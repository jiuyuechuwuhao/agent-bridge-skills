#!/usr/bin/env python3
"""Agent Bridge · 分支：Qoder CN

通道来源（全部实测，2026-10-07）
  App：/Applications/Qoder CN.app（Electron / VS Code 系）· 内置 qoder-cn-agent-sdk · cli 1.1.65
  读：~/.qoder-cn/projects/<项目>/<sessionId>.jsonl   （App 的会话存储；与 codex 的 rollout 同构）
      ~/.qoder-cn/logs/{sessions,runs}/               （运行日志）
  投递：CDP（必须带 --remote-debugging-port=9225 启动 App —— ⚠ 9222 已被 TRAE 占用）→ 定位输入框 → 注入 → 点「发送消息」
        实测：消息落进 App 会话存储 + 界面肉眼可见（已验证 2 次）

启动要求（关键）
  open -a "/Applications/Qoder CN.app" --args --remote-debugging-port=9225
  不带此参数则 CDP 不可用，投递通道失效。

已探明【不通】的路径（勿重试，2026-10-07 实测）
  ✗ CLI：qoderclicn --print --session-id <sid>
      通道本身可用（无头会话 exit 0 + 模型回复），但只落 CLI 自己的项目目录，
      App 界面不可见 ⇒ 不能作为"投递进 App"的手段（可作独立会话派单用）
  ✗ window.qoderDesktop.sendChatMessage：参数形状试 9 种皆不通；
      给 App 装记录器捕获为空 ⇒ App 自身发消息不走该接口
  ✗ 自动化任务 API：capabilities 只支持 triggerKinds=["schedule"] ⇒ 非即时投递
  ✗ 本地 MCP router 127.0.0.1:54620：鉴权头 X-Api-Key 正确但路由全 404

用法
  python3 qoder_cn_bridge.py status
  python3 qoder_cn_bridge.py sessions
  python3 qoder_cn_bridge.py read [--session <sid>] [-n 5]
  python3 qoder_cn_bridge.py send --session <sid> "<正文>"
  python3 qoder_cn_bridge.py progress [--session <sid>]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
QD = HOME / ".qoder-cn"
PROJECTS = QD / "projects"
CDP_PORT = int(os.environ.get("QODER_CDP_PORT", "9225"))   # ⚠ 9222 已被 TRAE 占用 ⇒ 改用 9225
CDP = f"http://127.0.0.1:{CDP_PORT}"
NODE = "/usr/local/bin/node"


# ── 工具 ─────────────────────────────────────────────────────
def cdp_alive() -> bool:
    """CDP 探活 —— ⚠ 必须验【端口归属】，不能只看"有没有人应答"。

    2026-10-08 实测教训：9222 被 TRAE SOLO CN 占用时，
    旧写法（`"Browser" in out` 即返回 True）照样报"可用" ⇒ 假阳性
    ⇒ 派单按"通道可用"往下走，实际投不进去、白跑一轮。
    判据：/json 的页面标题或 URL 必须能认出是 Qoder。
    """
    try:
        ver = subprocess.run(["curl", "-s", "--max-time", "5", f"{CDP}/json/version"],
                             capture_output=True, text=True, timeout=10).stdout
        if "Browser" not in ver:
            return False
        tl = subprocess.run(["curl", "-s", "--max-time", "5", f"{CDP}/json"],
                            capture_output=True, text=True, timeout=10).stdout
        low = (tl or "").lower()
        return ("qoder" in low) or ("loop-rich-editor" in low)
    except Exception:
        return False


def _tl_escape(s: str) -> str:
    """把字符串安全嵌进 JS 模板字面量（反引号）。

    ⚠ 2026-10-08 实测根因：json.dumps 产出的正文里含 `\\n`（反斜杠+n），
    直接塞进模板字面量会被【吃成真换行】⇒ 内层 JS 字符串断行 ⇒
    `SyntaxError: Invalid or unexpected token`，注入必失败。
    （症状特征：短文本/无换行的文本能过，一带换行的长正文立刻炸。）
    必须转义：反斜杠 → 双反斜杠；反引号；`${`。
    """
    return s.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")


def cdp_run_js(expr: str, timeout: int = 45) -> str:
    """在 App 渲染进程里执行 JS（经 CDP）。"""
    expr = _tl_escape(expr)          # ★ 关键：防模板字面量吃掉转义
    js = f"""
