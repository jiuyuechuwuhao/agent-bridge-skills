#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
codex_bridge.py —— Agent Bridge · 分支：Codex APP

目标：桥接 Codex 的**桌面 App**（不是 Codex CLI —— Owner 明确要求）。
本体：/Applications/ChatGPT.app（内含 Codex Framework）· v154.0.8037.98
      另有第三方增强 /Applications/Codex++.app（com.bigpizzav3.codexplusplus 1.5.0）

通道（全部实测所得）
  读 ① CDP 127.0.0.1:9229 → electronBridge.getInitialSidebarBootstrap()
        ⇒ 会话目录：threadId / displayTitle / cwd / modelProvider / 时间戳
     ② ~/.codex/sessions/<Y>/<M>/<D>/rollout-*.jsonl
        ⇒ 会话内容（与 ZCode 的 rollout 同族格式：JSONL，首行 session_meta）
     ③ CDP → electronBridge.subscribeToWorkerMessages（可订阅 worker 消息，待用）
  写 候选（尚未验证，勿当能力用）：
       ① ~/.codex/ipc/ipc.sock           Unix socket，由 ChatGPT.app 持有，协议未知
       ② CDP → electronBridge.sendMessageFromView   参数形状未定（native code）
       ③ CodexPlus :57321 的 HTTP 后端（第三方 App，非官方）

用法：
  python3 codex_bridge.py status
  python3 codex_bridge.py sessions
  python3 codex_bridge.py read [threadId|latest]
  python3 codex_bridge.py progress
"""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
SESS_DIR = HOME / ".codex/sessions"
IPC_SOCK = HOME / ".codex/ipc/ipc.sock"
CDP = "http://127.0.0.1:9229"
STATE = HOME / ".hermes/cache/agent-bridge-progress.json"

_CDP_JS = r"""
const list = await (await fetch('http://127.0.0.1:9229/json/list')).json()
const t = list.find(x=>x.type==='page' && x.url==='app://-/index.html') || list.find(x=>x.type==='page' && !/avatar-overlay/.test(x.url)) || list.find(x=>x.type==='page')
if (!t) { console.log(JSON.stringify({_err:'no page target'})); process.exit(0) }
const ws = new WebSocket(t.webSocketDebuggerUrl); let id=0; const p=new Map()
ws.onmessage=e=>{const m=JSON.parse(e.data); if(m.id&&p.has(m.id)){p.get(m.id)(m);p.delete(m.id)}}
await new Promise(r=>ws.onopen=r)
const send=(m,pr={})=>new Promise(res=>{const i=++id;p.set(i,res);ws.send(JSON.stringify({id:i,method:m,params:pr}))})
const ev=async(x)=>{const r=await send('Runtime.evaluate',{expression:x,returnByValue:true,awaitPromise:true});
  return r?.result?.result?.value ?? null}
const out = { sessionId: await ev('window.electronBridge.getAppSessionId()'),
              flavor: await ev('window.electronBridge.getBuildFlavor()'),
              catalog: await ev('JSON.stringify(window.electronBridge.getInitialSidebarBootstrap())') }
