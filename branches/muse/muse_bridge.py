#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""muse_bridge.py —— Agent Bridge · Meta Muse 分支（muse.ai Web · CDP 9333）

为什么走 Web 而不是桌面 App：
  Muse.app（com.meta.endo，Meta Endo / WKWebView 外壳）不是 Electron、没有 CDP；
  会话只存云端，本地数据目录里没有对话库；AX 通道只能读、抢不到输入焦点。
  ⇒ 桌面端两条路都断，唯一可用通道是 muse.ai 网页版 + 独立 Chrome profile + CDP。

通道等级（套件口径）：第 3 级 —— CDP DOM 注入（GUI 层）。
  读：DOM（[data-message-item]）
  写：textarea 原生 setter 注入 + 发送按钮/React 事件
  判据：投完轮询目标线程内新增的 user 消息（闭环校验），不信退出码。

命令：
  status   [--json]                         通道/登录/当前线程/消息数（只读）
  selftest | check                          零扰动自检（不输入、不发送、不导航）
  launch   [--json]                         幂等拉起专用 Chrome（冷启动）
  threads  [--query Q] [--json]             动态枚举线程（标题 + thread_id）
  read     [--thread SPEC] [--limit N] [--all] [--full] [--json]
  send     --thread SPEC (--text T | --file F | TEXT)
           [--marker M] [--timeout S] [--wait-reply S] [--dry-run]
           [--nav-timeout S] [--replace-draft] [--no-launch] [--json]
  deliver  同上（派单入口；send 的语义别名，同样做闭环校验）

目标选择（--thread，永不硬编码对话 ID）：
  <uuid>   直接按 thread_id 定位（首选，最稳）
  <title>  按侧栏标题精确匹配；无精确匹配时做唯一子串匹配；歧义/无匹配 → 退出码 3
  current  使用当前打开的线程（仅 read 允许省略时默认）

统一退出码：
  0 成功   1 参数/输入错误   2 通道不可用（Chrome/CDP/登录）
  3 目标线程不存在/歧义/定位校验失败
  4 已排队（QUEUED）
  5 发送动作未执行
  6 已尝试发送但未确认落进目标线程
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

try:
    import websockets
except Exception:  # pragma: no cover - 运行环境缺依赖时给明确提示
    websockets = None

HOME = Path.home()
PORT = int(os.environ.get("MUSE_CDP_PORT", "9333"))
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
PROFILE = Path(os.environ.get(
    "MUSE_PROFILE",
    str(HOME / ".hermes/cache/agent-bridge-muse/chrome-profile"),
))
BASE_URL = "https://muse.ai"
THREAD_URL = BASE_URL + "/thread/{tid}"
COMPOSER_SEL = 'textarea[aria-label="消息"]'
UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.I,
)

STATE_FILE = PROFILE.parent / "last-thread.json"


def load_last_thread() -> str | None:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None
    tid = str(data.get("thread_id") or data.get("thread") or "")
    return tid if UUID_RE.match(tid) else None


