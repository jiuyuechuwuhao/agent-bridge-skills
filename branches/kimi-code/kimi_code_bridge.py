#!/usr/bin/env python3
"""Agent Bridge · 分支：Kimi Code（Kimi Code.app com.kimi.code.desktop v1.1.3+）

通道定型（2026-10-25 实测）：官方 CLI（通道等级 2）× App 共享会话库
- 投递：cd <会话cwd> && ~/.kimi-code/bin/kimi -S session_<id> -p "<正文>"
- 会话库：~/.kimi-code/sessions/wd_*/session_*/（CLI 与桌面 App 共享，App 空间=workspace）
- 读：agents/main/wire.jsonl 事件流（turn.prompt/context.append_message/
      context.append_loop_event(content.part)/usage.record）
- 模型：会话绑定 modelAlias（App 侧可选 K3.1 Pro；CLI 新会话默认 kimi-for-coding，
  换模型需在 ~/.kimi-code/config.toml 注册 [models."kimi-code/k3.1-pro"] 或用 App 内会话）

用法：
  status                          工作区+会话盘点
  spaces                          列工作区（App 空间）
  read  <session_id>              读会话事件流（默认尾部 20 条实质事件）
  send  <session_id> "<正文>"     投递（CLI 续会话；不等待回复；同会话排他锁串行）
  deliver <session_id> "<正文>"   投递+有界轮询验证回复落盘（同会话排他锁串行）
  new   <工作区目录> "<正文>"      在工作区新建会话（cwd 绑定→App 空间归位）
  launch                          冷启动 App（UI 可见性用；CLI 投递不依赖它）
  selftest                        零打扰自检（退出码 0=通 2=断链）

退出码对齐全套件约定：0 成功 / 1 失败 / 2 通道不可用 / 3 未定位会话 / 6 未确认送达
"""
import json, os, sys, time, subprocess, glob, asyncio, fcntl, hashlib
from contextlib import contextmanager

HOME = os.path.expanduser("~")
KIMI = f"{HOME}/.kimi-code/bin/kimi"
ROOT = f"{HOME}/.kimi-code"
SESSIONS = f"{ROOT}/sessions"
SERVER_INST = f"{ROOT}/server/instances"
LOCK_DIR = f"{ROOT}/bridge-locks"
HELP_FLAGS = {"-h", "--help", "help", "-V", "--version"}


def _die(code, msg):
    print(msg, file=sys.stderr)
    sys.exit(code)


def _load_sessions():
    """返回 [(session_id, workspace_dir, state_dict, mtime)]，最近优先。"""
    out = []
    for st in sorted(glob.glob(f"{SESSIONS}/wd_*/session_*"), key=os.path.getmtime, reverse=True):
        sj = os.path.join(st, "state.json")
        if not os.path.exists(sj):
            continue
        try:
            state = json.load(open(sj, encoding="utf-8"))
        except Exception:
            continue
        sid = state.get("id") or os.path.basename(st)
        out.append((sid, os.path.basename(st), state, os.path.getmtime(sj)))
    return out


def _wire(sid):
    for wd in glob.glob(f"{SESSIONS}/wd_*"):
        p = os.path.join(wd, sid, "agents", "main", "wire.jsonl")
        if os.path.exists(p):
            return p
    return None


def cmd_status():
    if not os.path.exists(KIMI):
        _die(2, f"✗ CLI 不存在: {KIMI}")
    v = subprocess.run([KIMI, "--version"], capture_output=True, text=True).stdout.strip()
    hb = 0
    for f in glob.glob(f"{SERVER_INST}/*"):
        try:
            d = json.load(open(f))
            hb = max(hb, d.get("heartbeat_at", 0))
        except Exception:
            pass
    fresh = "✓ 新鲜" if time.time() * 1000 - hb < 600_000 else "⚠ 陈旧(>10min)"
    print(f"CLI: {v} | server 心跳: {time.strftime('%H:%M:%S', time.localtime(hb/1000))} {fresh}")
    for sid, wd, st, mt in _load_sessions()[:10]:
        title = (st.get("title") or "?")[:30]
        cwd = st.get("cwd", "?")
        print(f"  {sid[:24]}  [{time.strftime('%m-%d %H:%M', time.localtime(mt))}] {title}  @ {os.path.basename(cwd)}")


