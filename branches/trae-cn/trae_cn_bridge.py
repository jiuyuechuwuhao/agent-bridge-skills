#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
trae_cn_bridge.py —— Agent Bridge · 分支：Trae CN（由 TraeWork CN 更名）

Agent Bridge 约定接口：status | sessions | read | send | progress | selftest
复用 qoder-cn 的 CDP 骨架（同为 VS Code/Electron 系）。

⚠ 诚实边界（2026-10-18 实测复核）：
  · 会话记录库 ModularData/ai-agent/database.db 仍是【加密的】（非 SQLite 明文）
    ⇒ 桥【读不到对话正文】。所有"送达/执行/完成"判据都是【旁证】：
       ① renderer.log 的结构化事件（MetadataHandler / PlanItemHandler /
          AssistantMainBadge / DoneHandler）
       ② 产物文件落盘（最硬，可选 --file/--expect 校验）
       ③ DB/WAL 的 size+mtime、会话快照 mtime（弱旁证，仅作参考）
  · 投递走 CDP(9222)：div.chat-input-v2-input-box-editable + button.chat-input-v2-send-button
    必须带 --remote-debugging-port=9222 启动；未开时 send 返回 exit 2
  · 当前版本（Trae CN 3.4.3 / 2026-10-18）的 agent 命令【直接在宿主 macOS 执行】，
    vm/ 目录为 0B，未观察到隔离 VM；它能读写宿主文件、访问 ~/.agents 与 App Support。
  · 窗口关闭时 /json 里会残留无法响应的 page target；桥会逐个短超时探测并自动激活窗口。

退出码：0 已确认送达（旁证）/ 2 CDP 未开 / 3 未定位会话 / 4 未找到输入框 /
        5 发送按钮不可用 / 6 未能确认送达（旁证缺失，可能排队）
