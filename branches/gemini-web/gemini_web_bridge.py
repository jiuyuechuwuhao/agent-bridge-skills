#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gemini_web_bridge.py —— Gemini 网页通道（专用 Chrome 实例 + CDP 9335）

背景：Gemini 桌面 App 是原生 WebKit，无 CDP 口；Chrome 159 默认 profile 拒绝
--remote-debugging-port。本机 Chrome 专用 profile 已登录 Gemini 且已允许 Apple 事件
执行 JavaScript。2026-12-10 起改为 CDP 直连：profile ~/.hermes/cache/gemini-chrome，端口 9335（GEMINI_CDP_PORT 可覆盖）。

用法：
  python3 gemini_web_bridge.py status
  python3 gemini_web_bridge.py open [URL]
  python3 gemini_web_bridge.py send <文本文件>
  python3 gemini_web_bridge.py insert <文本文件>
  python3 gemini_web_bridge.py read [N]
  python3 gemini_web_bridge.py text
说明：所有 JS 只用单引号，避免 AppleScript 双引号转义冲突。
"""
import base64
import json
import os
import subprocess
import sys
import time
import urllib.request

CDP_PORT = int(os.environ.get('GEMINI_CDP_PORT', '9335'))

APP = "Google Chrome"


def osa(script: str, timeout=90) -> str:
    p = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip() or "osascript failed")
    return p.stdout.strip()


def _cdp_page():
    with urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/list", timeout=5) as r:
        lst = json.load(r)
    pages = [t for t in lst if t.get("type") == "page" and "gemini.google.com" in (t.get("url") or "")]
    if not pages:
        raise RuntimeError(f"CDP {CDP_PORT} 上没有 Gemini 页")
    return pages[0]


def js(expr: str, timeout=90) -> str:
    """走 CDP Runtime.evaluate（专用 Chrome 实例），不再依赖『最前窗口』的 AppleScript。"""
    import websocket
    flat = " ".join(expr.splitlines())
    page = _cdp_page()
    ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=timeout)
    try:
        ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                            "params": {"expression": flat, "returnByValue": True, "awaitPromise": True}}))
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = json.loads(ws.recv())
            if msg.get("id") == 1:
                res = msg.get("result", {})
                if res.get("exceptionDetails"):
                    raise RuntimeError(str(res["exceptionDetails"])[:400])
                v = (res.get("result") or {}).get("value")
                return "" if v is None else str(v)
        raise RuntimeError("CDP evaluate 超时")
    finally:
        ws.close()


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


JS_STATUS = (
    "JSON.stringify({url:location.href,title:document.title,"
    "editors:document.querySelectorAll('[contenteditable]').length,"
    "login:/登录即可/.test(document.body.innerText),"
    "tail:document.body.innerText.slice(-120)})"
)

JS_INSERT = """
(() => {
  const txt = new TextDecoder().decode(Uint8Array.from(atob('%s'), c => c.charCodeAt(0)));
  const eds = [...document.querySelectorAll('[contenteditable]')].filter(e => e.offsetParent !== null);
  if (!eds.length) return 'NO_EDITOR';
  const el = eds[eds.length - 1];
  el.focus();
  const sel = window.getSelection();
  sel.removeAllRanges();
  const r = document.createRange();
  r.selectNodeContents(el);
  r.collapse(false);
  sel.addRange(r);
  const ok = document.execCommand('insertText', false, txt);
  return JSON.stringify({ok: ok, len: el.innerText.length, head: el.innerText.slice(0, 40)});
})()
"""

JS_SEND = """
(() => {
  const eds = [...document.querySelectorAll('[contenteditable]')].filter(e => e.offsetParent !== null);
  const el = eds[eds.length - 1];
  const btns = [...document.querySelectorAll('button')];
  const send = btns.find(b => /发送消息|发送|Send/.test(b.getAttribute('aria-label') || ''));
  if (send && !send.disabled) send.click();
  if (el && el.innerText.trim().length > 1) {
    el.focus();
    el.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', code:'Enter', keyCode:13, which:13, bubbles:true}));
  }
  return JSON.stringify({len: el ? el.innerText.length : -1});
})()
"""

JS_READ = """
(() => {
  const blocks = [...document.querySelectorAll('message-content, .model-response-text, .markdown')];
  const tail = blocks.slice(-%d).map(e => e.innerText.trim());
  return JSON.stringify(tail);
})()
"""


JS_ATTACH_FIND = True  # 占位：attach 由 osascript 完成


def attach(fragment: str) -> str:
    """把已存在的 Gemini 标签页切到前台（禁再新开对话），走 CDP 专用实例。"""
    with urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/list", timeout=5) as r:
        lst = json.load(r)
    hit = [t for t in lst if t.get("type") == "page" and fragment in (t.get("url") or "")]
    if not hit:
        return "MISSING"
    t = hit[0]
    try:
        import websocket
        ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=10)
        ws.send(json.dumps({"id": 1, "method": "Page.bringToFront"}))
        ws.recv()
        ws.close()
    except Exception:
        pass
    return t.get("url") or ""


def mount_gembridge_chip():
    """@Gembridge是每条消息的工具芯片，insertText直插会被吞。
    逐字输入@Gembridge触发关联应用选择器并点击挂载，2026-12-21实测修复。"""
    js("(()=>{const e=[...document.querySelectorAll('[contenteditable]')].filter(x=>x.offsetParent!==null).pop();e.focus();document.execCommand('selectAll',false,null);document.execCommand('delete',false,null);return 'CLEARED'})()")
    for ch in '@Gembridge':
        js(f"(()=>{{const e=[...document.querySelectorAll('[contenteditable]')].filter(x=>x.offsetParent!==null).pop();e.focus();document.execCommand('insertText',false,'{ch}');return e.innerText}})()")
        time.sleep(0.35)
    time.sleep(1.5)
    r=js("(()=>{const els=[...document.querySelectorAll('*')].filter(e=>e.children.length===0&&e.innerText&&e.innerText.trim()==='Gembridge');const t=els[els.length-1];if(!t)return 'NOT_FOUND';let n=t;for(let i=0;i<5;i++){n.click&&n.click();n=n.parentElement;if(!n)break}return 'CLICKED'})()")
    time.sleep(1.5)
    chip=js("(()=>{const e=[...document.querySelectorAll('[contenteditable]')].filter(x=>x.offsetParent!==null).pop();return e.innerHTML.includes('data-at-mention-chip')?'CHIP_OK':'NO_CHIP'})()")
    print('gembridge_chip=',r,chip)
    return chip=='CHIP_OK'


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "steer":
        # Gemini 网页在生成中没有发送键（只有「停止回答」），文本只会留在输入框。
        # steer = 先点停止打断当前轮，再走 send 流程；代价是当前推理被打断，已改文件不丢。
        busy = js("([...document.querySelectorAll('button')].some(b=>/停止回答|Stop responding/i.test(b.getAttribute('aria-label')||'')))")
        if str(busy).strip() == "true":
            print(js("(()=>{const b=[...document.querySelectorAll('button')].find(x=>/停止回答|Stop responding/i.test(x.getAttribute('aria-label')||''));if(b){b.click();return 'STOPPED'}return 'NO_STOP_BTN'})()"))
            time.sleep(2.5)
        cmd = "send"
    if cmd == "attach":
        print(attach(sys.argv[2] if len(sys.argv) > 2 else "gemini.google.com/app/"))
        return
    if cmd == "status":
        print(js(JS_STATUS))
    elif cmd == "open":
        url = sys.argv[2] if len(sys.argv) > 2 else "https://gemini.google.com/app"
        req = urllib.request.Request(f"http://127.0.0.1:{CDP_PORT}/json/new?{url}", method="PUT")
        with urllib.request.urlopen(req, timeout=10) as r:
            json.load(r)
        time.sleep(8)
        print(js(JS_STATUS))
    elif cmd in ("send", "insert"):
        text = open(sys.argv[2], encoding="utf-8").read()
        if '@Gembridge' in text:
            # 2026-12-21 巡航根修:挂载失败禁止裸发(裸发=Gemini无工具只回脚本文本,产物零落盘)。
            # mount 返回值此前被丢弃,是票184/187/189三单零落盘的桥侧根因。
            mounted=False
            for _try in range(3):
                if mount_gembridge_chip():
                    mounted=True; break
                time.sleep(2)
            if not mounted:
                print('GEMBRIDGE_MOUNT_FAILED_ABORT: chip not mounted after 3 tries, NOT sending unmounted')
                sys.exit(2)
            text = text.replace('@Gembridge','',1).strip()
        print(js(JS_INSERT % b64(text)))
        time.sleep(1.5)
        if cmd == "send":
            for attempt in range(3):
                print(js(JS_SEND))
                time.sleep(2.5)
                left = js("(()=>{const e=[...document.querySelectorAll('[contenteditable]')].filter(x=>x.offsetParent!==null).pop();return String(e?e.innerText.trim().length:-1)})()")
                print('editor_left=', left)
                if left in ('0', '1', '-1'):
                    print('SUBMITTED')
                    break
                js("(()=>{const e=[...document.querySelectorAll('[contenteditable]')].filter(x=>x.offsetParent!==null).pop();if(!e)return 'NO_ED';e.focus();e.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',code:'Enter',keyCode:13,which:13,bubbles:true}));return 'ENTER'})()")
            time.sleep(1)
            print(js(JS_STATUS))
    elif cmd == "read":
        # Gemini 的 DOM class 全是混淆串、且无 message-content 元素；
        # 稳定做法：取正文文本，按“与 Gemini 对话”后的会话区裁剪。
        raw = js("document.body.innerText")
        head = raw.split("与 Gemini 对话", 1)
        body = head[1] if len(head) > 1 else raw
        body = body.split("问问 Gemini", 1)[0]
        body = body.replace("content_copy", "").replace("edit", "", 1).strip()
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 0
        if n and len(body) > n * 1200:
            body = body[-n * 1200:]
        print(body)
    elif cmd == "text":
        print(js("document.body.innerText.slice(-2000)"))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()