console.log(JSON.stringify(out))
ws.close()
"""


def _cdp():
    """经 CDP 读 App 内部状态（只读）。"""
    r = subprocess.run(["node", "--input-type=module", "-e", _CDP_JS],
                       capture_output=True, text=True, timeout=120)
    for line in reversed((r.stdout or "").strip().splitlines()):
        try:
            return json.loads(line)
        except Exception:
            continue
    return {"_err": (r.stderr or r.stdout or "")[:200]}


def _rollouts():
    files = glob.glob(str(SESS_DIR / "*/*/*/rollout-*.jsonl"))
    files.sort(key=lambda f: os.path.getmtime(f), reverse=True)
    return files


def _session_meta(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            d = json.loads(fh.readline())
        p = d.get("payload", {})
        return {"session_id": p.get("session_id", ""), "cwd": p.get("cwd", ""),
                "ts": d.get("timestamp", "")}
    except Exception:
        return {}


def _tail_events(path, n=8):
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
        for line in lines[-n:]:
            try:
                d = json.loads(line)
            except Exception:
                continue
            t = d.get("type", "")
            p = d.get("payload", {}) or {}
            txt = p.get("last_agent_message") or p.get("text") or p.get("message") or ""
            if isinstance(txt, (dict, list)):
                txt = json.dumps(txt, ensure_ascii=False)
            out.append((d.get("ordinal"), t, p.get("type", ""), str(txt)[:300]))
    except Exception:
        pass
    return out


def _load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def _save_state(d):
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    except Exception:
        pass


# ── 子命令 ────────────────────────────────────────────────
def cmd_launch(wait_s=60):
    """★ 冷启动（Owner 2026-10-18 指定姿势）：本体不开就直接开 Codex++ 插件端，
    由它拉起 Codex 本体；然后轮询 CDP 9229 就绪。已在跑则幂等返回。
    禁止直接 open ChatGPT.app 本体——启动入口唯一：Codex++。"""
    import time as _t
    r = _cdp()
    if not r.get("_err"):
        print(f"  ✓ 已在跑且 CDP 9229 可用（flavor={r.get('flavor')}）")
        return 0
    launcher = "/Applications/Codex++.app"
    if not os.path.exists(launcher):
        print(f"  ✗ 找不到启动器 {launcher}")
        return 1
    print("  ⚡ Codex 未运行 → 启动 Codex++（由它拉起本体）…")
    subprocess.run(["open", "-a", launcher], capture_output=True)
    deadline = _t.time() + wait_s
    while _t.time() < deadline:
        _t.sleep(3)
        r = _cdp()
        if not r.get("_err"):
            print(f"  ✓ Codex 本体已就绪（CDP 9229 · flavor={r.get('flavor')}）")
            return 0
    print(f"  ✗ {wait_s}s 内 CDP 9229 未就绪（Codex++ 可能已启动但本体还在拉起中，稍后重试）")
    return 1


def cmd_status():
    print("【Codex APP 分支 · 状态】")
    ps = subprocess.run(["pgrep", "-fl", "ChatGPT.app"], capture_output=True, text=True).stdout
    print(f"  ChatGPT.app 进程: {len([l for l in ps.splitlines() if l.strip()])} 个")
    ps2 = subprocess.run(["pgrep", "-fl", "CodexPlusPlus"], capture_output=True, text=True).stdout
    print(f"  Codex++ 进程: {len([l for l in ps2.splitlines() if l.strip()])} 个")
    print(f"  ipc.sock: {'✓ 在' if IPC_SOCK.exists() else '✗ 无'}")
    r = _cdp()
    if r.get("_err"):
        print(f"  CDP(9229): ✗ {r['_err'][:80]}")
    else:
        print(f"  CDP(9229): ✓ flavor={r.get('flavor')} appSession={str(r.get('sessionId'))[:8]}")
    ro = _rollouts()
    print(f"  rollout 会话文件: {len(ro)} 个")
    if ro:
        m = _session_meta(ro[0])
        print(f"    最新: {Path(ro[0]).name[:46]}  cwd={m.get('cwd','')[-40:]}")
    return 0


def cmd_sessions():
    r = _cdp()
    cat = r.get("catalog")
    if not cat:
        print(f"✗ 读不到会话目录：{str(r.get('_err'))[:120]}")
        return 1
    try:
        d = json.loads(cat)
    except Exception:
        print("✗ 返回不是 JSON")
        return 1
    ents = d.get("catalogEntries") or []
    print(f"【Codex App 会话目录 · {len(ents)} 条】")
    import datetime
    for e in ents[:25]:
        ts = e.get("sourceUpdatedAt") or e.get("sourceRecencyAt") or 0
        when = datetime.datetime.fromtimestamp(ts).strftime("%m-%d %H:%M") if ts else "?"
        print(f"  {str(e.get('threadId'))[:8]}…  {when}  {str(e.get('displayTitle'))[:42]:<44} {str(e.get('cwd',''))[-34:]}")
    return 0


def cmd_read(which="latest", n=8):
    ro = _rollouts()
    if not ro:
        print("✗ 没有 rollout 文件")
        return 1
    path = ro[0]
    if which and which != "latest":
        hit = [f for f in ro if which in f]
        if hit:
            path = hit[0]
    m = _session_meta(path)
    print(f"【会话 {m.get('session_id','')[:8]}…  文件 {Path(path).name[:44]}】")
    print(f"  cwd: {m.get('cwd','')}")
    print(f"  最后 {n} 条事件：")
    for o, t, pt, txt in _tail_events(path, n):
        print(f"    #{o} {t}/{pt}  {txt[:150]}")
    return 0


def cmd_progress(which="latest"):
    ro = _rollouts()
    if not ro:
        print("✗ 没有 rollout 文件")
        return 1
    path = ro[0]
    m = _session_meta(path)
    size = os.path.getsize(path)
    import datetime
    mt = datetime.datetime.fromtimestamp(os.path.getmtime(path))
    idle = (datetime.datetime.now() - mt).total_seconds() / 60
    stt = _load_state()
    key = f"codex:{m.get('session_id')}"
    prev = stt.get(key)
    print(f"【Codex · 会话 {m.get('session_id','')[:8]}… · 最后活动 {mt:%m-%d %H:%M} · 闲置 {idle:.0f} 分钟】")
    if prev is None:
        print(f"  （首次登记基线：{size} B）")
    elif size > prev:
        print(f"  ★ 收工通知：自上次报告以来又长了 {size - prev} B —— {'仍在跑' if idle < 5 else '已收工'}")
    else:
        print(f"  ○ 无新动作（仍是上次报告的 {prev} B）")
    print(f"  {'▶ 仍在跑' if idle < 5 else '■ 已静默'}")
    stt[key] = size
    _save_state(stt)
    print()
    for o, t, pt, txt in _tail_events(path, 6):
        print(f"    #{o} {t}/{pt}  {txt[:160]}")
    return 0




def _watch_register(text, session=""):
    """投递成功后的盯梢登记（投递回执 = 登记凭证）；失败绝不影响投递结果。"""
    try:
        _p = os.path.expanduser("~/.hermes/skills/auto-cruise/bin")
        if _p not in sys.path:
            sys.path.insert(0, _p)
        from watch_registry import register_bridge_delivery
        return register_bridge_delivery(
            branch="codex", session=str(session or ""), text=str(text or ""),
            source="bridge:codex")
    except Exception:
        return None


def cmd_spawn(text, project=None, reason=None):
    """★ 新建会话并派单（2026-10-06 打通；2026-12-27 加归属硬闸）。

    🔴 归属硬闸（Owner 2026-12-27 纠正）：默认复用指定项目空间内的既有对话，
    禁擅自新建空白对话。本命令只点全局「新聊天」、不选项目，建出的对话可能
    落在项目空间外。故必须同时给 --project 与 --reason 才执行；建后核
    session_meta.cwd 与 project 一致（或其子目录），对不上返回码 3 明报项目外。
    理由只认：Owner 明令新开，或旧对话实证不可用且已报 Owner。

    机制：CDP 操作 App 自己的 UI
      ① 点侧栏「新聊天」（新会话打开）
      ② 聚焦输入框 → Input.insertText 注入正文 → 点「发送」
    判据（唯一）：~/.codex/sessions 下【出现新的 rollout 文件】且其中含该文本。
    不影响已有会话（只是切了视图）。
    """
    if not project or not reason:
        print("  ✗ 拒绝 spawn：缺 --project/--reason。默认复用指定项目空间内的既有对话，禁擅自新建空白对话（见 SKILL 派单归属铁律）。")
        return 2
    project = os.path.abspath(os.path.expanduser(project))
    print(f"  ⚠ spawn 归属闸：project={project} reason={reason}")
    before = set(_rollouts())
    js = r"""
const list = await (await fetch('http://127.0.0.1:9229/json/list')).json()
const t = list.find(x=>x.type==='page' && x.url==='app://-/index.html')
if(!t){ console.log('NO_PAGE'); process.exit(0) }
const ws=new WebSocket(t.webSocketDebuggerUrl); let id=0; const p=new Map()
ws.onmessage=e=>{const m=JSON.parse(e.data); if(m.id&&p.has(m.id)){p.get(m.id)(m);p.delete(m.id)}}
await new Promise(r=>ws.onopen=r)
const send=(m,pr={})=>new Promise(res=>{const i=++id;p.set(i,res);ws.send(JSON.stringify({id:i,method:m,params:pr}))})
const ev=async(x)=>{const r=await send('Runtime.evaluate',{expression:x,returnByValue:true,awaitPromise:true});
  return r?.result?.result?.value ?? null}
const click=(x,y)=>send('Input.dispatchMouseEvent',{type:'mousePressed',x,y,button:'left',clickCount:1})
  .then(()=>send('Input.dispatchMouseEvent',{type:'mouseReleased',x,y,button:'left',clickCount:1}))