def cmd_spaces():
    try:
        w = json.load(open(f"{ROOT}/workspaces.json"))
    except Exception:
        _die(2, "✗ workspaces.json 不可读")
    for wid, meta in (w.get("workspaces") or {}).items():
        print(f"  {wid}  {meta.get('name','?')}  root={meta.get('root','?')}")


def cmd_read(sid):
    p = _wire(sid)
    if not p:
        _die(3, f"✗ 未定位会话: {sid}")
    events = []
    for l in open(p, encoding="utf-8"):
        try:
            d = json.loads(l)
        except Exception:
            continue
        t = d.get("type", "")
        if t == "turn.prompt":
            txt = "".join(c.get("text", "") for c in (d.get("input") or []) if isinstance(c, dict))
            events.append(("USER", txt))
        elif t == "context.append_loop_event":
            part = (d.get("event") or {}).get("part") or {}
            if part.get("type") == "text":
                events.append(("ASSISTANT", part.get("text", "")))
    print(f"会话 {sid} · 实质事件 {len(events)} 条 · 显示尾部：")
    for role, txt in events[-20:]:
        print(f"[{role}] {txt[:400]}")


def _kimi_run(cwd, sid, text, timeout=None):
    """在会话 cwd 下用 CLI 续会话投递。返回 (rc, stdout)。
    永不设超时、CLI 单独成会话组：2026-12-04 两次事故——外层限时一到就 kill 掉正在施工的 CLI，
    会话半路夭折、完成回报发不出（t731 被 280 秒包装器杀、t732 被 new 的 600 秒杀）。
    调用方不想等就用后台方式起桥，绝不靠超时杀进程。"""
    r = subprocess.run([KIMI, "-S", sid, "-p", text], capture_output=True,
                       text=True, timeout=timeout, cwd=cwd, start_new_session=True)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _wire_tail_count(p):
    n = 0
    for l in open(p, encoding="utf-8"):
        try:
            d = json.loads(l)
        except Exception:
            continue
        if d.get("type") == "context.append_loop_event":
            part = (d.get("event") or {}).get("part") or {}
            if part.get("type") == "text":
                n += 1
    return n


