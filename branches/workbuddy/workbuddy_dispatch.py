#!/usr/bin/env python3
"""
workbuddy_dispatch.py —— WorkBuddy UI 派单一键脚本（CDP 9226）

【为什么用它】
2026-10-24 实测：acp 激活通道「假成功但进程速死」，UI 路径是唯一走通的派单路径。
本脚本把该路径固化成一键命令，内置四个已踩过的坑：
  坑 A  composer 对注入有约 1200 字截断 → 注入后回读校验，超长直接拒绝
  坑 B  execCommand 注入绕过 Slate 状态机，发送键永远不解锁 → 改用 CDP Input.insertText
  坑 C  按钮定位不可靠 → CDP 真回车（vk=13）兜底发送
  坑 D  长文不可靠 → 只注入短指令 + 委托单绝对路径，让对端自己读盘

流程：
  ① 确保 App 带 --remote-debugging-port=9226（未带则重启）
  ② 侧栏定位指定空间的「新建任务」按钮并真实点击（新对话天生落在该空间）
  ③ composer 注入短指令（含委托单绝对路径）
  ④ 真实键盘事件解锁发送键 → 点击发送（失败则回车兜底）
  ⑤ 轮询 ~/.workbuddy/projects/<空间编码路径>/<sid>.jsonl，校验关键词命中
  ⑥ 输出 sid 与文件路径

用法：
  python3 workbuddy_dispatch.py status
  python3 workbuddy_dispatch.py spaces
  python3 workbuddy_dispatch.py send "请读委托单并执行" \
      --space "学术三引擎套件_设计规划" --file "/abs/path/委托单.md"
  可选：--timeout 180（等待 jsonl 落盘秒数） --no-restart（不自动重启） --dry-run（只做到注入前）

退出码：
  0 成功（jsonl 已落盘且关键词命中）
  2 CDP 不可用 / 重启失败
  3 空间或「新建任务」按钮未找到
  4 composer 未找到或注入校验失败
  5 发送未成功
  6 已发送但 jsonl 未在超时内确认（busy/unconfirmed，不等于失败）
  7 指令超长（>1200 字），请改成短指令 + 文件指针
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

PORT = int(os.environ.get("WORKBUDDY_CDP_PORT", "9226"))
CDP_BASE = "http://127.0.0.1:%d" % PORT
PROJECTS = os.path.expanduser("~/.workbuddy/projects")
HOME_WB_DB = os.path.expanduser("~/.workbuddy/workbuddy.db")
MAX_TEXT = 1200          # 实测 composer 截断阈值
NODE_CANDIDATES = ["/opt/homebrew/bin/node", "/usr/local/bin/node", "/usr/bin/node"]

CDP_HELPER = r"""
import fs from 'fs';

const H = process.env.WB_CDP || 'http://127.0.0.1:9226';
const actions = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));

const pages = await (await fetch(H + '/json')).json();
const page = pages.find(p => p.type === 'page');
if (!page) { console.log(JSON.stringify([{ op: 'fatal', error: '__NO_PAGE__' }])); process.exit(2); }

const ws = new WebSocket(page.webSocketDebuggerUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
let id = 0;
const pend = new Map();
ws.onmessage = e => {
  const m = JSON.parse(e.data);
  if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); }
};
const send = (method, params = {}) => new Promise(res => {
  const i = ++id; pend.set(i, res);
  ws.send(JSON.stringify({ id: i, method, params }));
});