"""
import argparse
import base64
import glob
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request

HOME = os.path.expanduser("~")
APP = "/Applications/Trae CN.app"
BUNDLE_ID = "cn.trae.app"
SUPPORT = f"{HOME}/Library/Application Support/Trae CN"
MODULAR = f"{SUPPORT}/ModularData/ai-agent"
CDP = "http://127.0.0.1:9222"
STATE_FILE = f"{HOME}/.hermes/cache/agent-bridge-progress-trae-cn.json"

HEX24 = r"[0-9a-f]{24}"
RE_TS = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}\+\d{2}:\d{2})")
RE_SESSION_ANY = re.compile(r"(?:session_?id|chat_session_id|sessionId|targetSessionId|eventSessionId|currentSessionId)[\"']?\s*[:=]\s*[\"']?(" + HEX24 + ")", re.I)
RE_SAVED_ROUTE = re.compile(r"savedRoute\\?\"?\s*:\s*\\?\"/session/(" + HEX24 + ")")
RE_METADATA = re.compile(r"\[MetadataHandler\] received metadata\s+(\{)")
RE_DONE = re.compile(r"\[DoneHandler\] Stream done event received\s+(\{)")
RE_PLAN = re.compile(r"\[PlanItemHandler\] New plan item created\s+(\{)")
RE_BADGE = re.compile(r"received plan_item_enqueued for assistant badge\s+(\{)")
RE_STATUS = re.compile(r"\[SessionStatusTrace\] Session status changed:\s+(\{)")


def _jsonish(line, regex):
    """从一行日志里截出首个 {...} 并尽量解析成 dict（失败返回 {}）。"""
    m = regex.search(line)
    if not m:
        return {}
    s = line[m.start(1):]
    depth = 0
    in_str = False
    esc = False
    for i, ch in enumerate(s):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(s[: i + 1])
                except Exception:
                    return {}
    return {}


def _fnum(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


# ───────────────────────── CDP 基础 ─────────────────────────

def cdp_version():
    try:
        with urllib.request.urlopen(f"{CDP}/json/version", timeout=3) as r:
            if r.status != 200:
                return {}
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return {}


def cdp_alive() -> bool:
    return bool(cdp_version())


def cdp_is_trae() -> bool:
    ua = (cdp_version() or {}).get("User-Agent", "")
    return ("TraeCN" in ua) or ("Trae CN" in ua)


def cdp_targets():
    try:
        with urllib.request.urlopen(f"{CDP}/json", timeout=5) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception:
        return []


def _target_rank(t):
    url = (t.get("url") or "")
    title = (t.get("title") or "")
    if "solo-lite" in url:
        return 0
    if title == "Agent":
        return 1
    if url and "floatingButton" not in url:
        return 2
    return 9


def _ws_cmd(ws_url: str, method: str, params: dict, timeout: int) -> dict:
    """单次 WebSocket CDP 调用；失败抛异常，由上层换 target。"""
    m = re.match(r"ws://([^:/]+):(\d+)(/.*)", ws_url)
    if not m:
        raise RuntimeError("BAD_WS")
    host, port, path = m.group(1), int(m.group(2)), m.group(3)

    def handshake(sock):
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += sock.recv(4096)
        return sock

    def send_frame(sock, payload: bytes):
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += n.to_bytes(2, "big")
        else:
            header.append(0x80 | 127)
            header += n.to_bytes(8, "big")
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        sock.sendall(bytes(header) + masked)

    def recv_frame(sock):
        def rd(n):
            b = b""
            while len(b) < n:
                c = sock.recv(n - len(b))
                if not c:
                    raise EOFError
                b += c
            return b
        h = rd(2)
        op = h[0] & 0x0F
        ln = h[1] & 0x7F
        if ln == 126:
            ln = int.from_bytes(rd(2), "big")
        elif ln == 127:
            ln = int.from_bytes(rd(8), "big")
        payload = rd(ln)
        if op == 0x9:  # ping → 用 pong 回（极少见，兜底）
            return None
        return payload

    s = socket.create_connection((host, port), timeout=timeout)
    try:
        handshake(s)
        msg = json.dumps({"id": 1, "method": method, "params": params})
        send_frame(s, msg.encode())
        deadline = time.time() + timeout
        while time.time() < deadline:
            data = recv_frame(s)
            if data is None:
                continue
            j = json.loads(data.decode("utf-8", "replace"))
            if j.get("id") == 1:
                return j
        raise TimeoutError("no response")
    finally:
        try:
            s.close()
        except Exception:
            pass


def _ws_eval(ws_url: str, expr: str, timeout: int) -> str:
    """单次 WebSocket Runtime.evaluate；失败抛异常，由上层换 target。"""
    j = _ws_cmd(ws_url, "Runtime.evaluate",
                {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout)
    r = j.get("result", {}).get("result", {})
    return str(r.get("value", r.get("description", "NO_VALUE")))


def cdp_run_js(expr: str, timeout: int = 20) -> str:
    """在 Trae 页面上跑 JS。逐个探测 page target，跳过已死/无响应的窗口。"""
    ts = [t for t in cdp_targets()
          if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
          and "floatingButton" not in (t.get("url") or "")]
    if not ts:
        return "NO_TARGET"
    ts.sort(key=_target_rank)
    errors = []
    for t in ts[:4]:
        try:
            return _ws_eval(t["webSocketDebuggerUrl"], expr, min(timeout, 12))
        except Exception as e:
            errors.append(f"{t.get('title') or t.get('url') or '?'}: {e}")
    return "NO_TARGET" if not errors else "CDP_ERR:" + " | ".join(errors)[:300]


def cdp_cmd(method: str, params: dict, timeout: int = 10) -> dict:
    """在 Trae 页面 target 上执行任意 CDP 方法（逐个 target 兜底）。"""
    ts = [t for t in cdp_targets()
          if t.get("type") == "page" and t.get("webSocketDebuggerUrl")
          and "floatingButton" not in (t.get("url") or "")]
    ts.sort(key=_target_rank)
    for t in ts[:4]:
        try:
            return _ws_cmd(t["webSocketDebuggerUrl"], method, params, min(timeout, 12))
        except Exception:
            continue
    return {}


def cdp_page_info():
    r = cdp_run_js("JSON.stringify({title:document.title,href:location.href})", timeout=8)
    if r.startswith("CDP_ERR") or r in ("NO_TARGET", "NO_RESULT"):
        return {}
    try:
        return json.loads(r)
    except Exception:
        return {}


# ───────────────────────── 日志 / 会话读通道 ─────────────────────────

def latest_log_dir() -> str:
    d = f"{SUPPORT}/logs"
    if not os.path.isdir(d):
        return ""
    cands = sorted([os.path.join(d, x) for x in os.listdir(d)
                    if os.path.isdir(os.path.join(d, x)) and re.match(r"\d{8}T\d{6}", x)],
                   key=lambda p: os.path.getmtime(p))
    return cands[-1] if cands else ""


def renderer_logs():
    """所有 window*/renderer.log，按 mtime 倒序（活跃窗口在前）。"""
    hits = glob.glob(f"{SUPPORT}/logs/*/window*/renderer.log")
    hits = [p for p in hits if os.path.exists(p)]
    return sorted(hits, key=lambda p: os.path.getmtime(p), reverse=True)


def renderer_log() -> str:
    """当前活跃窗口的 renderer.log（旧版写死 window1，已修）。"""
    hits = renderer_logs()
    return hits[0] if hits else ""


def _read_tail(p: str, nbytes: int = 1_000_000) -> str:
    if not p or not os.path.exists(p):
        return ""
    size = os.path.getsize(p)
    with open(p, encoding="utf-8", errors="replace") as f:
        if size > nbytes:
            f.seek(size - nbytes)
            first = f.readline()          # 丢掉半行
        return f.read()


def _read_from(p: str, offset: int):
    if not p or not os.path.exists(p):
        return "", offset
    size = os.path.getsize(p)
    if offset < 0 or offset > size:
        offset = 0
    with open(p, encoding="utf-8", errors="replace") as f:
        f.seek(offset)
        return f.read(), size


def parse_line(line: str):
    """把一行 renderer.log 解析成结构化旁证事件。"""
    ts_m = RE_TS.match(line)
    ts = ts_m.group(1) if ts_m else ""
    sid_m = RE_SESSION_ANY.search(line)
    sid = sid_m.group(1) if sid_m else ""

    if "[MetadataHandler] received metadata" in line:
        d = _jsonish(line, RE_METADATA)
        return {"kind": "message", "ts": ts, "session": d.get("sessionId") or sid,
                "message_id": d.get("message_id", ""), "turn_id": d.get("turn_id", ""),
                "reply_to": d.get("reply_to_message_id", ""),
                "index": d.get("message_index"), "status": d.get("status", "")}
    if "[DoneHandler] Stream done event received" in line:
        d = _jsonish(line, RE_DONE)
        return {"kind": "done", "ts": ts, "session": d.get("sessionId") or sid,
                "status": d.get("status", ""), "agent_message_id": d.get("agentMessageId", "")}
    if "[PlanItemHandler] New plan item created" in line:
        d = _jsonish(line, RE_PLAN)
        return {"kind": "plan", "ts": ts, "session": d.get("sessionId") or sid,
                "plan_item_id": d.get("planItemId", ""), "tool": d.get("toolCallName", "")}
    if "received plan_item_enqueued for assistant badge" in line:
        d = _jsonish(line, RE_BADGE)
        return {"kind": "tool", "ts": ts,
                "session": d.get("eventSessionId") or d.get("currentSessionId") or sid,
                "plan_item_id": d.get("planItemId", ""), "tool": d.get("toolCallName", "")}
    if "[SessionStatusTrace] Session status changed" in line:
        d = _jsonish(line, RE_STATUS)
        return {"kind": "status", "ts": ts, "session": d.get("sessionId") or sid,
                "source": d.get("source", ""), "prev": d.get("prevStatus"),
                "next": d.get("nextStatus")}
    if "savedRoute" in line and RE_SAVED_ROUTE.search(line):
        return {"kind": "session", "ts": ts, "session": RE_SAVED_ROUTE.search(line).group(1)}
    if sid and ("[MessageInput]" in line or "[BrowserUse]" in line):
        return {"kind": "session", "ts": ts, "session": sid}
    low = line.lower()
    if "[error]" in low and ("stream" in low or "agent" in low or "chat" in low):
        if "reposervice" in low or "git token" in low:
            return None       # 仓库/令牌噪音，不属于回合事件
        return {"kind": "error", "ts": ts, "session": sid, "text": line[:220]}
    return None


def events_from_text(text: str, limit: int = 0):
    out = []
    for ln in text.splitlines():
        ev = parse_line(ln)
        if ev:
            out.append(ev)
    return out[-limit:] if limit else out


def scan_events(p: str, offset: int = 0):
    text, size = _read_from(p, offset)
    return events_from_text(text), size


def scan_tail_events(p: str, nbytes: int = 1_500_000):
    return events_from_text(_read_tail(p, nbytes))


def session_from_events(events):
    for ev in reversed(events):
        if ev.get("session"):
            return ev["session"]
    return ""


def active_session() -> str:
    p = renderer_log()
    if not p:
        return ""
    evs = scan_tail_events(p, 2_000_000)
    return session_from_events(evs)


def turn_state(p: str = ""):
    """返回当前回合状态（基于日志旁证，不读正文）。"""
    p = p or renderer_log()
    evs = scan_tail_events(p, 2_000_000) if p else []
    sid = session_from_events(evs)
    same = [e for e in evs if not sid or e.get("session") in ("", sid)]
    last_status = next((e for e in reversed(same) if e["kind"] == "status"), None)
    last_msg = next((e for e in reversed(same) if e["kind"] == "message"), None)
    last_done = next((e for e in reversed(same) if e["kind"] == "done"), None)
    busy = False
    if last_status:
        busy = (last_status.get("next") == 3)
    elif last_msg and last_done:
        busy = last_msg["ts"] > last_done["ts"]
    elif last_msg and not last_done:
        busy = True
    return {"busy": busy, "last_message": last_msg, "last_done": last_done,
            "last_status": last_status, "session": session_from_events(evs)}


def chat_events(limit: int = 20):
    """兼容旧接口：返回 (ts, sid, kind) 列表 + 日志路径。"""
    p = renderer_log()
    evs = scan_tail_events(p, 1_500_000) if p else []
    rows = [(e.get("ts", ""), e.get("session", ""), e.get("kind", "")) for e in evs]
    return rows[-limit:], p


def db_stats():
    out = {}
    for name in ("database.db", "database.db-wal"):
        p = os.path.join(MODULAR, name)
        try:
            st = os.stat(p)
            out[name] = {"size": st.st_size, "mtime": st.st_mtime}
        except Exception:
            out[name] = {"size": 0, "mtime": 0}
    return out


def db_is_encrypted():
    p = os.path.join(MODULAR, "database.db")
    try:
        with open(p, "rb") as f:
            head = f.read(16)
        return not head.startswith(b"SQLite format 3")
    except Exception:
        return None


def snapshot_info(sid: str = ""):
    root = os.path.join(MODULAR, "snapshot")
    if not os.path.isdir(root):
        return {}
    dirs = [os.path.join(root, d) for d in os.listdir(root)
            if os.path.isdir(os.path.join(root, d))]
    if sid:
        cand = [d for d in dirs if os.path.basename(d) == sid]
        dirs = cand or dirs
    if not dirs:
        return {}
    latest = max(dirs, key=lambda p: os.path.getmtime(p))
    head = ""
    ref = os.path.join(latest, "v2", ".git", "refs", "heads", "main")
    try:
        with open(ref, encoding="utf-8") as f:
            head = f.read().strip()
    except Exception:
        try:
            r = subprocess.run(["git", "-C", os.path.join(latest, "v2"), "rev-parse", "HEAD"],
                               capture_output=True, text=True, timeout=5)
            head = r.stdout.strip()
        except Exception:
            pass
    return {"path": latest, "mtime": os.path.getmtime(latest), "head": head,
            "count": len(dirs)}


def file_fingerprint(path: str, hash_limit: int = 20 * 1024 * 1024):
    if not path:
        return {}
    p = os.path.abspath(os.path.expanduser(path))
    try:
        st = os.stat(p)
    except Exception:
        return {"path": p, "exists": False}
    fp = {"path": p, "exists": True, "size": st.st_size, "mtime": st.st_mtime}
    if st.st_size <= hash_limit:
        h = hashlib.sha256()
        try:
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            fp["sha256"] = h.hexdigest()
        except Exception:
            pass
    return fp


def check_file(path: str, expect: str = ""):
    fp = file_fingerprint(path)
    if not fp.get("exists"):
        return fp, False, "未落盘"
    if not expect:
        return fp, True, "已落盘"
    try:
        with open(fp["path"], encoding="utf-8", errors="replace") as f:
            body = f.read(4 * 1024 * 1024)
    except Exception as e:
        return fp, False, f"读取失败：{e}"
    ok = expect in body
    return fp, ok, ("内容含期望串" if ok else "内容不含期望串")


def vm_info():
    vm = os.path.join(MODULAR, "vm")
    if not os.path.isdir(vm):
        return {"exists": False, "size": ""}
    try:
        r = subprocess.run(["du", "-sh", vm], capture_output=True, text=True, timeout=10)
        size = (r.stdout.split() or ["?"])[0]
    except Exception:
        size = "?"
    return {"exists": True, "size": size}


def app_running() -> bool:
    """pgrep → ps → CDP 三重判据。

    2026-10-18 边界实测：在 Trae 自己的命令环境里 pgrep 对 App 主进程返回空，
    但 ps 能看到；因此不能只信 pgrep。
    """
    try:
        r = subprocess.run(["pgrep", "-f", f"{APP}/Contents/MacOS/Electron"],
                           capture_output=True, text=True, timeout=10)
        if r.stdout.strip():
            return True
    except Exception:
        pass
    try:
        r = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True, timeout=10)
        if f"{APP}/Contents/MacOS/Electron" in r.stdout:
            return True
    except Exception:
        pass
    return cdp_is_trae()


# ───────────────────────── 进度状态 ─────────────────────────

def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state: dict):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)


def _fmt_size(n):
    try:
        n = float(n)
    except Exception:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return (f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}")
        n /= 1024


def _fmt_delta(a, b):
    return f"{_fmt_size(b - a)}（{_fmt_size(a)} → {_fmt_size(b)}）"


def ensure_baseline(log_path: str, offset: int, sid: str, file_path: str = "", expect: str = ""):
    """send 前若还没有 progress 基线，就登记一份；已有则不动（避免吃掉增量）。"""
    st = load_state()
    if st:
        if file_path:
            st["file"] = file_fingerprint(file_path)
            st["expect"] = expect or ""
            st["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            save_state(st)
        return st
    fp = file_fingerprint(file_path) if file_path else {}
    st = {
        "branch": "trae-cn",
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "log": log_path, "offset": offset, "session": sid,
        "wal": db_stats().get("database.db-wal", {}),
        "snapshot": snapshot_info(sid),
        "file": fp if fp.get("path") else {},
        "expect": expect or "",
    }
    save_state(st)
    return st


# ───────────────────────── 命令 ─────────────────────────

def cmd_status(a):
    run = app_running()
    ver = cdp_version()
    alive = bool(ver)
    page = cdp_page_info() if alive else {}
    st = turn_state()
    sid = active_session() or st.get("session") or ""
    print("【Trae CN Bridge · 状态】")
    print(f"  App          : {'✓ 在跑' if run else '✗ 未运行'}  ({APP})")
    ua = ver.get("User-Agent", "")
    print(f"  CDP(9222)    : {'✓ ' + (ua.split('TraeCN/')[-1].split()[0] if 'TraeCN/' in ua else '在') if alive else '✗ 未开（需以 --remote-debugging-port=9222 启动）'}")
    if alive:
        print(f"  可响应页面   : {'✓ ' + page.get('title', '?') if page else '✗ 无（窗口可能已关闭 → open -a 激活，不必重启）'}")
    print(f"  活跃会话     : {sid or '（未从日志抓到）'}")
    if st.get("busy"):
        lm = st.get("last_message") or {}
        print(f"  回合状态     : ⏳ 进行中（自 {lm.get('ts','?')[11:19]}，message_id={lm.get('message_id','?')}）")
    elif st.get("last_done"):
        ld = st["last_done"]
        print(f"  回合状态     : ✓ 空闲（最近完成 {ld.get('ts','?')[11:19]} · DoneHandler {ld.get('status','?')}）")
    else:
        print("  回合状态     : ?（日志中暂无回合事件）")
    rl = renderer_log()
    if rl and os.path.exists(rl):
        age = int(time.time() - os.path.getmtime(rl))
        print(f"  日志         : {rl.replace(HOME, '~')}")
        print(f"                 {_fmt_size(os.path.getsize(rl))} · {age} 秒前写入")
    else:
        print("  日志         : 未找到")
    enc = db_is_encrypted()
    print(f"  记录库       : {'✗ 加密（正文不可读）' if enc else '⚠ 非加密？' if enc is False else '?'} —— 判据=日志事件+产物文件")
    vm = vm_info()
    if vm["exists"] and vm["size"] not in ("0", "0B", "?"):
        print(f"  执行环境     : vm/ 存在（{vm['size']}）")
    else:
        print("  执行环境     : 无隔离 VM（vm/ 0B）· 2026-10-18 实测命令直接在宿主 macOS 执行")
    return 0


def cmd_sessions(a):
    seen = {}
    logs = renderer_logs()[:6]
    for p in logs:
        for ev in scan_tail_events(p, 500_000):
            sid = ev.get("session")
            if not sid:
                continue
            d = seen.setdefault(sid, {"n": 0, "last": "", "message": 0, "plan": 0,
                                      "done": 0, "log": p})
            d["last"] = max(d["last"], ev.get("ts", ""))
            if ev["kind"] in ("session", "status"):
                continue          # 会话列表/状态更新不算活动，避免把侧栏历史全刷出来
            d["n"] += 1
            if ev["kind"] == "message":
                d["message"] += 1
            elif ev["kind"] == "plan":
                d["plan"] += 1
            elif ev["kind"] == "done":
                d["done"] += 1
    active = active_session()
    rows = [(sid, d) for sid, d in seen.items()
            if d["message"] or d["plan"] or d["done"] or sid == active]
    rows.sort(key=lambda kv: kv[1]["last"], reverse=True)
    print(f"【会话（有回合活动的 · {len(rows)} 个 · 扫描 {len(logs)} 个窗口日志）】")
    for sid, d in rows[:20]:
        mark = " ★活跃" if sid == active else ""
        print(f"  {sid}  事件 {d['n']:>4}  受理 {d['message']:>2}  计划 {d['plan']:>2}  完成 {d['done']:>2}  最近 {d['last'][11:19] or d['last']}{mark}")
    if not rows:
        print("  （未抓到；确认 App 正在跑且窗口已打开）")
    print("\n  ⚠ 会话 ID 来自日志旁证；记录库加密，正文不可读。")
    return 0


def cmd_read(a):
    n = a.lines
    p = renderer_log()
    evs = scan_tail_events(p, 1_500_000) if p else []
    evs = [e for e in evs if e["kind"] in ("message", "plan", "tool", "done", "status", "error")]
    print(f"【最近事件（末 {n} 条 · 来自 {p.replace(HOME, '~') if p else '无日志'}）】")
    for e in evs[-n:]:
        t = e.get("ts", "")[11:19]
        sid = (e.get("session") or "")[-6:]
        k = e["kind"]
        if k == "message":
            detail = f"message_id={e.get('message_id','')[-6:]} index={e.get('index')} status={e.get('status')}"
        elif k == "done":
            detail = f"status={e.get('status')} agent={e.get('agent_message_id','')[-6:]}"
        elif k == "plan":
            detail = f"plan={e.get('plan_item_id','')[-6:]} tool={e.get('tool') or '-'}"
        elif k == "tool":
            detail = f"tool={e.get('tool') or '-'} plan={e.get('plan_item_id','')[-6:]}"
        elif k == "status":
            detail = f"{e.get('source')} {e.get('prev')}→{e.get('next')}"
        else:
            detail = e.get("text", "")
        print(f"  {t}  {sid}  {k:<8} {detail}")
    if not evs:
        print("  （无）")
    print("\n  ⚠ 以上是 renderer.log 的结构化【旁证事件】，不是对话正文（记录库加密，正文不可读）。")
    return 0


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


INPUT_SELS_JS = ("['div.chat-input-v2-input-box-editable','.chat-input-v2-input-box-editable',"
                 "'[contenteditable=true]','textarea']")


def _input_state() -> dict:
    """回读输入框：{k: EMPTY|TEXT|NO_INPUT|CDP_ERR..., n, head, tail}。空白已归一。"""
    r = cdp_run_js(
        "(()=>{const sels=" + INPUT_SELS_JS + ";let e=null;"
        "for(const s of sels){e=document.querySelector(s);if(e)break;}"
        "if(!e)return 'NO_INPUT';"
        "const raw=(e.tagName==='TEXTAREA'||e.tagName==='INPUT')?e.value:(e.innerText||e.textContent||'');"
        "const v=(raw||'').replace(/\\s+/g,' ').trim();"
        "return JSON.stringify({k:v?'TEXT':'EMPTY',n:v.length,head:v.slice(0,40),tail:v.slice(-40)});})()",
        timeout=10)
    if r.startswith("CDP_ERR") or r in ("NO_TARGET", "NO_VALUE"):
        return {"k": r, "n": 0, "head": "", "tail": ""}
    try:
        return json.loads(r)
    except Exception:
        return {"k": "BAD_STATE:" + r[:80], "n": 0, "head": "", "tail": ""}


def _focus_and_select() -> str:
    return cdp_run_js(
        "(()=>{const sels=" + INPUT_SELS_JS + ";let e=null;"
        "for(const s of sels){e=document.querySelector(s);if(e)break;}"
        "if(!e)return 'NO_INPUT';e.focus();"
        "const r=document.createRange();r.selectNodeContents(e);"
        "const s=window.getSelection();s.removeAllRanges();s.addRange(r);"
        "return 'FOCUSED';})()", timeout=10)


def _js_clear() -> str:
    return cdp_run_js(
        "(()=>{const sels=" + INPUT_SELS_JS + ";let e=null;"
        "for(const s of sels){e=document.querySelector(s);if(e)break;}"
        "if(!e)return 'NO_INPUT';e.focus();"
        "if(e.tagName==='TEXTAREA'||e.tagName==='INPUT'){e.value='';"
        "e.dispatchEvent(new Event('input',{bubbles:true}));return 'CLEARED';}"
        "document.execCommand('selectAll',false,null);"
        "document.execCommand('delete',false,null);"
        "return 'CLEARED';})()", timeout=10)


def _native_select_all_delete():
    """Lexical 对 execCommand 可能慢/无效时，用 CDP 原生键兜底（Meta+A、Backspace）。"""
    cdp_cmd("Input.dispatchKeyEvent", {
        "type": "keyDown", "modifiers": 4, "key": "a", "code": "KeyA",
        "windowsVirtualKeyCode": 65, "nativeVirtualKeyCode": 0,
        "commands": ["selectAll"]})
    cdp_cmd("Input.dispatchKeyEvent", {
        "type": "keyUp", "modifiers": 4, "key": "a", "code": "KeyA",
        "windowsVirtualKeyCode": 65, "nativeVirtualKeyCode": 0})
    cdp_cmd("Input.dispatchKeyEvent", {
        "type": "keyDown", "key": "Backspace", "code": "Backspace",
        "windowsVirtualKeyCode": 8, "nativeVirtualKeyCode": 51,
        "commands": ["delete"]})
    cdp_cmd("Input.dispatchKeyEvent", {
        "type": "keyUp", "key": "Backspace", "code": "Backspace",
        "windowsVirtualKeyCode": 8, "nativeVirtualKeyCode": 51})


def _clear_input(max_wait=3.0):
    """清空 + 轮询确认。返回 (ok, state_str)。"""
    if _focus_and_select() == "NO_INPUT":
        return False, "NO_INPUT"
    _js_clear()
    st = _input_state()
    end = time.time() + max_wait
    while time.time() < end:
        if st.get("k") == "EMPTY":
            return True, "EMPTY"
        time.sleep(0.3)
        st = _input_state()
    if st.get("k") == "EMPTY":
        return True, "EMPTY"
    _native_select_all_delete()
    end = time.time() + max_wait
    while time.time() < end:
        st = _input_state()
        if st.get("k") == "EMPTY":
            return True, "EMPTY"
        time.sleep(0.3)
    return False, st.get("k", "?") + ":" + (st.get("head") or "")


def _insert_text(text: str) -> str:
    return cdp_run_js(
        "(()=>{const sels=" + INPUT_SELS_JS + ";let e=null;"
        "for(const s of sels){e=document.querySelector(s);if(e)break;}"
        "if(!e)return 'NO_INPUT';e.focus();"
        "if(e.tagName==='TEXTAREA'||e.tagName==='INPUT'){e.value=" + json.dumps(text) + ";"
        "e.dispatchEvent(new Event('input',{bubbles:true}));return 'INSERTED';}"
        "document.execCommand('insertText',false," + json.dumps(text) + ");"
        "return 'INSERTED';})()", timeout=15)


def _text_matches(d: dict, want: str) -> bool:
    if d.get("k") != "TEXT":
        return False
    if d.get("n") != len(want):
        return False
    if d.get("head") != want[:40]:
        return False
    return len(want) <= 40 or d.get("tail") == want[-40:]


def _fill_and_send(text: str, probe: str):
    """清空 → 注入 → 回读校验 → 点发送。内容不一致绝不点发送。"""
    want = _norm_text(text)
    d = {}
    for attempt in (1, 2):
        ok, st = _clear_input()
        if not ok:
            return "CLEAR_FAILED:" + st, "", st
        ins = _insert_text(text)
        if ins.startswith("CDP_ERR") or ins in ("NO_TARGET", "NO_INPUT"):
            return "INSERT_ERR:" + ins, "", ins

        # Lexical 的插入是异步的：轮询等 DOM 真正出现目标文本
        end = time.time() + 4.0
        while time.time() < end:
            d = _input_state()
            if _text_matches(d, want):
                break
            time.sleep(0.25)

        if _text_matches(d, want):
            click_js = ("(()=>{const b=document.querySelector('button.chat-input-v2-send-button');"
                        "if(b){if(b.disabled)return 'DISABLED(class)';b.click();return 'CLICKED(class)';}"
                        "const c=['发送','发送消息','Send'];"
                        "const x=[...document.querySelectorAll('button,[role=button]')]"
                        ".find(y=>c.some(t=>(y.getAttribute('aria-label')||y.title||y.textContent||'').trim()===t));"
                        "if(!x)return 'NO_BTN';if(x.disabled)return 'DISABLED';x.click();return 'CLICKED(aria)';})()")
            btn = cdp_run_js(click_js, timeout=15)
            return f"FILLED:{d.get('n')}", btn, ""

        if attempt == 2:
            break
        # 内容不符（残留/重复/截断）：清掉重试一轮，期间不点发送
        print(f"    注入回读不符（{d.get('k')}:{d.get('n')}，期望 {len(want)}）⇒ 清空重试")
    return f"MISMATCH:{d.get('k')}:{d.get('n')}/{len(want)}:{(d.get('head') or '')[:30]}", "", ""


def _input_empty():
    d = _input_state()
    if d.get("k") == "EMPTY":
        return "EMPTY"
    if d.get("k") == "TEXT":
        return "TEXT:" + (d.get("head") or "")
    return d.get("k", "?")


def _activate_and_probe():
    try:
        subprocess.run(["osascript", "-e", f'tell application "Trae CN" to activate'],
                       timeout=10, capture_output=True)
        subprocess.run(["open", "-a", APP], timeout=10, capture_output=True)
    except Exception as e:
        print(f"     激活失败：{e}")
    INPUT_SELS = "['div.chat-input-v2-input-box-editable','.chat-input-v2-input-box-editable','[contenteditable=true]','textarea']"
    probe_js = ("(()=>{const sels=" + INPUT_SELS + ";"
                "for(const s of sels){const e=document.querySelector(s);if(e)return 'FOUND:'+s;}return 'NOT_FOUND';})()")
    probe = "NO_TARGET"
    for wait in (3, 6, 10):
        time.sleep(wait)
        probe = cdp_run_js(probe_js, timeout=10)
        if probe.startswith("FOUND"):
            break
    return probe


def _watch_register(text, session=""):
    """投递成功后的盯梢登记（投递回执 = 登记凭证）；失败绝不影响投递结果。"""
    try:
        _p = os.path.expanduser("~/.hermes/skills/auto-cruise/bin")
        if _p not in sys.path:
            sys.path.insert(0, _p)
        from watch_registry import register_bridge_delivery
        return register_bridge_delivery(
            branch="trae-cn", session=str(session or ""), text=str(text or ""),
            source="bridge:trae-cn")
    except Exception:
        return None


def cmd_send(a):
    if not cdp_alive():
        print("  ✗ CDP 不可用 —— 投递通道未开。")
        print("    开启方式（需重启 App，属 Owner 动作，先报 Owner）：")
        print(f'      osascript -e \'quit app "Trae CN"\'; sleep 6')
        print(f'      open -a "{APP}" --args --remote-debugging-port=9222')
        return 2
    if not cdp_is_trae():
        print("  ✗ 9222 上的进程不是 Trae CN（User-Agent 不含 TraeCN）—— 拒绝投递，避免串台。")
        return 2

    text = a.text.strip()
    if not text:
        print("  ✗ 正文为空")
        return 2

    INPUT_SELS = "['div.chat-input-v2-input-box-editable','.chat-input-v2-input-box-editable','[contenteditable=true]','textarea']"
    probe_js = ("(()=>{const sels=" + INPUT_SELS + ";"
                "for(const s of sels){const e=document.querySelector(s);if(e)return 'FOUND:'+s;}return 'NOT_FOUND';})()")
    probe = cdp_run_js(probe_js, timeout=10)
    if not probe.startswith("FOUND"):
        print(f"  ⚠ 首次探测失败（{probe}）⇒ 自动激活 App 后重试")
        probe = _activate_and_probe()
        if not probe.startswith("FOUND"):
            print(f"  ✗ 激活重试后仍未找到输入框（{probe}）→ exit 4")
            print('     人工处置：open -a "Trae CN" 让窗口到前台后重投')
            return 4
        print("  ✓ 自动激活后找到输入框")
    print(f"  ✓ 输入框: {probe}")

    # ── 投递前基线 ──
    log_before = renderer_log()
    offset = os.path.getsize(log_before) if log_before and os.path.exists(log_before) else 0
    log_at_start = log_before
    log_start_size = offset
    sid_before = active_session()
    db_before = db_stats()
    snap_before = snapshot_info(sid_before)
    ensure_baseline(log_before, offset, sid_before, a.file or "", a.expect or "")
    started = time.time()
    started_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(started))

    filled, btn, extra = _fill_and_send(text, probe)
    print(f"  注入: {filled}")
    if not filled.startswith("FILLED"):
        print("  ✗ 注入/回读校验失败（内容不一致时不点发送）→ exit 4")
        return 4
    print(f"  发送键: {btn}")
    if btn.startswith("NO_BTN") or btn.startswith("DISABLED"):
        print("  ✗ 发送按钮不可用 → exit 5")
        return 5

    # 输入框清空 = 提交动作完成（UI 旁证，不依赖日志）
    submitted = False
    for _ in range(6):
        time.sleep(0.6)
        st = _input_empty()
        if st == "EMPTY":
            submitted = True
            break
    print(f"  提交（输入框清空）: {'✓' if submitted else '✗ ' + _input_empty()}")

    # ── 轮询日志旁证 ──
    wait = max(1, int(getattr(a, "wait", 25)))
    deadline = time.time() + wait
    msg_ev = None
    plan_evs = []
    done_ev = None
    status_evs = []
    errors = []
    turn_sid = ""
    log_after = log_before
    seen_log_size = offset
    while time.time() < deadline:
        cur = renderer_log()
        if cur and cur != log_before:
            log_before = cur
            offset = 0
        if cur:
            log_after = cur
            evs, seen_log_size = scan_events(cur, offset)
            for e in evs:
                if e["kind"] == "message":
                    if not msg_ev:
                        msg_ev = e
                        turn_sid = e.get("session") or turn_sid
                elif e["kind"] == "plan":
                    if not turn_sid or e.get("session") == turn_sid:
                        plan_evs.append(e)
                elif e["kind"] == "tool":
                    if not turn_sid or e.get("session") == turn_sid:
                        plan_evs.append(e)
                elif e["kind"] == "done":
                    if not turn_sid or e.get("session") == turn_sid:
                        done_ev = e
                elif e["kind"] == "status":
                    status_evs.append(e)
                elif e["kind"] == "error":
                    errors.append(e)
            offset = seen_log_size
        if msg_ev:
            break
        time.sleep(1.2)

    # ── 可选：等完成（即使没抓到 MetadataHandler，也按时间窗等 DoneHandler）──
    if getattr(a, "done", False) and not done_ev:
        done_deadline = time.time() + max(10, int(getattr(a, "timeout", 900)))
        while time.time() < done_deadline and not done_ev:
            time.sleep(2)
            cur = renderer_log()
            if cur and cur != log_after:
                log_after = cur
                offset = 0
            evs, new_off = scan_events(log_after, offset)
            offset = new_off
            for e in evs:
                if e["kind"] == "done":
                    if (not msg_ev) or e.get("session") == turn_sid:
                        done_ev = e
                        turn_sid = turn_sid or e.get("session") or ""
                elif e["kind"] == "plan":
                    if not turn_sid or e.get("session") == turn_sid:
                        plan_evs.append(e)
                elif e["kind"] == "tool":
                    if not turn_sid or e.get("session") == turn_sid:
                        plan_evs.append(e)
                elif e["kind"] == "status":
                    status_evs.append(e)
                elif e["kind"] == "error":
                    errors.append(e)

    # ── 报告 ──
    log_size_after = os.path.getsize(log_after) if log_after and os.path.exists(log_after) else 0
    db_after = db_stats()
    snap_after = snapshot_info(sid_before)
    tools = []
    for e in plan_evs:
        t = e.get("tool")
        if t and t not in tools:
            tools.append(t)
    print("\n  【投递结果 · 旁证（记录库加密，正文不可读）】")
    print(f"    开始时刻           : {started_iso}")
    if turn_sid:
        switch = f"（投递前 {sid_before[-6:] or '?'} → 本回合 {turn_sid[-6:]}）" if sid_before and turn_sid != sid_before else ""
        print(f"    本回合会话         : {turn_sid}{switch}")
    print(f"    提交（UI 输入框清空）: {'✓' if submitted else '✗'}")
    if msg_ev:
        print(f"    受理（MetadataHandler）: ✓ {msg_ev.get('ts','')[11:19]} · message_id={msg_ev.get('message_id','')} · turn_id={msg_ev.get('turn_id','')} · index={msg_ev.get('index')} · {msg_ev.get('status')}")
    else:
        print(f"    受理（MetadataHandler）: ✗ 未在 {wait}s 内观察到（可能仍在排队）")
    if plan_evs:
        print(f"    执行（计划项）        : ✓ {len(plan_evs)} 条事件 · tool={','.join(tools) if tools else '-'}")
    else:
        print("    执行（计划项）        : · 尚未观察到")
    if done_ev:
        print(f"    完成（DoneHandler）   : ✓ {done_ev.get('ts','')[11:19]} · status={done_ev.get('status')} · agent={done_ev.get('agent_message_id','')}")
    else:
        print("    完成（DoneHandler）   : · 尚未观察到" + ("（仍在执行/排队）" if msg_ev else ""))
    if errors:
        print(f"    错误事件             : ⚠ {len(errors)} 条（见 read -n）")
    if not log_after:
        growth_txt = "?"
    elif log_after == log_at_start:
        growth_txt = f"+{_fmt_size(max(0, log_size_after - log_start_size))}（{_fmt_size(log_start_size)} → {_fmt_size(log_size_after)}）"
    else:
        growth_txt = f"日志切换（旧 {_fmt_size(log_start_size)} → 新 {_fmt_size(log_size_after)}）"
    print(f"    日志增长             : {growth_txt}")
    wal_b, wal_a = db_before.get("database.db-wal", {}), db_after.get("database.db-wal", {})
    print(f"    DB WAL（弱旁证）      : {_fmt_delta(wal_b.get('size', 0), wal_a.get('size', 0))} · mtime {time.strftime('%H:%M:%S', time.localtime(wal_a.get('mtime', 0))) if wal_a.get('mtime') else '?'}")
    if snap_after:
        changed = snap_after.get("mtime") != snap_before.get("mtime")
        print(f"    会话快照（弱旁证）    : {'有变化' if changed else '未变化'} · mtime {time.strftime('%m-%d %H:%M:%S', time.localtime(snap_after.get('mtime', 0)))} · HEAD {(snap_after.get('head') or '?')[:12]}")
    if a.file:
        fp, ok, why = check_file(a.file, a.expect or "")
        print(f"    产物文件（硬旁证）    : {'✓' if ok else '✗'} {fp.get('path')} · {why}" +
              (f" · {fp.get('size')} B" if fp.get("exists") else "") +
              (f" · sha256={(fp.get('sha256') or '')[:16]}…" if fp.get("sha256") else ""))
        if not done_ev and ok:
            print("      注：产物已出现；若任务只要求落盘，可视为已完成。")
    print("    ⚠ 以上均为日志/文件【旁证】。记录库加密，桥未读取、也无法读取对话正文。")

    st = load_state()
    st["lastSend"] = {
        "startedAt": started_iso,
        "log": log_at_start,
        "offset": log_start_size,
        "session": turn_sid or sid_before,
        "messageId": (msg_ev or {}).get("message_id", ""),
        "turnId": (msg_ev or {}).get("turn_id", ""),
        "agentMessageId": (done_ev or {}).get("agent_message_id", ""),
        "done": bool(done_ev),
    }
    if a.file:
        st["file"] = file_fingerprint(a.file)
        st["expect"] = a.expect or ""
    st["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    save_state(st)

    if not msg_ev:
        return 6
    _watch_register(text, turn_sid or sid_before or "")
    return 0


def _summarize_events(evs):
    messages = [e for e in evs if e["kind"] == "message"]
    plans = [e for e in evs if e["kind"] == "plan"]
    tools = [e for e in evs if e["kind"] == "tool"]
    dones = [e for e in evs if e["kind"] == "done"]
    statuses = [e for e in evs if e["kind"] == "status"]
    errors = [e for e in evs if e["kind"] == "error"]
    tool_names = []
    for e in tools:
        t = e.get("tool")
        if t and t not in tool_names:
            tool_names.append(t)
    return {"messages": messages, "plans": plans, "tools": tools, "dones": dones,
            "statuses": statuses, "errors": errors, "tool_names": tool_names}


def cmd_probe(a=None):
    """只读活体探测（不写 progress 基线）：DB/WAL + 快照 mtime（弱旁证）。

    ⚠ renderer.log 是应用级心跳，patrol 已标为不可信源；这里只取
      database.db / database.db-wal / 会话快照 mtime，避免"后台服务恒热"假活。
    """
    db = db_stats()
    main = db.get("database.db", {}) or {}
    wal = db.get("database.db-wal", {}) or {}
    snap = snapshot_info()
    ts = max(float(main.get("mtime") or 0), float(wal.get("mtime") or 0),
             float(snap.get("mtime") or 0))
    if not ts:
        print(json.dumps({"ok": False, "branch": "trae-cn",
                          "error": "no_activity_source"}, ensure_ascii=False))
        return 1
    print(json.dumps({
        "ok": True, "branch": "trae-cn",
        "session": active_session() or "",
        "last_activity_ts": ts,
        "idle_min": round((time.time() - ts) / 60, 1),
        "wal_size": wal.get("size", 0), "snapshot": bool(snap),
        "source": "db-wal+snapshot",
    }, ensure_ascii=False))
    return 0


def cmd_progress(a):
    p = renderer_log()
    sid = active_session()
    state = load_state()
    wal = db_stats().get("database.db-wal", {})
    snap = snapshot_info(sid)
    if a.file:
        fp = file_fingerprint(a.file)
    else:
        fp = state.get("file") or {}
    expect = a.expect if a.expect is not None else (state.get("expect") or "")

    if getattr(a, "reset", False) or not state:
        state = {
            "branch": "trae-cn",
            "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "log": p, "offset": os.path.getsize(p) if p and os.path.exists(p) else 0,
            "session": sid, "wal": wal, "snapshot": snap,
            "file": fp.get("path") and fp or {},
            "expect": expect,
        }
        save_state(state)
        print("【Trae CN 进度 · 首访基线已登记】")
        print(f"  会话        : {sid or '?'}")
        print(f"  日志        : {p.replace(HOME, '~') if p else '未找到'}")
        print(f"  基线偏移    : {state['offset']} B")
        print(f"  DB WAL      : {_fmt_size(wal.get('size', 0))} @ {time.strftime('%H:%M:%S', time.localtime(wal.get('mtime', 0))) if wal.get('mtime') else '?'}")
        if fp.get("path"):
            print(f"  产物基线    : {fp['path']} · {'存在' if fp.get('exists') else '未落盘'}")
        print("\n  ⇒ 下次运行 progress 时会对比日志事件增量；正文不可读，判据均为旁证。")
        return 0

    old_offset = int(state.get("offset", 0))
    old_log = state.get("log", "")
    old_session = state.get("session", "")
    if old_log and p and old_log != p:
        print(f"  ⚠ 活跃日志已切换：{old_log.replace(HOME,'~')} → {p.replace(HOME,'~')}")
        old_offset = 0
    if p and old_offset > os.path.getsize(p):
        old_offset = 0

    evs, new_offset = scan_events(p, old_offset) if p else ([], old_offset)
    s = _summarize_events(evs)
    print("【Trae CN 进度（旁证 · 正文不可读）】")
    print(f"  会话        : {sid or old_session or '?'}")
    print(f"  日志        : {p.replace(HOME, '~') if p else '未找到'}")
    print(f"  新增字节    : {_fmt_size(max(0, new_offset - old_offset))}（{old_offset} → {new_offset}）")
    print(f"  新受理消息  : {len(s['messages'])}")
    for e in s["messages"][-5:]:
        print(f"      {e.get('ts','')[11:19]} · message_id={e.get('message_id','')} · index={e.get('index')} · {e.get('status')}")
    print(f"  新计划项    : {len(s['plans'])}" + (f"（tool={','.join(s['tool_names'])}）" if s["tool_names"] else ""))
    for e in s["plans"][-5:]:
        print(f"      {e.get('ts','')[11:19]} · plan={e.get('plan_item_id','')} · tool={e.get('tool') or '-'}")
    print(f"  新完成事件  : {len(s['dones'])}")
    for e in s["dones"][-5:]:
        print(f"      {e.get('ts','')[11:19]} · status={e.get('status')} · agent={e.get('agent_message_id','')}")
    if s["errors"]:
        print(f"  错误事件    : ⚠ {len(s['errors'])} 条")
        for e in s["errors"][-3:]:
            print(f"      {e.get('text','')[:180]}")
    wal2 = db_stats().get("database.db-wal", {})
    print(f"  DB WAL      : {_fmt_delta(state.get('wal',{}).get('size',0), wal2.get('size',0))} · 弱旁证（加密库，只比 size/mtime）")
    snap2 = snapshot_info(sid)
    old_snap = state.get("snapshot") or {}
    if snap2:
        print(f"  会话快照    : {'有变化' if snap2.get('mtime') != old_snap.get('mtime') else '未变化'} · 弱旁证")
    if fp.get("path"):
        fp2, ok, why = check_file(fp["path"], expect)
        print(f"  产物文件    : {'✓' if ok else '✗'} {fp2.get('path')} · {why}" +
              (f" · {fp2.get('size')} B" if fp2.get("exists") else "") +
              (f" · sha256={(fp2.get('sha256') or '')[:16]}…" if fp2.get("sha256") else ""))
    else:
        print("  产物文件    : （未指定；可加 --file/--expect 获得硬旁证）")

    if s["dones"]:
        verdict = "✓ 观察到完成旁证（DoneHandler completed）"
    elif s["messages"] or s["plans"] or s["tools"]:
        verdict = "⏳ 有执行旁证，尚未观察到 DoneHandler（可能仍在跑/排队）"
    else:
        verdict = "· 自上次基线以来无新结构化事件（可能在排队，或当前空闲）"
    print(f"  判定        : {verdict}")
    print("  ⚠ 以上为 renderer.log 结构化事件/文件旁证；未读取加密记录库中的对话正文。")

    state.update({
        "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "log": p, "offset": new_offset, "session": sid or old_session,
        "wal": wal2, "snapshot": snap2 or old_snap,
        "file": fp2 if fp.get("path") else state.get("file", {}),
        "expect": expect,
    })
    save_state(state)
    return 0


def cmd_selftest(a):
    run = app_running()
    ver = cdp_version()
    alive = bool(ver)
    page = cdp_page_info() if alive else {}
    rl = renderer_log()
    evs = scan_tail_events(rl, 300_000) if rl else []
    sid = session_from_events(evs)
    enc = db_is_encrypted()
    print("【自检】")
    print(f"  App 存在      : {'✓' if os.path.isdir(APP) else '✗'}")
    print(f"  App 在跑      : {'✓' if run else '✗'}")
    print(f"  CDP           : {'✓' if alive else '✗（投递不可用，属预期）'}" + (f"  UA={ver.get('User-Agent','').split('TraeCN/')[-1].split()[0]}" if 'TraeCN/' in ver.get('User-Agent', '') else ""))
    print(f"  可响应页面    : {'✓ ' + page.get('title','?') if page else '✗（窗口关闭或 target 已死）'}")
    print(f"  日志可读      : {'✓' if rl and os.path.exists(rl) else '✗'}" + (f"  {rl.replace(HOME,'~')}" if rl else ""))
    print(f"  会话解析      : {'✓ ' + sid if sid else '✗（日志中暂无会话 ID）'}")
    print(f"  记录库（加密） : {'✓ 加密（正文不可读）' if enc else '⚠ 非加密？' if enc is False else '?'}")
    snap = snapshot_info(sid)
    print(f"  会话快照      : {'✓ ' + str(snap.get('count')) + ' 个' if snap else '✗'}")
    vm = vm_info()
    if vm["exists"] and vm.get("size") not in ("0", "0B", "?"):
        print(f"  执行环境      : vm/ {vm.get('size')}")
    else:
        print("  执行环境      : 无隔离 VM（命令直接在宿主 macOS 执行）")
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        writable = os.access(os.path.dirname(STATE_FILE), os.W_OK)
    except Exception:
        writable = False
    print(f"  进度状态文件  : {STATE_FILE.replace(HOME,'~')} · {'✓ 可写' if writable else '✗'}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Agent Bridge · Trae CN 分支")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("sessions").set_defaults(fn=cmd_sessions)
    r = sub.add_parser("read"); r.add_argument("-n", "--lines", type=int, default=10); r.set_defaults(fn=cmd_read)
    s = sub.add_parser("send"); s.add_argument("text")
    s.add_argument("--wait", type=int, default=25, help="等待受理旁证的秒数（默认 25）")
    s.add_argument("--done", action="store_true", help="继续等待 DoneHandler 完成旁证")
    s.add_argument("--timeout", type=int, default=900, help="--done 的最长等待秒数（默认 900）")
    s.add_argument("--file", help="产物文件路径（硬旁证）")
    s.add_argument("--expect", help="产物文件应包含的字符串")
    s.set_defaults(fn=cmd_send)
    pr = sub.add_parser("progress")
    pr.add_argument("--reset", action="store_true", help="重置基线")
    pr.add_argument("--file", help="要校验的产物文件")
    pr.add_argument("--expect", help="产物文件应包含的字符串")
    pr.set_defaults(fn=cmd_progress)
    pr = sub.add_parser("probe")
    pr.set_defaults(fn=cmd_probe)
    sub.add_parser("selftest").set_defaults(fn=cmd_selftest)
    a = ap.parse_args()
    if not getattr(a, "fn", None):
        ap.print_help()
        return 0
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
