#!/usr/bin/env python3
"""Agent Bridge · MiniMax Code（2026-12-19 根源重写）
旧病灶：文档已写明发送键是 div[aria-label=发送消息]、忙时被停止生成替换，
脚本却按 button 找键＋合成 click，注入成功点击扑空、正文压框没进进程。
本版：忙闲前置检测、忙态残留合并清框重注入、真指针点发送 div、残留≤1＋进流双判据、端口动态防撞、
--draft 只插不发、--session 指定会话、read/sessions。文本>1200字拒收落盘发路径。
"""
import argparse, json, os, pathlib, socket, subprocess, sys, time, urllib.request

APP = "MiniMax Code"
NODE = "/usr/local/bin/node"
MAX_LEN = 1200
RESIDUAL_SEP = "\n\n——\n\n"
_PORT_FILE = pathlib.Path.home() / ".minimax-bridge" / "port.json"
_PORT_RANGE = range(9207, 9227)


def _pages(port):
    try:
        return json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2))
    except Exception:
        return []


def _owner(port):
    return any(p.get("type") == "page" and (p.get("title") or "") == APP for p in _pages(port))


def _free(port):
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _resolve_port():
    env = os.environ.get("MINIMAX_CDP_PORT")
    if env:
        return int(env)
    cand = []
    try:
        saved = json.loads(_PORT_FILE.read_text()).get("port")
        if saved:
            cand.append(int(saved))
    except Exception:
        pass
    cand += [9227] + [p for p in _PORT_RANGE if p not in cand]
    for port in cand:
        if _owner(port) or _free(port):
            try:
                _PORT_FILE.parent.mkdir(parents=True, exist_ok=True)
                _PORT_FILE.write_text(json.dumps({"port": port}))
            except Exception:
                pass
            return port
    raise RuntimeError("端口池全部被占且无一归属 MiniMax Code")


PORT = _resolve_port()
H = f"http://127.0.0.1:{PORT}"


def sh(cmd, timeout=15):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def cdp_alive():
    return _owner(PORT)


def app_running():
    return sh(["pgrep", "-x", APP]).returncode == 0 or cdp_alive()


def ensure_cdp():
    if cdp_alive():
        return True
    print("  CDP 未开 → 带口重启 App…")
    sh(["osascript", "-e", f'quit app "{APP}"'])
    for _ in range(15):
        time.sleep(1)
        if not app_running():
            break
    else:
        sh(["pkill", "-9", "-f", f"{APP}.app/Contents/MacOS"])
        time.sleep(2)
    sh(["open", "-a", f"/Applications/{APP}.app", "--args", f"--remote-debugging-port={PORT}"])
    for _ in range(20):
        time.sleep(2)
        if cdp_alive():
            return True
    return False


def _node_ws(body, timeout=45):
    js = f"""
const H='{H}';
(async()=>{{
  const pages=await (await fetch(H+'/json/list')).json();
  const main=pages.find(p=>p.type==='page'&&(p.title||'')==='{APP}');
  if(!main){{console.log('NO_PAGE');process.exit(1)}}
  const ws=new WebSocket(main.webSocketDebuggerUrl);
  await new Promise(r=>ws.onopen=r);
  let id=0;const pend=new Map();
  ws.onmessage=e=>{{const m=JSON.parse(e.data);if(m.id&&pend.has(m.id)){{pend.get(m.id)(m);pend.delete(m.id)}}}};
  const send=(mm,pp={{}})=>new Promise(res=>{{const i=++id;pend.set(i,res);ws.send(JSON.stringify({{id:i,method:mm,params:pp}}))}});
  {body}
  ws.close();
}})().catch(e=>{{console.log('ERR:'+String(e.message||e));process.exit(1)}});
"""
    p = sh([NODE, "-e", js], timeout=timeout)
    return (p.stdout or "").strip()


