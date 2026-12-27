#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
doubao_work_bridge.py —— Agent Bridge · 分支：豆包工作（DoubaoWork）

形态：Chromium 定制外壳（非 Electron）＋ 真·本地能力栈
  · sandbox_runtime/bases/<hash>/bin/{node,npm,npx,python,pip}   ← 完整运行时
  · McpService.xpc + McpHelperWorker（playwright-mcp 在跑）· chatcut-desktop-mcp
  · AgentInfraService.xpc（com.work.pc.doubao.browser.agentinfra）
  · FinderSyncExtension（com.work.pc.doubao.FinderSyncExtension）
  ⇒ 可读本地文件、跑脚本、写产物（够格当外审方）

通道：
  投递  CDP(9224) → .tiptap.ProseMirror（contenteditable）focus + insertText → 派发 Enter
        ⚠ 该编辑器【没有发送按钮】，必须靠 Enter 键（keydown/keypress/keyup 三连）
  读    CDP 读页面文本（对话内容就在 DOM 里）＋ 侧栏项目列表
  ⚠ CDP 必须带 --remote-debugging-port=9224 启动（重启属 Owner 动作）

退出码：0 已送达 / 2 CDP 未开 / 4 未找到编辑器 / 6 未能确认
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
APP = "/Applications/DoubaoWork.app"
CDP_PORT = 9224
CDP = f"http://127.0.0.1:{CDP_PORT}"
WANT_URL = "doubaowork-chat/chat"
EDITOR = ".tiptap.ProseMirror"
_PROJ_JS = ("(()=>{const t=document.body.innerText||'';"
            "const i=t.indexOf('项目');"
            "return i<0?'（读不到）':t.slice(i,i+90).replace(/\\s+/g,' ');})()")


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
    ts = [t for t in _targets() if t.get("type") == "page" and WANT_URL in (t.get("url") or "")
          and t.get("webSocketDebuggerUrl")]
    if not ts:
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
            h = bytearray([0x81]); n = len(p)
            if n < 126: h.append(0x80 | n)
            elif n < 65536: h.append(0x80 | 126); h += n.to_bytes(2, "big")
            else: h.append(0x80 | 127); h += n.to_bytes(8, "big")
            msk = os.urandom(4); h += msk
            s.sendall(bytes(h) + bytes(b ^ msk[i % 4] for i, b in enumerate(p)))

        def recv():
            h = rd(s, 2); ln = h[1] & 0x7F
            if ln == 126: ln = int.from_bytes(rd(s, 2), "big")
            elif ln == 127: ln = int.from_bytes(rd(s, 8), "big")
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


def cmd_status(a):
    run = bool(subprocess.run(["pgrep", "-f", f"{APP}/Contents/MacOS/DoubaoWork"],
                              capture_output=True).stdout.strip())
    print("【豆包工作 分支 · 状态】")
    print(f"  App          : {'✓ 在跑' if run else '✗ 未运行'}  ({APP})")
    print(f"  CDP({CDP_PORT})    : {'✓ 在（投递通道可用）' if cdp_alive() else '✗ 未开（需以 --remote-debugging-port=9224 启动）'}")
    if cdp_alive():
        ts = [t.get("url") for t in _targets() if t.get("type") == "page"]
        print(f"  page targets : {ts}")
        print(f"  编辑器       : {run_js('(()=>{return document.querySelector(' + repr(EDITOR) + ')?\"✓ .tiptap.ProseMirror\":\"✗ 未找到\"})()')}")
        print(f"  当前项目     : {run_js(_PROJ_JS)}")
    print(f"  本地能力     : sandbox_runtime(node/python) · MCP(McpService) · Finder 扩展")
    return 0


def cmd_projects(a):
    if not cdp_alive():
        print("  ✗ CDP 未开 → exit 2"); return 2
    print("【侧栏项目里出现的名字（含目标工作区）】")
    r = run_js("""(()=>{const t=document.body.innerText||'';
const i=t.indexOf('项目');return i<0?'（无）':t.slice(i,i+400).replace(/\\s+/g,' ');})()""")
    print("  " + str(r)[:400])
    return 0


def cmd_read(a):
    if not cdp_alive():
        print("  ✗ CDP 未开 → exit 2"); return 2
    txt = run_js("(document.body.innerText||'').replace(/\\s+/g,' ')")
    n = a.chars
    print(f"【当前页面文本（末 {n} 字）】")
    print("  " + str(txt)[-n:])
    return 0


