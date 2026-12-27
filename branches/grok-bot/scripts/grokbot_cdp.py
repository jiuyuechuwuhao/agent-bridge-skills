#!/usr/bin/env python3
"""grok-bot 分支 · CDP 直连桥（Grok Bot 1.6.0 实测·2026-12-04）

为什么另起一条：老打法（剪贴板＋物理点击＋回车）要抢前台焦点，Owner 在用机时不能用；
新版 Electron 壳带调试口启动后，可以直接往输入框里落字并发送，零抢焦点。

用法：
  python3 grokbot_cdp.py status                    调试口、当前会话、是否在生成、输入框有无草稿
  python3 grokbot_cdp.py read [N]                  当前会话最近 N 条（默认 6；发件方＋时间＋正文）
  python3 grokbot_cdp.py deliver "<正文>"           投到当前打开的会话
  python3 grokbot_cdp.py deliver "@<文件绝对路径>" [--bot <会话名>]
                                                   先切到指定会话再投（切完核对页头就是它）

退出码：0 送达并回读确认｜2 调试口不通｜3 对方在生成（忙，别投）｜4 输入框有草稿（不覆盖）｜5 投了但没见到落框／没发出
送达只认回读：输入框清空 ＋ 消息区出现这条的开头。命令返回 ok 不算。
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request

import websocket  # websocket-client

PORT = int(os.environ.get("GROKBOT_CDP_PORT", "9239"))
COMPOSER_JS = 'document.querySelector(\'[contenteditable="true"][role="textbox"]\')'
ROWS_JS = '[...document.querySelectorAll(\'[role="article"].sand-virtual-transcript__row\')]'


def _page():
    try:
        ts = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=4))
    except Exception as e:
        print(f"调试口 {PORT} 不通：{e}")
        print("恢复：空闲时退出应用，再 open -a \"Grok Bot\" --args --remote-debugging-port=9239")
        sys.exit(2)
    ps = [x for x in ts if x.get("type") == "page"]
    if not ps:
        print("调试口在，但没有页面")
        sys.exit(2)
    # 连接要 suppress_origin：这个壳对带 Origin 的握手回 403
    return websocket.create_connection(ps[0]["webSocketDebuggerUrl"], timeout=20, suppress_origin=True)


class C:
    def __init__(self):
        self.ws = _page()
        self.n = 0

    def call(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            r = json.loads(self.ws.recv())
            if r.get("id") == self.n:
                if "error" in r:
                    raise RuntimeError(r["error"])
                return r.get("result", {})

    def ev(self, expr):
        r = self.call("Runtime.evaluate", expression=expr, returnByValue=True)
        return r.get("result", {}).get("value")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _state(c: C) -> dict:
    return c.ev(r"""(() => {
      const ed = %s;
      const rows = %s;
      const last = rows.length ? rows[rows.length-1].innerText.replace(/\s+/g,' ').slice(0,120) : '';
      const stop = [...document.querySelectorAll('button')].find(b => /停止|打断|stop/i.test((b.getAttribute('aria-label')||b.getAttribute('title')||'')));
      const head = (document.body.innerText||'').replace(/\s+/g,' ').slice(0,40);
      return {hasEd: !!ed, placeholder: ed ? (ed.getAttribute('aria-placeholder')||'') : '', draft: ed ? (ed.innerText||'').trim() : '',
              rows: rows.length, last, busy: !!stop, stopName: stop ? (stop.getAttribute('aria-label')||stop.getAttribute('title')) : '', head};
    })()""" % (COMPOSER_JS, ROWS_JS)) or {}


def _rows(c: C, n: int):
    return c.ev(r"""(() => %s.slice(-%d).map(r => (r.innerText||'').replace(/[ \t]+/g,' ').trim()))()""" % (ROWS_JS, n)) or []


def cmd_status():
    c = C()
    try:
        s = _state(c)
        print(f"调试口 {PORT} 通 · 输入框 {'在' if s.get('hasEd') else '不在'} · 当前会话：{s.get('placeholder') or '认不出'}")
        print(f"{'对方在生成（忙）' if s.get('busy') else '对方空闲'} · 输入框草稿 {len(s.get('draft') or '')} 字 · 消息区已渲染 {s.get('rows')} 行")
        print("最后一条：", (s.get("last") or "")[:110])
    finally:
        c.close()


def cmd_read(n=6):
    c = C()
    try:
        for r in _rows(c, n):
            print("·", r[:600].replace("\n", " "))
    finally:
        c.close()


def cmd_deliver(text: str, bot: str | None = None):
    c = C()
    try:
        if bot:
            if not c.ev("""(() => { const b=[...document.querySelectorAll('button')].find(x => (x.innerText||'').trim() === %s); if(!b) return false; b.click(); return true; })()""" % json.dumps(bot, ensure_ascii=False)):
                print(f"侧栏找不到会话「{bot}」")
                sys.exit(5)
            time.sleep(2.0)
            s = _state(c)
            if bot not in (s.get("placeholder") or ""):
                print(f"切会话后页头不是「{bot}」，而是「{s.get('placeholder')}」——没切过去，停手")
                sys.exit(5)
        s = _state(c)
        if not s.get("hasEd"):
            print("页面上找不到输入框")
            sys.exit(5)
        if s.get("busy"):
            print(f"对方在生成中（{s.get('stopName')}），不投；稍后再试")
            sys.exit(3)
        if s.get("draft"):
            print(f"输入框里已有 {len(s['draft'])} 字草稿，不覆盖：{s['draft'][:40]}")
            sys.exit(4)
        before = s.get("rows") or 0
        c.call("Runtime.evaluate", expression=f"{COMPOSER_JS}.focus()")
        try:
            c.call("Input.insertText", text=text)
        except Exception:
            c.ev(f"{COMPOSER_JS}.focus(); document.execCommand('insertText', false, {json.dumps(text, ensure_ascii=False)}); 1")
        time.sleep(0.8)
        got = _norm(_state(c).get("draft"))
        want = _norm(text)
        if got[:40] != want[:40] or (len(want) > 60 and got[-40:] != want[-40:]):
            print(f"落框核对不过：框内 {len(got)} 字（应为 {len(want)}），没发。框内开头：{got[:40]}")
            c.ev(f"{COMPOSER_JS}.focus(); document.execCommand('selectAll'); document.execCommand('delete'); 1")
            sys.exit(5)
        for t in ("rawKeyDown", "keyUp"):
            c.call("Input.dispatchKeyEvent", type=t, key="Enter", code="Enter", windowsVirtualKeyCode=13, nativeVirtualKeyCode=13,
                   **({"text": "\r", "unmodifiedText": "\r"} if t == "rawKeyDown" else {}))
        ok = False
        for _ in range(20):
            time.sleep(0.5)
            s = _state(c)
            if not s.get("draft") and _norm(text)[:30] in _norm("\n".join(_rows(c, 6))):
                ok = True
                break
        if ok:
            print(f"已送达并回读确认：{s.get('placeholder') or ''} · 正文 {len(text)} 字 · 消息区 {before} → {s.get('rows')} 行 · {time.strftime('%H:%M:%S')}")
        else:
            s = _state(c)
            print(f"投了但没确认：输入框草稿 {len(s.get('draft') or '')} 字，消息区 {before} → {s.get('rows')} 行——按「没送达」处理，先 read 复核，不要重发")
            sys.exit(5)
    finally:
        c.close()


def main():
    a = sys.argv[1:]
    if not a or a[0] == "status":
        cmd_status()
    elif a[0] == "read":
        cmd_read(int(a[1]) if len(a) > 1 else 6)
    elif a[0] == "deliver":
        if len(a) < 2:
            print("用法：deliver \"<正文>\" 或 deliver \"@<文件>\" [--bot <会话名>]"); sys.exit(1)
        src = a[1]
        if src.startswith("@"):
            p = os.path.expanduser(src[1:])
            text = open(p, encoding="utf-8").read()
        else:
            text = src
        bot = a[a.index("--bot") + 1] if "--bot" in a else None
        cmd_deliver(text, bot)
    else:
        print(__doc__); sys.exit(1)


if __name__ == "__main__":
    main()
