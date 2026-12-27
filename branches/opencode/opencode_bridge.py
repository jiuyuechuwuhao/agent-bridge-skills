#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
opencode_bridge.py —— Agent Bridge · 分支：OpenCode

两条通道：
  · CLI 通道（官方）  ~/.local/bin/opencode  run/serve/attach/session/export
                      已实测：run -m <model> "..." → exit 0 · 落库会话
  · APP 通道（CDP）   须以 --remote-debugging-port=9223 启动
                      div[contenteditable][aria-label="提示词"] + button[aria-label="发送"]
                      ⚠ 用 9223，避开 Trae 占用的 9222

⚠ 关键事实（2026-10-08 实测）：
  · App 的本地服务 127.0.0.1:49220 用 HTTP Basic 鉴权，密码 = 每次启动随机 UUID
    （App 源码：const password = randomUUID()）→ 不落盘、外部拿不到 ⇒ 不走它
  · CLI 与 App 共享后端（~/.local/share/opencode/{opencode.db, storage}）
  · CLI 建的会话落库，但不保证出现在 App 界面上 ⇒ 要"界面肉眼可见"必须走 CDP

⚠ 模型铁律（2026-10-18 实测修复）：
  · 默认模型 = ~/.config/opencode/opencode.jsonc 的 "model": "kimi/kimi-for-coding"
    ⇒ `opencode run "<任务>"` 不带 -m 直接可用；-m 仅用于临时覆盖
  · 默认解析顺序（Opencode 1.2.27 源码）：
      ① config.model → ② state/model.json 的 recent（跳过已不存在的模型）
      → ③ config.provider 里第一个 provider 的排序首模型
    本机曾因 ① 为空、② 全是已下线的 free 模型，回退到 ③ minimaxio/MiniMax-M3（坏 key 2049）。
  · 禁用默认：minimaxio/MiniMax-M3（invalid api key 2049）；
              opencode/*-free（外部 CLI 禁）；
              zaiwen/*（余额不足，实测 Insufficient balance）
  · 只改 model 字段，禁止改动/覆盖任何 api key。

退出码：0 已送达 / 2 CDP 未开 / 4 未找到输入框 / 5 发送键不可用 / 6 未能确认
"""
import argparse
import base64
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request

HOME = os.path.expanduser("~")
APP = "/Applications/OpenCode.app"
import glob as _glob
_new = sorted(_glob.glob(f"{HOME}/Library/Application Support/rune-opencode.stable/cli/*/opencode-cli"))
CLI = _new[-1] if _new else f"{HOME}/.local/bin/opencode"
NEW_CLI = bool(_new)
DEFAULT_MODEL = "magpie/aws-quick/advanced"
SPACE_DIRS = {
 "Downloads": f"{HOME}/Downloads",
}
_space_name = os.environ.get("AGENT_BRIDGE_OPENCODE_SPACE_NAME", "").strip()
_space_dir = os.environ.get("AGENT_BRIDGE_OPENCODE_SPACE_DIR", "").strip()
if _space_name and _space_dir:
    SPACE_DIRS[_space_name] = os.path.expanduser(_space_dir)
DEFAULT_SPACE = _space_name or "Downloads"
CDP_PORT = 9223
CDP = f"http://127.0.0.1:{CDP_PORT}"

INPUT_JS_SEL = 'div[contenteditable="true"][aria-label="提示词"]'
SEND_JS_SEL = 'button[aria-label="发送"]'
CONFIG_PATHS = (f"{HOME}/.config/opencode/opencode.jsonc",
                f"{HOME}/.config/opencode/opencode.json")


def configured_model() -> str:
    """只读全局配置里的默认 model（不碰 key、不写配置）。"""
    for p in CONFIG_PATHS:
        try:
            with open(p, encoding="utf-8") as f:
                m = re.search(r'"model"\s*:\s*"([^"]+)"', f.read())
            if m:
                return m.group(1)
        except Exception:
            continue
    return ""


# ───────────────── CDP ─────────────────