def run_js(expr, timeout=45):
    expr = expr.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")
    out = _node_ws(f"""
  const r=await send('Runtime.evaluate',{{expression:`{expr}`,returnByValue:true,awaitPromise:true}});
  console.log(JSON.stringify(r&&r.result&&"value" in r.result?r.result.value:(r&&r.result)||null));
""", timeout)
    try:
        obj = json.loads(out)
        if isinstance(obj, dict) and "value" in obj:
            v = obj["value"]
        elif isinstance(obj, dict) and isinstance(obj.get("result"), dict):
            r = obj["result"]
            v = r.get("value", r)
        else:
            v = obj
        if isinstance(v, str) and v[:1] in ('"', "{", "["):
            try:
                v2 = json.loads(v)
                v = v2.get("value", v2) if isinstance(v2, dict) else v2
            except Exception:
                pass
        return v
    except Exception:
        return out


def cdp_input(events):
    out = _node_ws(f"""
  for(const [m,p] of {json.dumps(events)}) await send(m,p);
  console.log('OK');
""")
    return "OK" in out


def _state():
    s = run_js("""(()=>{const el=document.querySelector('[contenteditable="true"]');
      const send=document.querySelector('div[aria-label="发送消息"]');
      const stop=document.querySelector('div[aria-label="停止生成"]');
      const sess=[...document.querySelectorAll('[data-session-id]')].map(e=>e.getAttribute('data-session-id'));
      return JSON.stringify({composer_len:el?(el.innerText||'').trim().length:-1,
        send_div:!!send, busy:!!stop, sessions:sess.slice(0,10)});})()""")
    return s if isinstance(s, dict) else {}