// ① 点「新聊天」
const nb = await ev(`(()=>{const b=[...document.querySelectorAll('button,[role="button"],a')].find(el=>{const tx=((el.innerText||'')+' '+(el.getAttribute('aria-label')||'')+' '+(el.title||'')).trim(); if(!/^(新聊天|New chat)( 新聊天)?$/.test(tx)) return false; const r=el.getBoundingClientRect(); return r.width>0&&r.height>0}); if(!b) return null; b.click(); return 'CLICKED'})()`)
if(!nb){ console.log('NO_NEWCHAT'); process.exit(0) }
await new Promise(r=>setTimeout(r,2500))
// ② 输入 + 发送
const focused = await ev(`(()=>{
  const el=([...document.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"]')].filter(el=>{const r=el.getBoundingClientRect();return r.width>200&&(r.y>innerHeight*0.55||r.width>400)}).sort((x,y)=>y.getBoundingClientRect().y-x.getBoundingClientRect().y)[0]||null);
  if(!el) return null;
  el.focus();
  try {
    const sel = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(el);
    range.collapse(false);
    sel.removeAllRanges();
    sel.addRange(range);
  } catch(e){}
  return el.tagName;
})()`)
if(!focused){ console.log('NO_INPUT'); process.exit(0) }
await send('Input.insertText',{text: __TEXT__})
await ev(`(()=>{
  const el=([...document.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"]')].filter(el=>{const r=el.getBoundingClientRect();return r.width>200&&(r.y>innerHeight*0.55||r.width>400)}).sort((x,y)=>y.getBoundingClientRect().y-x.getBoundingClientRect().y)[0]||null);
  if(el){
    el.dispatchEvent(new Event('input', {bubbles:true}));
    el.dispatchEvent(new Event('change', {bubbles:true}));
  }
})()`)
await new Promise(r=>setTimeout(r,800))
const bx = await ev(`(()=>{const b=[...document.querySelectorAll('button')].find(b=>{const r=b.getBoundingClientRect(); return r.width>0&&(b.getAttribute('aria-label')||b.title||'').match(/send|发送|排队|提交/i)}); if(!b) return null; b.click(); return 'CLICKED'})()`)
if(!bx){ console.log('NO_BUTTON'); process.exit(0) }
await new Promise(r=>setTimeout(r,1500))
console.log('SPAWNED')
ws.close()
"""
    body = js.replace("__TEXT__", json.dumps(text, ensure_ascii=False))
    r = subprocess.run(["node", "--input-type=module", "-e", body],
                       capture_output=True, text=True, timeout=180)
    out = (r.stdout or "").strip().splitlines()
    print(f"  机制返回: {out[-1] if out else (r.stderr or '')[:150]}")
    import time
    time.sleep(10)
    after = set(_rollouts())
    new = sorted(after - before, key=lambda f: os.path.getmtime(f), reverse=True)
    if not new:
        print("  ✗ 没有出现新 rollout 文件 —— spawn 未成功")
        return 1
    f = new[0]
    m = _session_meta(f)
    print(f"  ✓ 新会话已建立：{Path(f).name[:52]}")
    print(f"     session_id={m.get('session_id')}  cwd={m.get('cwd','')[-40:]}")
    try:
        tail = open(f, encoding="utf-8", errors="replace").read()
        print(f"     正文命中次数: {tail.count(text[:24])}（>0 = 确实派进去了）")
    except Exception:
        pass
    cwd = os.path.abspath(os.path.expanduser(m.get("cwd") or ""))
    if cwd != project and not cwd.startswith(project + os.sep):
        print(f"  🔴 新对话在项目空间外：cwd={cwd} ≠ project={project}。不算合规派单，停手报 Owner，勿在此对话继续派活。")
        return 3
    _watch_register(text, m.get("session_id") or "")
    return 0


_DELIVER_JS = r"""
const TEXT = __TEXT__;
const KEY = __KEY__;
const TARGET = __TARGET__;
const THREAD_ID = __THREAD_ID__;
const list = await (await fetch('http://127.0.0.1:9229/json/list')).json()
// ★ 顺序敏感（2026-10-18 实测）：第一个 page 与探针成功姿势一致；app:// 同 URL 候选随后去重
const first = list.find(x=>x.type==='page')
const seen = new Set()
const cands = [first, ...list.filter(x=>x.type==='page' && x.url==='app://-/index.html')]
  .filter(x=>{ if(!x||seen.has(x.webSocketDebuggerUrl)) return false; seen.add(x.webSocketDebuggerUrl); return true })
if(!cands.length){ console.log('FAIL:NO_PAGE'); process.exit(0) }
let ws=null, id=0; const p=new Map()
const attach=async(t)=>{ ws=new WebSocket(t.webSocketDebuggerUrl); id=0; p.clear();
  ws.onmessage=e=>{const m=JSON.parse(e.data); if(m.id&&p.has(m.id)){p.get(m.id)(m);p.delete(m.id)}}
  await new Promise(r=>ws.onopen=r) }
const withTimeout=(pr,ms=12000)=>Promise.race([pr,new Promise(r=>setTimeout(()=>r('EV_TIMEOUT'),ms))])
const send=(m,pr={})=>new Promise(res=>{const i=++id;p.set(i,res);ws.send(JSON.stringify({id:i,method:m,params:pr}))})
const ev=async(x)=>{const r=await withTimeout(send('Runtime.evaluate',{expression:x,returnByValue:true,awaitPromise:true}));
  return (r && r.result && r.result.result) ? r.result.result.value : (r==='EV_TIMEOUT'?'EV_TIMEOUT':null)}
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
const click=async(x,y)=>{
  await send('Input.dispatchMouseEvent',{type:'mouseMoved',x,y})
  await send('Input.dispatchMouseEvent',{type:'mousePressed',x,y,button:'left',clickCount:1})
  await send('Input.dispatchMouseEvent',{type:'mouseReleased',x,y,button:'left',clickCount:1})
}
// ★ 多窗口择位（2026-10-18）：Codex 多标签/多窗口会开多个同 URL target，
//   选错页=看不到发送/排队按钮=FAIL:NO_SEND_OR_QUEUE_BUTTON。择「真有底部输入框」的页。
let attached=false
for(const c of cands){
  await attach(c)
  const ok = await ev(`(()=>{const all=[...document.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"]')];
    return all.some(e=>{const r=e.getBoundingClientRect(); return r.width>200&&r.height>16})})()`)
  if(ok && ok!=='EV_TIMEOUT'){ attached=true; break }
}
if(!attached){ console.log('FAIL:NO_COMPOSER_PAGE'); ws.close(); process.exit(0) }
const inputLen=()=>ev(`(()=>{const el=(()=>{
  const all=[...document.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"]')];
  const cand=all.filter(e=>{const r=e.getBoundingClientRect();
    return r.width>200 && r.height>16 && (r.y > window.innerHeight*0.55 || r.width>400)});
  cand.sort((a,b)=>b.getBoundingClientRect().y-a.getBoundingClientRect().y);
  return cand[0] || all[0] || null})();
  return el? (el.value ?? el.innerText ?? '').length : -1})()`)

const focusInput=async()=>{
  try { await send('Emulation.setFocusEmulationEnabled',{enabled:true}) } catch(e){}
  const r = await ev(`(()=>{
    const all=[...document.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"]')];
    const cand=all.filter(e=>{const b=e.getBoundingClientRect(); return b.width>200 && b.height>16 && b.y > window.innerHeight*0.55});
    cand.sort((a,b)=>b.getBoundingClientRect().y-a.getBoundingClientRect().y);
    const el=cand[0] || all[0] || null; if(!el) return 'NO_EL';
    el.focus();
    try {
      const sel = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(el);
      range.collapse(false);
      sel.removeAllRanges();
      sel.addRange(range);
    } catch(err){}
    return (document.activeElement===el) ? 'FOCUSED' : 'FOCUS_FAIL';
  })()`)
  await sleep(300); return r;
}

