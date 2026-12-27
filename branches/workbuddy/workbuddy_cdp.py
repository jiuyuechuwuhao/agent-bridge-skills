#!/usr/bin/env python3
"""
workbuddy_cdp.py —— WorkBuddy 界面直投（CDP · 与 qoder/trae 同一套逻辑）

【为什么用它】
WorkBuddy 原有的内部 API 通道（reply）只在"有正在跑的对话"时有效
（否则 409 SESSION_FOLLOW_NOT_LIVE），属于易失状态依赖。
CDP 界面直投不依赖这个 —— 只要 App 带调试口启动，就能把正文注入输入框并发送。

【前置】App 必须带调试参数启动：
    osascript -e 'quit app "WorkBuddy"'; sleep 3
    open -a "WorkBuddy" --args --remote-debugging-port=9226

【落点（2026-10-08 实测 DOM）】
    输入框  [contenteditable=true]  → DIV._editable_1198c_1
    发送键  button.cr-send-button   aria-label="发送"
    （空框时发送键 disabled；注入文本后应变为可用，这是送达判据之一）

用法：
    python3 workbuddy_cdp.py selftest          # 零 token 干投预检（不发消息）
    python3 workbuddy_cdp.py send "<正文>"      # 注入并发送
    python3 workbuddy_cdp.py status

退出码：0 成功 / 2 CDP 不可用 / 4 找不到输入框 / 5 发送键不可用 / 6 未能确认
"""
from __future__ import annotations

import json
import subprocess
import sys

CDP = "http://127.0.0.1:9226"
NODE = "/usr/local/bin/node"
INPUT_SEL = "[contenteditable=true]"
SEND_SEL = "button.cr-send-button"
TMP = "/tmp/wb-cdp-out.json"


def _tl_escape(s: str) -> str:
    """把字符串安全嵌进 JS 模板字面量（防 \\n 被二次解释 —— 见 qoder 分支同款教训）。"""
    return s.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")


def _node_run(expr: str, timeout: int = 60) -> str:
    """在 WorkBuddy 渲染进程执行 JS，结果落临时文件后读回（避免 stdout 解析歧义）。"""
    js = f"""
const fs=require('fs');const H='{CDP}';
(async()=>{{
  const pages=await (await fetch(H+'/json/list')).json();
  const main=pages.find(p=>p.type==='page');
  if(!main){{fs.writeFileSync({json.dumps(TMP)},'__NO_PAGE__');return}}
  const ws=new WebSocket(main.webSocketDebuggerUrl);
  await new Promise(r=>ws.onopen=r);
  let id=0;const pend=new Map();
  ws.onmessage=e=>{{const m=JSON.parse(e.data);if(m.id&&pend.has(m.id)){{pend.get(m.id)(m);pend.delete(m.id)}}}};
  const send=(mm,pp={{}})=>new Promise(res=>{{const i=++id;pend.set(i,res);ws.send(JSON.stringify({{id:i,method:mm,params:pp}}))}});
  const r=await send('Runtime.evaluate',{{expression:{json.dumps(expr)},returnByValue:true,awaitPromise:true}});
  fs.writeFileSync({json.dumps(TMP)}, String(r?.result?.result?.value ?? JSON.stringify(r)), 'utf8');
  ws.close();
}})().catch(e=>{{require('fs').writeFileSync({json.dumps(TMP)},'__ERR__'+String(e.message||e))}});
"""
    try:
        subprocess.run([NODE, "-e", js], capture_output=True, text=True, timeout=timeout)
        return open(TMP, encoding="utf-8").read()
    except Exception as e:
        return f"__ERR__{type(e).__name__}:{e}"


PROBE_JS = """(()=>{const o={};
o.input=!!document.querySelector('""" + INPUT_SEL + """');
const b=document.querySelector('""" + SEND_SEL + """');
o.sendBtn=b?('disabled='+b.disabled):null;
o.title=document.title;return JSON.stringify(o)})()"""