def _watch_register(text, session=""):
    """投递成功后的盯梢登记（投递回执 = 登记凭证）；失败绝不影响投递结果。"""
    try:
        _p = os.path.expanduser("~/.hermes/skills/auto-cruise/bin")
        if _p not in sys.path:
            sys.path.insert(0, _p)
        from watch_registry import register_bridge_delivery
        return register_bridge_delivery(
            branch="doubao-work", session=str(session or ""), text=str(text or ""),
            source="bridge:doubao-work")
    except Exception:
        return None


def cmd_send(a):
    if not cdp_alive():
        print("  ✗ CDP 不可用 —— 投递通道未开。")
        print('    开启（重启 App，属 Owner 动作）：')
        print(f'      osascript -e \'quit app "DoubaoWork"\'; sleep 2; \\')
        print(f'      open -a "{APP}" --args --remote-debugging-port={CDP_PORT}')
        return 2
    text = a.text
    probe = run_js(f"(()=>{{const e=document.querySelector('{EDITOR}');"
                   f"return e?('FOUND:'+e.getBoundingClientRect().width):'NOT_FOUND';}})()")
    if not str(probe).startswith("FOUND"):
        print(f"  ✗ 未找到编辑器（{probe}）→ exit 4")
        return 4
    print(f"  ✓ 编辑器: {probe}")
    filled = run_js("(()=>{const e=document.querySelector('" + EDITOR + "');"
                    "if(!e)return 'NO_EDITOR';e.focus();"
                    "document.execCommand('insertText',false," + json.dumps(text) + ");"
                    "return 'FILLED:'+(e.innerText||'').length;})()")
    print(f"  注入: {filled}")
    if not str(filled).startswith("FILLED"):
        return 4
    time.sleep(1.0)
    # ⚠ TipTap 无发送按钮 ⇒ 派发 Enter
    ent = run_js("(()=>{const e=document.querySelector('" + EDITOR + "');if(!e)return 'NO_EDITOR';"
                 "const o={key:'Enter',code:'Enter',keyCode:13,which:13,bubbles:true,cancelable:true,composed:true};"
                 "['keydown','keypress','keyup'].forEach(t=>e.dispatchEvent(new KeyboardEvent(t,o)));"
                 "return 'ENTER_SENT';})()")
    print(f"  Enter: {ent}")
    time.sleep(2.5)
    left = run_js("(()=>{const e=document.querySelector('" + EDITOR + "');"
                  "return e?('LEN='+(e.innerText||'').trim().length):'GONE';})()")
    print(f"  投递后编辑器: {left}")
    if not str(left).startswith(("LEN=0", "GONE")):
        return 6
    # 闭环：页面文本里出现我们投的标记片段
    # ⚠ TipTap ProseMirror 会在标点、符号或排版中插入空白字符，必须做空白归一化比对
    mark = "".join(text.split())[:20]
    seen = "NOT_SEEN"
    for _ in range(12):
        time.sleep(2)
        seen = run_js("(()=>{const t=(document.body.innerText||'').replace(/\\s+/g,'');return t.includes(" + json.dumps(mark) + ")?'IN_PAGE':'NOT_SEEN';})()")
        if str(seen) == "IN_PAGE":
            break
    print(f"  闭环校验: {seen}")
    if str(seen) == "IN_PAGE":
        _watch_register(text, "")
        return 0
    return 6


def cmd_selftest(a):
    print("【自检】")
    print(f"  App 存在   : {'✓' if os.path.isdir(APP) else '✗'}")
    print(f"  CDP({CDP_PORT}) : {'✓' if cdp_alive() else '✗'}")
    if cdp_alive():
        print(f"  编辑器      : {run_js('(()=>{return document.querySelector(' + repr(EDITOR) + ')?\"✓\":\"✗\"})()')}")
        print(f"  chat 页     : {'✓' if any(WANT_URL in (t.get('url') or '') for t in _targets()) else '✗'}")
    print(f"  sandbox 运行时: {'✓' if os.path.isdir(os.path.expanduser('~/Library/Application Support/DoubaoWork/sandbox_runtime')) else '✗'}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Agent Bridge · 豆包工作 分支")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("projects").set_defaults(fn=cmd_projects)
    r = sub.add_parser("read"); r.add_argument("-c", "--chars", type=int, default=600); r.set_defaults(fn=cmd_read)
    s = sub.add_parser("send"); s.add_argument("text"); s.set_defaults(fn=cmd_send)
    sub.add_parser("selftest").set_defaults(fn=cmd_selftest)
    a = ap.parse_args()
    if not getattr(a, "fn", None):
        ap.print_help(); return 0
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())