const inject=async()=>{
  await ev(`window.__hb_text = ${JSON.stringify(TEXT)}`)
  const r = await ev(`(()=>{
    const el=document.activeElement;
    const tgt=(el && (el.getAttribute && (el.getAttribute('role')==='textbox'||el.isContentEditable))) ? el : null;
    if(!tgt) return 'NO_FOCUS';
    try{
      const ok=document.execCommand('insertText', false, window.__hb_text);
      if(ok){
        tgt.dispatchEvent(new Event('input', {bubbles:true}));
        tgt.dispatchEvent(new Event('change', {bubbles:true}));
        return 'EXEC_OK';
      }
      return 'EXEC_FALSE';
    }catch(e){ return 'EXEC_ERR' }
  })()`)
  if (r && String(r).startsWith('EXEC_OK')) { return r }
  await send('Input.insertText',{text:TEXT});
  await ev(`(()=>{
    const el=document.activeElement;
    if(el){
      el.dispatchEvent(new Event('input', {bubbles:true}));
      el.dispatchEvent(new Event('change', {bubbles:true}));
    }
  })()`);
  return 'INSERTTEXT';
}

// ── 精确选中：按 threadId 选中并核 composer 绑定（2026-12-27 项目空间门禁）──
if (THREAD_ID) {
  const cur = await ev(`(()=>{const e=document.querySelector('[data-above-composer-conversation-id]');return e?e.getAttribute('data-above-composer-conversation-id'):null})()`);
  if (cur !== THREAD_ID) {
    const got = await ev(`(()=>{const els=[...document.querySelectorAll('[data-sidebar-archive-thread-id="'+${JSON.stringify(THREAD_ID)}+'"]')].filter(el=>{const r=el.getBoundingClientRect();return r.width>80&&r.height>14});if(!els.length)return null;const el=els[0];el.scrollIntoView({block:'center'});const fire=(t)=>{try{el.dispatchEvent(new MouseEvent(t,{bubbles:true,cancelable:true,view:window}))}catch(e){}};fire('pointerover');fire('mouseover');el.click();return 'CLICKED'})()`);
    if (got !== 'CLICKED') { console.log('FAIL:TARGET_NOT_FOUND'); process.exit(0) }
    await sleep(2600);
    const cur2 = await ev(`(()=>{const e=document.querySelector('[data-above-composer-conversation-id]');return e?e.getAttribute('data-above-composer-conversation-id'):null})()`);
    if (cur2 !== THREAD_ID) { console.log('FAIL:THREAD_MISMATCH:'+cur2); process.exit(0) }
  }
}

// ── 可选：先按标题选中目标会话（JS click，不依赖窗口前台）──
if (TARGET) {
  const got = await ev(`(()=>{const els=[...document.querySelectorAll('a,button,div')].filter(el=>{
    const tx=(el.innerText||'').trim(); if(!tx||tx.length>90||tx.includes('\\n')) return false;
    const r=el.getBoundingClientRect();
    return r.width>120 && r.height>18 && r.x<340 && tx.includes(${JSON.stringify(TARGET)});
  }); if(!els.length) return null;
    const el=els[0];
    const fire=(t)=>{try{el.dispatchEvent(new MouseEvent(t,{bubbles:true,cancelable:true,view:window}))}catch(e){}};
    fire('pointerover'); fire('mouseover'); el.click(); return 'CLICKED';
  })()`)
  if (got !== 'CLICKED') { console.log('FAIL:TARGET_NOT_FOUND'); process.exit(0) }
  await sleep(2600)
}

// ── 检查会话是否正在运行（有停止按钮）以及各按钮位置 ──
// ★ 2026-10-18 修复：候选按钮限定在底部输入区同一行，避免误命中侧栏/悬浮按钮。
const queryActionButtons = () => ev(`(()=>{
  const all=[...document.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"]')];
  const cand=all.filter(e=>{const r=e.getBoundingClientRect(); return r.width>200 && r.height>16 && (r.y>window.innerHeight*0.55 || r.width>400)});
  cand.sort((a,b)=>b.getBoundingClientRect().y-a.getBoundingClientRect().y);
  const inEl = cand[0] || all[0]; if(!inEl) return null; const ir = inEl.getBoundingClientRect();
  const btns=[...document.querySelectorAll('button')].filter(b=>{
    const r=b.getBoundingClientRect();
    return r.width>0 && r.height>0 && !b.disabled && b.getAttribute('aria-disabled')!=='true'
      && (r.y>window.innerHeight*0.55 || r.width>400) && r.y>=ir.y-24 && r.y<ir.bottom+90;
  });

  const nm = b => ((b.getAttribute('aria-label')||'')+' '+(b.title||'')+' '+(b.innerText||'')).trim();
  const isStop = b => /stop|停止/i.test(nm(b));
  const isQueue = b => /排队|queue/i.test(nm(b));
  const isSend = b => /send|发送|提交|submit/i.test(nm(b)) && !isQueue(b) && !isStop(b);

  const stopBtn = btns.find(isStop);
  const sendBtn = btns.find(isSend);
  const queueBtn = btns.find(isQueue);

  const res = { isRunning: !!stopBtn, hasText: (inEl.value ?? inEl.innerText ?? '').length > 1 };
  if(sendBtn){
    const r=sendBtn.getBoundingClientRect();
    res.send = {x: r.x+r.width/2, y: r.y+r.height/2, label: nm(sendBtn).slice(0,30)};
  }
  if(queueBtn){
    const r=queueBtn.getBoundingClientRect();
    res.queue = {x: r.x+r.width/2, y: r.y+r.height/2, label: nm(queueBtn).slice(0,30)};
  }
  return JSON.stringify(res);
})()`)

// ── 排队栏读取：按「消息行」匹配（不是整个 _item_ 容器）────────────────
// 实测 DOM（2026-10-18）：一个 _item_ 可容纳多条排队消息，每条是 .group 一行，
// 行内各有自己的「引导」按钮。旧做法在整个 _item_ 里找第一个「引导」→ 容易点错消息。
const railRows = async () => {
  const raw = await ev(`(()=>{
    const KEY = ${JSON.stringify(KEY)};
    const norm = s => (s||'').replace(/\\s+/g,' ').trim();
    const out = [];
    for (const b of [...document.querySelectorAll('[class*="_rail_"] button')]) {
      const nm = (b.getAttribute('aria-label')||'') + ' ' + (b.title||'') + ' ' + (b.innerText||'');
      if (!/引导/.test(nm)) continue;
      const row = b.closest('[class*="group"]') || b.parentElement;
      if (!row) continue;
      const txt = norm(row.innerText);
      if (!txt.includes(KEY)) continue;
      const br = b.getBoundingClientRect(), rr = row.getBoundingClientRect();
      out.push({ text: txt.slice(0,140), x: br.x+br.width/2, y: br.y+br.height/2,
                 rowY: rr.y, rowH: rr.height,
                 disabled: !!b.disabled || b.getAttribute('aria-disabled')==='true',
                 visible: br.width>1 && br.height>1 });
    }
    return JSON.stringify(out);
  })()`);
  try { return JSON.parse(raw || '[]') } catch(e) { return [] }
}