const H='{CDP}';
(async()=>{{
  const pages=await (await fetch(H+'/json/list')).json();
  const main=pages.find(p=>p.type==='page'&&/index\\.html/.test(p.url||''));
  if(!main){{console.log('NO_PAGE');process.exit(1)}}
  const ws=new WebSocket(main.webSocketDebuggerUrl);
  await new Promise(r=>ws.onopen=r);
  let id=0;const pend=new Map();
  ws.onmessage=e=>{{const m=JSON.parse(e.data);if(m.id&&pend.has(m.id)){{pend.get(m.id)(m);pend.delete(m.id)}}}};
  const send=(mm,pp={{}})=>new Promise(res=>{{const i=++id;pend.set(i,res);ws.send(JSON.stringify({{id:i,method:mm,params:pp}}))}});
  const r=await send('Runtime.evaluate',{{expression:`{expr}`,returnByValue:true,awaitPromise:true}});
  console.log(JSON.stringify(r?.result?.value ?? r?.result));
  ws.close();
}})().catch(e=>{{console.log('ERR:'+String(e.message||e));process.exit(1)}});
"""
    p = subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=timeout)
    out = (p.stdout or "").strip()
    # CDP 返回可能是 {"result":{"type":"string","value":"…"}} —— 统一解包
    try:
        obj = json.loads(out)
        if isinstance(obj, dict) and "result" in obj:
            r = obj["result"]
            if isinstance(r, dict) and "value" in r:
                return r["value"]
            return r
        return obj
    except Exception:
        return out


def find_session_files(sid: str | None = None):
    pat = f"{sid or '*'}.jsonl"
    fs = glob.glob(str(PROJECTS / "*" / pat))
    return sorted(fs, key=os.path.getmtime, reverse=True)


def sessions_from_disk():
    rows = []
    for f in glob.glob(str(PROJECTS / "*" / "*.jsonl")):
        d = Path(f).parent.name
        rows.append({
            "sessionId": Path(f).stem,
            "projectDir": d,
            "size": os.path.getsize(f),
            "mtime": time.strftime("%m-%d %H:%M", time.localtime(os.path.getmtime(f))),
            "path": f,
        })
    # 只保留有用户消息的（15 行以下的多为 CLI 空会话）
    keep = []
    for r in rows:
        try:
            n = sum(1 for _ in open(r["path"], encoding="utf-8", errors="replace"))
            r["lines"] = n
            if n >= 5:
                keep.append(r)
        except Exception:
            pass
    return sorted(keep, key=lambda x: -os.path.getmtime(x["path"]))


def live_session():
    """App 当前打开的会话（从页面 URL 的 #/chat/<sid> 取）"""
    try:
        out = subprocess.run(["curl", "-s", "--max-time", "5", f"{CDP}/json/list"],
                             capture_output=True, text=True, timeout=10).stdout
        for item in json.loads(out or "[]"):
            u = item.get("url") or ""
            if "#/chat/" in u:
                return u.split("#/chat/")[1].split("?")[0].split("/")[0]
    except Exception:
        pass
    return None


# ── 子命令 ───────────────────────────────────────────────────
def cmd_status(a):
    print("【Qoder CN 分支 · 状态】")
    print(f"  App 路径 : /Applications/Qoder CN.app")
    print(f"  App 进程 : {'✓ 在' if subprocess.run(['pgrep','-f','Qoder CN.app/Contents/MacOS'],capture_output=True).returncode==0 else '✗ 未运行'}")
    alive = cdp_alive()
    print(f"  CDP({CDP_PORT}): {'✓ 在（投递通道可用·已验端口归属）' if alive else '✗ 未开（需以 --remote-debugging-port=%d 启动）' % CDP_PORT}")
    live = live_session() if alive else None
    print(f"  当前界面会话: {live or '（未取到）'}")
    ss = sessions_from_disk()
    print(f"  会话文件 : {len(ss)} 条（有内容的）")
    for s in ss[:6]:
        print(f"     {s['mtime']}  {s['sessionId'][:8]}…  {s['lines']:5}行  {s['size']//1024:5}KB  {s['projectDir'][:38]}")
    return 0