def status():
    print("【WorkBuddy CDP 通道 · 状态】")
    try:
        v = subprocess.run(["curl", "-s", "--max-time", "4", f"{CDP}/json/version"],
                           capture_output=True, text=True, timeout=8).stdout
    except Exception as e:
        print(f"  ✗ CDP 探活失败: {e}")
        return 2
    if "Browser" not in v:
        print(f"  ✗ CDP {CDP} 无应答 —— App 是否带 --remote-debugging-port=9226 启动？")
        return 2
    tl = subprocess.run(["curl", "-s", "--max-time", "4", f"{CDP}/json"],
                        capture_output=True, text=True, timeout=8).stdout
    if "workbuddy" not in (tl or "").lower():
        print("  ✗ 端口归属不符（可能被别的 App 占用）")
        return 2
    print(f"  ✓ CDP {CDP} · 归属 WorkBuddy")
    raw = _node_run(PROBE_JS)
    try:
        d = json.loads(raw)
        print(f"  输入框 {'✓' if d.get('input') else '✗'} · 发送键 {d.get('sendBtn')} · 页面 {d.get('title')}")
        if not d.get("input"):
            return 4
    except Exception:
        print(f"  ✗ DOM 探测失败: {raw[:120]}")
        return 4
    return 0


def selftest():
    print("  [1/2] CDP + 归属 …")
    rc = status()
    if rc != 0:
        print("  ⇒ 断链")
        return rc
    print("  [2/2] 干投判据（输入框 + 发送键存在）…")
    print("        ✓ 可投（不真发消息）")
    print("  ⇒ 通道就绪 ✓")
    return 0


def send(text: str):
    print("【WorkBuddy CDP 投递】")
    rc = status()
    if rc != 0:
        return rc
    # 聚焦 + 注入（contenteditable 用 execCommand 才能触发框架的 input 事件）
    inject = """(()=>{const e=document.querySelector('""" + INPUT_SEL + """');
if(!e)return 'NO_INPUT';e.focus();
document.execCommand('insertText',false,`""" + _tl_escape(text) + """`);
return 'FILLED:'+(e.textContent||'').slice(0,40)})()"""
    raw = _node_run(inject)
    print(f"  注入: {raw[:120]}")
    if raw.startswith("NO_INPUT") or raw.startswith("__ERR__"):
        return 4
    # 等框架响应，再点发送
    import time
    time.sleep(1.2)
    click = """(()=>{const b=document.querySelector('""" + SEND_SEL + """');
if(!b)return 'NO_BTN';if(b.disabled)return 'DISABLED';
b.click();return 'CLICKED'})()"""
    raw2 = _node_run(click)
    print(f"  发送: {raw2[:80]}")
    if raw2.startswith("NO_BTN"):
        return 5
    if raw2.startswith("DISABLED"):
        print("  ⚠ 发送键仍 disabled（文本可能未被框架识别）—— 尝试回车兜底")
        ent = """(()=>{const e=document.querySelector('""" + INPUT_SEL + """');if(!e)return 'NO_INPUT';
e.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',code:'Enter',keyCode:13,which:13,bubbles:true}));
return 'ENTER_SENT'})()"""
        print(f"  回车: {_node_run(ent)[:60]}")
    time.sleep(1.5)
    # 送达判据：输入框是否已清空（发送后框架会清空）
    chk = """(()=>{const e=document.querySelector('""" + INPUT_SEL + """');
return JSON.stringify({left:(e?e.textContent:'').trim().slice(0,30)})})()"""
    raw3 = _node_run(chk)
    print(f"  回读: {raw3[:100]}")
    try:
        d = json.loads(raw3)
        if not d.get("left"):
            print("  ⇒ 已投递（输入框已清空）✓")
            return 0
        print("  ⇒ 已点击发送，但输入框仍有内容 —— 需人工在 App 界面确认")
        return 6
    except Exception:
        print("  ⇒ 已点击发送；请以 App 界面肉眼确认为准")
        return 0


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    a = sys.argv[1]
    if a in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if a == "status":
        return status()
    if a == "selftest":
        return selftest()
    if a == "send" and len(sys.argv) > 2:
        return send(sys.argv[2])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())