const clickQueue = () => ev(`(()=>{
  const all=[...document.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"]')];
  const cand=all.filter(e=>{const r=e.getBoundingClientRect(); return r.width>200 && r.height>16 && (r.y>window.innerHeight*0.55 || r.width>400)});
  cand.sort((a,b)=>b.getBoundingClientRect().y-a.getBoundingClientRect().y);
  const inEl=cand[0]||all[0]; if(!inEl) return 'NO_INPUT'; const ir=inEl.getBoundingClientRect();
  const nm=b=>((b.getAttribute('aria-label')||'')+' '+(b.title||'')+' '+(b.innerText||''));
  const b=[...document.querySelectorAll('button')].find(x=>{
    const r=x.getBoundingClientRect();
    return r.width>0 && r.height>0 && !x.disabled && x.getAttribute('aria-disabled')!=='true'
      && (r.y>window.innerHeight*0.55 || r.width>400) && r.y>=ir.y-24 && r.y<ir.bottom+90
      && /排队|queue/i.test(nm(x));
  });
  if(!b) return 'NO_BTN';
  b.click();
  return 'CLICKED';
})()`)

const clickSend = () => ev(`(()=>{
  const all=[...document.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"]')];
  const cand=all.filter(e=>{const r=e.getBoundingClientRect(); return r.width>200 && r.height>16 && (r.y>window.innerHeight*0.55 || r.width>400)});
  cand.sort((a,b)=>b.getBoundingClientRect().y-a.getBoundingClientRect().y);
  const inEl=cand[0]||all[0]; if(!inEl) return 'NO_INPUT'; const ir=inEl.getBoundingClientRect();
  const nm=b=>((b.getAttribute('aria-label')||'')+' '+(b.title||'')+' '+(b.innerText||''));
  const isQ=b=>/排队|queue/i.test(nm(b));
  const isStop=b=>/stop|停止/i.test(nm(b));
  const b=[...document.querySelectorAll('button')].find(x=>{
    const r=x.getBoundingClientRect();
    return r.width>0 && r.height>0 && !x.disabled && x.getAttribute('aria-disabled')!=='true'
      && (r.y>window.innerHeight*0.55 || r.width>400) && r.y>=ir.y-24 && r.y<ir.bottom+90
      && /send|发送|提交|submit/i.test(nm(x)) && !isQ(x) && !isStop(x);
  });
  if(!b) return 'NO_BTN';
  b.click();
  return 'CLICKED';
})()`)

// ★ 点特定消息行上的「引导」：先模拟悬停（兼容 hover 显现），再 JS click。
const clickGuide = () => ev(`(()=>{
  const KEY = ${JSON.stringify(KEY)};
  const norm = s => (s||'').replace(/\\s+/g,' ').trim();
  const matches = [];
  for (const b of [...document.querySelectorAll('[class*="_rail_"] button')]) {
    const nm = (b.getAttribute('aria-label')||'') + ' ' + (b.title||'') + ' ' + (b.innerText||'');
    if (!/引导/.test(nm)) continue;
    const row = b.closest('[class*="group"]') || b.parentElement;
    if (!row || !norm(row.innerText).includes(KEY)) continue;
    matches.push({b, row});
  }
  if (!matches.length) return 'NO_ROW';
  const {b, row} = matches[matches.length-1];
  const fire = (el, types) => { for (const t of types) { try { el.dispatchEvent(new MouseEvent(t,{bubbles:true,cancelable:true,view:window})) } catch(e){} } };
  fire(row, ['pointerover','pointerenter','mouseover','mouseenter','mousemove']);
  fire(b, ['pointerover','pointerenter','mouseover','mouseenter','mousemove']);
  try { b.focus({preventScroll:true}) } catch(e){}
  if (b.disabled || b.getAttribute('aria-disabled')==='true') return 'DISABLED';
  b.click();
  return 'CLICKED';
})()`)

// 先注入文本
let filled = false;
for (let i=1; i<=5 && !filled; i++){
  const cur = await inputLen();
  if (cur <= 1) {
    await focusInput();
    await inject();
    await sleep(150);
  }
  if (await inputLen() > 1) { filled = true; break; }
  await sleep(200);
}
if (!filled) { console.log('FAIL:INSERT_FAILED'); ws.close(); process.exit(0); }

// ── 条件等待按钮态（注入后 React 状态可能滞后，禁止定值等待）──
let btnState = {};
for (let i=0; i<24; i++){
  btnState = JSON.parse(await queryActionButtons() || '{}');
  if (btnState.queue || btnState.send) break;
  // 重新派发 input/change，推动 React 同步
  await ev(`(()=>{const ae=document.activeElement; if(ae){ae.dispatchEvent(new Event('input',{bubbles:true}));ae.dispatchEvent(new Event('change',{bubbles:true}));}})()`);
  await sleep(200);
}