def cmd_sessions(a):
    if cdp_alive():
        v = cdp_run_js("(async()=>{const s=await window.qoderDesktop.listChatSessions();return JSON.stringify(s.map(x=>({id:x.sessionId,title:x.title,ws:x.workspaceName,cwd:x.cwd})));})()")
        arr = None
        try:
            arr = json.loads(v)
            if isinstance(arr, str):
                arr = json.loads(arr)          # CDP 结果可能双重编码
        except Exception:
            arr = None
        if isinstance(arr, list):
            print(f"  【App 会话目录 · {len(arr)} 条（经 App 官方接口）】")
            for x in arr[:20]:
                print(f"    {str(x.get('id'))[:8]}…  {str(x.get('title'))[:34]:36} {str(x.get('ws'))[:20]}")
            return 0
    print("  （CDP 不可用或解析失败，回退磁盘）")
    for s in sessions_from_disk()[:20]:
        print(f"    {s['mtime']}  {s['sessionId'][:8]}…  {s['lines']}行  {s['projectDir'][:40]}")
    return 0


def cmd_read(a):
    sid = a.session or live_session()
    fs = find_session_files(sid)
    if not fs:
        print(f"  ✗ 未找到会话文件（sid={sid}）")
        return 1
    f = fs[0]
    print(f"  【会话 {Path(f).stem[:8]}…】{f}")
    lines = open(f, encoding="utf-8", errors="replace").read().splitlines()
    print(f"  {len(lines)} 行 / {os.path.getsize(f)} B / 改于 {time.strftime('%H:%M:%S', time.localtime(os.path.getmtime(f)))}")
    shown = 0
    for ln in reversed(lines):
        if shown >= a.n:
            break
        try:
            d = json.loads(ln)
        except Exception:
            continue
        t = d.get("type")
        if t not in ("user", "assistant"):
            continue
        # 结构：{type, timestamp, message:{content:[{type:'text',text}]}}
        msg = d.get("message") or {}
        parts = []
        c = msg.get("content")
        if isinstance(c, list):
            for x in c:
                if isinstance(x, dict) and x.get("type") == "text":
                    parts.append(x.get("text") or "")
        elif isinstance(c, str):
            parts.append(c)
        if not parts and d.get("humanInput"):
            parts.append(str((d.get("humanInput") or {}).get("text") or ""))
        txt = " ".join(parts).strip()
        if not txt:
            continue
        ts = str(d.get("timestamp") or "")[:19].replace("T", " ")
        print(f"    [{ts}] [{t}] {txt[:220]}")
        shown += 1
    return 0


def _watch_register(text, session=""):
    """投递成功后的盯梢登记（投递回执 = 登记凭证）；失败绝不影响投递结果。"""
    try:
        _p = os.path.expanduser("~/.hermes/skills/auto-cruise/bin")
        if _p not in sys.path:
            sys.path.insert(0, _p)
        from watch_registry import register_bridge_delivery
        return register_bridge_delivery(
            branch="qoder-cn", session=str(session or ""), text=str(text or ""),
            source="bridge:qoder-cn")
    except Exception:
        return None


