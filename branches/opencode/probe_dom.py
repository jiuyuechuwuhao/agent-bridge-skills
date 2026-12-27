#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OpenCode CDP DOM 探针 —— 找输入框与发送按钮（9223）"""
import base64, json, os, re, socket, sys, urllib.request

CDP = "http://127.0.0.1:9223"


def targets():
    with urllib.request.urlopen(f"{CDP}/json", timeout=5) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def run_js(expr, timeout=45):
    ts = [t for t in targets() if t.get("type") == "page" and t.get("webSocketDebuggerUrl")]
    if not ts:
        return "NO_TARGET"
    m = re.match(r"ws://([^:/]+):(\d+)(/.*)", ts[0]["webSocketDebuggerUrl"])
    host, port, path = m.group(1), int(m.group(2)), m.group(3)
    s = socket.create_connection((host, port), timeout=timeout)
    key = base64.b64encode(os.urandom(16)).decode()
    s.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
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
        def rd(n):
            b = b""
            while len(b) < n:
                c = s.recv(n - len(b))
                if not c: raise EOFError
                b += c
            return b
        h = rd(2); ln = h[1] & 0x7F
        if ln == 126: ln = int.from_bytes(rd(2), "big")
        elif ln == 127: ln = int.from_bytes(rd(8), "big")
        return rd(ln)

    send({"id": 1, "method": "Runtime.evaluate",
          "params": {"expression": expr, "returnByValue": True, "awaitPromise": True}})
    while True:
        j = json.loads(recv().decode("utf-8", "replace"))
        if j.get("id") == 1:
            s.close()
            r = j.get("result", {}).get("result", {})
            return str(r.get("value", r.get("description", "NO_VALUE")))


print("① 输入框候选")
print(" ", run_js("""(()=>{const o=[];const p=(e,k)=>{if(!e)return;const r=e.getBoundingClientRect();
if(r.width<60||r.height<12)return;o.push({k,tag:e.tagName,cls:(e.className||'').toString().slice(0,80),
ce:e.getAttribute('contenteditable'),ph:e.getAttribute('placeholder')||'',aria:e.getAttribute('aria-label')||'',
w:Math.round(r.width),h:Math.round(r.height)});};
document.querySelectorAll('textarea').forEach(e=>p(e,'textarea'));
document.querySelectorAll('[contenteditable="true"]').forEach(e=>p(e,'ce'));
document.querySelectorAll('[role="textbox"]').forEach(e=>p(e,'role'));
return JSON.stringify(o.slice(0,10));})()""")[:1500])

print("\n② 按钮候选（send/submit/发送）")
print(" ", run_js("""(()=>{const o=[];
document.querySelectorAll('button,[role=button]').forEach(e=>{const t=(e.getAttribute('aria-label')||e.title||e.textContent||'').trim();
const c=(e.className||'').toString();
if(/send|submit|发送/i.test(t)||/send|submit/i.test(c)){const r=e.getBoundingClientRect();
o.push({t:t.slice(0,26),cls:c.slice(0,70),dis:!!e.disabled,w:Math.round(r.width),h:Math.round(r.height)});}});
return JSON.stringify(o.slice(0,10));})()""")[:1200])

print("\n③ 页面骨架（chat/editor/input 类名）")
print(" ", run_js("""(()=>{const n=[];
document.querySelectorAll('[class*="chat"],[class*="editor"],[class*="input"],[class*="composer"],[class*="prompt"]').forEach(e=>{
const c=(e.className||'').toString().split(' ')[0]; if(c&&n.indexOf(c)<0)n.push(c);});
return JSON.stringify(n.slice(0,30));})()""")[:1200])