def remember_thread(thread_id: str, url: str = "") -> None:
    tid = str(thread_id or "")
    if not UUID_RE.match(tid):
        return
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_name(STATE_FILE.name + ".tmp")
    tmp.write_text(json.dumps({
        "thread_id": tid,
        "url": url,
        "updated_at": time.time(),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(STATE_FILE)


def restore_url() -> str:
    tid = load_last_thread()
    return THREAD_URL.format(tid=tid) if tid else BASE_URL


EXIT_OK = 0
EXIT_USAGE = 1
EXIT_CHANNEL = 2
EXIT_TARGET = 3
EXIT_QUEUED = 4
EXIT_NOT_SENT = 5
EXIT_UNCONFIRMED = 6


class BridgeError(Exception):
    def __init__(self, code: int, message: str, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.extra = extra


class ChannelError(BridgeError):
    def __init__(self, message: str, **extra):
        super().__init__(EXIT_CHANNEL, message, **extra)


class TargetError(BridgeError):
    def __init__(self, message: str, **extra):
        super().__init__(EXIT_TARGET, message, **extra)


# ───────────────────────────── 小工具 ─────────────────────────────

def norm_ws(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def clip(s: str, n: int) -> str:
    s = s or ""
    return s if len(s) <= n else s[:n] + f"…（截断 {len(s) - n} 字）"


def port_listening(port: int = PORT, timeout: float = 0.6) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex(("127.0.0.1", port)) == 0


def http_json(url: str, timeout: float = 3.0):
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def new_tab(url: str) -> None:
    """在专用 Chrome 里新开标签页（Chrome 新版本要求 PUT）。"""
    q = urllib.parse.quote(url, safe="")
    last = None
    for method in ("PUT", "GET"):
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{PORT}/json/new?{q}", method=method
            )
            with urllib.request.urlopen(req, timeout=5):
                return
        except Exception as e:  # noqa: BLE001
            last = e
    raise ChannelError(f"无法新开 muse.ai 标签页：{last}")


def chrome_cmdlines() -> list[str]:
    try:
        r = subprocess.run(
            ["ps", "-axo", "command="], capture_output=True, text=True, errors="replace", timeout=6
        )
    except Exception:
        return []
    return [
        ln for ln in (r.stdout or "").splitlines()
        if "Google Chrome" in ln and "Helper" not in ln
    ]


def profile_running() -> bool:
    return any(str(PROFILE) in ln for ln in chrome_cmdlines())


def cdp_port_owner() -> list[str]:
    try:
        r = subprocess.run(
            ["lsof", "-nP", f"-iTCP:{PORT}", "-sTCP:LISTEN", "-t"],
            capture_output=True, text=True, timeout=6,
        )
        pids = [p for p in (r.stdout or "").split() if p.isdigit()]
    except Exception:
        return []
    out = []
    for pid in pids:
        try:
            r = subprocess.run(
                ["ps", "-p", pid, "-o", "command="],
                capture_output=True, text=True, timeout=5,
            )
            out.append((r.stdout or "").strip())
        except Exception:
            pass
    return [x for x in out if x]


def cdp_port_is_profile() -> bool:
    """只认监听当前 CDP 端口的进程，避免全机 Chrome 扫描造成误判。"""
    return any(f"--user-data-dir={PROFILE}" in ln for ln in cdp_port_owner())


def launch_chrome(wait: float = 25.0) -> dict:
    """拉起专用 Chrome。已就绪则直接返回。"""
    if port_listening():
        if not cdp_port_is_profile():
            owner = "\n  ".join(cdp_port_owner()) or "（取不到进程命令行）"
            raise ChannelError(
                f"CDP 端口 {PORT} 已被其他 Chrome 实例占用，且不是本分支的 profile。\n"
                f"  占用进程：\n  {owner}\n"
                f"  本分支 profile：{PROFILE}\n"
                f"  处理：退出占用实例，或给本分支换端口（MUSE_CDP_PORT）。"
            )
        return {"launched": False, "reason": "already-listening", "port": PORT}

    if not CHROME.exists():
        raise ChannelError(f"未找到 Chrome：{CHROME}")

    PROFILE.mkdir(parents=True, exist_ok=True)
    args = [
        str(CHROME),
        f"--user-data-dir={PROFILE}",
        f"--remote-debugging-port={PORT}",
        "--remote-allow-origins=*",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-session-crashed-bubble",
        "--disable-features=Translate",
        restore_url(),
    ]
    try:
        subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
    except Exception as e:  # noqa: BLE001
        raise ChannelError(f"拉起 Chrome 失败：{e}")

    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if port_listening():
            return {"launched": True, "reason": "spawned", "port": PORT}
        time.sleep(0.35)
    raise ChannelError(
        f"Chrome 已拉起但 {wait:.0f}s 内 CDP 端口 {PORT} 未监听。\n"
        f"  profile：{PROFILE}\n"
        f"  处理：确认 Chrome 未弹「恢复页面/首次运行」阻塞窗口，或手动启动后重试。"
    )


# ───────────────────────────── JS 片段 ─────────────────────────────

THREADS_JS = r"""
(() => {
  const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  const rows = [...document.querySelectorAll('[data-testid="hatch-thread-row"]')];
  const out = [];
  for (const el of rows) {
    const rowText = (el.innerText || '').trim().replace(/\s+/g, ' ');
    let id = null, title = null, active = null;
    const fk = Object.keys(el).find(k => k.startsWith('__reactFiber$'));
    if (fk) {
      let f = el[fk];
      let keyCandidate = null;
      for (let i = 0; f && i < 80; i++, f = f.return) {
        if (f.key && UUID.test(String(f.key))) keyCandidate = String(f.key);
        const pp = f.pendingProps || f.memoizedProps;
        if (!pp || typeof pp !== 'object') continue;
        const meta = pp.actionAnalyticsMetadata;
        if (meta && UUID.test(String(meta.thread_id || ''))) {
          id = String(meta.thread_id);
          title = pp.title || pp.label || rowText;
          active = pp.isActive === true;
          break;
        }
      }
      if (!id && keyCandidate) { id = keyCandidate; title = rowText; }
    }
    if (!id) continue;
    if (rowText === '主要聊天') continue;
    out.push({
      id: id,
      title: String(title || rowText),
      active: active === true || el.getAttribute('aria-current') === 'page',
      rowText: rowText
    });
  }
  return out;
})()
"""

PAGE_STATE_JS = r"""
(() => {
  const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  const m = location.pathname.match(/\/thread\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/i);
  let entry = null;
  const ep = document.querySelector('[data-hatch-link-entry-point]');
  if (ep) {
    for (const raw of [ep.getAttribute('data-hatch-link-entry-point'), ep.textContent]) {
      if (!raw) continue;
      try {
        const o = JSON.parse(raw);
        if (o && typeof o === 'object') { entry = o; break; }
      } catch (e) {}
    }
  }
  function tid(el) {
    if (!el) return null;
    const fk = Object.keys(el).find(k => k.startsWith('__reactFiber$'));
    if (!fk) return null;
    let f = el[fk];
    for (let i = 0; f && i < 80; i++, f = f.return) {
      const pp = f.pendingProps || f.memoizedProps;
      if (!pp || typeof pp !== 'object') continue;
      const meta = pp.actionAnalyticsMetadata;
      if (meta && UUID.test(String(meta.thread_id || ''))) return String(meta.thread_id);
    }
    return null;
  }
  const active = document.querySelector('[data-testid="hatch-thread-row"][aria-current="page"]');
  const ta = document.querySelector('textarea[aria-label="消息"]');
  const body = (document.body.innerText || '');
  const getAttr = name => {
    const el = document.querySelector('[' + name + ']');
    return el ? el.getAttribute(name) : null;
  };
  const hydrationState = getAttr('data-hatch-shell-hydration-state');
  const contentState = getAttr('data-hatch-shell-content-state');
  const loadingState = getAttr('data-hatch-loading-state');
  const composerPrehydration = !!(ta && !Object.keys(ta).some(k => k.startsWith('__react')));
  return {
    href: location.href,
    origin: location.origin,
    path: location.pathname,
    title: document.title,
    url_thread: m ? m[1] : null,
    entry: entry,
    entry_thread: entry && entry.thread_id ? String(entry.thread_id) : null,
    is_primary: entry && typeof entry.is_primary_thread === 'boolean' ? entry.is_primary_thread : null,
    active_row_thread: tid(active),
    active_row_text: active ? (active.innerText || '').trim().replace(/\s+/g, ' ') : null,
    composer: !!ta && !composerPrehydration && hydrationState !== 'server',
    composer_raw: !!ta,
    composer_prehydration: composerPrehydration,
    composer_len: ta ? (ta.value || '').length : null,
    visibility: document.visibilityState,
    hidden: !!document.hidden,
    hydration_state: hydrationState,
    content_state: contentState,
    loading_state: loadingState,
    messages: document.querySelectorAll('[data-message-item]').length,
    body_len: body.length,
    body_head: body.slice(0, 240)
  };
})()
"""

MESSAGES_JS = r"""
(() => {
  return [...document.querySelectorAll('[data-message-item]')].map((el, i) => {
    const role = el.getAttribute('data-message-role') || '';
    const body = el.querySelector('[data-hatch-assistant-message-body]');
    let text = body ? (body.innerText || '').trim() : (el.innerText || '').trim();
    if (role === 'user') text = text.replace(/^(你|用户消息|用户)[:：]\s*/, '').trim();
    return {
      i: i,
      role: role,
      id: el.getAttribute('data-message-id') || '',
      turn: el.getAttribute('data-message-turn-id') || '',
      text: text
    };
  });
})()
"""

INJECT_JS = r"""
(() => {
  const text = __TEXT_JSON__;
  const ta = document.querySelector('textarea[aria-label="消息"]');
  if (!ta) return {ok: false, reason: 'composer-not-found'};
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
  setter.call(ta, text);
  ta.dispatchEvent(new Event('input', {bubbles: true}));
  ta.dispatchEvent(new Event('change', {bubbles: true}));
  ta.focus();
  return {ok: true, value: ta.value, len: ta.value.length, expected: text};
})()
"""

CLEAR_IF_OURS_JS = r"""
(() => {
  const text = __TEXT_JSON__;
  const ta = document.querySelector('textarea[aria-label="消息"]');
  if (!ta) return {ok: false, reason: 'composer-not-found'};
  if (ta.value !== text) return {ok: false, reason: 'draft-changed', value: ta.value};
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
  setter.call(ta, '');
  ta.dispatchEvent(new Event('input', {bubbles: true}));
  ta.dispatchEvent(new Event('change', {bubbles: true}));
  return {ok: true};
})()
"""

SEND_BTN_JS = r"""
(() => {
  const slot = document.querySelector('[data-hatch-composer-action-slot="true"]');
  const scope = slot || document;
  const btns = [...scope.querySelectorAll('button')];
  const label = b => ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).trim();
  const b = btns.find(x => (x.getAttribute('aria-label') || '') === '发送')
         || btns.find(x => /发送/.test(label(x)));
  if (!b) return {found: false, buttons: btns.map(label).filter(Boolean).slice(0, 12)};
  b.scrollIntoView({block: 'center', inline: 'center'});
  const r = b.getBoundingClientRect();
  return {
    found: true,
    label: label(b),
    disabled: !!b.disabled || b.getAttribute('aria-disabled') === 'true',
    rect: {x: r.x + r.width / 2, y: r.y + r.height / 2, w: r.width, h: r.height}
  };
})()
"""

SEND_BTN_CLICK_JS = r"""
(() => {
  const slot = document.querySelector('[data-hatch-composer-action-slot="true"]');
  const scope = slot || document;
  const btns = [...scope.querySelectorAll('button')];
  const label = b => ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).trim();
  const b = btns.find(x => (x.getAttribute('aria-label') || '') === '发送')
         || btns.find(x => /发送/.test(label(x)));
  if (!b) return false;
  b.click();
  return true;
})()
"""

QUEUE_JS = r"""
(() => {
  const label = el => ((el.getAttribute('aria-label') || '') + ' ' +
    (el.getAttribute('title') || '') + ' ' + (el.innerText || '')).trim();
  const buttons = [...document.querySelectorAll('button,[role="button"]')]
    .map(label)
    .filter(s => /排队|队列|等待发送|queued|\bqueue\b|steer|引导/i.test(s))
    .slice(0, 6);
  const body = document.body.innerText || '';
  const m = body.match(/(排队中|已排队|等待发送|queued|in queue|steer)/i);
  return {buttons: buttons, hint: m ? m[0] : null};
})()
"""

OPEN_SWITCHER_JS = r"""
(() => {
  const cands = [...document.querySelectorAll('button,[role="button"],a')].filter(el => {
    const s = ((el.getAttribute('aria-label') || '') + ' ' +
      (el.getAttribute('title') || '') + ' ' + (el.innerText || '')).trim();
    return /(聊天|会话|线程|历史记录|chat|threads|history|sidebar)/i.test(s);
  });
  if (!cands.length) return {ok: false, reason: 'no-switcher'};
  const el = cands[0];
  const r = el.getBoundingClientRect();
  if (r.width <= 0 || r.height <= 0) return {ok: false, reason: 'switcher-hidden'};
  const opts = {bubbles: true, cancelable: true, view: window,
                clientX: r.x + r.width / 2, clientY: r.y + r.height / 2};
  try { el.dispatchEvent(new PointerEvent('pointerdown', opts)); } catch (e) {}
  el.dispatchEvent(new MouseEvent('mousedown', opts));
  try { el.dispatchEvent(new PointerEvent('pointerup', opts)); } catch (e) {}
  el.dispatchEvent(new MouseEvent('mouseup', opts));
  el.dispatchEvent(new MouseEvent('click', opts));
  return {ok: true, label: ((el.getAttribute('aria-label') || '') + ' ' +
    (el.innerText || '')).trim().slice(0, 80)};
})()
"""


# ───────────────────────────── CDP 客户端 ─────────────────────────────

def list_pages() -> list[dict]:
    try:
        pages = http_json(f"http://127.0.0.1:{PORT}/json")
    except Exception as e:  # noqa: BLE001
        raise ChannelError(
            f"CDP {PORT} 不可达：{e}\n"
            f"  处理：python3 {Path(__file__).name} launch"
        )
    return [p for p in pages if p.get("type") == "page"]


def pick_page(pages: list[dict], prefer_thread: str | None = None) -> dict | None:
    cands = [
        p for p in pages
        if "muse.ai" in (p.get("url") or "") and not (p.get("url") or "").startswith("devtools://")
    ]
    if not cands:
        return None
    def score(p):
        u = p.get("url") or ""
        s = 0
        if prefer_thread and prefer_thread.lower() in u.lower():
            s -= 100
        if "/thread/" in u:
            s -= 10
        return (s, p.get("id", ""))
    cands.sort(key=score)
    return cands[0]


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0

    async def send(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        mid = self._id
        await self.ws.send(json.dumps(
            {"id": mid, "method": method, "params": params or {}}
        ))
        while True:
            raw = await asyncio.wait_for(self.ws.recv(), timeout=60)
            msg = json.loads(raw)
            if msg.get("id") != mid:
                continue
            if "error" in msg:
                err = msg["error"]
                raise RuntimeError(f"CDP {method}: {err.get('message')} {err.get('data', '')}")
            return msg.get("result", {})

    async def eval(self, expr: str, await_promise: bool = True):
        r = await self.send("Runtime.evaluate", {
            "expression": expr,
            "returnByValue": True,
            "awaitPromise": await_promise,
        })
        if r.get("exceptionDetails"):
            d = r["exceptionDetails"]
            desc = (d.get("exception") or {}).get("description") or d.get("text") or ""
            raise RuntimeError(f"JS 异常：{desc[:400]}")
        return r.get("result", {}).get("value")

    async def click_xy(self, x: float, y: float) -> None:
        await self.send("Input.dispatchMouseEvent", {
            "type": "mouseMoved", "x": x, "y": y,
        })
        await self.send("Input.dispatchMouseEvent", {
            "type": "mousePressed", "x": x, "y": y,
            "button": "left", "clickCount": 1,
        })
        await self.send("Input.dispatchMouseEvent", {
            "type": "mouseReleased", "x": x, "y": y,
            "button": "left", "clickCount": 1,
        })

    async def close(self) -> None:
        try:
            await self.ws.close()
        except Exception:
            pass


async def connect(prefer_thread: str | None = None, auto_open: bool = False):
    if websockets is None:
        raise ChannelError("缺少 Python 依赖 websockets（pip3 install websockets）")
    prefer_thread = prefer_thread or load_last_thread()
    pages = list_pages()
    page = pick_page(pages, prefer_thread)
    if page is None and auto_open:
        new_tab(restore_url())
        await asyncio.sleep(1.0)
        page = pick_page(list_pages(), prefer_thread)
    if page is None:
        raise ChannelError(
            f"CDP {PORT} 在线，但没有 muse.ai 标签页。\n"
            f"  处理：python3 {Path(__file__).name} launch"
        )
    try:
        ws = await websockets.connect(
            page["webSocketDebuggerUrl"],
            origin=f"http://127.0.0.1:{PORT}",
            open_timeout=6,
            max_size=32 * 1024 * 1024,
            ping_interval=20,
            ping_timeout=20,
        )
    except Exception as e:  # noqa: BLE001
        raise ChannelError(f"连接 muse.ai 页面失败：{type(e).__name__}: {e}")
    cdp = CDP(ws)
    await cdp.send("Runtime.enable")
    m = re.search(r"/thread/([0-9a-f-]{36})", page.get("url") or "", re.I)
    if m:
        remember_thread(m.group(1), page.get("url") or "")
    return cdp, page


# ───────────────────────────── 页面语义层 ─────────────────────────────

async def page_state(cdp: CDP) -> dict:
    st = await cdp.eval(PAGE_STATE_JS)
    return st if isinstance(st, dict) else {}


async def get_messages(cdp: CDP) -> list[dict]:
    msgs = await cdp.eval(MESSAGES_JS)
    return msgs if isinstance(msgs, list) else []


async def get_threads(cdp: CDP, allow_open: bool = True, wait: float = 4.0) -> list[dict]:
    """取侧栏线程。SPA 冷启动时行是异步挂载的 ⇒ 零行时短暂重试，防假阴性。"""
    raw = await cdp.eval(THREADS_JS)
    rows = raw if isinstance(raw, list) else []
    opened_once = False
    deadline = time.monotonic() + wait
    while not rows and time.monotonic() < deadline:
        if allow_open and not opened_once:
            opened_once = True
            opened = await cdp.eval(OPEN_SWITCHER_JS)
            if isinstance(opened, dict) and opened.get("ok"):
                await asyncio.sleep(0.9)
        else:
            await asyncio.sleep(0.5)
        raw = await cdp.eval(THREADS_JS)
        rows = raw if isinstance(raw, list) else []
    seen: dict[str, dict] = {}
    for r in rows:
        tid = str(r.get("id") or "").lower()
        if not UUID_RE.match(tid):
            continue
        item = {
            "id": tid,
            "title": str(r.get("title") or r.get("rowText") or "").strip(),
            "active": bool(r.get("active")),
            "row_text": str(r.get("rowText") or "").strip(),
        }
        if tid not in seen:
            seen[tid] = item
        else:
            if item["active"]:
                seen[tid]["active"] = True
            if not seen[tid]["title"]:
                seen[tid]["title"] = item["title"]
    return list(seen.values())


def resolve_title(spec: str, threads: list[dict]) -> dict:
    q = re.sub(r"\s+", " ", spec or "").strip()
    if not q:
        raise TargetError("线程标题为空")
    nq = norm_ws(q)
    exact = [t for t in threads if norm_ws(t["title"]) == nq]
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise TargetError(
            f"标题「{q}」命中 {len(exact)} 个线程，无法确定目标；请改用 thread_id。",
            candidates=exact,
        )
    sub = [t for t in threads if nq in norm_ws(t["title"])]
    if len(sub) == 1:
        return sub[0]
    if len(sub) > 1:
        raise TargetError(
            f"标题「{q}」是 {len(sub)} 个线程的子串，无法确定目标；请改用 thread_id。",
            candidates=sub,
        )
    raise TargetError(
        f"找不到标题为「{q}」的线程。",
        candidates=threads[:12],
    )


async def wake_page(cdp: CDP, reload: bool = False) -> dict:
    """唤醒被 Chrome 后台节流/最小化挂起的 muse.ai 页面，必要时软重载以触发 React 水合。"""
    info: dict = {"unminimized": False, "brought_to_front": False, "focus_emulated": False, "reloaded": False}
    try:
        win = await cdp.send("Browser.getWindowForTarget", {})
        wid = win.get("windowId")
        bounds = win.get("bounds") or {}
        if wid is not None and bounds.get("windowState") == "minimized":
            await cdp.send("Browser.setWindowBounds", {
                "windowId": wid,
                "bounds": {"windowState": "normal"},
            })
            info["unminimized"] = True
    except Exception:
        pass
    try:
        await cdp.send("Page.bringToFront", {})
        info["brought_to_front"] = True
    except Exception:
        pass
    try:
        await cdp.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        info["focus_emulated"] = True
    except Exception:
        pass
    if reload:
        try:
            await cdp.send("Page.reload", {"ignoreCache": False})
            info["reloaded"] = True
        except Exception:
            pass
    return info


async def wait_for_thread(cdp: CDP, tid: str, timeout: float) -> dict:
    """等待页面真正落到目标线程，并做三重一致性校验。"""
    start = time.monotonic()
    deadline = start + timeout
    last = {}
    woke = False
    reloaded = False
    while time.monotonic() < deadline:
        try:
            st = await page_state(cdp)
        except Exception:
            st = {}
        last = st
        if st.get("hidden") or st.get("hydration_state") == "server" or st.get("composer_prehydration"):
            if not woke:
                await wake_page(cdp, reload=False)
                woke = True
                await asyncio.sleep(0.8)
                continue
            if (
                not reloaded
                and (time.monotonic() - start) >= 6.0
                and st.get("hydration_state") == "server"
                and (st.get("body_len") or 0) == 0
            ):
                await wake_page(cdp, reload=True)
                reloaded = True
                await asyncio.sleep(1.2)
                continue
        if st.get("url_thread") == tid:
            entry_thread = st.get("entry_thread")
            if entry_thread == tid and st.get("composer"):
                active = st.get("active_row_thread")
                if active and active != tid:
                    raise TargetError(
                        f"线程定位校验失败：URL/entry 指向 {tid}，"
                        f"但侧栏高亮行是 {active}。已中止发送。",
                        state=st,
                    )
                return st
            if entry_thread and entry_thread != tid and st.get("composer"):
                # entry 已经刷新成别的线程 ⇒ 多半被重定向
                raise TargetError(
                    f"线程定位校验失败：URL 是 {tid}，页面 entry 是 {entry_thread}。已中止发送。",
                    state=st,
                )
        # 登录失效/被重定向到首页时快速报错
        path = st.get("path") or ""
        if path and path != "/" and "/thread/" not in path and st.get("body_len"):
            raise ChannelError(
                f"页面被重定向到 {path}，疑似登录失效或无权限。\n"
                f"  当前 URL：{st.get('href')}"
            )
        await asyncio.sleep(0.4)
    diag = (
        f"visibility={last.get('visibility')}, hydration={last.get('hydration_state')}, "
        f"loading={last.get('loading_state')}, body_len={last.get('body_len')}"
    )
    raise TargetError(
        f"{timeout:.0f}s 内未落到目标线程 {tid}；线程可能不存在、无权限，或页面未加载完（{diag}）。",
        state=last,
    )


async def open_thread(cdp: CDP, spec: str, nav_timeout: float = 25.0) -> dict:
    spec = (spec or "").strip()
    if not spec:
        raise TargetError("--thread 必填（thread_id / 标题 / current）")

    if spec.lower() == "current":
        st = await page_state(cdp)
        tid = st.get("url_thread")
        if not tid:
            raise TargetError("当前页面不是线程页；请用 --thread <thread_id|标题> 指定目标。",
                              state=st)
        return await wait_for_thread(cdp, tid, nav_timeout)

    if UUID_RE.match(spec):
        tid = spec.lower()
        st = await page_state(cdp)
        if st.get("url_thread") == tid and st.get("entry_thread") == tid:
            return await wait_for_thread(cdp, tid, nav_timeout)
        info = await get_threads(cdp, allow_open=False)
        title = next((t["title"] for t in info if t["id"] == tid), None)
        await cdp.send("Page.navigate", {"url": THREAD_URL.format(tid=tid)})
        st = await wait_for_thread(cdp, tid, nav_timeout)
        if title:
            st = {**st, "thread_title": title}
        return st

    threads = await get_threads(cdp, allow_open=True)
    if not threads:
        raise TargetError(
            "侧栏里没有解析到任何线程（可能是 UI 改版或侧栏未加载）。"
            "可先用 --thread <thread_id> 直连。"
        )
    hit = resolve_title(spec, threads)
    tid = hit["id"]
    st = await page_state(cdp)
    if not (st.get("url_thread") == tid and st.get("entry_thread") == tid):
        await cdp.send("Page.navigate", {"url": THREAD_URL.format(tid=tid)})
        st = await wait_for_thread(cdp, tid, nav_timeout)
    else:
        st = await wait_for_thread(cdp, tid, nav_timeout)
    return {**st, "thread_title": hit["title"]}


async def ensure_channel(auto_launch: bool) -> None:
    if not port_listening():
        if auto_launch:
            launch_chrome()
        else:
            raise ChannelError(
                f"CDP {PORT} 未监听，Chrome 未以专用 profile 启动。\n"
                f"  处理：python3 {Path(__file__).name} launch"
            )
    if not profile_running():
        owner = "\n  ".join(cdp_port_owner()) or "（取不到进程命令行）"
        raise ChannelError(
            f"端口 {PORT} 在线，但不是本分支的专用 Chrome profile。\n"
            f"  占用进程：\n  {owner}\n"
            f"  本分支 profile：{PROFILE}"
        )


async def wait_for_composer(cdp: CDP, timeout: float = 20.0) -> dict:
    """冷启动后 SPA 需要时间挂载；等到输入框真正水合就绪再判登录态。"""
    start = time.monotonic()
    deadline = start + timeout
    st = {}
    woke = False
    reloaded = False
    while time.monotonic() < deadline:
        try:
            st = await page_state(cdp)
        except Exception:
            st = {}
        if st.get("composer"):
            return st
        if st.get("hidden") or st.get("hydration_state") == "server" or st.get("composer_prehydration"):
            if not woke:
                await wake_page(cdp, reload=False)
                woke = True
                await asyncio.sleep(0.8)
                continue
            if not reloaded and (time.monotonic() - start) >= 6.0 and st.get("hydration_state") == "server":
                await wake_page(cdp, reload=True)
                reloaded = True
                await asyncio.sleep(1.2)
                continue
        await asyncio.sleep(0.4)
    raise ChannelError(
        "muse.ai 页面已打开，但找不到已水合的输入框（未登录、页面未水合或 UI 已改版）。\n"
        f"  当前 URL：{st.get('href')}（visibility={st.get('visibility')}, hydration={st.get('hydration_state')}）\n"
        "  未登录处理：在专用 Chrome 窗口里登录一次，登录态会留在 profile 里。"
    )


async def read_thread_head(cdp: CDP) -> dict:
    return await wait_for_composer(cdp, timeout=10.0)


# ───────────────────────────── 发送闭环 ─────────────────────────────

async def wait_for_new_user(
    cdp: CDP,
    baseline: list[dict],
    text: str,
    marker: str | None,
    timeout: float,
) -> tuple[dict | None, list[dict]]:
    baseline_ids = {m.get("id") for m in baseline if m.get("id")}
    baseline_n = len(baseline)
    full = norm_ws(text)
    head = full[:48]
    tail = full[-36:] if len(full) > 48 else full
    deadline = time.monotonic() + timeout
    last: list[dict] = []
    while time.monotonic() < deadline:
        try:
            msgs = await get_messages(cdp)
        except Exception:
            msgs = last
        last = msgs
        for i, m in enumerate(msgs):
            if m.get("role") != "user":
                continue
            mid = m.get("id")
            if mid and mid in baseline_ids:
                continue
            if not mid and i < baseline_n:
                continue
            nm = norm_ws(m.get("text", ""))
            if marker:
                if norm_ws(marker) in nm:
                    return m, msgs
            else:
                if len(full) <= 80:
                    if full and full in nm:
                        return m, msgs
                elif head and tail and head in nm and tail in nm:
                    return m, msgs
        await asyncio.sleep(0.45)
    return None, last


async def wait_for_new_assistant(
    cdp: CDP, baseline: list[dict], user_msg: dict, timeout: float
) -> dict | None:
    baseline_ids = {m.get("id") for m in baseline if m.get("id")}
    deadline = time.monotonic() + timeout
    user_idx = user_msg.get("i", 0)
    while time.monotonic() < deadline:
        try:
            msgs = await get_messages(cdp)
        except Exception:
            msgs = []
        for m in msgs:
            if m.get("role") != "assistant":
                continue
            if m.get("i", -1) < user_idx:
                continue
            mid = m.get("id")
            if mid and mid in baseline_ids:
                continue
            if (m.get("text") or "").strip():
                return m
        await asyncio.sleep(0.8)
    return None


async def do_send(args) -> dict:
    text = resolve_text(args)
    if not text or not text.strip():
        raise BridgeError(EXIT_USAGE, "发送内容为空（--text / --file / 位置参数 / stdin 都没有内容）")
    if len(text) > 200_000:
        raise BridgeError(EXIT_USAGE, f"发送内容过长（{len(text)} 字，上限 200000）")
    marker = getattr(args, "marker", None)
    if marker and norm_ws(marker) not in norm_ws(text):
        raise BridgeError(
            EXIT_USAGE,
            f"--marker「{marker}」不在发送内容里；marker 只用于校验，不会替你追加。",
        )

    await ensure_channel(auto_launch=not getattr(args, "no_launch", False))
    prefer = args.thread if UUID_RE.match(args.thread or "") else None
    cdp, page = await connect(prefer_thread=prefer, auto_open=True)
    try:
        st = await open_thread(cdp, args.thread, args.nav_timeout)
        st = await read_thread_head(cdp)
        tid = st.get("url_thread")
        if not tid:
            raise TargetError("定位后 URL 里没有 thread_id，已中止发送。", state=st)
        remember_thread(tid, st.get("href"))
        title = st.get("thread_title") or st.get("active_row_text") or st.get("title") or ""

        if getattr(args, "dry_run", False):
            return {
                "ok": True,
                "dry_run": True,
                "thread": {
                    "id": tid,
                    "title": title,
                    "is_primary": st.get("is_primary"),
                },
                "text_chars": len(text),
                "text_head": clip(text, 120),
                "composer": {
                    "found": True,
                    "draft_len": st.get("composer_len"),
                },
                "note": "dry-run：只做线程定位与输入框检查，未输入、未发送。",
            }

        baseline = await get_messages(cdp)
        base_state = await page_state(cdp)
        if (base_state.get("composer_len") or 0) > 0 and not getattr(args, "replace_draft", False):
            raise BridgeError(
                EXIT_USAGE,
                f"目标线程输入框里已有草稿（{base_state.get('composer_len')} 字），"
                "拒绝覆盖。确认可覆盖请加 --replace-draft。",
            )

        injected = await cdp.eval(INJECT_JS.replace("__TEXT_JSON__", json.dumps(text, ensure_ascii=False)))
        if not isinstance(injected, dict) or not injected.get("ok"):
            raise BridgeError(EXIT_NOT_SENT, f"输入框注入失败：{injected}")
        await asyncio.sleep(0.35)

        # 等发送按钮可用（消息输入后 React 才把它挂出来）
        btn = None
        for _ in range(10):
            btn = await cdp.eval(SEND_BTN_JS)
            if isinstance(btn, dict) and btn.get("found") and not btn.get("disabled"):
                break
            await asyncio.sleep(0.25)

        clicked = False
        if isinstance(btn, dict) and btn.get("found") and not btn.get("disabled"):
            r = btn.get("rect") or {}
            if r.get("w", 0) > 0 and r.get("h", 0) > 0:
                await cdp.click_xy(r["x"], r["y"])
                clicked = True
                # 若合成坐标点击被吞导致正文仍留在输入框，补一次 DOM click（绝不双发）
                await asyncio.sleep(1.2)
                after_click = await page_state(cdp)
                if (after_click.get("composer_len") or 0) > 0:
                    early_msg, _ = await wait_for_new_user(cdp, baseline, text, marker, 0.2)
                    if early_msg is None:
                        await cdp.eval(SEND_BTN_CLICK_JS)
        if not clicked:
            clicked = bool(await cdp.eval(SEND_BTN_CLICK_JS))

        if not clicked:
            cleared = await cdp.eval(
                CLEAR_IF_OURS_JS.replace("__TEXT_JSON__", json.dumps(text, ensure_ascii=False))
            )
            raise BridgeError(
                EXIT_NOT_SENT,
                f"找不到可用的发送按钮（按钮信息：{btn}）。"
                + ("已清空本次注入的草稿。" if isinstance(cleared, dict) and cleared.get("ok") else ""),
                send_button=btn,
            )

        user_msg, msgs = await wait_for_new_user(
            cdp, baseline, text, marker, args.timeout
        )
        if user_msg is None:
            # 队列判定：有排队/引导按钮，或页面出现排队提示
            queue = await cdp.eval(QUEUE_JS)
            draft_state = await page_state(cdp)
            if isinstance(queue, dict) and (queue.get("buttons") or queue.get("hint")):
                return {
                    "ok": False,
                    "queued": True,
                    "code": EXIT_QUEUED,
                    "thread": {"id": tid, "title": title},
                    "queue": queue,
                    "note": "页面出现排队/引导状态，消息尚未进入线程 ⇒ QUEUED。",
                }
            if (draft_state.get("composer_len") or 0) == 0:
                # 草稿被清空但线程里仍没有新消息 ⇒ 已发出但无法确认
                raise BridgeError(
                    EXIT_UNCONFIRMED,
                    f"发送动作已执行、草稿已清空，但 {args.timeout:.0f}s 内目标线程"
                    f"没有出现匹配的新 user 消息。",
                    thread={"id": tid, "title": title},
                    tail_messages=msgs[-4:] if msgs else [],
                )
            cleared = await cdp.eval(
                CLEAR_IF_OURS_JS.replace("__TEXT_JSON__", json.dumps(text, ensure_ascii=False))
            )
            raise BridgeError(
                EXIT_NOT_SENT,
                f"发送动作未生效（{args.timeout:.0f}s 内无新消息，草稿仍在输入框）。"
                + ("已清空本次注入的草稿。" if isinstance(cleared, dict) and cleared.get("ok") else ""),
                thread={"id": tid, "title": title},
                send_button=btn,
            )

        result = {
            "ok": True,
            "delivered": True,
            "thread": {"id": tid, "title": title, "is_primary": st.get("is_primary")},
            "message": {
                "id": user_msg.get("id"),
                "turn": user_msg.get("turn"),
                "chars": len(user_msg.get("text") or ""),
                "text_head": clip(user_msg.get("text") or "", 160),
            },
            "channel": f"CDP {PORT} · muse.ai Web",
            "note": "闭环校验通过：目标线程内已出现本次注入的 user 消息。",
        }
        wait_reply = getattr(args, "wait_reply", 0) or 0
        if wait_reply > 0:
            reply = await wait_for_new_assistant(cdp, baseline, user_msg, wait_reply)
            result["reply_seen"] = bool(reply)
            if reply:
                result["reply"] = {
                    "id": reply.get("id"),
                    "turn": reply.get("turn"),
                    "chars": len(reply.get("text") or ""),
                    "head": clip(reply.get("text") or "", 200),
                }
            else:
                result["reply_note"] = (
                    f"{wait_reply:.0f}s 内未看到新的 assistant 消息；"
                    "这只表示未在窗口内回复，不代表投递失败。"
                )
        return result
    finally:
        await cdp.close()


def resolve_text(args) -> str:
    t = getattr(args, "text", None)
    if t is not None:
        return t
    f = getattr(args, "file", None)
    if f:
        if f == "-":
            return sys.stdin.read()
        p = Path(os.path.expanduser(f))
        if not p.exists():
            raise BridgeError(EXIT_USAGE, f"--file 不存在：{p}")
        return p.read_text(encoding="utf-8", errors="replace")
    if getattr(args, "text_pos", None):
        return args.text_pos
    if not sys.stdin.isatty():
        return sys.stdin.read()
    return ""


# ───────────────────────────── 各命令 ─────────────────────────────

async def cmd_status(args) -> dict:
    if not port_listening():
        raise ChannelError(
            f"CDP {PORT} 未监听。\n"
            f"  处理：python3 {Path(__file__).name} launch"
        )
    if not cdp_port_is_profile():
        raise ChannelError(
            f"端口 {PORT} 被其他 Chrome 实例占用，不是本分支的专用 profile。\n"
            f"  profile：{PROFILE}"
        )
    cdp, page = await connect()
    try:
        st = await page_state(cdp)
        remember_thread(st.get("url_thread"), st.get("href"))
        threads = await get_threads(cdp, allow_open=False)
        msgs = await get_messages(cdp)
        current = None
        if st.get("url_thread"):
            current = {
                "id": st.get("url_thread"),
                "title": st.get("active_row_text") or st.get("title") or "",
                "is_primary": st.get("is_primary"),
                "entry_thread": st.get("entry_thread"),
            }
        healthy = bool(st.get("composer"))
        extra = {}
        if not healthy:
            extra["code"] = EXIT_CHANNEL
            if st.get("hydration_state") == "server" or st.get("hidden"):
                extra["warning"] = "页面处于后台/未水合骨架屏态（send/read/launch 将自动唤醒，或切回专用 Chrome 窗口刷新）"
            else:
                extra["warning"] = "页面已打开但输入框不可用（未登录或 UI 改版）"
        return {
            "ok": healthy,
            **extra,
            "channel": f"CDP {PORT} · muse.ai Web",
            "level": 3,
            "profile": str(PROFILE),
            "page": {
                "url": st.get("href"),
                "title": st.get("title"),
                "composer": bool(st.get("composer")),
                "composer_prehydration": bool(st.get("composer_prehydration")),
                "visibility": st.get("visibility"),
                "hydration_state": st.get("hydration_state"),
                "muse_pages": len([p for p in list_pages() if "muse.ai" in (p.get("url") or "")]),
            },
            "current_thread": current,
            "threads_seen": len(threads),
            "messages_seen": len(msgs),
        }
    finally:
        await cdp.close()


async def cmd_selftest(args) -> dict:
    checks: list[dict] = []
    problems: list[str] = []

    def add(name: str, ok: bool, detail: str = "", critical: bool = True):
        checks.append({"name": name, "ok": ok, "detail": detail, "critical": critical})
        if not ok and critical:
            problems.append(name)

    add("Chrome 已安装", CHROME.exists(), str(CHROME))
    add(f"CDP {PORT} 在监听", port_listening(), "LISTEN" if port_listening() else "未监听")
    if problems:
        return {"ok": False, "checks": checks, "problems": problems,
                "code": EXIT_CHANNEL, "note": "环境未就绪；selftest 不会自动拉起 Chrome。"}

    add("CDP 端口属于本分支 profile", cdp_port_is_profile(), str(PROFILE))
    if problems:
        return {"ok": False, "checks": checks, "problems": problems,
                "code": EXIT_CHANNEL, "note": "端口被其他 Chrome 实例占用。"}

    cdp, page = await connect()
    try:
        add("muse.ai 页面存在", True, page.get("url") or "")
        probe = await cdp.eval("1+1")
        add("React 运行时可用", probe == 2, f"1+1={probe}")
        st = await page_state(cdp)
        if st.get("composer"):
            comp_detail = "textarea[aria-label=消息] 已水合就绪"
        elif st.get("composer_prehydration") or st.get("hydration_state") == "server":
            comp_detail = (
                f"仅见 SSR 预水合占位框（页面处于后台挂起/未水合态："
                f"visibility={st.get('visibility')}, hydration={st.get('hydration_state')}）"
            )
        else:
            comp_detail = "找不到输入框"
        add("登录态 / 输入框就绪", bool(st.get("composer")), comp_detail)
        add("消息选择器可用", st.get("messages") is not None,
            f"[data-message-item] × {st.get('messages', 0)}",
            critical=bool(st.get("url_thread") and (st.get("messages") or 0) > 0))
        threads = await get_threads(cdp, allow_open=False, wait=4.0)
        add("线程枚举可用（动态 thread_id）", len(threads) > 0,
            f"解析到 {len(threads)} 个线程" if threads else "侧栏行解析为 0", critical=True)
        if st.get("url_thread"):
            ok = st.get("entry_thread") in (None, st.get("url_thread"))
            add("当前线程三重校验", ok,
                f"url={st.get('url_thread')} entry={st.get('entry_thread')} "
                f"active={st.get('active_row_thread')}", critical=False)
        else:
            add("当前线程三重校验", True, "当前不在线程页（不影响发送命令）", critical=False)
        return {
            **({"ok": True, "checks": checks, "problems": [],
                "threads_seen": len(threads),
                "current_thread": st.get("url_thread"),
                "note": "零扰动：未输入、未发送、未导航。"}
               if not problems else
               {"ok": False, "checks": checks, "problems": problems,
                "code": EXIT_CHANNEL if any(
                    c["name"] in ("登录态 / 输入框就绪",) and not c["ok"] for c in checks
                ) else 5,
                "note": "UI 选择器/页面语义疑似失效；未做任何写操作。"}),
        }
    finally:
        await cdp.close()


async def cmd_launch(args) -> dict:
    info = launch_chrome()
    cdp, page = await connect(auto_open=True)
    try:
        st = await wait_for_composer(cdp, timeout=25.0)
        remember_thread(st.get("url_thread"), st.get("href"))
        threads = await get_threads(cdp, allow_open=False, wait=8.0)
        return {
            "ok": True,
            **info,
            "channel": f"CDP {PORT} · muse.ai Web",
            "profile": str(PROFILE),
            "page": st.get("href"),
            "logged_in": True,
            "threads_seen": len(threads),
            "current_thread": st.get("url_thread"),
        }
    finally:
        await cdp.close()


async def cmd_threads(args) -> dict:
    await ensure_channel(auto_launch=False)
    cdp, page = await connect()
    try:
        threads = await get_threads(cdp, allow_open=True)
        st = await page_state(cdp)
        q = getattr(args, "query", None)
        if q:
            nq = norm_ws(q)
            threads = [t for t in threads if nq in norm_ws(t["title"]) or nq in t["id"]]
        cur = st.get("url_thread")
        for t in threads:
            t["current"] = bool(cur and t["id"] == cur)
        return {
            "ok": True,
            "count": len(threads),
            "current_thread": cur,
            "threads": threads,
            "note": "thread_id 从 React fiber 动态提取；未硬编码任何对话 ID。",
        }
    finally:
        await cdp.close()


async def cmd_read(args) -> dict:
    await ensure_channel(auto_launch=False)
    cdp, page = await connect()
    try:
        spec = getattr(args, "thread", None) or "current"
        st = await open_thread(cdp, spec, args.nav_timeout)
        remember_thread(st.get("url_thread"), st.get("href"))
        all_msgs = await get_messages(cdp)
        total = len(all_msgs)
        msgs = all_msgs
        if not getattr(args, "all", False):
            msgs = all_msgs[-args.limit:] if args.limit > 0 else []
        return {
            "ok": True,
            "full": bool(getattr(args, "full", False)),
            "thread": {
                "id": st.get("url_thread"),
                "title": st.get("thread_title") or st.get("active_row_text") or st.get("title"),
                "is_primary": st.get("is_primary"),
            },
            "total": total,
            "count": len(msgs),
            "messages": msgs,
            "note": "用户消息开头的「你：」前缀已剥离；count 为本次返回条数，total 为线程总条数。",
        }
    finally:
        await cdp.close()


def _watch_register(text, session=""):
    """投递成功后的盯梢登记（投递回执 = 登记凭证）；失败绝不影响投递结果。"""
    try:
        _p = os.path.expanduser("~/.hermes/skills/auto-cruise/bin")
        if _p not in sys.path:
            sys.path.insert(0, _p)
        from watch_registry import register_bridge_delivery
        return register_bridge_delivery(
            branch="muse", session=str(session or ""), text=str(text or ""),
            source="bridge:muse")
    except Exception:
        return None


async def cmd_send(args) -> dict:
    r = await do_send(args)
    if r.get("ok") and not r.get("dry_run"):
        try:
            _watch_register(resolve_text(args),
                            (r.get("thread") or {}).get("id") or getattr(args, "thread", "") or "")
        except Exception:
            pass
    if r.get("queued"):
        r["code"] = EXIT_QUEUED
    return r


# ───────────────────────────── 输出 ─────────────────────────────

def human_status(r: dict) -> list[str]:
    p = r.get("page") or {}
    c = r.get("current_thread") or {}
    lines = [
        "Meta Muse · muse.ai Web（CDP {}）".format(PORT),
        f"  通道: {'✓ 可用' if r.get('ok') else '✗ 页面未就绪'} · {p.get('url') or '-'}",
        f"  profile: {r.get('profile')}",
    ]
    if p.get("hydration_state") == "server" or p.get("visibility") == "hidden":
        lines.append(
            f"  页面态: visibility={p.get('visibility')} · hydration={p.get('hydration_state')}（未水合）"
        )
    if c:
        kind = "主聊天" if c.get("is_primary") else "侧边聊天"
        lines.append(f"  当前线程: {c.get('id')} · {c.get('title') or '-'} [{kind}]")
    else:
        lines.append("  当前线程: -（不在任何线程页）")
    lines.append(f"  侧栏线程: {r.get('threads_seen', 0)} 个 · 当前页消息: {r.get('messages_seen', 0)} 条")
    return lines


def human_selftest(r: dict) -> list[str]:
    lines = ["Muse 分支自检（零扰动）", "─" * 46]
    for c in r.get("checks", []):
        mark = "✓" if c["ok"] else ("✗" if c["critical"] else "⚠")
        det = f"  {c['detail']}" if c.get("detail") else ""
        lines.append(f"  {mark} {c['name']}{det}")
    if r.get("problems"):
        lines.append(f"\n  ✗ {len(r['problems'])} 项未通过：{', '.join(r['problems'])}")
    else:
        lines.append("\n  ✓ 全通过 —— 通道、登录、选择器、线程枚举均可用")
    if r.get("note"):
        lines.append(f"  {r['note']}")
    return lines


def human_threads(r: dict) -> list[str]:
    lines = [f"线程列表（{r.get('count', 0)} 个）"]
    for t in r.get("threads", []):
        mark = "*" if t.get("current") else " "
        lines.append(f" {mark} {t['id']}  {t['title']}")
    if not r.get("threads"):
        lines.append("  （空：侧栏可能未加载或 UI 已改版）")
    lines.append("\n  * = 当前打开；--thread 接受 thread_id 或标题。")
    return lines


def human_read(r: dict) -> list[str]:
    t = r.get("thread") or {}
    kind = "主聊天" if t.get("is_primary") else "侧边聊天"
    lines = [
        f"线程 {t.get('id')} · {t.get('title') or '-'} [{kind}] · "
        f"共 {r.get('total', r.get('count', 0))} 条，显示 {r.get('count', 0)} 条",
        "─" * 60,
    ]
    full = bool(r.get("full"))
    for m in r.get("messages", []):
        if not (m.get("text") or "").strip():
            continue
        role = {"user": "你", "assistant": "Muse"}.get(m.get("role"), m.get("role") or "?")
        text = m.get("text", "") if full else clip(m.get("text", ""), 3000)
        lines.append(f"[{role}] {text}")
        lines.append("")
    return lines


def human_send(r: dict) -> list[str]:
    if r.get("dry_run"):
        t = r.get("thread") or {}
        return [
            "dry-run · 未发送",
            f"  目标线程: {t.get('id')} · {t.get('title') or '-'}",
            f"  文本长度: {r.get('text_chars')} 字",
            f"  预览: {r.get('text_head')}",
            f"  输入框: {'✓' if (r.get('composer') or {}).get('found') else '✗'} "
            f"现有草稿 {(r.get('composer') or {}).get('draft_len', 0)} 字",
        ]
    if r.get("queued"):
        t = r.get("thread") or {}
        return [
            f"[QUEUED] 已触发发送，但 Muse 处于排队/引导状态，消息尚未进入线程。",
            f"  目标线程: {t.get('id')} · {t.get('title') or '-'}",
            f"  排队线索: {r.get('queue')}",
            "  处理：稍后 read/status 复核，或用 send 重试；不要当作已送达。",
        ]
    t = r.get("thread") or {}
    m = r.get("message") or {}
    lines = [
        "✓ 已送达（闭环校验通过）",
        f"  目标线程: {t.get('id')} · {t.get('title') or '-'}",
        f"  新 user 消息: {m.get('id') or '(无 id)'} · {m.get('chars', 0)} 字",
        f"  首段: {m.get('text_head')}",
    ]
    if "reply_seen" in r:
        if r.get("reply_seen"):
            lines.append(f"  Muse 已有新回复: {clip((r.get('reply') or {}).get('head', ''), 200)}")
        else:
            lines.append("  Muse 尚未在等待窗口内回复（不影响投递判定）")
    lines.append("  注：0 码表示消息已落入目标线程，不代表任务已完成。")
    return lines


def human_launch(r: dict) -> list[str]:
    lines = [
        "✓ Muse 通道已就绪",
        f"  方式: {'新拉起 Chrome' if r.get('launched') else 'Chrome 已在运行'} · CDP {PORT}",
        f"  profile: {r.get('profile')}",
        f"  页面: {r.get('page')}",
        f"  登录: {'✓' if r.get('logged_in') else '✗'} · 侧栏线程 {r.get('threads_seen', 0)} 个",
    ]
    if r.get("current_thread"):
        lines.append(f"  当前线程: {r['current_thread']}")
    return lines


def emit(r: dict, as_json: bool, cmd: str) -> None:
    if as_json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return
    if cmd in ("send", "deliver"):
        for ln in human_send(r):
            print(ln)
    elif cmd in ("selftest", "check"):
        for ln in human_selftest(r):
            print(ln)
    elif cmd == "threads":
        for ln in human_threads(r):
            print(ln)
    elif cmd == "read":
        for ln in human_read(r):
            print(ln)
    elif cmd == "launch":
        for ln in human_launch(r):
            print(ln)
    else:
        for ln in human_status(r):
            print(ln)


# ───────────────────────────── 参数 ─────────────────────────────

def add_send_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("thread_pos", nargs="?", help="位置形式：<thread_id|标题>")
    p.add_argument("text_pos", nargs="?", help="位置形式：消息文本")
    p.add_argument("--thread", help="目标线程：thread_id / 标题 / current")
    p.add_argument("--text", help="消息文本")
    p.add_argument("--file", help="从文件读消息（- 表示 stdin）")
    p.add_argument("--marker", help="校验用标记串（必须已包含在内容中，不会自动追加）")
    p.add_argument("--timeout", type=float, default=25.0, help="等待新 user 消息的秒数（默认 25）")
    p.add_argument("--wait-reply", type=float, default=0, help="投递后等新 assistant 回复的秒数（可选）")
    p.add_argument("--nav-timeout", type=float, default=25.0, help="线程定位/加载超时秒数（默认 25）")
    p.add_argument("--replace-draft", action="store_true", help="允许覆盖输入框里已有的草稿")
    p.add_argument("--no-launch", action="store_true", help="不自动拉起 Chrome，通道未就绪直接报错")
    p.add_argument("--dry-run", action="store_true", help="只定位线程与检查输入框，不输入不发送")
    p.add_argument("--json", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="muse_bridge.py",
        description="Agent Bridge · Meta Muse（muse.ai Web · CDP）",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("status", help="通道/登录/当前线程（只读）")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("selftest", help="零扰动自检")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("check", help="selftest 别名（给 bridge-check 用）")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("launch", help="幂等拉起专用 Chrome")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("threads", help="动态枚举线程")
    p.add_argument("--query", help="按标题/ID 过滤")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("read", help="读取线程消息")
    p.add_argument("--thread", help="thread_id / 标题 / current（默认 current）")
    p.add_argument("--limit", type=int, default=20, help="只读最后 N 条（默认 20）")
    p.add_argument("--all", action="store_true", help="读全部消息（忽略 --limit）")
    p.add_argument("--full", action="store_true", help="人类输出不截断单条消息")
    p.add_argument("--nav-timeout", type=float, default=25.0)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("send", help="发送并闭环校验")
    add_send_args(p)

    p = sub.add_parser("deliver", help="派单入口（send 的语义别名）")
    add_send_args(p)
    return ap


def normalize_args(args) -> None:
    """支持 send <thread> "<text>" 的位置形式。"""
    if args.cmd in ("send", "deliver"):
        if args.thread and args.thread_pos:
            raise BridgeError(EXIT_USAGE, "目标线程重复：--thread 与位置参数只能给一个")
        if not args.thread:
            args.thread = args.thread_pos
        if args.text is not None and args.text_pos:
            raise BridgeError(EXIT_USAGE, "消息文本重复：--text 与位置参数只能给一个")


async def run(args) -> dict:
    if args.cmd == "status":
        return await cmd_status(args)
    if args.cmd in ("selftest", "check"):
        return await cmd_selftest(args)
    if args.cmd == "launch":
        return await cmd_launch(args)
    if args.cmd == "threads":
        return await cmd_threads(args)
    if args.cmd == "read":
        return await cmd_read(args)
    if args.cmd in ("send", "deliver"):
        return await cmd_send(args)
    raise BridgeError(EXIT_USAGE, f"未知命令 {args.cmd}")


def main() -> int:
    ap = build_parser()
    args = ap.parse_args()
    as_json = bool(getattr(args, "json", False))
    try:
        normalize_args(args)
        result = asyncio.run(run(args))
        code = int(result.get("code", EXIT_OK)) if not result.get("ok") else EXIT_OK
        if result.get("ok"):
            code = EXIT_OK
        emit(result, as_json, args.cmd)
        return code
    except BridgeError as e:
        payload = {
            "ok": False,
            "code": e.code,
            "error": e.message,
            **e.extra,
        }
        if as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"✗ {e.message}", file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        return 130
    except Exception as e:  # noqa: BLE001
        payload = {
            "ok": False,
            "code": EXIT_UNCONFIRMED,
            "error": f"{type(e).__name__}: {e}",
        }
        if as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"✗ 未预期异常：{type(e).__name__}: {e}", file=sys.stderr)
        return EXIT_UNCONFIRMED


if __name__ == "__main__":
    sys.exit(main())