def cmd_send(a):
    if not cdp_alive():
        print(f"  ✗ CDP 不可用：请以 `open -a \"/Applications/Qoder CN.app\" --args --remote-debugging-port={CDP_PORT}` 启动")
        return 2
    sid = a.session or live_session()
    if not sid:
        print("  ✗ 未指定会话，且取不到当前界面会话")
        return 3
    fs = find_session_files(sid)
    before = os.path.getsize(fs[0]) if fs else 0
    before_lines = sum(1 for _ in open(fs[0], encoding="utf-8", errors="replace")) if fs else 0

    text = a.text
    # ① 切到目标会话（若当前不是）
    if cdp_alive() and live_session() != sid:
        sw = cdp_run_js(f"(async()=>{{try{{await window.qoderDesktop.openChatSession({json.dumps(sid)});return 'OPENED'}}catch(e){{return 'ERR:'+String(e.message)}}}})()")
        time.sleep(2)
        # ★ 2026-10-17 修：此前【不校验切换结果】——openChatSession 跨工作区切不动时，
        #   会静默把消息发到【当前打开的会话】（响亮失败 vs 静默错发，已实测踩中）。
        now_sid = live_session()
        if str(sw).strip() != "OPENED" or (now_sid and now_sid != sid):
            print(f"  ✗ 切不到目标会话 {sid}")
            print(f"    openChatSession 返回: {sw} · 当前界面会话: {now_sid}")
            print(f"    ⇒ 目标多半在【另一个工作区】，CDP 无法跨工作区跳。")
            print(f"    请先在 Qoder CN 里打开该工作区，或改用当前工作区内的会话。")
            return 7

    # ② 注入文本
    inj = cdp_run_js("(()=>{const ed=document.querySelector('div.loop-rich-editor')||document.querySelector('[contenteditable=\"true\"]');if(!ed)return 'NO_INPUT';ed.focus();const s=window.getSelection();s.removeAllRanges();const r=document.createRange();r.selectNodeContents(ed);s.addRange(r);document.execCommand('insertText',false," + json.dumps(text) + ");return 'INJ='+(ed.innerText||'').length;})()")
    print(f"  ① 注入: {inj}")
    if "NO_INPUT" in str(inj):
        return 4
    time.sleep(0.7)

    # ③ 点发送
    clk = cdp_run_js("(()=>{const b=[...document.querySelectorAll('button')].find(x=>(x.getAttribute('aria-label')||'')==='发送消息');if(!b)return 'NO_BTN';if(b.disabled)return 'DISABLED';b.click();return 'CLICKED';})()")
    print(f"  ② 发送: {clk}")
    if "CLICKED" not in str(clk):
        return 5
    time.sleep(1)
    # 【2026-11-14 Owner 亲令·默认双 Enter】点发送后补两发 Enter（CDP keyDown/keyUp 到焦点输入框）·防字留 composer 假绿
    try:
        for _ in range(2):
            cdp_run_js("(()=>{const ed=document.querySelector('div.loop-rich-editor');if(!ed)return 'NO_ED';ed.focus();return 'FOCUSED';})()")
            import subprocess as _sp
            _sp.run(['osascript', '-e', 'tell application "System Events" to key code 126'], capture_output=True, timeout=5)  # 不弹错
            _sp.run(['osascript', '-e', 'tell application "System Events" to key code 36'], capture_output=True, timeout=5)   # 36=Return
            time.sleep(0.5)
        print("  ②b 补发双 Enter: DONE")
    except Exception as _e:
        print(f"  ②b 补发 Enter 异常（不阻断·有排空校验兜底）: {str(_e)[:60]}")
    time.sleep(3)

    # ④ 校验（输入框清空 + 文件增长）
    # ⚠ 有界轮询 —— 判"未送达"必须留观察窗口（2026-10-08 实测：固定 sleep 4s
    #    就判会把"已送达"误判成"文件未增长"；队列式落盘/长正文渲染都要等）。
    empty = "?"
    after = before
    after_lines = before_lines
    for _ in range(10):
        empty = cdp_run_js("(()=>{const ed=document.querySelector('div.loop-rich-editor');return String((ed?.innerText||'').length);})()")
        fs2 = find_session_files(sid)
        after = os.path.getsize(fs2[0]) if fs2 else 0
        after_lines = sum(1 for _ in open(fs2[0], encoding="utf-8", errors="replace")) if fs2 else 0
        if (after > before) or (after_lines > before_lines):
            break
        time.sleep(4)
    ok = (after > before) or (after_lines > before_lines)
    print(f"  ③ 校验: 输入框残留={empty} · 会话 {before_lines}→{after_lines} 行 / {before}→{after} B")
    if ok and str(empty).strip() in ("0", "1"):
        print("  ✓ 已送达（会话文件增长 + 输入框清空）")
        _watch_register(text, sid)
        return 0
    print("  ✗ 未能确认送达（文件未增长）")
    return 6


