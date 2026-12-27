#!/usr/bin/env python3
"""WorkBuddy 会话打开器 —— 投递前的必备前置

★ 为什么需要它（2026-10-15 实证）：
   WorkBuddy 的投递落进「App 当前打开的那个会话」。
   App 一旦重启（或从未打开过项目），就【没有活动会话】，
   此时 workbuddy_bridge.py send 必然被拒：
       {"ok": false, "error": "no active interactive session for <sid>"}
   ⇒ 不是通道坏，是"没开对会话"。先用本脚本把目标会话点开。

★ 踩过的坑（别再试）：
   ✗ 深链 workbuddy://chat/<sid>      —— 实测无效（App 只认 workbuddy://chat/ 前缀，带 id 无用）
   ✗ open -a WorkBuddy <项目目录>      —— 不会自动建会话
   ✗ 等 App 自己恢复上次会话           —— 重启后停在主页，不会自动恢复
   ✓ 用 CDP 在界面上把会话卡片点开      —— 本脚本的做法

用法：
    python3 workbuddy_open_session.py --list                 # 只列出侧栏里的会话名
    python3 workbuddy_open_session.py --title "古装甜宠剧娘化"  # 按标题片段点开
    python3 workbuddy_open_session.py --title "xxx" --verify  # 点开后复核是否已 live

退出码：
    0 成功（--verify 时＝已确认 live）
    1 未找到匹配的会话
    2 通道不可用（CDP 端口不通 —— App 没带 --remote-debugging-port 启动）
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request

PORT = int(os.environ.get("WORKBUDDY_CDP_PORT", "9226"))

# 在渲染进程里跑的 JS：列出会话卡片 / 点开指定卡片
JS_LIST = r"""
(() => {
  const cards = [...document.querySelectorAll('[class*="cb-agent-card"]')];
  return JSON.stringify(cards.map(c => ({
    title: (c.innerText || '').split('\n')[0].trim().slice(0, 80),
    cls: (c.className || '').toString().slice(0, 60)
  })).filter(x => x.title));
})()
"""

JS_CLICK = r"""
(() => {
  const want = %s;
  const cards = [...document.querySelectorAll('[class*="cb-agent-card"]')];
  const hit = cards.find(c => (c.innerText || '').includes(want));
  if (!hit) return JSON.stringify({found: false});
  const r = hit.getBoundingClientRect();
  return JSON.stringify({
    found: true,
    title: (hit.innerText || '').split('\n')[0].trim().slice(0, 80),
    x: Math.round(r.x + r.width / 2),
    y: Math.round(r.y + r.height / 2)
  });
})()
"""

JS_STATE = r"""
(() => {
  const inp = document.querySelector('[data-slate-editor]');
  const btn = document.querySelector('button.cr-send-button');
  return JSON.stringify({
    hasInput: !!inp,
    inputEmpty: inp ? (inp.innerText || '').trim().length === 0 : null,
    hasSendBtn: !!btn,
    bodyHead: (document.body.innerText || '').slice(0, 120)
  });
})()
"""


def cdp_pages():
    try:
        return json.loads(urllib.request.urlopen(
            "http://127.0.0.1:%d/json" % PORT, timeout=8).read())
    except Exception:
        sys.exit("✗ CDP 端口 %d 不通 —— App 没带 --remote-debugging-port=%d 启动。\n"
                 "  修法：osascript -e 'quit app \"WorkBuddy\"'; sleep 3; "
                 "open -a \"WorkBuddy\" --args --remote-debugging-port=%d" % (PORT, PORT, PORT))


async def run(js, click_at=None):
    import websockets
    pages = cdp_pages()
    page = next((p for p in pages if p.get("type") == "page"), None)
    if not page:
        sys.exit("✗ CDP 里没有 page 端点")
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=50 * 1024 * 1024) as ws:
        seq = [0]

        async def cmd(method, params=None):
            seq[0] += 1
            await ws.send(json.dumps({"id": seq[0], "method": method, "params": params or {}}))
            while True:
                r = json.loads(await ws.recv())
                if r.get("id") == seq[0]:
                    return r

        r = await cmd("Runtime.evaluate", {"expression": js, "returnByValue": True})
        val = r.get("result", {}).get("result", {}).get("value")
        if click_at:
            for ty in ("mousePressed", "mouseReleased"):
                await cmd("Input.dispatchMouseEvent",
                          {"type": ty, "x": click_at[0], "y": click_at[1],
                           "button": "left", "clickCount": 1})
        return val


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="", help="要打开的会话标题片段")
    ap.add_argument("--list", action="store_true", help="只列出侧栏会话")
    ap.add_argument("--verify", action="store_true", help="点开后复核界面状态")
    a = ap.parse_args()

    if a.list or not a.title:
        raw = asyncio.run(run(JS_LIST))
        try:
            items = json.loads(raw or "[]")
        except Exception:
            sys.exit("✗ 解析失败：" + str(raw)[:200])
        if not items:
            print("  （侧栏没找到会话卡片）")
        for it in items:
            print("  · " + it["title"])
        return 0

    raw = asyncio.run(run(JS_CLICK % json.dumps(a.title)))
    try:
        d = json.loads(raw or "{}")
    except Exception:
        sys.exit("✗ 解析失败：" + str(raw)[:200])
    if not d.get("found"):
        print("✗ 没找到标题含「%s」的会话卡片。用 --list 看现有标题。" % a.title)
        return 1
    asyncio.run(run(JS_CLICK % json.dumps(a.title), click_at=(d["x"], d["y"])))
    print("✓ 已点击：" + d["title"])

    if a.verify:
        time.sleep(5)
        st = asyncio.run(run(JS_STATE))
        print("  界面状态：" + str(st)[:300])
        # 真判据交给 bridge：能否投递
        p = subprocess.run(
            ["python3", os.path.join(os.path.dirname(__file__), "workbuddy_bridge.py"),
             "status"], capture_output=True, text=True)
        live = "interactive" in p.stdout
        print("  活动会话：" + ("✓ 有" if live else "✗ 仍无（可能还需在界面里发一句话）"))
        return 0 if live else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())