@contextmanager
def _session_lock(key):
    """同一会话只允许一个 CLI 施工进程；send/deliver 在此串行，App 另席不参与施工。"""
    os.makedirs(LOCK_DIR, exist_ok=True)
    name = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24] + ".lock"
    f = open(os.path.join(LOCK_DIR, name), "a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f"⏳ 同一会话已有 CLI 在跑，排队等待: {key}", file=sys.stderr, flush=True)
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        f.seek(0)
        f.truncate()
        f.write(str(os.getpid()))
        f.flush()
        yield
    finally:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        finally:
            f.close()


@contextmanager
def _workspace_lock(workspace):
    """同一工作区只允许一个 CLI 写手；new/send/deliver 共用，防止并发回写同一文件。"""
    os.makedirs(LOCK_DIR, exist_ok=True)
    key = 'workspace:' + os.path.realpath(workspace)
    name = hashlib.sha256(key.encode('utf-8')).hexdigest()[:24] + '.lock'
    f = open(os.path.join(LOCK_DIR, name), 'a+', encoding='utf-8')
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        f.seek(0)
        f.truncate()
        f.write(str(os.getpid()))
        f.flush()
        yield
    finally:
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        finally:
            f.close()


def _dispatch(sid, text, wait_reply):
    ss = {s[0]: s for s in _load_sessions()}
    key = sid if sid in ss else (f"session_{sid}" if f"session_{sid}" in ss else None)
    if not key:
        _die(3, f"✗ 未定位会话: {sid}（现有: {[s[0][:28] for s in _load_sessions()[:5]]}）")
    _, wd, state, _ = ss[key]
    # 会话的工作目录键名是 workDir（2026-12-04 实测）；只读 cwd 会让续投落到主目录，
    # CLI 报「Session was created under a different directory」——续投失败＝会话停在那里没人接。
    cwd = state.get("workDir") or state.get("cwd") or os.path.expanduser("~")
    wire = _wire(key)
    if not wire:
        _die(2, "✗ wire.jsonl 不存在")
    before = _wire_tail_count(wire)
    size_before = os.path.getsize(wire)
    try:
        with _workspace_lock(cwd):
            with _session_lock(key):
                rc, out = _kimi_run(cwd, key, text)
    except subprocess.TimeoutExpired:
        _die(1, "✗ CLI 超时（300s）")
    if rc != 0:
        _die(1, f"✗ CLI 退出码 {rc}: {out[:300]}")
    if not wait_reply:
        print(f"✓ 已投递（未等回复）: {key}")
        return
    # 有界轮询验证回复（12×10s）
    for _ in range(12):
        time.sleep(10)
        after = _wire_tail_count(wire)
        if after > before or os.path.getsize(wire) > size_before:
            # 取最新 assistant 文本
            last = ""
            for l in open(wire, encoding="utf-8"):
                try:
                    d = json.loads(l)
                except Exception:
                    continue
                if d.get("type") == "context.append_loop_event":
                    part = (d.get("event") or {}).get("part") or {}
                    if part.get("type") == "text":
                        last = part.get("text", "")
            print(f"✓ 已送达且回复落盘: {key}\n回复: {last[:400]}")
            return
    _die(6, "✗ 已投递但 120s 内未确认回复落盘（可能仍在生成，稍后用 read 复核）")


def _ui_refresh(target_sid=None):
    """投递后让 App 立即可见（根因：App 侧栏列表来自 server 内存 registry，
    外部 CLI 新建会话不进 registry，侧栏+软刷新都刷不出来）。
    解法：CDP 把 App 的会话页直接导航到目标会话 —— 会话当场弹开，必然可见。
    target_sid 带前缀（session_xxx）。"""
    import urllib.request
    try:
        out = subprocess.run(["lsof", "-iTCP", "-sTCP:LISTEN", "-P", "-n"],
                             capture_output=True, text=True, timeout=10).stdout
        ports = sorted({int(l.split()[8].rsplit(":", 1)[1]) for l in out.splitlines()
                        if "Kimi" in l and l.split()[8].startswith("127.0.0.1:")}, reverse=True)
    except Exception:
        return "（UI 可见化跳过：端口探测失败）"
    for port in ports:
        try:
            ts = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3))
        except Exception:
            continue
        pages = [t for t in ts if t.get("type") == "page" and "sessions/session_" in (t.get("url") or "")]
        if not pages:
            continue  # 不是 Kimi Code 的 CDP
        for t in pages:
            try:
                import websockets
                url = f"app://renderer/sessions/{target_sid}" if target_sid else "app://renderer/sessions"
                ok = asyncio.run(_ws_navigate(t["webSocketDebuggerUrl"], target_sid or "sessions"))
            except Exception:
                ok = False
        return ((f"✓ App 已弹开目标会话（CDP {port} → {target_sid[:24]}…）" if ok
                 else f"⚠ 导航未粘住，请在 App 内手动切换到 {target_sid[:24]}…") if target_sid
                else "✓ App 会话页已刷新")
    return "（UI 可见化跳过：App 未带调试口——用 launch 子命令带口启动后即可实时可见）"


async def _ws_navigate(url, target, retries=3):
    """把 App 会话页导航到目标会话（让会话当场弹开）。
    ⚠ 实测边界：界面只能显示 App 启动时点的会话状态（server 启动快照），
    CLI 启动后补写的回合界面看不到——这不是导航失败，是 Kimi Code 架构限制。
    禁止 location.reload()：实测会把会话页卡死在"正在打开会话…"。"""
    import websockets
    async with websockets.connect(url, max_size=10 * 1024 * 1024) as ws:
        for _ in range(retries):
            await ws.send(json.dumps({"id": 1, "method": "Page.navigate",
                                      "params": {"url": f"app://renderer/sessions/{target}"}}))
            await asyncio.sleep(3)
            await ws.send(json.dumps({"id": 2, "method": "Runtime.evaluate",
                                      "params": {"expression": "location.href",
                                                 "returnByValue": True}}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == 2:
                    break
            href = (m.get("result", {}).get("result", {}) or {}).get("value", "")
            if target in href:
                return True
            await asyncio.sleep(2)
        return False


async def _ws_reload(url):
    import websockets
    async with websockets.connect(url, max_size=10 * 1024 * 1024) as ws:
        await ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                                  "params": {"expression": "location.reload(); 1", "returnByValue": True}}))
        await asyncio.sleep(1)


def cmd_send(sid, text):
    key = sid if sid.startswith("session_") else f"session_{sid}"
    _dispatch(sid, text, wait_reply=False)
    print(_ui_refresh(key))


def cmd_deliver(sid, text):
    key = sid if sid.startswith("session_") else f"session_{sid}"
    _dispatch(sid, text, wait_reply=True)
    print(_ui_refresh(key))


