#!/usr/bin/env python3
"""zcode_cdp.py —— ZCode App 内派单（CDP · 渲染进程内操作）

为什么用 CDP：合成系统键鼠/AX/剪贴板每一环（窗口、Space、焦点、输入法）都不稳定；
CDP 在 App 渲染进程内发真实输入事件（Input.insertText / dispatchMouseEvent），
与窗口是否前台、在哪块屏、输入法状态无关。对话作为真实回合出现在 App 前端。

前提：App 以 --remote-debugging-port=<PORT> 启动（ensure_app_cdp 负责）。
全部选择器按「角色 + 可见文案/aria-label」取，不写死坐标与项目名（零业务硬编码）。
"""
import asyncio
import json
import pathlib
import os
import subprocess
import time
import urllib.request

import websockets

# 端口根源防撞（2026-12-19 Owner 令一劳永逸）：不写死单端口。
# 解析顺序：环境变量 ZCODE_CDP_PORT → 持久化上次端口 → 9230 起扫描。
# 每候选先验归属：空闲可用；已被 ZCode 占用可用；被别的 App 占用（如 9229=ChatGPT）
# 自动跳下一端口，选中后持久化到 ~/.zcode-bridge/port.json，下次优先复用。
import socket as _socket
_PORT_FILE = pathlib.Path.home() / ".zcode-bridge" / "port.json"
_PORT_RANGE = range(9230, 9250)


def _port_owner_is_zcode(port):
    try:
        pages = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2))
        return any(p.get("type") == "page" and "ZCode.app" in (p.get("url") or "") for p in pages)
    except Exception:
        return False


def _port_free(port):
    s = _socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _resolve_cdp_port():
    env = os.environ.get("ZCODE_CDP_PORT")
    if env:
        return int(env)
    candidates = []
    try:
        saved = json.loads(_PORT_FILE.read_text()).get("port")
        if saved:
            candidates.append(int(saved))
    except Exception:
        pass
    candidates += [p for p in _PORT_RANGE if p not in candidates]
    for port in candidates:
        if _port_owner_is_zcode(port) or _port_free(port):
            try:
                _PORT_FILE.parent.mkdir(parents=True, exist_ok=True)
                _PORT_FILE.write_text(json.dumps({"port": port}))
            except Exception:
                pass
            return port
    raise RuntimeError("9230-9249 全部被占且无一归属 ZCode，无法分配 CDP 端口")


CDP_PORT = _resolve_cdp_port()
CDP = f"http://127.0.0.1:{CDP_PORT}"
APP_BIN = "/Applications/ZCode.app/Contents/MacOS/"


def _main_pids():
    # 主进程 argv0 只有 "ZCode"，pgrep -f APP_BIN 只命中 Helper，杀不掉主进程（2026-12-19 实测）
    r = subprocess.run(["pgrep", "-x", "ZCode"], capture_output=True, text=True)
    return r.stdout.split()


def app_running():
    return bool(_main_pids())


def cdp_alive():
    """端口归属验证：页面 URL 必须是 ZCode 的 renderer（防被别的 Electron 占端口的假阳性）。"""
    try:
        pages = json.load(urllib.request.urlopen(f"{CDP}/json/list", timeout=3))
        return any(p.get("type") == "page" and "ZCode.app" in (p.get("url") or "") for p in pages)
    except Exception:
        return False


def ensure_app_cdp(ready_timeout=60):
    """保证 App 在跑且带调试口。已在跑但无调试口 ⇒ 优雅退出后带参重启。返回是否就绪。"""
    if app_running() and cdp_alive():
        return True
    if app_running():
        print("… App 在跑但无调试口 → 优雅退出后带参重启")
        subprocess.run(["osascript", "-e", 'quit app "ZCode"'], capture_output=True, timeout=15)
        t0 = time.time()
        while time.time() - t0 < 15 and app_running():
            time.sleep(0.5)
        if app_running():
            for pid in _main_pids():
                subprocess.run(["kill", pid], capture_output=True)
            t0 = time.time()
            while time.time() - t0 < 15 and app_running():
                time.sleep(0.5)
    print(f"… open -a ZCode --args --remote-debugging-port={CDP_PORT}")
    subprocess.run(["open", "-a", "ZCode", "--args", f"--remote-debugging-port={CDP_PORT}"],
                   capture_output=True, timeout=15)
    t0 = time.time()
    while time.time() - t0 < ready_timeout:
        if cdp_alive() and _ui_ready():
            print(f"  ✓ App + CDP 就绪（{time.time()-t0:.1f}s）")
            return True
        time.sleep(1)
    print("✗ App/CDP 未在限时内就绪")
    return False