const out = [];
for (const a of actions) {
  if (a.op === 'eval') {
    const r = await send('Runtime.evaluate', { expression: a.expr, returnByValue: true, awaitPromise: true });
    if (r.result?.exceptionDetails) out.push({ op: 'eval', error: JSON.stringify(r.result.exceptionDetails).slice(0, 600) });
    else out.push({ op: 'eval', value: r.result?.result?.value });
  } else if (a.op === 'mouse') {
    await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: a.x, y: a.y });
    await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: a.x, y: a.y, button: 'left', clickCount: 1 });
    await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: a.x, y: a.y, button: 'left', clickCount: 1 });
    out.push({ op: 'mouse', ok: true });
  } else if (a.op === 'key') {
    const base = {
      key: a.key, code: a.code,
      windowsVirtualKeyCode: a.vk, nativeVirtualKeyCode: a.vk
    };
    const down = { type: 'keyDown', ...base };
    if (a.text !== undefined) { down.text = a.text; down.unmodifiedText = a.text; }
    await send('Input.dispatchKeyEvent', down);
    await send('Input.dispatchKeyEvent', { type: 'keyUp', ...base });
    out.push({ op: 'key', ok: true });
  } else if (a.op === 'insertText') {
    await send('Input.insertText', { text: a.text });
    out.push({ op: 'insertText', ok: true });
  } else if (a.op === 'sleep') {
    await new Promise(r => setTimeout(r, a.ms));
    out.push({ op: 'sleep', ok: true });
  }
}
console.log(JSON.stringify(out));
ws.close();
"""


class CdpError(RuntimeError):
    pass


class Cdp:
    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="wbdisp_")
        self.helper = os.path.join(self.tmp, "cdp.mjs")
        with open(self.helper, "w", encoding="utf-8") as f:
            f.write(CDP_HELPER)

    def _node(self) -> str:
        for p in NODE_CANDIDATES:
            if os.path.exists(p):
                return p
        p = shutil.which("node")
        if p:
            return p
        raise CdpError("找不到 node（WorkBuddy dispatch 需要 Node ≥18 的 WebSocket）")

    def run(self, actions):
        ap = os.path.join(self.tmp, "actions.json")
        with open(ap, "w", encoding="utf-8") as f:
            json.dump(actions, f)
        env = dict(os.environ, WB_CDP=CDP_BASE)
        p = subprocess.run([self._node(), self.helper, ap], capture_output=True, text=True,
                           timeout=180, env=env)
        line = (p.stdout or "").strip().splitlines()
        if p.returncode != 0 or not line:
            raise CdpError("CDP helper 失败: rc=%s %s" % (p.returncode, (p.stderr or "")[:300]))
        try:
            out = json.loads(line[-1])
        except Exception as e:
            raise CdpError("CDP helper 输出不可解析: %s / %s" % (e, line[-1][:200]))
        for item in out:
            if item.get("op") == "fatal":
                raise CdpError(item.get("error"))
        return out

    def eval(self, expr):
        out = self.run([{"op": "eval", "expr": expr}])[0]
        if out.get("error"):
            raise CdpError(out["error"])
        return out.get("value")

    def click(self, x, y):
        self.run([{"op": "mouse", "x": int(x), "y": int(y)}])

    def key(self, key, code, vk, text=None):
        a = {"op": "key", "key": key, "code": code, "vk": vk}
        if text is not None:
            a["text"] = text
        self.run([a])

    def insert_text(self, text: str):
        self.run([{"op": "insertText", "text": text}])

    def sleep(self, ms):
        self.run([{"op": "sleep", "ms": int(ms)}])


# ────────────────────────── CDP 探活 / 重启 ──────────────────────────

def cdp_alive():
    try:
        v = urllib.request.urlopen(CDP_BASE + "/json/version", timeout=3).read().decode("utf-8", "ignore")
        if "Browser" not in v:
            return False
        pages = json.loads(urllib.request.urlopen(CDP_BASE + "/json", timeout=3).read())
        page = next((p for p in pages if p.get("type") == "page"), None)
        return bool(page and "workbuddy" in (page.get("title", "") + page.get("url", "")).lower())
    except Exception:
        return False


def app_main_pids():
    """App 主进程 PID 列表。取不到时返回 None（≠ 空列表）。

    2026-12-13 修：在受限 shell（沙箱/无 ps 权限）里 pgrep 会失败并回空，
    旧实现把它当成「无进程」⇒ status 报「App 主进程: 无」而 CDP 却通，
    自相矛盾，容易被误读成 App 未起。现在区分「查不到」与「确实没有」。
    """
    try:
        p = subprocess.run(["pgrep", "-f", "WorkBuddy.app/Contents/MacOS/Electron"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if p.returncode not in (0, 1):
        return None
    out = [x for x in (p.stdout or "").split() if x.strip()]
    return out


def restart_app():
    print("  · App 未带 9226，按规程重启…")
    subprocess.run(["osascript", "-e", 'quit app "WorkBuddy"'], capture_output=True, text=True)
    for _ in range(20):
        if not app_main_pids():
            break
        time.sleep(1)
    if app_main_pids():
        print("  · 旧进程残留，清理：" + ",".join(app_main_pids()))
        subprocess.run(["pkill", "-f", "WorkBuddy.app/Contents/MacOS/Electron"], capture_output=True)
        time.sleep(2)
    subprocess.run(["open", "-a", "WorkBuddy", "--args", "--remote-debugging-port=%d" % PORT],
                   capture_output=True, text=True)
    for _ in range(45):
        if cdp_alive():
            print("  ✓ 已带 --remote-debugging-port=%d 启动" % PORT)
            return True
        time.sleep(1)
    return False


def ensure_cdp(auto_restart=True):
    if cdp_alive():
        return True
    if not auto_restart:
        return False
    return restart_app()


# ────────────────────────── 界面操作 ──────────────────────────

JS_SPACES = r"""(() => {
  const one = s => (s || '').replace(/\s+/g, ' ').trim();
  return JSON.stringify([...document.querySelectorAll('.collapsible-section')].map(s => {
    const h = s.querySelector('.collapsible-section-header');
    const b = s.querySelector('.workspace-new-task-button');
    const wrap = s.closest('.height-section-motion');
    const r = b ? b.getBoundingClientRect() : null;
    return {
      name: h ? one(h.innerText).split('\n')[0].trim() : '',
      btn: !!b,
      expanded: !!(wrap && /is-open/.test(String(wrap.className || ''))),
      w: r ? Math.round(r.width) : 0,
      y: r ? Math.round(r.y) : null
    };
  }).filter(x => x.name));
})()"""


# ── 2026-12-20 五项测试根修①：侧栏收起时自动展开 ──
# 病灶：WB 5.13.2 侧栏可被收起（layout-window-frame__nav is-collapsed·宽 0），
#   此时 JS_SPACES/js_find_section 读到 0 个空间，派单误报「空间未找到」或错投当前对话。
JS_ENSURE_NAV = r"""(() => {
  const nav = document.querySelector('.layout-window-frame__nav');
  if (!nav) return JSON.stringify({nav:false});
  const collapsed = /is-collapsed/.test(nav.className) || nav.getBoundingClientRect().width < 40;
  if (!collapsed) return JSON.stringify({nav:true, collapsed:false});
  const btn = [...document.querySelectorAll('button')].find(e => e.getAttribute('aria-label')==='展开侧边栏');
  if (!btn) return JSON.stringify({nav:true, collapsed:true, btn:false});
  const r = btn.getBoundingClientRect();
  return JSON.stringify({nav:true, collapsed:true, btn:true,
                         x:Math.round(r.x+r.width/2), y:Math.round(r.y+r.height/2)});
})()"""


def ensure_sidebar(c, tries=3):
    """侧栏收起则点「展开侧边栏」直到展开；返回 True=已展开可见。"""
    for _ in range(tries):
        st = json.loads(c.eval(JS_ENSURE_NAV))
        if not st.get("collapsed"):
            return True
        if st.get("btn") and st.get("x"):
            c.click(st["x"], st["y"])
            c.sleep(1200)
    return not json.loads(c.eval(JS_ENSURE_NAV)).get("collapsed", True)


def js_find_section(space: str) -> str:
    return r"""(() => {
  const want = %s;
  const one = s => (s || '').replace(/\s+/g, ' ').trim();
  const secs = [...document.querySelectorAll('.collapsible-section')];
  const nameOf = s => { const h = s.querySelector('.collapsible-section-header'); return h ? one(h.innerText).split('\n')[0].trim() : ''; };
  let s = secs.find(x => nameOf(x) === want);
  let exact = !!s;
  if (!s) s = secs.find(x => nameOf(x).includes(want));
  if (!s) return JSON.stringify({found: false});
  s.scrollIntoView({block: 'center'});
  const wrap = s.closest('.height-section-motion');
  const header = s.querySelector('.collapsible-section-header');
  const btn = s.querySelector('.workspace-new-task-button');
  const hr = header ? header.getBoundingClientRect() : null;
  const br = btn ? btn.getBoundingClientRect() : null;
  return JSON.stringify({
    found: true, exact, name: nameOf(s),
    expanded: !!(wrap && /is-open/.test(String(wrap.className || ''))),
    header: hr ? {x: Math.round(hr.x + hr.width / 2), y: Math.round(hr.y + hr.height / 2)} : null,
    btn: br ? {x: Math.round(br.x + br.width / 2), y: Math.round(br.y + br.height / 2),
               w: Math.round(br.width), h: Math.round(br.height)} : null
  });
})()""" % json.dumps(space, ensure_ascii=False)


def js_composer_state() -> str:
    return r"""(() => {
  const one = s => (s || '').replace(/\s+/g, ' ').trim();
  // Slate 的占位符是真实 DOM 节点，会污染 innerText —— 读取时临时隐藏
  const readText = e => {
    const ph = [...e.querySelectorAll('[data-slate-placeholder="true"]')];
    const prev = ph.map(n => n.style.display);
    ph.forEach(n => { n.style.display = 'none'; });
    const t = e.innerText || '';
    ph.forEach((n, i) => { n.style.display = prev[i]; });
    return t;
  };
  const vis = b => { const r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const send = [...document.querySelectorAll('button')].filter(b =>
      vis(b) && /发送/.test((b.getAttribute('aria-label') || '') + (b.innerText || '') + (b.title || '')))[0] || null;
  const sb = send ? send.getBoundingClientRect() : null;
  const eds = [...document.querySelectorAll('[contenteditable="true"]')]
    .filter(e => { const r = e.getBoundingClientRect();
                   return r.width > 100 && r.height > 0 && r.x > 280 && r.bottom > 0 && r.top < innerHeight; })
    .map(e => { const r = e.getBoundingClientRect();
                return { e, r, d: sb ? Math.hypot(r.x + r.width / 2 - (sb.x + sb.width / 2),
                                                  r.y + r.height / 2 - (sb.y + sb.height / 2)) : 0 }; })
    .filter(x => !sb || x.d < 500)
    .sort((a, b) => a.d - b.d);
  const picker = [...document.querySelectorAll('[class*="workspace-picker"],[class*="workspacePicker"]')]
    .map(e => one(e.innerText)).filter(Boolean).slice(0, 4);
  const stop = [...document.querySelectorAll('button')].some(b =>
      vis(b) && /停止|stop/i.test((b.getAttribute('aria-label') || '') + (b.innerText || '') + (b.title || '')));
  return JSON.stringify({
    send: send ? {x: Math.round(sb.x + sb.width / 2), y: Math.round(sb.y + sb.height / 2),
                  disabled: !!send.disabled} : null,
    composer: eds.length ? {x: Math.round(eds[0].r.x + eds[0].r.width / 2),
                            y: Math.round(eds[0].r.y + eds[0].r.height / 2),
                            text: one(readText(eds[0].e)), len: readText(eds[0].e).length,
                            d: Math.round(eds[0].d)} : null,
    pickers: picker, stop,
    head: one(document.body.innerText).slice(0, 100)
  });
})()"""


def js_focus_clear() -> str:
    return r"""(() => {
  const vis = b => { const r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const send = [...document.querySelectorAll('button')].filter(b =>
      vis(b) && /发送/.test((b.getAttribute('aria-label') || '') + (b.innerText || '') + (b.title || '')))[0] || null;
  const sb = send ? send.getBoundingClientRect() : null;
  const eds = [...document.querySelectorAll('[contenteditable="true"]')]
    .filter(e => { const r = e.getBoundingClientRect();
                   return r.width > 100 && r.height > 0 && r.x > 280 && r.bottom > 0 && r.top < innerHeight; })
    .map(e => { const r = e.getBoundingClientRect();
                return { e, d: sb ? Math.hypot(r.x + r.width / 2 - (sb.x + sb.width / 2),
                                                r.y + r.height / 2 - (sb.y + sb.height / 2)) : 0 }; })
    .filter(x => !sb || x.d < 500)
    .sort((a, b) => a.d - b.d);
  if (!eds.length) return JSON.stringify({ok: false, err: 'NO_COMPOSER'});
  const e = eds[0].e;
  e.scrollIntoView({block: 'center'});   // 2026-12-20 修：编辑框滚出视口时点击/注入全失效
  e.focus();
  const sel = window.getSelection();
  sel.selectAllChildren(e);
  document.execCommand('delete');
  sel.selectAllChildren(e);
  sel.collapseToEnd();
  return JSON.stringify({ok: true});
})()"""


def js_read_composer() -> str:
    return r"""(() => {
  const readText = e => {
    const ph = [...e.querySelectorAll('[data-slate-placeholder="true"]')];
    const prev = ph.map(n => n.style.display);
    ph.forEach(n => { n.style.display = 'none'; });
    const t = e.innerText || '';
    ph.forEach((n, i) => { n.style.display = prev[i]; });
    return t;
  };
  const vis = b => { const r = b.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const send = [...document.querySelectorAll('button')].filter(b =>
      vis(b) && /发送/.test((b.getAttribute('aria-label') || '') + (b.innerText || '') + (b.title || '')))[0] || null;
  const sb = send ? send.getBoundingClientRect() : null;
  const eds = [...document.querySelectorAll('[contenteditable="true"]')]
    .filter(e => { const r = e.getBoundingClientRect();
                   return r.width > 100 && r.height > 0 && r.x > 280 && r.bottom > 0 && r.top < innerHeight; })
    .map(e => { const r = e.getBoundingClientRect();
                return { e, d: sb ? Math.hypot(r.x + r.width / 2 - (sb.x + sb.width / 2),
                                                r.y + r.height / 2 - (sb.y + sb.height / 2)) : 0 }; })
    .filter(x => !sb || x.d < 500)
    .sort((a, b) => a.d - b.d);
  const all = eds.map(x => readText(x.e));
  const active = (document.activeElement && document.activeElement.isContentEditable)
      ? readText(document.activeElement) : '';
  return JSON.stringify({text: eds.length ? all[0] : null, all: all, active: active,
                         disabled: send ? !!send.disabled : null});
})()"""


def norm(s: str) -> str:
    return re.sub(r"[\s\u200b\ufeff]+", " ", s or "").strip()


def _birthtime(path: str) -> float:
    """文件创建时间（macOS 有 st_birthtime；不可用时回落 mtime）。"""
    try:
        st = os.stat(path)
    except OSError:
        return 0.0
    return float(getattr(st, "st_birthtime", 0) or getattr(st, "st_ctime", 0) or st.st_mtime)


def _tail_lines(path: str, max_bytes: int = 512 * 1024):
    """读文件尾部并按行切分；顺带返回「全文行数下界」（尾部行数不足时按尾部计）。"""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            f.seek(max(0, size - max_bytes))
            raw = f.read().decode("utf-8", "ignore")
    except OSError:
        return [], 0
    lines = [ln for ln in raw.splitlines() if ln.strip()]
    return lines, len(lines)


def keyword_evidence(path: str, keyword: str):
    """回读校验用证据：本单 user 消息条数 + 最后一次命中距文件尾的行距。

    2026-12-13 加固（对应工单「回读校验」）：
      旧版只用 `keyword in raw` 判送达，撞历史旧句也会判成功（SKILL.md 已记该坑，
      但脚本从未落实）。现在同时给出两个读数，调用方据此判：
        · user_hits：本文本以 user 身份出现的次数；应为 1，≥2 才是真重复投递
        · tail_gap：最后一次命中距文件末尾的行数；≤200 才算落在尾部（新投递）
    """
    lines, total = _tail_lines(path)
    if not lines:
        return {"user_hits": 0, "any_hits": 0, "tail_gap": -1, "total": 0}
    user_hits = any_hits = 0
    last_hit_idx = -1
    for i, ln in enumerate(lines):
        if keyword not in ln:
            continue
        any_hits += 1
        last_hit_idx = i
        try:
            obj = json.loads(ln)
        except Exception:
            obj = None
        if isinstance(obj, dict) and str(obj.get("role") or obj.get("type") or "") == "user":
            user_hits += 1
    tail_gap = (total - 1 - last_hit_idx) if last_hit_idx >= 0 else -1
    return {"user_hits": user_hits, "any_hits": any_hits, "tail_gap": tail_gap, "total": total}


def find_new_jsonl(keyword: str, since: float, timeout: int, preexisting=None):
    """轮询 projects 目录，找 mtime≥since 且含关键词的 jsonl（内容增长才重读）。

    preexisting：发送前已存在的 jsonl 路径集合。关键词若落进其中任意一个，
    说明「新建任务」失败、信被塞进了旧会话——按失败处理（散单闸，2026-11-15 三连发后钉）。
    """
    kw_escaped = json.dumps(keyword, ensure_ascii=True)[1:-1]
    deadline = time.time() + timeout
    sizes = {}
    strays = []
    while time.time() < deadline:
        for path in glob.glob(os.path.join(PROJECTS, "*", "*.jsonl")):
            try:
                mt = os.path.getmtime(path)
            except OSError:
                continue
            if mt < since - 3:
                continue
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            if sizes.get(path) == size:
                continue
            try:
                with open(path, "rb") as f:
                    f.seek(max(0, size - 512 * 1024))
                    raw = f.read().decode("utf-8", "ignore")
            except OSError:
                continue
            sizes[path] = size
            if keyword in raw or kw_escaped in raw:
                if preexisting and path in preexisting:
                    if path not in strays:
                        strays.append(path)
                    continue
                return path, True
        time.sleep(3)
    return (strays[0] if strays else None), False


def classify_stray(path: str, keyword: str, t_start: float, pre_birth: dict):
    """把一个「落在 preexisting 里的命中」分类（2026-12-13 散单闸误报修复的核心判别）。

    返回 (kind, ev, bt)：
      kind == "delayed" —— 首次点击「新建任务」后延迟约 60s 才建出的**新会话**，
                          它落盘晚于 t_start，但因为在快照之后才被 glob 到而被误当旧会话。
                          判据：创建时间距派单开始 ≤240s + 本单 user 消息 ≥1 条 +
                          命中在尾部（尾距 ≤200 行）。user_hits ≥2 时另告警「真重复投递」。
      kind == "stray"   —— 真正落进旧会话（新建任务失败），必须 exit 7。
    """
    bt = pre_birth.get(path) or _birthtime(path)
    ev = keyword_evidence(path, keyword)
    fresh = bt >= (t_start - 240)
    has_user = ev["user_hits"] >= 1
    in_tail = 0 <= ev["tail_gap"] <= 200
    return ("delayed" if (fresh and has_user and in_tail) else "stray"), ev, bt


def jsonl_workspace(path: str):
    """从会话 jsonl 里取真实工作区路径（对端 project context 的 Workspace Folder）。"""
    try:
        with open(path, "rb") as f:
            raw = f.read(1024 * 1024).decode("utf-8", "ignore")
    except OSError:
        return None
    m = re.search(r"Workspace Folder:\s*([^\n\"\\\\]+)", raw)
    return m.group(1).strip() if m else None


# ────────────────────────── 子命令 ──────────────────────────

def cmd_status():
    print("【WorkBuddy Dispatch · 状态】")
    ok = cdp_alive()
    print("  CDP %s : %s" % (CDP_BASE, "✓ WorkBuddy" if ok else "✗ 不可用"))
    if ok:
        c = Cdp()
        st = json.loads(c.eval(js_composer_state()))
        print("  composer: %s" % ("✓" if st.get("composer") else "✗"))
        snd = st.get("send")
        if not snd:
            print("  发送键: 缺失（当前对话在跑/该对话无发送键，派单时注入后会自动出现，缺失即走回车兜底）")
        else:
            print("  发送键: %s" % ("可用" if not snd["disabled"] else "disabled（空框正常，注入后自动解锁）"))
        if st.get("stop"):
            print("  当前对话: 在跑（stop=true）⇒ 新建任务可能延迟建出，勿在 60–90s 内重派")
        else:
            print("  当前对话: 空闲")
    pids = app_main_pids()
    if pids:
        print("  App 主进程: %s" % ",".join(pids))
    elif not ok:
        # 只在 CDP 不通时才有诊断价值；CDP 通还报「无进程」是自相矛盾的假读数（2026-12-13 修）
        print("  App 主进程: 无 / 查不到（以 CDP 探活为准）")
    return 0 if ok else 2


def cmd_spaces():
    if not ensure_cdp(auto_restart=False):
        print("✗ CDP 不可用（%s）。先跑一次 send 会自动重启，或手动带 9226 启动。" % CDP_BASE)
        return 2
    c = Cdp()
    if not ensure_sidebar(c):
        print("✗ 侧栏无法展开（layout-window-frame__nav 仍收起），拒绝盲派。请人工展开侧栏后重试。")
        return 3
    items = json.loads(c.eval(JS_SPACES))
    print("【空间列表】%d 个" % len(items))
    for it in items:
        print("  · %s%s%s" % (it["name"], "" if it["expanded"] else "（折叠）",
                              "" if it["btn"] else "（无新建按钮）"))
    return 0


def cmd_send(a):
    text = a.text.strip()
    if bool(a.space) == bool(a.conversation):
        print("✗ --space 与 --conversation 必须二选一（指定空间新建 / 指定对话直投）")
        return 4
    fp = os.path.abspath(os.path.expanduser(a.file))
    if not os.path.isfile(fp):
        print("✗ 委托单不存在：%s" % fp)
        return 4
    if fp not in text:
        text = text + "\n委托单：%s" % fp
    if len(text) > MAX_TEXT:
        print("✗ 指令 %d 字 > %d 字上限（坑 A：composer 会截断）。请用短指令 + --file。" % (len(text), MAX_TEXT))
        return 7

    print("【WorkBuddy UI 派单】")
    t_start = time.time()
    if not cdp_alive():
        if not ensure_cdp(auto_restart=not a.no_restart):
            print("✗ CDP %s 不可用 / 重启失败" % CDP_BASE)
            return 2
    print("  ✓ CDP %s · WorkBuddy" % CDP_BASE)
    c = Cdp()

    # 2026-12-20 根修①：派单前确保侧栏展开（收起时找不到空间＝错投高发态）
    if not ensure_sidebar(c):
        print("✗ 侧栏无法展开（layout-window-frame__nav 仍收起），拒绝盲派。")
        return 3
    print("  ✓ 侧栏已展开可见")
    # ★ 散单闸基准必须在「点新建任务/进目标对话之前」取（2026-12-13 修）
    #   旧版把快照放在发送之后，此时若「新建任务」延迟 60 秒建出的新会话已经落盘，
    #   它会被当成 preexisting ⇒ 关键词命中 ⇒ 误报「落进旧会话」exit 7，触发无谓重派。
    preexisting = set(glob.glob(os.path.join(PROJECTS, "*", "*.jsonl")))
    pre_birth = {p: _birthtime(p) for p in preexisting}
    print("  · 散单闸基准：%d 个既有会话（已快照，先于新建任务）" % len(preexisting))

    if a.conversation:
        # 2026-12-20 根修②：指定对话ID直投（v2：SPA 拦截 location.href 直跳，改走侧栏条目点击）
        conv = a.conversation
        # 从 WB 库反查会话标题（侧栏条目文本=标题）
        try:
            import sqlite3
            db = sqlite3.connect(str(HOME_WB_DB))
            row = db.execute("SELECT coalesce(title,'') FROM sessions WHERE id=?", (conv,)).fetchone()
            db.close()
            title = (row[0] if row else "").strip()
        except Exception as e:
            title = ""
        if not title:
            print("✗ 会话 %s 在 WB 库查不到标题，无法定位侧栏条目。" % conv[:8])
            return 3
        js_item = r"""(() => {
  const want = %s;
  const one = s => (s || '').replace(/\s+/g, ' ').trim();
  const nav = document.querySelector('.layout-window-frame__nav') || document.body;
  const els = [...nav.querySelectorAll('div,span,a,button')].filter(e => {
    const t = one(e.innerText);
    if (t !== want && !want.startsWith(t.slice(0,12)) && !t.startsWith(want.slice(0,12))) return false;
    const r = e.getBoundingClientRect();
    return r.width > 0 && e.querySelectorAll('*').length <= 6;
  });
  if (!els.length) return JSON.stringify({found:false});
  els.sort((a,b) => a.querySelectorAll('*').length - b.querySelectorAll('*').length);
  const e = els[0];
  e.scrollIntoView({block:'center'});
  const r = e.getBoundingClientRect();
  return JSON.stringify({found:true, x:Math.round(r.x+r.width/2), y:Math.round(r.y+r.height/2)});
})()""" % json.dumps(title, ensure_ascii=False)
        pos = json.loads(c.eval(js_item))
        if not pos.get("found"):
            print("✗ 侧栏未找到会话条目「%s」（可能未在最近列表，先在 App 里打开过一次）。" % title[:30])
            return 3
        c.click(pos["x"], pos["y"])
        c.sleep(2500)
        print("  ✓ 已点击侧栏条目「%s」进入目标对话 %s" % (title[:24], conv[:8]))
    else:
        # ① 定位空间 → 新建任务
        info = json.loads(c.eval(js_find_section(a.space)))
        if not info.get("found"):
            print("✗ 空间「%s」未找到。用 `spaces` 查看现有空间。" % a.space)
            return 3
        print("  · 空间「%s」%s" % (info["name"], "（精确匹配）" if info.get("exact") else "（模糊匹配）"))
        if not info.get("expanded"):
            if info.get("header"):
                c.click(info["header"]["x"], info["header"]["y"])
                c.sleep(900)
            info = json.loads(c.eval(js_find_section(a.space)))
        btn = info.get("btn")
        if not btn or btn.get("w", 0) <= 0:
            print("✗ 空间「%s」的「新建任务」按钮不可见/不可点" % a.space)
            return 3
        c.click(btn["x"], btn["y"])
        print("  ✓ 已点击「新建任务」(%d,%d)" % (btn["x"], btn["y"]))

    # ② 等新对话就绪（2026-12-13 修：就绪判据只看 composer，不再强制要求发送键）
    #   旧版要求 composer AND send 同时存在 → 发送键短暂缺失即 exit 4 ⇒ 触发重派 ⇒ 散单。
    #   send 的三种状态（缺失/disabled 空框正常/可用）只作提示，缺键走回车兜底（步骤④）。
    st = {}
    for _ in range(30):
        c.sleep(700)
        st = json.loads(c.eval(js_composer_state()))
        if st.get("composer"):
            break
    if not st.get("composer"):
        print("✗ 新对话 composer 未就绪：%s" % json.dumps(st, ensure_ascii=False)[:300])
        print("  ⇒ 首次点击后可能延迟建出会话（约 60s）。**不要立刻重派**：先数会话总数是否 +1，")
        print("     再看是否已有含本单关键词的新 jsonl；确认没建出来再重派。")
        return 4
    send_state = st.get("send")
    send_desc = ("缺失（走回车兜底）" if not send_state
                 else ("可用" if not send_state.get("disabled") else "disabled（空框正常，注入后自动解锁）"))
    pickers = " | ".join(st.get("pickers") or [])
    print("  ✓ 新对话 composer 就绪 · 发送键：%s" % send_desc)
    print("    空间选择器：%s" % (pickers or "（未取到，靠 jsonl 落点校验）"))
    if pickers and norm(a.space) and norm(a.space) not in norm(pickers):
        print("  ⚠ 空间选择器未包含目标空间名，落点以 jsonl 目录校验为准（不阻断）")

    if a.dry_run:
        print("  · --dry-run：已停在注入前")
        return 0

    # ③ 注入（Input.insertText：走真实输入管线，Slate 状态才会登记；execCommand 会绕过状态机）
    r = json.loads(c.eval(js_focus_clear()))
    if not r.get("ok"):
        print("✗ 聚焦 composer 失败：%s" % json.dumps(r, ensure_ascii=False))
        return 4
    got = ""
    for attempt in range(3):
        c.insert_text(text)
        c.sleep(800)
        rd = json.loads(c.eval(js_read_composer()))
        cands = [rd.get("text") or "", rd.get("active") or ""] + list(rd.get("all") or [])
        got = next((x for x in cands if x and norm(x)), "")
        if any(norm(x) == norm(text) for x in cands if x):
            got = text
            break
        # 兜底：真实鼠标点一次 composer 中心再注入（JS focus 有时被 React 抢走）
        try:
            box = json.loads(c.eval(js_composer_state()))
            comp = box.get("composer") or {}
            if comp.get("x"):
                c.run([{"op": "click", "x": comp["x"], "y": comp["y"]}])
                c.sleep(400)
                c.eval(js_focus_clear())
        except Exception:
            pass
    if norm(got) != norm(text):
        print("✗ 注入回读不一致（疑似截断/排版差异）")
        print("   期望 %d 字：%s" % (len(norm(text)), norm(text)[:100]))
        print("   实得 %d 字：%s" % (len(norm(got)), norm(got)[:100]))
        return 4
    print("  ✓ 已注入 %d 字（含委托单绝对路径）" % len(text))

    # ④ 发送键门控（Input.insertText 正常会直接解锁；未解锁则回车兜底）
    state = json.loads(c.eval(js_read_composer()))
    unlocked = state.get("disabled") is False
    print("  %s 发送键%s" % ("✓" if unlocked else "!", "已解锁" if unlocked else "仍 disabled/缺失，走回车兜底"))

    # ⑤ 发送
    t_send = time.time()
    sent = False
    if unlocked:
        st2 = json.loads(c.eval(js_composer_state()))
        if st2.get("send"):
            c.click(st2["send"]["x"], st2["send"]["y"])
            sent = True
            print("  ✓ 已点击发送")
    if not sent:
        c.key("Enter", "Enter", 13, text="\r")
        print("  ✓ 已发送 CDP 真回车（vk=13）")
    for _ in range(8):
        c.sleep(700)
        s2 = json.loads(c.eval(js_composer_state()))
        if s2.get("stop"):
            print("  ✓ 对端已开跑（检测到停止键）")
            break
        if not norm((s2.get("composer") or {}).get("text", "")):
            break
    # 点了发送但输入框没清空 ⇒ 回车兜底
    s3 = json.loads(c.eval(js_composer_state()))
    if norm((s3.get("composer") or {}).get("text", "")) and not s3.get("stop"):
        c.key("Enter", "Enter", 13, text="\r")
        print("  ✓ 发送键未生效，已改发 CDP 真回车")
        c.sleep(1200)

    # ⑥ jsonl 落点校验（含回读校验：命中条数 + 尾部行距）
    keyword = os.path.basename(fp)
    if a.conversation:
        # 2026-12-20 根修②配套：指定对话直投的落点校验＝目标 <id>.jsonl 增长且含关键词
        print("  · 等待目标对话 jsonl 命中（%s.jsonl 含「%s」，上限 %ds）…" % (a.conversation[:8], keyword, a.timeout))
        tpath = None
        kw_esc = json.dumps(keyword, ensure_ascii=True)[1:-1]
        deadline = time.time() + a.timeout
        while time.time() < deadline and not tpath:
            for p in glob.glob(os.path.join(PROJECTS, "*", a.conversation + ".jsonl")):
                try:
                    if os.path.getmtime(p) < t_send - 3:
                        continue
                    with open(p, "rb") as f:
                        f.seek(max(0, os.path.getsize(p) - 512 * 1024))
                        raw = f.read().decode("utf-8", "ignore")
                except OSError:
                    continue
                if keyword in raw or kw_esc in raw:
                    tpath = p
                    break
            if not tpath:
                time.sleep(3)
        if not tpath:
            print("  ⚠ 超时未确认目标 jsonl 命中（已发出，可能仍在排队）⇒ 稍后 grep %s" % keyword)
            return 6
        ev = keyword_evidence(tpath, keyword)
        print("  ✓ 目标 jsonl 命中：%s" % tpath)
        print("  ✓ 关键词命中：%s（本单 user 消息 %d 条｜尾距 %d 行 / 共 %d 行）"
              % (keyword, ev["user_hits"], ev["tail_gap"], ev["total"]))
        if ev["user_hits"] == 0:
            print("  ⚠ 命中未落在 user 消息角色上 ⇒ 换词重查")
        if ev["tail_gap"] > 200:
            print("  ⚠ 命中行远离文件末尾（尾距 %d 行）⇒ 送达证据不足" % ev["tail_gap"])
        return 0
    print("  · 等待 jsonl 落盘（关键词：%s，上限 %ds）…" % (keyword, a.timeout))
    path, hit = find_new_jsonl(keyword, t_send, a.timeout, preexisting)
    if path and path in preexisting:
        # 旧版这里一律判「落进旧会话」。2026-12-13 修：先分流「延迟建出的新会话」。
        kind, ev, bt = classify_stray(path, keyword, t_start, pre_birth)
        if kind == "delayed":
            print("  ✓ 判定为「延迟建出的新会话」（非散单）：创建于 %s，本单 user 消息 %d 条，"
                  "尾距 %d 行" % (time.strftime("%H:%M:%S", time.localtime(bt)),
                                 ev["user_hits"], ev["tail_gap"]))
            if ev["user_hits"] >= 2:
                print("  ⚠ 本单 user 消息 ≥2 条 ⇒ 真重复投递，须补发「同一份只做一遍」并核旧落点")
                return 8
            print("  ⇒ 已送达且已开工，散单闸误报已销账，勿重派")
            return 0
        print("  ✗ 散单闸拦截：关键词落进旧会话（新建任务失败）：%s" % path)
        print("     创建时间 %s（早于本次派单）｜本单 user 消息 %d 条｜尾距 %d 行"
              % (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(bt)), ev["user_hits"], ev["tail_gap"]))
        print("  ⇒ 请勿采信本单已投递；先修复界面（重启 App）再重派")
        return 7
    if not path:
        print("  ⚠ 超时未确认（已发出，可能仍在排队）")
        print("  ⇒ busy_inject_unconfirmed：请稍后 grep %s" % keyword)
        return 6
    sid = os.path.basename(path)[:-6]
    proj = os.path.basename(os.path.dirname(path))
    ev = keyword_evidence(path, keyword)
    print("  ✓ jsonl 落盘：%s" % path)
    print("  ✓ 关键词命中：%s（本单 user 消息 %d 条｜尾距 %d 行 / 共 %d 行）"
          % (keyword, ev["user_hits"], ev["tail_gap"], ev["total"]))
    if ev["user_hits"] >= 2:
        print("  ⚠ 本单 user 消息 ≥2 条 ⇒ 真重复投递，须补发「同一份只做一遍」")
    elif ev["user_hits"] == 0:
        print("  ⚠ 命中未落在 user 消息角色上（可能撞到工具输出里的同名字符串）⇒ 换词重查")
    if ev["tail_gap"] > 200:
        print("  ⚠ 命中行远离文件末尾（尾距 %d 行）⇒ 疑似撞历史旧句，本次送达证据不足" % ev["tail_gap"])
    print("  sid = %s" % sid)
    print("  空间目录 = %s" % proj)
    ws = jsonl_workspace(path)
    if ws:
        print("  工作区路径 = %s" % ws)
    if norm(a.space) and norm(a.space) not in proj:
        print("  ⚠ 落点目录与空间名不一致（请人工确认是否落在目标空间）")
    # ⑦ 双落点检查（2026-11-27 实发漏报）：同文先落进当时打开的旧对话、半分钟后又落进新对话，
    #    上面的散单闸只看第一个命中就判成功。这里把「派单开始前已存在、发送后被写过」的会话再扫一遍。
    kw_escaped = json.dumps(keyword, ensure_ascii=True)[1:-1]
    strays = []
    for p in preexisting:
        try:
            if os.path.getmtime(p) < t_send - 3:
                continue
            with open(p, "rb") as f:
                f.seek(max(0, os.path.getsize(p) - 512 * 1024))
                raw = f.read().decode("utf-8", "ignore")
        except OSError:
            continue
        if keyword in raw or kw_escaped in raw:
            # 回读校验：只认「本单 user 消息 ≥1 且靠近尾部」的命中，排除撞历史旧句
            pv = keyword_evidence(p, keyword)
            if pv["user_hits"] >= 1 and 0 <= pv["tail_gap"] <= 200:
                strays.append(os.path.basename(p)[:-6][:8])
    if strays:
        print("  ⚠ 同一份派单也落进了旧对话：%s" % "、".join(strays))
        print("  ⇒ 退出码 8 = 新对话已送达，但旧对话也收到了同一份。必须马上给旧对话发作废声明（--session 指明），并核它有没有开跑。")
        return 8
    return 0


def main():
    ap = argparse.ArgumentParser(description="WorkBuddy UI 派单一键脚本（CDP 9226）")
    sub = ap.add_subparsers(dest="cmd")

    sub.add_parser("status", help="CDP/界面状态")
    sub.add_parser("spaces", help="列出侧栏空间")

    sp = sub.add_parser("send", help="在指定空间新建对话并派单，或直投指定对话（--conversation）")
    sp.add_argument("text", help="短指令（≤1200 字，建议只写任务要点）")
    sp.add_argument("--space", default="", help="空间名（侧栏分组头部文本）；与 --conversation 二选一")
    sp.add_argument("--conversation", default="", help="目标对话ID（直投既有对话，2026-12-20 根修②）；与 --space 二选一")
    sp.add_argument("--file", required=True, help="委托单绝对路径（自动追加进指令）")
    sp.add_argument("--timeout", type=int, default=150, help="等待 jsonl 落盘秒数（默认 150）")
    sp.add_argument("--no-restart", action="store_true", help="CDP 不通时不自动重启 App")
    sp.add_argument("--dry-run", action="store_true", help="只到注入前，不发消息")

    a = ap.parse_args()
    if a.cmd == "status":
        return cmd_status()
    if a.cmd == "spaces":
        return cmd_spaces()
    if a.cmd == "send":
        return cmd_send(a)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