def cmd_new(workspace, text):
    if not os.path.isdir(workspace):
        _die(3, f"✗ 工作区目录不存在: {workspace}")
    try:
        with _workspace_lock(workspace):
            r = subprocess.run([KIMI, "-p", text], capture_output=True, text=True,
                               timeout=None, cwd=workspace, start_new_session=True)
    except subprocess.TimeoutExpired:
        _die(1, "✗ CLI 超时")
    if r.returncode != 0:
        _die(1, f"✗ 新建失败: {(r.stdout or '') + (r.stderr or '')[:300]}")
    print((r.stdout or "")[-600:] or "✓ 已执行（回显为空，用 status 查新会话）")
    newest = max(glob.glob(f"{SESSIONS}/wd_*/session_*"), key=os.path.getmtime, default="")
    if newest:
        print(_ui_refresh(os.path.basename(newest)))


def cmd_pop(sid):
    """程序化「重试连接」：CLI 会话不在 App 启动快照里·侧栏刷不出——
    退 App→带调试口重启（重启时 server 重新拉 registry·CLI 会话入列）→CDP 弹开目标会话。
    2026-11-12 Owner 令：派完必须 App 端立即可见·不等人工点重试连接。"""
    import subprocess as sp, time
    sp.run(["osascript", "-e", 'quit app "Kimi Code"'], capture_output=True)
    time.sleep(3)
    sp.run(["pkill", "-f", "Kimi Code"], capture_output=True)
    time.sleep(2)
    sp.run(["open", "-a", "Kimi Code", "--args", "--remote-debugging-port=9228"])
    time.sleep(12)
    print(_ui_refresh(sid))


def cmd_launch():
    """冷启动并带调试口（保证投递后可软刷新侧栏）。已带口则不动。"""
    import subprocess as sp
    out = sp.run(["lsof", "-iTCP", "-sTCP:LISTEN", "-P", "-n"], capture_output=True, text=True).stdout
    if "Kimi" in out:
        print("✓ App 已在跑")
        return
    sp.run(["osascript", "-e", 'quit app "Kimi Code"'], capture_output=True)
    time.sleep(3)
    sp.run(["pkill", "-f", "Kimi Code"], capture_output=True)
    time.sleep(2)
    sp.run(["open", "-a", "Kimi Code", "--args", "--remote-debugging-port=9228"])
    time.sleep(10)
    print("✓ 已带调试口 9228 启动（投递后侧栏可实时软刷新）")


def cmd_selftest():
    """零打扰自检：CLI 在位 / server 心跳新鲜 / 会话库可读。退出码 0=通 2=断链。"""
    ok = True
    if not (os.path.exists(KIMI) and os.access(KIMI, os.X_OK)):
        print("✗ CLI 缺失或不可执行"); ok = False
    hb = 0
    for f in glob.glob(f"{SERVER_INST}/*"):
        try:
            hb = max(hb, json.load(open(f)).get("heartbeat_at", 0))
        except Exception:
            pass
    if hb and time.time() * 1000 - hb < 3_600_000:
        print("✓ server 心跳新鲜")
    else:
        print("⚠ server 心跳陈旧/缺失（App 未跑？CLI 投递仍可用，UI 可见性受影响）")
    if not os.path.isdir(SESSIONS):
        print("✗ 会话目录缺失"); ok = False
    else:
        n = len(_load_sessions())
        print(f"✓ 会话库可读（{n} 个会话）")
    sys.exit(0 if ok else 2)


def main():
    a = sys.argv[1:]
    if not a or a[0] in HELP_FLAGS:
        print(__doc__)
        return
    cmd, rest = a[0], a[1:]
    if cmd == "status": cmd_status()
    elif cmd == "spaces": cmd_spaces()
    elif cmd == "read" and rest: cmd_read(rest[0])
    elif cmd == "send" and len(rest) >= 2: cmd_send(rest[0], " ".join(rest[1:]))
    elif cmd == "deliver" and len(rest) >= 2: cmd_deliver(rest[0], " ".join(rest[1:]))
    elif cmd == "new" and len(rest) >= 2: cmd_new(rest[0], " ".join(rest[1:]))
    elif cmd == "launch": cmd_launch()
    elif cmd == "pop" and rest: cmd_pop(rest[0])
    elif cmd == "selftest": cmd_selftest()
    else: print(__doc__)


if __name__ == "__main__":
    main()