def click_send():
    pos = run_js("""(()=>{const b=document.querySelector('div[aria-label="发送消息"]');
      if(!b)return '';const r=b.getBoundingClientRect();
      return JSON.stringify({x:r.x+r.width/2,y:r.y+r.height/2});})()""")
    if not isinstance(pos, dict) or "x" not in pos:
        return False
    x, y = pos["x"], pos["y"]
    return cdp_input([
        ["Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}],
        ["Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1}],
        ["Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1}],
    ])


def click_send_js():
    return run_js("""(()=>{const b=document.querySelector('div[aria-label=\"发送消息\"]');
      if(!b||b.getAttribute('data-can-send')!=='true')return false;
      const r=b.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
      for(const t of ['pointerdown','mousedown','pointerup','mouseup','click'])
        b.dispatchEvent(new (t.startsWith('pointer')?PointerEvent:MouseEvent)(t,
          {bubbles:true,cancelable:true,clientX:x,clientY:y,button:0,buttons:1,pointerId:1,pointerType:'mouse',isPrimary:true}));
      return true;})()""")


def send_existing():
    # 残留自愈：框里已有派单且可发，先把它送达，不堵新单
    if click_send_js():
        time.sleep(2)
        if _state().get('composer_len',-1)<=1: return True
    focus_composer(); press_enter(); time.sleep(2)
    return _state().get('composer_len',-1)<=1


def focus_composer():
    return run_js("""(()=>{const c=document.querySelector('[contenteditable=\"true\"]');
      if(!c)return false;c.focus();const r=document.createRange();
      r.selectNodeContents(c);r.collapse(false);const sel=getSelection();
      sel.removeAllRanges();sel.addRange(r);return document.activeElement===c;})()""")


def press_enter():
    return cdp_input([
        ["Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13}],
        ["Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13}],
    ])


def merge_residual_text(residual, incoming):
    """忙态发送前：把框内残留与本次正文合成一条，保留两单内容，不留跨单残片。"""
    left = str(residual or "").strip()
    if len(left) <= 1:
        return incoming
    return left + RESIDUAL_SEP + incoming


def composer_text():
    """只读读取输入框当前文本；读失败返回 None，调用方不得盲清框。"""
    v = run_js("""(()=>{const el=document.querySelector('[contenteditable="true"]');
      return el ? String(el.innerText || '').trim() : null;})()""")
    if not isinstance(v, str) or v.startswith("ERR:") or v in ("NO_PAGE", "NO_EL"):
        return None
    return v.strip()


def inject_append(text):
    """空闲/空框原路径：把正文追加到输入框末尾。"""
    return run_js(f"""(()=>{{
      const el=document.querySelector('[contenteditable="true"]');
      if(!el)return 'NO_EL';
      el.focus();
      const s=window.getSelection();s.removeAllRanges();
      const rg=document.createRange();rg.selectNodeContents(el);rg.collapse(false);
      s.addRange(rg);
      const before=(el.innerText||'').trim();
      const sep=before.length>1?{json.dumps(RESIDUAL_SEP)}:'';
      document.execCommand('insertText',false,sep+{json.dumps(text)});
      return 'INJ='+String((el.innerText||'').trim().length);
    }})()""")


def inject_replace(text):
    """忙态残留路径：整框选中后一次 insertText，等价于清框再注入合并正文。"""
    return run_js(f"""(()=>{{
      const el=document.querySelector('[contenteditable="true"]');
      if(!el)return 'NO_EL';
      el.focus();
      const s=window.getSelection();s.removeAllRanges();
      const rg=document.createRange();rg.selectNodeContents(el);
      s.addRange(rg);
      document.execCommand('insertText',false,{json.dumps(text)});
      return 'INJ='+String((el.innerText||'').trim().length);
    }})()""")


def cmd_status(_):
    print("【MiniMax Code 分支 · 状态】")
    print(f"  App 进程 : {'✓ 在' if app_running() else '✗ 不在'}")
    print(f"  CDP({PORT}) : {'✓ 在（归属已验）' if cdp_alive() else '✗ 未开'}")
    if cdp_alive():
        print(f"  页面状态 : {_state()}")
    return 0


def cmd_sessions(_):
    if not ensure_cdp():
        print("  ✗ CDP 拉不起来")
        return 2
    for s in _state().get("sessions", []):
        print(s)
    return 0


def cmd_read(a):
    if not ensure_cdp():
        print("  ✗ CDP 拉不起来")
        return 2
    print(run_js(f"(()=>document.body.innerText.slice(-{a.chars}))()"))
    return 0


def spawn_watcher(key, timeout_s=1800):
    """独立观察器：对端忙时正文已进框，等发送键恢复即点发送＋回执落盘。
    一击即中语义：注入永远当场成功；发送由观察器自动完成，不等人不轮询飞书。"""
    qdir = _PORT_FILE.parent
    code = (
        "import time, json, sys\n"
        f"sys.path.insert(0, {json.dumps(str(pathlib.Path(__file__).parent))})\n"
        "from minimax_bridge import ensure_cdp, click_send_js, click_send, focus_composer, press_enter, _state, run_js\n"
        f"key = {json.dumps(key)}\n"
        f"deadline = time.time() + {int(timeout_s)}\n"
        "rcpt = " + json.dumps(str(qdir / "last-delivery.json")) + "\n"
        "sent = False\n"
        "while time.time() < deadline:\n"
        "    try:\n"
        "        st = _state()\n"
        "        if not st.get('busy') and st.get('send_div') and st.get('composer_len', 0) > 1:\n"
        "            if click_send_js():\n"
        "                time.sleep(2.5)\n"
        "            st2 = _state()\n"
        "            if st2.get('composer_len', 99) > 1:\n"
        "                click_send(); time.sleep(2.5); st2 = _state()\n"
        "            if st2.get('composer_len', 99) > 1:\n"
        "                focus_composer(); press_enter(); time.sleep(2.5); st2 = _state()\n"
        "            if st2.get('composer_len', 99) <= 1:\n"
        "                instream = run_js('(()=>document.body.innerText.includes(' + json.dumps(key) + '))()')\n"
        "                json.dump({'delivered': True, 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'in_stream': bool(instream), 'key': key}, open(rcpt, 'w'))\n"
        "                sent = True\n"
        "                break\n"
        "    except Exception:\n"
        "        pass\n"
        "    time.sleep(5)\n"
        "if not sent:\n"
        "    json.dump({'delivered': False, 'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'key': key}, open(rcpt, 'w'))\n"
    )
    subprocess.Popen([sys.executable, "-c", code],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)


def cmd_send(a):
    text = a.text
    if len(text) > MAX_LEN:
        print(f"  ✗ 文本 {len(text)} 字 > {MAX_LEN} 上限。正文落盘，只发短指令+文件绝对路径。")
        return 8
    if not ensure_cdp():
        print("  ✗ CDP 拉不起来")
        return 2
    if a.session:
        r = run_js(f"""(()=>{{const e=document.querySelector('[data-session-id="{a.session}"]');
          if(!e)return 'NO_SESSION';e.click();return 'OPENED';}})()""")
        print(f"  ⓪ 打开指定会话 {a.session}: {r}")
        if "OPENED" not in str(r):
            return 4
        time.sleep(1.5)
    st = _state()
    if st.get("composer_len", -1) < 0:
        print("  ✗ 找不到输入框（可能不在对话页）")
        return 4
    pending_text = text
    replace_composer = False
    # 空闲且可发先走既有残留自愈；忙/发送键不可用且确有残留时，合并后清框重注入。
    if not a.draft and st.get("composer_len", 0) > 1:
        if not st.get("busy") and st.get("send_div"):
            if send_existing():
                print("  ✓ 残留已送达，框已清。")
                time.sleep(1)
                st = _state()
            else:
                print("  ⚠ 残留未清（对端状态变化），新单改为追加注入。")
        else:
            residual = composer_text()
            if residual is None:
                print("  ✗ 对端忙·读取输入框残留失败，拒绝清框/注入（避免丢字或叠框）。")
                return 5
            if len(residual) > 1:
                pending_text = merge_residual_text(residual, text)
                replace_composer = True
    if replace_composer:
        r = inject_replace(pending_text)
        print(f"  ① 对端忙·残留并入本次正文并清框重注入: {r}")
    else:
        r = inject_append(text)
        print(f"  ① 注入: {r}")
    if "NO_EL" in str(r) or "INJ=0" in str(r):
        return 4
    if a.draft:
        print(f"  ④ 草稿已插入未发送，残留={_state().get('composer_len')}")
        return 0
    time.sleep(0.7)
    st2 = _state()
    if not st2.get("busy") and st2.get("send_div"):
        print(f"  ② JS 指针事件点发送 div: {'✓' if click_send_js() else '✗'}")
        time.sleep(2.5)
    else:
        print("  ② 对端忙·发送键暂被停止键替换——正文已进框，挂自动观察器。")
    after = _state().get("composer_len", -1)
    if after > 1:
        print(f"  ③ 残留 {after}，CDP 真指针补点")
        click_send()
        time.sleep(2.5)
        after = _state().get("composer_len", -1)
    if after > 1:
        print(f"  ③ 残留 {after}，聚焦输入框后 Enter 发送")
        focus_composer()
        press_enter()
        time.sleep(2.5)
        after = _state().get("composer_len", -1)
    print(f"  ③ 输入框残留: {after}（≤1=已清空）")
    if after <= 1:
        key = text.strip()[:12]
        in_stream = run_js(f"(()=>document.body.innerText.includes({json.dumps(key)}))()")
        print(f"  ✓ 已送达（框空＋关键句进流={in_stream}）")
        return 0
    # 忙时兜底：正文在框里，观察器等发送键恢复即发＋回执落盘 ~/.minimax-bridge/last-delivery.json
    key = text.strip()[:12]
    spawn_watcher(key, timeout_s=max(a.wait * 10, 1800))
    rc = _PORT_FILE.parent / "last-delivery.json"
    print(f"  ✓ 已入队（正文已进框·观察器已挂·一闲即发）")
    print(f"    回执将写 {rc}——下轮巡航 read/status 或 guard 即可核送达")
    return 0


def cmd_selftest(_):
    print(f"  CLI 在位    : {'✓' if os.path.exists(NODE) else '✗'}")
    print(f"  App 进程    : {'✓' if app_running() else '✗'}")
    print(f"  CDP({PORT})   : {'✓ 归属已验' if cdp_alive() else '✗'}")
    if cdp_alive():
        print(f"  页面状态    : {_state()}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Agent Bridge · MiniMax Code 分支")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("selftest")
    sub.add_parser("sessions")
    r = sub.add_parser("read")
    r.add_argument("--chars", type=int, default=3000)
    s = sub.add_parser("send")
    s.add_argument("text")
    s.add_argument("--session", default=None)
    s.add_argument("--wait", type=int, default=180)
    s.add_argument("--draft", action="store_true")
    a = ap.parse_args()
    return {"status": cmd_status, "selftest": cmd_selftest, "sessions": cmd_sessions,
            "read": cmd_read, "send": cmd_send}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