def cmd_progress(a):
    sid = a.session or live_session()
    fs = find_session_files(sid)
    if not fs:
        print("  ✗ 未找到会话")
        return 1
    f = fs[0]
    st = HOME / ".hermes/cache/agent-bridge-progress.json"
    try:
        d = json.loads(st.read_text())
    except Exception:
        d = {}
    d[f"qoder-cn:{Path(f).stem}"] = os.path.getsize(f)
    st.parent.mkdir(parents=True, exist_ok=True)
    st.write_text(json.dumps(d, ensure_ascii=False, indent=2))
    print(f"  ✓ 基线已记：qoder-cn:{Path(f).stem[:8]}… = {os.path.getsize(f)} B")
    return 0


def cmd_probe(a):
    """只读活体探测（不写 progress 基线）：会话文件 mtime/size。"""
    sid = a.session or live_session()
    fs = find_session_files(sid)
    if not fs:
        print(json.dumps({"ok": False, "branch": "qoder-cn", "session": sid or "",
                          "error": "no_session"}, ensure_ascii=False))
        return 1
    f = fs[0]
    st = os.stat(f)
    print(json.dumps({
        "ok": True, "branch": "qoder-cn", "session": Path(f).stem,
        "size": st.st_size, "last_activity_ts": st.st_mtime,
        "idle_min": round((time.time() - st.st_mtime) / 60, 1),
        "source": "session-jsonl",
    }, ensure_ascii=False))
    return 0


def cmd_selftest(a=None):
    """零 token 自检：只验通道各环节就绪，不发任何消息。退出码 0 全绿 / 2 断链。"""
    fails = []
    print("  [1/3] Qoder CN App 进程 …")
    try:
        n = len(set(subprocess.run(["pgrep", "-f", "Qoder CN.app/Contents/MacOS"], capture_output=True, text=True).stdout.split())
                    | set(subprocess.run(["pgrep", "-f", "Qoder CN"], capture_output=True, text=True).stdout.split())
                    | set(subprocess.run(["pgrep", "-x", "Qoder CN"], capture_output=True, text=True).stdout.split()))
    except Exception:
        n = 0
    if n > 0:
        print(f"        ✓ {n} 个进程")
    else:
        print("        ✗ 未在跑"); fails.append("App 未运行")
    print(f"  [2/3] CDP {CDP_PORT} 可应答且端口归属正确 …")
    if cdp_alive():
        print(f"        ✓ {CDP}（含端口归属校验）")
    else:
        print(f"        ✗ {CDP} 不可用或无归属"); fails.append(f"CDP {CDP_PORT} 不可用")
    print("  [3/3] 会话目录可读 …")
    try:
        ss = sessions_from_disk()
    except Exception:
        ss = []
    if ss:
        print(f"        ✓ {len(ss)} 个会话")
    else:
        print("        ✗ 无会话"); fails.append("会话目录不可读")
    if fails:
        print("  ⇒ 断链：" + " · ".join(fails))
        return 2
    print("  ⇒ 通道就绪 ✓")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Agent Bridge · Qoder CN 分支")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("selftest").set_defaults(fn=cmd_selftest)
    sub.add_parser("sessions").set_defaults(fn=cmd_sessions)
    p = sub.add_parser("read"); p.add_argument("--session"); p.add_argument("-n", type=int, default=5); p.set_defaults(fn=cmd_read)
    p = sub.add_parser("send"); p.add_argument("--session"); p.add_argument("text"); p.set_defaults(fn=cmd_send)
    p = sub.add_parser("progress"); p.add_argument("--session"); p.set_defaults(fn=cmd_progress)
    p = sub.add_parser("probe"); p.add_argument("--session"); p.set_defaults(fn=cmd_probe)
    a = ap.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()