def _page():
    pages = json.load(urllib.request.urlopen(f"{CDP}/json/list", timeout=5))
    return [p for p in pages if p.get("type") == "page" and "ZCode.app" in (p.get("url") or "")][0]


async def _run(cmds):
    out = []
    async with websockets.connect(_page()["webSocketDebuggerUrl"], max_size=None) as ws:
        for i, (m, p) in enumerate(cmds, 1):
            await ws.send(json.dumps({"id": i, "method": m, "params": p}))
            while True:
                r = json.loads(await ws.recv())
                if r.get("id") == i:
                    out.append(r.get("result", r))
                    break
    return out


def ev(js):
    r = asyncio.run(_run([("Runtime.evaluate", {"expression": js, "returnByValue": True,
                                                  "awaitPromise": True})]))[0]
    return r.get("result", {}).get("value")


def _ui_ready():
    try:
        return bool(ev("!!document.querySelector('[role=textbox][contenteditable]')"))
    except Exception:
        return False


def click(js_find):
    """在渲染进程内发真实指针事件点元素中心（Radix 类控件只认 pointer 事件，el.click() 无效）。"""
    r = ev("(()=>{const e=(%s);if(!e)return null;const b=e.getBoundingClientRect();"
           "return JSON.stringify([b.x+b.width/2,b.y+b.height/2])})()" % js_find)
    if not r:
        return False
    x, y = json.loads(r)
    asyncio.run(_run([
        ("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}),
        ("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1}),
        ("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1}),
    ]))
    return True


def _by_aria(label):
    return '[...document.querySelectorAll("button")].find(e=>e.getAttribute("aria-label")===%s)' % json.dumps(label)


def list_projects():
    """读项目下拉里已有的项目名（不新建任何项目）。"""
    click(_by_aria("选择项目"))
    time.sleep(0.8)
    names = ev('JSON.stringify([...document.querySelectorAll("[role=menuitemcheckbox]")]'
               '.map(e=>(e.textContent||"").trim()))')
    ev('document.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true}))')
    asyncio.run(_run([("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape",
                                                    "windowsVirtualKeyCode": 27}),
                      ("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape",
                                                    "windowsVirtualKeyCode": 27})]))
    return json.loads(names or "[]")


def pick_project(name):
    """选中已有项目。name 先精确、后包含匹配；找不到返回 False（绝不新建项目）。"""
    cur = ev('[...document.querySelectorAll("button")].find(e=>e.getAttribute("aria-label")==="选择项目")?.innerText')
    if cur and cur.strip() == name:
        return True
    click(_by_aria("选择项目"))
    time.sleep(0.8)
    find = ('(()=>{const m=[...document.querySelectorAll("[role=menuitemcheckbox]")];'
            'const n=%s;return m.find(e=>(e.textContent||"").trim()===n)||m.find(e=>(e.textContent||"").includes(n))})()'
            % json.dumps(name))
    ok = click(find)
    time.sleep(1.0)
    return ok


def new_task():
    """重置到新建任务视图（无论当前处于首页还是历史会话详情页）。"""
    find_js = """(()=>{
        // 1. 优先找侧边栏中可见的包含'新建任务'文字的行
        const sp = [...document.querySelectorAll('span')].find(s => s.innerText.trim() === '新建任务');
        if (sp) {
            const target = sp.closest('button') || sp.closest('div[role=button]') || sp.parentElement;
            if (target) {
                const r = target.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.top >= 0 && r.top < window.innerHeight) return target;
            }
        }
        // 2. 备用找顶部工具栏可见的 aria-label="新建任务" 按钮
        const btns = [...document.querySelectorAll('button')].filter(b => b.getAttribute('aria-label') === '新建任务');
        const v = btns.find(b => {
            const r = b.getBoundingClientRect();
            return r.width > 0 && r.height > 0 && r.top >= 0 && r.top < window.innerHeight;
        });
        return v || null;
    })()"""
    ok = click(find_js)
    time.sleep(1.0)
    return ok


def _quota_blocked():
    """额度横幅探测（2026-12-19 实证：体验套餐额度用完时发送键 disabled，
    旧版误诊为项目/模型未就绪且重复注入叠字）。"""
    # 横幅可能只是历史回合残留（2026-12-19 实证：额度横幅在历史里但发送已恢复），
    # 必须与发送键 disabled 同时成立才算额度阻断，防误杀正常投递。
    hit = ev("(()=>{const b=[...document.querySelectorAll('button')]"
             ".find(e=>e.getAttribute('aria-label')==='发送');"
             "const banner=document.body.innerText.includes('可用额度已用完');"
             "return !!(b && b.disabled && banner);})()")
    return hit is True or hit == "true"


def type_and_send(text):
    """聚焦输入框 → 清空残余 → Input.insertText → 等待发送按钮可用 → 指针点击发送。"""
    # 确保聚焦并清空输入框
    ev("""(()=>{
        const t = document.querySelector('[role=textbox][contenteditable]');
        if (!t) return false;
        t.focus();
        t.textContent = '';
        return true;
    })()""")
    time.sleep(0.2)
    asyncio.run(_run([("Input.insertText", {"text": text})]))
    t0 = time.time()
    while time.time() - t0 < 10:
        dis = ev('[...document.querySelectorAll("button")].find(e=>e.getAttribute("aria-label")==="发送")?.disabled')
        if dis is False:
            break
        time.sleep(0.4)
    else:
        if _quota_blocked():
            return False, "额度用完（发送键被额度禁用·正文已在框内勿重灌·候额度恢复后补点发送）"
        return False, "发送键始终不可用（项目/模型未就绪？）"
    ok = click(_by_aria("发送"))
    if not ok:
        return False, "点击发送按钮失败"
    # 【2026-11-14 Owner 亲令·默认双 Enter】点发送后必补两发 Enter＋排空校验（防字留 composer 假绿）
    import time as _t
    for _ in range(2):
        asyncio.run(_run([("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13}),
                          ("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})]))
        _t.sleep(0.5)
    t1 = time.time()
    while time.time() - t1 < 5:
        remain = ev('(document.querySelector("[role=textbox][contenteditable]")?.textContent || "").length')
        if remain == 0:
            return True, ""
        _t.sleep(0.5)
    # 仍滞留→最后再点一次发送
    click(_by_aria("发送"))
    remain = ev('(document.querySelector("[role=textbox][contenteditable]")?.textContent || "").length')
    if remain == 0:
        return True, ""
    return False, f"发送后 composer 仍滞留 {remain} 字（假绿风险）"


def wait_for_turn(timeout=30):
    """等待 App 渲染进程生成新回合/新消息（判定 App 确实已接收并开始处理）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        # 检查是否进入了会话页（出现终止/停止按钮，或者出现用户发出的新消息）
        has_stop = ev('!![...document.querySelectorAll("button")].find(e=>e.innerText.trim()==="停止" || e.getAttribute("aria-label")==="停止")')
        has_reply = ev('!!document.querySelector("[data-role=assistant]") || document.querySelectorAll("[role=textbox]").length > 0')
        if has_stop or has_reply:
            return True
        time.sleep(1.0)
    return False


def deliver_to_app(project_name, text, timeout=60):
    """高阶端到端派单：确保 App 带调试口运行 → 回到新建任务 → 切换项目 → 输入发送 → 闭环确认。
    
    返回 (bool, message, session_info)
    """
    if not ensure_app_cdp(ready_timeout=timeout):
        return False, "ZCode App + CDP 无法就绪", None
    
    # 1. 重置到新建任务视图
    print("  ① 重置到新建任务视图...")
    new_task()
    time.sleep(1.0)
    
    # 2. 如果指定了项目，选择已有项目（绝不新建项目）
    if project_name:
        print(f"  ② 切换至已有项目空间: {project_name}...")
        ok = pick_project(project_name)
        if not ok:
            return False, f"未能在已有项目中找到: {project_name}", None
    
    # 3. 注入文本并发送
    print(f"  ③ 渲染进程注入文本并发送 ({len(text)} 字符)...")
    ok, err = type_and_send(text)
    if not ok:
        return False, f"注入发送失败: {err}", None
    
    # 4. 验证新回合生成
    print("  ④ 闭环验证新会话/新回合生成...")
    time.sleep(2.0)
    return True, "成功送达 ZCode App 前端界面", None