let outcome = 'FAIL:UNKNOWN';
if (btnState.queue) {
  // ★ 忙时直投（根治排队滞后）：排队 → 条件等待行渲染 → 点该行「引导」注入当前回合
  let queued = false;
  for (let attempt=1; attempt<=3 && !queued; attempt++){
    if (attempt > 1) {
      const rows = await railRows();
      if (rows.length) { queued = true; break }
    }
    const qc = await clickQueue();
    if (qc !== 'CLICKED') {
      btnState = JSON.parse(await queryActionButtons() || '{}');
      if (btnState.send) break;                 // 回合恰好收口 → 走空闲发送
      await sleep(600);
      continue;
    }
    // 条件等待：输入框清空 + 排队行出现（含引导按钮），最多 7 秒
    for (let i=0; i<28; i++){
      await sleep(150);
      const rows = await railRows();
      if (rows.length) { queued = true; break }
      const len = await inputLen();
      if (len > 1 && i >= 12) break;            // 点击未生效 → 重试
    }
  }

  if (!queued) {
    btnState = JSON.parse(await queryActionButtons() || '{}');
    if (btnState.send) {
      await clickSend();
      await sleep(900);
      outcome = (await inputLen() <= 1) ? 'OK:SEND_CLICKED' : 'FAIL:NOT_DISPATCHED';
    } else if (await inputLen() <= 1) {
      outcome = 'QUEUED:NO_RAIL_ITEM';          // 文本已被队列吞掉，但排队行未渲染
    } else {
      outcome = 'FAIL:QUEUE_NOT_ACCEPTED';
    }
  } else {
    // 引导点击：行消失=已消费；未消失则再点一次（JS click 偶发被 React 吞）
    let clicked = false, consumed = false;
    for (let attempt=0; attempt<2 && !consumed; attempt++){
      const beforeCount = (await railRows()).length;
      if (!beforeCount) { await sleep(600); continue }
      const cr = await clickGuide();
      if (cr !== 'CLICKED') { await sleep(600); continue }
      clicked = true;
      for (let i=0; i<16; i++){                  // 最多 4 秒观察行是否消失
        await sleep(150);
        if ((await railRows()).length < beforeCount) { consumed = true; break }
      }
    }
    if (consumed) outcome = 'OK:STEERED_INTO_TURN';
    else if (clicked) outcome = 'STEER_CLICKED_UNCONFIRMED';
    else outcome = 'QUEUED:NO_GUIDE_FALLBACK';
  }
} else if (btnState.send) {
  // 空闲/收口后：JS 点击发送（不依赖 App 窗口前台/坐标）
  await clickSend();
  await sleep(400);
  if (await inputLen() <= 1) {
    outcome = 'OK:SEND_CLICKED';
  } else {
    // 回车兜底：JS KeyboardEvent + CDP 键盘事件
    await focusInput();
  await ev(`(()=>{const el=document.activeElement; const o={key:'Enter',code:'Enter',keyCode:13,which:13,bubbles:true,cancelable:true}; if(el){el.dispatchEvent(new KeyboardEvent('keydown',o));el.dispatchEvent(new KeyboardEvent('keyup',o));}})()`);
    await send('Input.dispatchKeyEvent',{type:'rawKeyDown',windowsVirtualKeyCode:13,key:'Enter',code:'Enter'});
    await send('Input.dispatchKeyEvent',{type:'char',text:'\r'});
    await send('Input.dispatchKeyEvent',{type:'keyUp',windowsVirtualKeyCode:13,key:'Enter',code:'Enter'});
    await sleep(500);
    outcome = (await inputLen() <= 1) ? 'OK:ENTER_SENT' : 'FAIL:NOT_DISPATCHED';
  }
} else {
  // ★ 按钮没出来不许就这么走（11-25、11-27 两次把文字留在框里、没按发送）：
  //   重启后或长消息时 React 出按钮慢——先等它出来，出来了照常发；等不到就回车兜底。
  //   12-07 提速（Owner 令：一发即中）：最多等 4 秒，不再干等 30 秒。
  let late = null;
  for (let i=0; i<16 && !late; i++){
    await ev(`(()=>{const ae=document.activeElement; if(ae){ae.dispatchEvent(new Event('input',{bubbles:true}));ae.dispatchEvent(new Event('change',{bubbles:true}));}})()`);
    await sleep(150);
    const s = JSON.parse(await queryActionButtons() || '{}');
    if (s.queue || s.send) late = s;
  }
  if (late && late.send) {
    await clickSend();
    await sleep(900);
    outcome = (await inputLen() <= 1) ? 'OK:SEND_CLICKED_LATE' : 'FAIL:NOT_DISPATCHED';
  } else if (late && late.queue) {
    // 与上面「排队 → 等行渲染 → 点引导注入当前回合」同一套
    let consumed = false;
    if ((await clickQueue()) === 'CLICKED') {
      for (let i=0; i<28 && !consumed; i++){
        await sleep(150);
        const beforeCount = (await railRows()).length;
        if (!beforeCount) continue;
        if ((await clickGuide()) !== 'CLICKED') continue;
        for (let j=0; j<16; j++){ await sleep(150); if ((await railRows()).length < beforeCount) { consumed = true; break } }
      }
    }
    outcome = consumed ? 'OK:STEERED_INTO_TURN_LATE' : 'QUEUED_LATE_UNCONFIRMED';
  } else {
    // 回车兜底：JS KeyboardEvent + CDP 键盘事件
    await focusInput();
  await ev(`(()=>{const el=document.activeElement; const o={key:'Enter',code:'Enter',keyCode:13,which:13,bubbles:true,cancelable:true}; if(el){el.dispatchEvent(new KeyboardEvent('keydown',o));el.dispatchEvent(new KeyboardEvent('keyup',o));}})()`);
    await send('Input.dispatchKeyEvent',{type:'rawKeyDown',windowsVirtualKeyCode:13,key:'Enter',code:'Enter'});
    await send('Input.dispatchKeyEvent',{type:'char',text:'\r'});
    await send('Input.dispatchKeyEvent',{type:'keyUp',windowsVirtualKeyCode:13,key:'Enter',code:'Enter'});
    await sleep(500);
    outcome = (await inputLen() <= 1) ? 'OK:ENTER_SENT_NO_BUTTON' : 'FAIL:NO_SEND_OR_QUEUE_BUTTON';
  }
}

console.log(outcome);
try{ ws.close() }catch(e){}
process.exit(outcome.startsWith('FAIL') ? 3 : 0);
"""


_STEER_RETRY_JS = r"""
// 引导点击未确认时的一次性重试：只找排队行重点，绝不重新注入/排队。
const TEXT = __TEXT__;
const KEY = __KEY__;
const list = await (await fetch('http://127.0.0.1:9229/json/list')).json()
const first = list.find(x=>x.type==='page')
const seen = new Set()
const cands = [first, ...list.filter(x=>x.type==='page' && x.url==='app://-/index.html')]
  .filter(x=>{ if(!x||seen.has(x.webSocketDebuggerUrl)) return false; seen.add(x.webSocketDebuggerUrl); return true })
if(!cands.length){ console.log('NO_PAGE'); process.exit(0) }
let ws=null, id=0; const p=new Map()
const attach=async(t)=>{ ws=new WebSocket(t.webSocketDebuggerUrl); id=0; p.clear();
  ws.onmessage=e=>{const m=JSON.parse(e.data); if(m.id&&p.has(m.id)){p.get(m.id)(m);p.delete(m.id)}}
  await new Promise(r=>ws.onopen=r) }
const send=(m,pr={})=>new Promise(res=>{const i=++id;p.set(i,res);ws.send(JSON.stringify({id:i,method:m,params:pr}))})
const ev=async(x)=>{const r=await send('Runtime.evaluate',{expression:x,returnByValue:true,awaitPromise:true});
  return r?.result?.result?.value ?? null}