def cdp_alive() -> bool:
    try:
        with urllib.request.urlopen(f"{CDP}/json/version", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def _targets():
    try:
        with urllib.request.urlopen(f"{CDP}/json", timeout=5) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return []


def run_js(expr: str, timeout: int = 45) -> str:
    ts = [t for t in _targets() if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    if not ts:
        return "NO_TARGET"
    m = re.match(r"ws://([^:/]+):(\d+)(/.*)", ts[0]["webSocketDebuggerUrl"])
    host, port, path = m.group(1), int(m.group(2)), m.group(3)

    def rd(s, n):
        b = b""
        while len(b) < n:
            c = s.recv(n - len(b))
            if not c:
                raise EOFError
            b += c
        return b

    try:
        s = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        s.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
                   f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                   f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += s.recv(4096)

        def send(obj):
            p = json.dumps(obj).encode()
            h = bytearray([0x81])
            n = len(p)
            if n < 126:
                h.append(0x80 | n)
            elif n < 65536:
                h.append(0x80 | 126); h += n.to_bytes(2, "big")
            else:
                h.append(0x80 | 127); h += n.to_bytes(8, "big")
            msk = os.urandom(4); h += msk
            s.sendall(bytes(h) + bytes(b ^ msk[i % 4] for i, b in enumerate(p)))

        def recv():
            h = rd(s, 2)
            ln = h[1] & 0x7F
            if ln == 126:
                ln = int.from_bytes(rd(s, 2), "big")
            elif ln == 127:
                ln = int.from_bytes(rd(s, 8), "big")
            return rd(s, ln)

        send({"id": 1, "method": "Runtime.evaluate",
              "params": {"expression": expr, "returnByValue": True, "awaitPromise": True}})
        while True:
            j = json.loads(recv().decode("utf-8", "replace"))
            if j.get("id") == 1:
                s.close()
                r = j.get("result", {}).get("result", {})
                return str(r.get("value", r.get("description", "NO_VALUE")))
    except Exception as e:
        return f"CDP_ERR:{e}"


# ───────────────── 命令 ─────────────────

def cli(*args, timeout=180):
    try:
        r = subprocess.run([CLI, *args], capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "(超时)"
    except Exception as e:
        return 1, str(e)


def cmd_status(a):
    run = bool(subprocess.run(["pgrep", "-f", f"{APP}/Contents/MacOS/OpenCode"],
                              capture_output=True).stdout.strip())
    print("【OpenCode 分支 · 状态】")
    print(f"  App          : {'✓ 在跑' if run else '✗ 未运行'}  ({APP})")
    print(f"  通道         : {'✓ APP后台服务(new CLI, Tauri版无CDP)' if NEW_CLI else ('✓ CDP' if cdp_alive() else '✗ CDP未开')}")
    print(f"  CLI          : {'✓ ' + CLI if os.path.exists(CLI) else '✗ 未找到'}")
    rc, out = cli("--version", timeout=30)
    print(f"  CLI 版本     : {out.strip().splitlines()[-1][:40] if rc == 0 else '（取不到）'}")
    print(f"  CLI 默认模型 : {configured_model() or '（config 未设 model；按 recent/首 provider 回退）'}")
    print(f"  send新建模型 : {DEFAULT_MODEL}（仅send新建会话；指定会话cli须显式-m与会话当前模型一致）")
    rc2, out2 = cli("session", "list", timeout=60)
    n = len([x for x in out2.splitlines() if x.strip().startswith("ses_")])
    print(f"  会话数       : {n}（CLI 读，App 共享同一后端）")
    print(f"  后端         : ~/.local/share/opencode/{{opencode.db, storage}}")
    print(f"  本地服务     : ✗ 49220 用 Basic 鉴权·密码随机 UUID 不落盘（不走它）")
    return 0


def cmd_sessions(a):
    rc, out = cli("session", "list", timeout=60)
    print("【会话列表（opencode session list）】" if rc == 0 else f"【失败 rc={rc}】")
    for ln in out.splitlines()[:25]:
        print("  " + ln[:150])
    return 0


def cmd_read(a):
    rc, out = cli("session", "list", timeout=60)
    sids = [ln.split()[0] for ln in out.splitlines() if ln.strip().startswith("ses_")]
    if not sids:
        print("  无会话"); return 0
    sid = a.session or sids[0]
    rc2, out2 = cli("session", "export", sid, timeout=120) if NEW_CLI else cli("export", sid, timeout=120)
    if rc2 != 0:
        print(f"  export 失败 rc={rc2}: {out2[:200]}"); return 0
    try:
        d = json.loads(out2)
        msgs = d.get("messages") or d.get("session", {}).get("messages") or []
        print(f"【会话 {sid} · {len(msgs)} 条消息（末 {a.lines}）】")
        for m in msgs[-a.lines:]:
            role = m.get("role") or m.get("type") or "?"
            txt = str(m.get("text") or "")
            for p in (m.get("parts") or m.get("content") or []):
                if isinstance(p, dict) and p.get("type") == "text":
                    txt += str(p.get("text", ""))
            txt = re.sub(r"\s+", " ", txt).strip()
            print(f"  [{role}] {txt[:200]}")
    except Exception as e:
        print(f"  解析失败: {e}")
        print("  " + out2[:400])
    return 0


def _spaces_js():
    """列出侧栏项目空间。

    ⚠ 锚定方式（2026-10-08 修正）：**按「新建会话」按钮文字做文本锚定**，
    不再依赖 Tailwind 类名 —— App 更新后项目行的 class 已从 `group/project`
    变成裸 `group`（旧写法 class 匹配直接失效 → SPACE_NOT_FOUND）。
    结构：项目行 = 最内层「含『新建会话』文字」的容器；其文本去掉该按钮文字即项目名。
    """
    return ("(()=>{const out=[];"
            "document.querySelectorAll('div[class*=\"group\"]').forEach(e=>{"
            "const r=e.getBoundingClientRect();"
            "if(r.left>360||r.width<80||r.height<20||r.height>46)return;"   # 侧栏左侧 · 单行高
            "const t=(e.innerText||'').replace(/\\s+/g,' ').trim();"
            "if(!t||t.length>44)return;"
            "if(out.indexOf(t)<0)out.push(t);});"
            "return JSON.stringify(out);})()")


def _row_anchor_js(name_expr):
    """JS 前缀：定义 `const _row = 项目行元素` —— **按『新建会话』文字锚定**（不依赖类名）。

    name_expr：已 JSON 化的名字表达式，如 json.dumps("示例空间名")
    用法：run_js(_row_anchor_js(...) + "const el=_row; …; })()")
    """
    return ("(()=>{let _row=null;"
            "document.querySelectorAll('div,li,section').forEach(e=>{"
            "if(_row)return;"
            "const t=(e.innerText||'').replace(/\\s+/g,' ').trim();"
            "if(!t.includes('新建会话'))return;"
            "const nm=t.replace('新建会话','').trim();"
            "const N=" + name_expr + ";"
            "if(nm===N||nm.endsWith(' '+N)||nm.slice(1)===N||nm.includes(N))_row=e;});")


def _last_session():
    """读最新会话（id/title/directory）—— 用于闭环校验投递落点"""
    import sqlite3
    p = f"{HOME}/.local/share/opencode/opencode.db"
    try:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
        c = con.cursor()
        c.execute("SELECT id,title,directory FROM session ORDER BY time_created DESC LIMIT 1")
        r = c.fetchone()
        con.close()
        return {"id": r[0], "title": r[1], "directory": r[2]} if r else None
    except Exception:
        return None


def cmd_spaces(a):
    if NEW_CLI:
        for k, v in SPACE_DIRS.items():
            print(f"  {'✓' if os.path.isdir(v) else '✗'} {k} -> {v}")
        return 0
    """列出 App 侧栏的项目空间（.group/project 元素）"""
    if not cdp_alive():
        print("  ✗ CDP 未开 → exit 2")
        return 2
    r = run_js(_spaces_js())
    try:
        arr = json.loads(r)
    except Exception:
        print(f"  解析失败: {r[:200]}")
        return 1
    print(f"【项目空间 {len(arr)} 个】")
    for x in arr:
        mark = " ← 当前目标" if a.match and a.match in x else ""
        print(f"  · {x}{mark}")
    return 0


def cmd_space(a):
    """切换到指定项目空间（点侧栏 .group/project）"""
    if not cdp_alive():
        print("  ✗ CDP 未开 → exit 2"); return 2
    name = a.name
    before = run_js("(()=>{const e=document.querySelector('div[contenteditable=\"true\"][aria-label=\"提示词\"]');return e?(e.innerText||'').trim().length:'GONE';})()")
    js = (_row_anchor_js(json.dumps(name)) +
          "const el=_row;if(!el)return 'SPACE_NOT_FOUND';"
          "el.click();"
          "return 'CLICKED:'+(el.innerText||'').replace(/\\s+/g,' ').trim().slice(0,40);})()")
    r = run_js(js)
    print(f"  切换空间 → {r}")
    if not str(r).startswith("CLICKED"):
        return 3
    time.sleep(1.5)
    # 验空间是否真切了（读会话标题区/界面文本）
    ok = run_js("(()=>{const t=document.body.innerText||'';return " +
                json.dumps(name) + " && t.includes(" + json.dumps(name) + ") ? 'IN_VIEW' : 'NOT_IN_VIEW';})()")
    print(f"  空间校验: {ok}")
    return 0


def _watch_register(text, session=""):
    """投递成功后的盯梢登记（投递回执 = 登记凭证）；失败绝不影响投递结果。"""
    try:
        _p = os.path.expanduser("~/.hermes/skills/auto-cruise/bin")
        if _p not in sys.path:
            sys.path.insert(0, _p)
        from watch_registry import register_bridge_delivery
        return register_bridge_delivery(
            branch="opencode", session=str(session or ""), text=str(text or ""),
            source="bridge:opencode")
    except Exception:
        return None


def cmd_send(a):
    if NEW_CLI:
        space = getattr(a, "space", None) or DEFAULT_SPACE
        d = SPACE_DIRS.get(space, space)
        if not os.path.isdir(d):
            print(f"  ✗ 空间目录不存在: {d}"); return 3
        r = subprocess.run([CLI, "run", "-m", DEFAULT_MODEL, "--title", a.text[:40], a.text],
                           cwd=d, capture_output=True, text=True, timeout=1800)
        out = (r.stdout or "") + (r.stderr or "")
        print(f"  通道: APP后台服务(new CLI) 空间={space} 目录={d} 模型={DEFAULT_MODEL} 退出码={r.returncode}")
        print("  " + "\n  ".join(out.strip().splitlines()[-8:]))
        return 0 if r.returncode == 0 else 6
    if not cdp_alive():
        print("  ✗ CDP 不可用 —— APP 投递通道未开。")
        print('    开启（重启 App，属 Owner 动作）：')
        print(f'      osascript -e \'quit app "OpenCode"\'; sleep 2; \\')
        print(f'      open -a "{APP}" --args --remote-debugging-port={CDP_PORT}')
        return 2
    # ── 可选：先切到指定项目空间 ──
    if getattr(a, "space", None):
        rc = cmd_space(argparse.Namespace(name=a.space))
        if rc != 0:
            print(f"  ✗ 空间切换失败 → exit 3")
            return 3
    text = a.text
    # ── 输入框不在（切完空间停在项目页）→ 点该空间的「新建会话」 ──
    probe = run_js(f"(()=>{{const e=document.querySelector('{INPUT_JS_SEL}');"
                   f"return e?('FOUND:'+e.getBoundingClientRect().width):'NOT_FOUND';}})()")
    if not str(probe).startswith("FOUND") and getattr(a, "space", None):
        print("  输入框不在（停在项目页）→ 点该空间「新建会话」")
        # 结构真相（2026-10-08 二次修正）：项目行 = 含「新建会话」文字的最内层容器；
        # 该按钮就在这个行元素【内部】。⚠ 不再用 group/project 类名（App 更新后已变裸 group）
        click_js = (_row_anchor_js(json.dumps(a.space)) +
                    "const row=_row;"
                    "if(!row)return 'SPACE_NOT_FOUND';"
                    "const b=[...row.querySelectorAll('button,[role=button],a')]"
                    ".find(x=>{const s=((x.getAttribute('aria-label')||'')+(x.title||'')+(x.innerText||'')).trim();"
                    "return s.includes('新建会话');});"
                    "if(!b)return 'NO_NEW_BTN_IN_ROW';"
                    "b.click();"
                    "return 'NEW_SESSION_CLICKED@'+(row.innerText||'').replace(/\\s+/g,' ').trim().slice(0,20);"
                    "})()")
        cr = run_js(click_js)
        print(f"  新建会话 → {cr}")
        if str(cr).startswith("NEW_SESSION_CLICKED"):
            for _ in range(6):
                time.sleep(1.2)
                probe = run_js(f"(()=>{{const e=document.querySelector('{INPUT_JS_SEL}');"
                               f"return e?('FOUND:'+e.getBoundingClientRect().width):'NOT_FOUND';}})()")
                if str(probe).startswith("FOUND"):
                    break
    if not str(probe).startswith("FOUND"):
        print(f"  ✗ 未找到输入框（{probe}）→ exit 4")
        return 4
    print(f"  ✓ 输入框: {probe}")
    filled = run_js("(()=>{const e=document.querySelector('" + INPUT_JS_SEL + "');"
                    "if(!e)return 'NO_INPUT';e.focus();"
                    "document.execCommand('insertText',false," + json.dumps(text) + ");"
                    "return 'FILLED:'+e.innerText.length;})()")
    print(f"  注入: {filled}")
    time.sleep(1.0)
    btn = run_js("(()=>{const b=document.querySelector('" + SEND_JS_SEL + "');"
                 "if(!b)return 'NO_BTN';"
                 "if(b.disabled)return 'DISABLED';"
                 "b.click();return 'CLICKED';})()")
    print(f"  发送键: {btn}")
    if btn in ("NO_BTN", "DISABLED"):
        return 5
    time.sleep(2)
    left = run_js("(()=>{const e=document.querySelector('" + INPUT_JS_SEL + "');"
                  "return e?('LEN='+(e.innerText||'').trim().length):'GONE';})()")
    print(f"  投递后输入框: {left}")
    if not str(left).startswith(("LEN=0", "GONE")):
        return 6
    # ── 闭环校验：最新会话的 directory 是否真落在指定空间 ──
    if getattr(a, "space", None):
        d = _last_session()
        if d:
            ok = (a.space in (d.get("directory") or "")) or (a.space in (d.get("title") or ""))
            print(f"  ⭐ 最新会话: {d.get('title')!r}")
            print(f"     directory = {d.get('directory')}")
            print(f"     空间校验  = {'✓ 落在该空间' if ok else '✗ 未落在指定空间（投错了）'}")
            if not ok:
                return 6
    _watch_register(text, "")
    return 0


def cmd_cli(a):
    """用官方 CLI 派单（独立会话通道；App 界面不一定可见）"""
    args = ["run"]
    if a.session:
        args += ["-s", a.session]
    if a.model:
        args += ["-m", a.model]
        model_note = f"{a.model}（--model 覆盖）"
    else:
        model_note = (configured_model() or "CLI 自动回退") + "（config 默认）"
    for f in (a.file or []):
        args += ["-f", f]
    args.append(a.text)
    if a.session and not a.model:
        print("  警告: 指定会话未传-m，将走config默认模型，可能与会话当前模型不一致；派单应显式传-m")
    print(f"  模型: {model_note}")
    print(f"  → opencode {' '.join(args[:6])} …")
    rc, out = cli(*args, timeout=a.timeout)
    print(f"  退出码={rc}")
    print("  " + "\n  ".join(out.strip().splitlines()[-12:]))
    return 0 if rc == 0 else rc


def cmd_selftest(a):
    print("【自检】")
    print(f"  App 存在   : {'✓' if os.path.isdir(APP) else '✗'}")
    print(f"  CDP({CDP_PORT}) : {'✓' if cdp_alive() else '✗'}")
    print(f"  CLI 可执行 : {'✓' if os.path.exists(CLI) else '✗'}")
    print(f"  输入框      : {run_js('(()=>{return document.querySelector(' + repr(INPUT_JS_SEL) + ')?\"✓\":\"✗\"})()')}")
    print(f"  发送键      : {run_js('(()=>{return document.querySelector(' + repr(SEND_JS_SEL) + ')?\"✓ 在\":\"（空输入框时不渲染/disabled · 属正常，不是断链）\"})()')}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Agent Bridge · OpenCode 分支")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("sessions").set_defaults(fn=cmd_sessions)
    sp = sub.add_parser("spaces"); sp.add_argument("--match"); sp.set_defaults(fn=cmd_spaces)
    sg = sub.add_parser("space"); sg.add_argument("name"); sg.set_defaults(fn=cmd_space)
    r = sub.add_parser("read"); r.add_argument("-s", "--session"); r.add_argument("-n", "--lines", type=int, default=8); r.set_defaults(fn=cmd_read)
    s = sub.add_parser("send"); s.add_argument("text"); s.add_argument("--space", help="先切到该项目空间再投递，缺省读 AGENT_BRIDGE_OPENCODE_SPACE_NAME"); s.set_defaults(fn=cmd_send)
    c = sub.add_parser("cli"); c.add_argument("text"); c.add_argument("-s", "--session"); c.add_argument("-m", "--model")
    c.add_argument("-f", "--file", action="append"); c.add_argument("--timeout", type=int, default=300); c.set_defaults(fn=cmd_cli)
    sub.add_parser("selftest").set_defaults(fn=cmd_selftest)
    a = ap.parse_args()
    if not getattr(a, "fn", None):
        ap.print_help(); return 0
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())