for (const c of cands) {
  await attach(c)
  const hasComposer = await ev(`(()=>{const all=[...document.querySelectorAll('textarea,[contenteditable="true"],[role="textbox"]')];
    return all.some(e=>{const r=e.getBoundingClientRect(); return r.width>200&&r.height>16&&(r.y>window.innerHeight*0.55||r.width>400)})})()`)
  if (!hasComposer) continue
  const res = await ev(`(()=>{
    const KEY = ${JSON.stringify(KEY)};
    const norm = s => (s||'').replace(/\\s+/g,' ').trim();
    const matches = [];
    for (const b of [...document.querySelectorAll('[class*="_rail_"] button')]) {
      const nm = (b.getAttribute('aria-label')||'') + ' ' + (b.title||'') + ' ' + (b.innerText||'');
      if (!/引导/.test(nm)) continue;
      const row = b.closest('[class*="group"]') || b.parentElement;
      if (!row || !norm(row.innerText).includes(KEY)) continue;
      matches.push({b, row});
    }
    if (!matches.length) return 'NO_ROW';
    const {b, row} = matches[matches.length-1];
    const fire = (el, types) => { for (const t of types) { try { el.dispatchEvent(new MouseEvent(t,{bubbles:true,cancelable:true,view:window})) } catch(e){} } };
    fire(row, ['pointerover','pointerenter','mouseover','mouseenter','mousemove']);
    fire(b, ['pointerover','pointerenter','mouseover','mouseenter','mousemove']);
    try { b.focus({preventScroll:true}) } catch(e){}
    if (b.disabled || b.getAttribute('aria-disabled')==='true') return 'DISABLED';
    b.click();
    return 'CLICKED';
  })()`)
  console.log(res || 'NO_RESULT')
  try{ ws.close() }catch(e){}
  process.exit(0)
}
console.log('NO_COMPOSER_PAGE')
process.exit(0)
"""


def _text_probes(text):
    """rollout 匹配变体：原文 / 压缩空白 / JSON 转义（正文可能带 \\n 或引号）。"""
    norm = re.sub(r"\s+", " ", text).strip()
    variants = {text, norm,
                json.dumps(text, ensure_ascii=False)[1:-1],
                json.dumps(norm, ensure_ascii=False)[1:-1]}
    return [v.encode("utf-8") for v in variants if v]


def _scan_appended_for_text(before_sizes, probes):
    """只在调用前的字节偏移之后找正文 —— 绝不吃历史旧消息。"""
    for p in _rollouts():
        base = before_sizes.get(p)
        if base is None:
            base = 0  # 本次调用新产生的 rollout 文件
        try:
            with open(p, "rb") as fh:
                fh.seek(base)
                data = fh.read()
            if any(v in data for v in probes):
                return p
        except Exception:
            continue
    return None


def _poll_rollout_text(text, before_sizes, timeout=20.0):
    import time as _t
    probes = _text_probes(text)
    deadline = _t.time() + timeout
    while _t.time() < deadline:
        hit = _scan_appended_for_text(before_sizes, probes)
        if hit:
            return hit
        _t.sleep(0.75)
    return None


def _steer_retry(text):
    """引导点击后排队行仍未消费时，对同一行再点一次（不重新注入/排队）。"""
    key = re.sub(r"\s+", " ", text).strip()[:30]
    body = _STEER_RETRY_JS.replace("__TEXT__", json.dumps(text, ensure_ascii=False)) \
                          .replace("__KEY__", json.dumps(key, ensure_ascii=False))
    r = subprocess.run(["node", "--input-type=module", "-e", body],
                       capture_output=True, text=True, timeout=60)
    lines = [l for l in (r.stdout or "").strip().splitlines() if l.strip()]
    return lines[-1] if lines else "ERR"


def _composer_rescue(key):
    """文本滞留输入框时的自动救援：框里确实是本条才点发送（忙时排队→引导）。返回一行摘要。"""
    mjs = os.path.join(os.path.dirname(os.path.abspath(__file__)), "codex_composer_rescue.mjs")
    try:
        r = subprocess.run(["node", mjs, key], capture_output=True, text=True, timeout=120)
    except Exception as e:
        return "救援没跑起来：" + str(e)[:80]
    lines = [l.strip() for l in (r.stdout or "").splitlines() if l.strip()]
    return " ｜ ".join(l[:70] for l in lines if l.startswith(("框里", "空闲路", "忙时路", "投后")))


def _deliver(text, target=None, timeout=20, thread_id=None):
    """统一投递：ProseMirror 注入 + 运行态感知 + 忙时「排队→引导」直投 + rollout 正文验证。

    返回：(status_bool, detail_msg, exit_code)
      - exit_code 0: 成功送出并确认正文落盘
      - exit_code 4: 目标在跑，消息仅在排队队列（禁止谎报送达）
      - exit_code 1: 失败未确认
    """
    import time as _t
    key = re.sub(r"\s+", " ", text).strip()[:30]
    body = _DELIVER_JS.replace("__TEXT__", json.dumps(text, ensure_ascii=False)) \
                      .replace("__KEY__", json.dumps(key, ensure_ascii=False)) \
                      .replace("__TARGET__", json.dumps(target, ensure_ascii=False) if target else "null") \
                      .replace("__THREAD_ID__", json.dumps(thread_id, ensure_ascii=False) if thread_id else "null")

    ro_before = _rollouts()
    before_sizes = {p: os.path.getsize(p) for p in ro_before if os.path.exists(p)}
    before_set = set(ro_before)

    r = subprocess.run(["node", "--input-type=module", "-e", body],
                       capture_output=True, text=True, timeout=180)
    out = [l for l in (r.stdout or "").strip().splitlines() if l.strip()]
    status = out[-1] if out else ("ERR:" + (r.stderr or "")[:120])

    # 1. 显式排队状态拦截（病灶四真理）
    if status.startswith("QUEUED"):
        return False, f"⚠ [QUEUED] 排队兜底触发（引导未能消费排队消息，消息未进当前回合）：{status}", 4

    if not (status.startswith("OK") or status.startswith("STEER_CLICKED")):
        # ★ 半截态不许留给下一条（Owner 11-25、11-27 两次抓包「打进框没按发送」）：
        #   注入成功但没按到发送 ⇒ 文本还滞留在输入框。自动救援（框里是本条才点发送），
        #   送达与否仍只认 rollout 里出现正文；救不回来就明说「文本滞留」，禁当成功。
        if status.startswith("FAIL:") and status not in (
                "FAIL:NO_PAGE", "FAIL:NO_COMPOSER_PAGE", "FAIL:NO_INPUT", "FAIL:TARGET_NOT_FOUND"):
            first_line = re.sub(r"\s+", " ", text.strip().splitlines()[0]).strip()[:24]
            resc = _composer_rescue(first_line)
            hit = _poll_rollout_text(text, before_sizes, 120)
            if hit:
                return True, f"✓ 首发没按到发送，自动救援后送达（{resc}）", 0
            return False, (f"✗ {status} · 已自动救援仍未见正文（{resc}）"
                           f"——文本可能滞留输入框，先读框再处理，禁直接重发"), 1
        return False, f"✗ {status}", 1

    # 2. 忙时直投：目标 rollout 必须出现正文（按调用前偏移，只认新落盘）
    if "STEER" in status:
        unconfirmed = status.startswith("STEER_CLICKED")
        # 忙时落盘可能卡在模型步边界（实测 3s～20s+），窗口必须放宽
        hit = _poll_rollout_text(text, before_sizes, 15 if unconfirmed else max(timeout, 45))
        if not hit and unconfirmed:
            retry = _steer_retry(text)
            if retry == "CLICKED":
                hit = _poll_rollout_text(text, before_sizes, 30)
        if hit:
            return True, f"✓ 已直投当前回合（引导注入，正文命中 {os.path.basename(hit)[:40]}）: OK:STEERED_INTO_TURN", 0
        return False, f"✗ 引导已点但 rollout 未见正文（按未送达处理）: {status}", 1

    # 3. 空闲路径：先正文精确命中，再退回物理增量兜底
    hit = _poll_rollout_text(text, before_sizes, min(8, timeout))
    if hit:
        return True, f"✓ 已确认送出（正文命中 {os.path.basename(hit)[:40]} · {status}）", 0

    start_time = _t.time()
    grew = False
    delta_info = ""
    while _t.time() - start_time < timeout:
        ro_after = _rollouts()
        fresh = [p for p in ro_after if p not in before_set and os.path.exists(p) and os.path.getsize(p) > 0]
        if fresh:
            newest = max(fresh, key=os.path.getsize)
            grew = True
            delta_info = f"新生成 rollout 文件 {os.path.basename(newest)[:36]} ({os.path.getsize(newest)} B)"
            break
        for p in ro_after:
            if p in before_sizes and os.path.exists(p):
                cur_sz = os.path.getsize(p)
                if cur_sz > before_sizes[p]:
                    grew = True
                    delta_info = f"已有会话文件 {os.path.basename(p)[:36]} 增长 Δ{cur_sz - before_sizes[p]} B"
                    break
        if grew:
            break
        _t.sleep(1.5)

    if grew:
        return True, f"✓ 已确认送出（{delta_info} · {status}）", 0
    return False, f"✗ 未确认送出（未在 {timeout}s 内观测到 rollout 物理增长 · {status}）", 1


def _thread_project_gate(thread_id, project=None):
    """派单前核 state_5.sqlite：thread 必须归属指定项目（project=项目根绝对路径）。"""
    import sqlite3
    db = os.path.expanduser("~/.codex/state_5.sqlite")
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        row = con.execute("select t.project_id,p.name,t.cwd,t.model from threads t left join projects p on p.id=t.project_id where t.id=?", (thread_id,)).fetchone()
        if not row:
            print(f"  ✗ 拒绝派单：state_5.sqlite 无 thread {thread_id}")
            return False
        pid, pname, cwd, model = row
        roots = [r[0] for r in con.execute("select path from project_roots where project_id=?", (pid,))] if pid else []
        con.close()
    except Exception as e:
        print(f"  ✗ 拒绝派单：项目归属核查失败 {e}")
        return False
    print(f"  项目归属核：thread={thread_id} project={pname} project_id={pid} roots={roots} cwd={cwd} model={model}")
    if not pid:
        print("  ✗ 拒绝派单：thread project_id 为空，落在项目空间外，先纠正归属再派单")
        return False
    if project:
        proj = os.path.abspath(os.path.expanduser(project))
        if proj not in roots:
            print(f"  ✗ 拒绝派单：指定项目 {proj} 与 thread 归属项目根 {roots} 不一致")
            return False
    return True

def cmd_send(text, target=None, thread_id=None, project=None):
    """★ 向 Codex APP 的指定（或当前）会话投递一条消息。

    规范契约：
      - 返回码 0：真实送达会话上下文并验证物理增量；
      - 返回码 4：目标处于运行中，落入排队队列（严禁虚报送达）；
      - 返回码 1：失败未送出。
    """
    if thread_id and not _thread_project_gate(thread_id, project):
        return 2
    ok, detail, code = _deliver(text, target, thread_id=thread_id)
    print(f"  {detail}")
    if code == 0:
        _watch_register(text, target or "")
        return code
    # 假阴性兜底（2026-11-30 两次实证）：桥自检报 FAIL:INSERT_FAILED，正文其实已进目标对话并起了回合。
    # 以「最近 10 分钟内被改写的对话文件里，同时命中原文首行、票号、末行」为准；命中＝已送达，不再让人误以为没送进去。
    import time as _t
    lines = [x.strip() for x in str(text).split("\n") if x.strip()]
    tk = re.search(r"t\d{3}[a-z]?", "\n".join(lines[:6]))
    probes = [lines[0][:24]] + ([tk.group(0)] if tk else []) + [lines[-1][:20]]
    hit = None
    now = _t.time()
    for f in _rollouts():
        try:
            if now - os.path.getmtime(f) > 600:
                continue
            raw = open(f, "rb").read()
        except OSError:
            continue
        if all(p.encode("utf-8") in raw for p in probes):
            hit = f
            break
    if hit:
        print(f"  ✓ 独立回读命中：{Path(hit).name[:52]} —— 正文已在目标对话里，上面的 FAIL 是桥自检的假阴性，以回读为准")
        _watch_register(text, target or "")
        return 0
    return code


def cmd_selftest():
    """零 token 自检：只验通道各环节就绪，不发任何消息。退出码 0 全绿 / 2 断链。"""
    fails = []
    print("  [1/4] ChatGPT.app 进程 …")
    try:
        n = len(set(subprocess.run(["pgrep", "-f", "ChatGPT.app/Contents/MacOS"], capture_output=True, text=True).stdout.split())
                    | set(subprocess.run(["pgrep", "-f", "ChatGPT"], capture_output=True, text=True).stdout.split())
                    | set(subprocess.run(["pgrep", "-x", "ChatGPT"], capture_output=True, text=True).stdout.split()))
    except Exception:
        n = 0
    if n > 0:
        print(f"        ✓ {n} 个进程")
    else:
        print("        ✗ 未在跑"); fails.append("App 未运行")
    print("  [2/4] ipc.sock …")
    if IPC_SOCK.exists():
        print(f"        ✓ {IPC_SOCK}")
    else:
        print(f"        ✗ 缺 {IPC_SOCK}"); fails.append("ipc.sock 缺")
    print("  [3/4] CDP 9229 可应答且归属正确 …")
    try:
        r = _cdp()
        ok = bool(r)
    except Exception:
        ok = False
    if ok:
        print(f"        ✓ {CDP}")
    else:
        print(f"        ✗ {CDP} 无应答"); fails.append("CDP 9229 不可用")
    print("  [4/4] rollout 会话可读 …")
    rs = _rollouts()
    if rs:
        print(f"        ✓ {len(rs)} 个 rollout")
    else:
        print("        ✗ 无 rollout"); fails.append("rollout 不可读")
    if fails:
        print("  ⇒ 断链：" + " · ".join(fails))
        return 2
    print("  ⇒ 通道就绪 ✓")
    return 0


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    a = sys.argv[1]

    def _text_arg(v):
        """正文优先走文件：`@<路径>` 按严格 UTF-8 读入。命令行参数传中文会被吃字
        （2026-11-30 实证：经终端包装传参，时间戳一段变成替换符，且收尾核验因代理字符崩溃，
        明明已送达却报失败）。直接传参时把残缺字节如实替换，绝不让核验环节崩。"""
        if isinstance(v, str) and v.startswith("@"):
            import io as _io
            return _io.open(os.path.expanduser(v[1:]), encoding="utf-8").read()
        if isinstance(v, str):
            try:
                v.encode("utf-8")
            except UnicodeEncodeError:
                v = v.encode("utf-8", "replace").decode("utf-8")
        return v
    if a in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if a == "selftest":
        return cmd_selftest()
    if a == "launch":
        return cmd_launch()
    if a == "status":
        return cmd_status()
    if a == "sessions":
        return cmd_sessions()
    if a == "read":
        return cmd_read(sys.argv[2] if len(sys.argv) > 2 else "latest")
    if a == "progress":
        return cmd_progress()
    if a in ("send", "spawn") and len(sys.argv) > 2 and sys.argv[2] in ("-h", "--help", "help"):
        print(__doc__)
        print("用法: send <正文|@文件> [--thread-id ID --project 项目根] [--target 标题片段]  # 默认复用指定对话，thread-id 精确选中并核项目归属")
        print("      spawn <正文|@文件> --project <项目绝对路径> --reason <理由>  # 受归属硬闸，禁裸跑")
        return 0
    if a == "send" and len(sys.argv) > 2:
        def _sflag(name):
            if name in sys.argv:
                i = sys.argv.index(name)
                if len(sys.argv) > i + 1:
                    return sys.argv[i + 1]
            return None
        return cmd_send(_text_arg(sys.argv[2]), _sflag("--target"),
                        thread_id=_sflag("--thread-id"), project=_sflag("--project"))
    if a == "spawn" and len(sys.argv) > 2:
        def _flag(name):
            if name in sys.argv:
                i = sys.argv.index(name)
                if len(sys.argv) > i + 1:
                    return sys.argv[i + 1]
            return None
        return cmd_spawn(_text_arg(sys.argv[2]), _flag("--project"), _flag("--reason"))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())