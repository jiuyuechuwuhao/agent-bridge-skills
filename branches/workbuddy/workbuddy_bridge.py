#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
workbuddy_bridge.py —— Agent Bridge · 分支：WorkBuddy（CodeBuddy）

通道来源（全部实测，非猜测）
  本体：/Applications/WorkBuddy.app（Electron）· 版本 2.147.0
  CLI ：/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/cli/bin/codebuddy
        别名 cbc · 用法 codebuddy|cbc [options] [command] [prompt]

读通道（零风险，本脚本只用这三条）
  ① ~/.workbuddy/sessions/<pid>.json        活跃会话索引（sessionId/cwd/心跳/端点）
  ② ~/.workbuddy/audit-log/<date>.jsonl     安全审计流（category: file-safety/command-safety…）
  ③ ~/.workbuddy/logs/{main,daemon,renderer}.log

投递通道（WorkBuddy CN App API，禁止回退 CLI）
  ① ACP session/inject_history：先把用户原文追加进目标会话 JSONL。
     busy 状态下这是可靠的已接收凭证；单独 POST /reply 只进内存队列。
  ② POST /api/v1/sessions/{sessionId}/reply：投递处理触发器。
     idle 立即执行；busy 进入 App 内部队列，当前回合结束后处理。
  端口：从 interactive 会话 PID 的监听端口反推，不依赖可能缺省的 endpoint 字段。
  鉴权：ps -Eww -p <pid> 中的 CODEBUDDY_GATEWAY_PASSWORD。

用法：
  python3 workbuddy_bridge.py status
  python3 workbuddy_bridge.py read [--lines 15]
  python3 workbuddy_bridge.py progress [sessionId]
  python3 workbuddy_bridge.py send "<正文>"
  python3 workbuddy_bridge.py send --session <sessionId> "<正文>"
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import urllib.error
from pathlib import Path

HOME = Path.home()
WB = HOME / ".workbuddy"
SESS_DIR = WB / "sessions"
AUDIT_DIR = WB / "audit-log"
LOG_DIR = WB / "logs"
STATE = HOME / ".hermes/cache/agent-bridge-progress.json"
APP_INFO_PLIST = Path("/Applications/WorkBuddy.app/Contents/Info.plist")


def _gateway_token(serve_pid: int) -> str | None:
    """从 codebuddy --serve 进程环境变量中提取 CODEBUDDY_GATEWAY_PASSWORD。"""
    try:
        out = subprocess.run(
            ["ps", "-Eww", "-p", str(serve_pid)],
            capture_output=True, text=True, timeout=10
        ).stdout
        m = re.search(r"CODEBUDDY_GATEWAY_PASSWORD=(\S+)", out)
        return m.group(1) if m else None
    except Exception:
        return None


def _app_version() -> str:
    try:
        import plistlib
        with APP_INFO_PLIST.open("rb") as fh:
            return str(plistlib.load(fh).get("CFBundleShortVersionString", "unknown"))
    except Exception:
        return "unknown"


def _gateway_endpoint(serve_pid: int) -> str | None:
    """Resolve the App-owned loopback gateway even when endpoint is absent."""
    try:
        out = subprocess.run(
            ["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-a", "-p", str(serve_pid)],
            capture_output=True, text=True, timeout=10
        ).stdout
        ports = re.findall(r"127\.0\.0\.1:(\d+)\s+\(LISTEN\)", out)
        return f"http://127.0.0.1:{min(int(p) for p in ports)}" if ports else None
    except Exception:
        return None


def _session_jsonl(session_id: str) -> Path | None:
    if not session_id:
        return None
    root = WB / "projects"
    if not root.is_dir():
        return None
    matches = list(root.rglob(f"{session_id}.jsonl"))
    return max(matches, key=lambda p: p.stat().st_mtime) if matches else None


def _jsonl_hits(session_id: str, text: str) -> tuple[Path | None, list[int]]:
    path = _session_jsonl(session_id)
    if not path or not path.exists():
        return None, []
    hits = []
    with path.open(errors="replace") as fh:
        for line_no, line in enumerate(fh, 1):
            if text in line:
                hits.append(line_no)
    return path, hits


def _api_json(endpoint: str, path: str, token: str, method: str = "GET",
              body: dict | None = None, timeout: int = 10) -> dict:
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{endpoint.rstrip('/')}{path}", data=data, method=method,
        headers={"Authorization": f"Bearer {token}",
                 **({"Content-Type": "application/json"} if data else {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {"ok": True, "status": resp.status,
                    "body": json.loads(resp.read().decode("utf-8", errors="replace"))}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "error": exc.reason,
                "body": exc.read().decode("utf-8", errors="replace")}
    except Exception as exc:
        return {"ok": False, "status": 0, "error": str(exc)}


def _acp_rpc(endpoint: str, connection_id: str, payload: dict,
             token: str, timeout: int = 15) -> dict:
    req = urllib.request.Request(
        f"{endpoint.rstrip('/')}/api/v1/acp",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream",
                 "acp-connection-id": connection_id}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        parsed = None
        for line in raw.splitlines():
            if not line.startswith("data: "):
                continue
            try:
                value = json.loads(line[6:])
            except Exception:
                continue
            if value.get("id") == payload.get("id"):
                parsed = value
                break
        if parsed is None:
            return {"ok": False, "status": 200, "error": "ACP response not found", "body": raw}
        if "error" in parsed:
            return {"ok": False, "status": 200, "error": parsed["error"], "body": raw}
        return {"ok": True, "status": 200, "result": parsed.get("result", {}), "body": raw}
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code, "error": exc.reason,
                "body": exc.read().decode("utf-8", errors="replace")}
    except Exception as exc:
        return {"ok": False, "status": 0, "error": str(exc)}


def _wait_jsonl_hits(session_id: str, text: str, attempts: int = 7, delay: float = 4.0):
    """read-after-write 有界轮询回读。

    WorkBuddy 的消息是【队列式】：注入 RPC 成功后，正文要等它排到队、
    真正处理时才写进 session jsonl。注入后立刻回读必然扑空 ⇒ 假阴性。
    （2026-10-07 实测踩坑：判了"投递失败"，44 分钟后它把活干完了。）
    """
    import time
    path, hits = _jsonl_hits(session_id, text)
    for _ in range(attempts):
        if path and hits:
            return path, hits
        time.sleep(delay)
        path, hits = _jsonl_hits(session_id, text)
    return path, hits


def _deliver_via_app_api(endpoint: str, session_id: str, token: str, text: str) -> dict:
    """Persist the original text, then enqueue an App-owned processing trigger."""
    status = _api_json(endpoint, "/api/v1/status", token)
    live_id = status.get("body", {}).get("data", {}).get("activeSessionId") if status.get("ok") else None
    if live_id != session_id:
        return {"ok": False, "error": "target session is not the App live session", "detail": status}

    # Idle: /reply is the normal user-input path and is rendered by the UI.
    if status.get("body", {}).get("data", {}).get("busy") is not True:
        queued = _api_json(endpoint, f"/api/v1/sessions/{session_id}/reply", token,
                           method="POST", body={"text": text}, timeout=90)
        path, hits = _jsonl_hits(session_id, text)
        return {"ok": bool(queued.get("ok") and hits), "confirmed": bool(hits),
                "persisted": bool(hits),
                "queued": bool(queued.get("ok")), "mode": "direct_reply",
                "status": queued.get("status"), "response": queued,
                "path": str(path) if path else None, "lineNumbers": hits}

    connect = _api_json(endpoint, "/api/v1/acp/connect", token, method="POST", body={})
    connection_id = connect.get("body", {}).get("connectionId") if connect.get("ok") else None
    if not connection_id:
        return {"ok": False, "error": "ACP connect failed", "detail": connect}

    init = _acp_rpc(endpoint, connection_id, {
        "jsonrpc": "2.0", "id": "agent-bridge-init", "method": "initialize",
        "params": {"protocolVersion": 1, "capabilities": {},
                   "clientInfo": {"name": "agent-bridge-workbuddy", "version": "1.0"}}
    }, token, timeout=8)
    if not init.get("ok"):
        return {"ok": False, "error": "ACP initialize failed", "detail": init}

    injected = _acp_rpc(endpoint, connection_id, {
        "jsonrpc": "2.0", "id": "agent-bridge-inject", "method": "session/inject_history",
        "params": {"sessionId": session_id,
                   "messages": [{"role": "user", "content": text}]}
    }, token, timeout=15)
    if not injected.get("ok"):
        return {"ok": False, "error": "history injection failed", "detail": injected}

    path, hits = _wait_jsonl_hits(session_id, text)
    if not path or not hits:
        # 不判死：注入 RPC 已成功，回读只是没在窗口内确认（排队中）。
        # 曾把"还没落盘"误判成"投递失败" ⇒ 改为显式"未确认"态，退出码 6。
        return {"ok": True, "confirmed": False, "persisted": False,
                "mode": "busy_inject_unconfirmed",
                "warning": "注入 RPC 成功；回读未在窗口内确认（可能排队中/延迟落盘）",
                "path": str(path) if path else None, "lineNumbers": hits}

    trigger = "请处理上一条 injected user message；只完成它要求的回复，不要重复或总结它的原文。"
    queued = _api_json(endpoint, f"/api/v1/sessions/{session_id}/reply", token,
                       method="POST", body={"text": trigger}, timeout=30)
    return {"ok": bool(queued.get("ok")), "confirmed": True, "persisted": True,
            "queued": bool(queued.get("ok")), "mode": "busy_inject_and_trigger",
            "status": queued.get("status"),
            "response": queued, "path": str(path), "lineNumbers": hits}


def _acp_fallback(text: str):
    """★ WorkBuddy 投递正解（2026-10-08 由 Antigravity IDE 破局 · 已验证）

    根因：输入框是 Slate 且被上层 ChatInputStore 强管控；从外部往 DOM 塞字会打乱
    React 调度树 ⇒ React removeChild 崩溃 ⇒ 输入框降级为隐藏错误边界 ⇒ 发送键恒 disabled。
    正解：穿透 React Fiber 拿 store.api.setText() + store.api.send()。

    实现在 workbuddy_deliver.mjs（Node）。成功返回 {"ok": True, ...}；
    通道不可用（无调试口等）返回 None，让调用方走老路，不把"假失败"当结论。
    """
    here = Path(__file__).resolve().parent
    mjs = here / "workbuddy_deliver.mjs"
    if not mjs.exists():
        return None
    node = shutil.which("node") or "/usr/local/bin/node"
    try:
        r = subprocess.run([node, str(mjs), text], capture_output=True, text=True, timeout=120)
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        if r.returncode == 0 and '"ok": true' in out.replace("'", '"'):
            return {"ok": True, "channel": "cdp-fiber-store",
                    "via": "React Fiber → ChatInputStore.api.setText/send",
                    "detail": out.splitlines()[-4:]}
        if "No CDP pages" in out or "ECONNREFUSED" in out or "fetch failed" in out:
            return None   # 调试口没开 ⇒ 不是投递失败，是通道没起来
        return {"ok": False, "channel": "cdp-fiber-store", "error": out[-400:]}
    except Exception as e:
        return {"ok": False, "channel": "cdp-fiber-store", "error": f"{type(e).__name__}: {e}"}


_ACTIVE_FLAG = [False]  # --active 显式声明「就打当前打开的对话」；默认 False＝不带 --session 即拒绝


def cmd_send_api(session_id: str, text: str) -> dict:
    """通过 HTTP API 投递消息到指定 WorkBuddy 会话。"""
    serve_info = None
    candidates = []
    if SESS_DIR.is_dir():
        for f in sorted(SESS_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                d = json.loads(f.read_text())
                if d.get("kind") == "interactive":
                    candidates.append(d)
            except Exception:
                pass

    if session_id:
        serve_info = next((d for d in candidates if d.get("sessionId") == session_id), None)

    if not serve_info:
        if session_id:
            return {"ok": False, "error": f"no active interactive session for {session_id}"}
        # ★★ 根因修复（2026-10-08）：没有活会话时，不再干等 —— 自己造一个。
        #    WorkBuddy 的投递本质是"插进正在跑的对话轮次"（reply 端点会 409
        #    SESSION_FOLLOW_NOT_LIVE）。旧逻辑依赖 sessions/<pid>.json 里恰好有
        #    kind=interactive 的记录，一旦没有就报 no live session（假死）。
        #    新逻辑：扫 /tmp/codebuddy-prewarm-*.sock 找 idle 预热进程 →
        #    activate 造会话 → 拿网关钥匙+端口 → ACP(connect/initialize/prompt) 投递。
        acp = _acp_fallback(text)
        if acp is not None:
            return acp
        # Child TUI sessions can have newer heartbeats; only /status owns "live".
        for d in candidates:
            pid = d.get("pid")
            token = _gateway_token(pid)
            endpoint = _gateway_endpoint(pid) or d.get("endpoint")
            if not token or not endpoint:
                continue
            status = _api_json(endpoint, "/api/v1/status", token, timeout=3)
            live_id = status.get("body", {}).get("data", {}).get("activeSessionId")
            if status.get("ok") and live_id == d.get("sessionId"):
                serve_info = d
                break
        if not serve_info:
            return {"ok": False, "error": "no WorkBuddy App live session found"}

    pid = serve_info["pid"]
    sid = session_id or serve_info.get("sessionId", "")
    token = _gateway_token(pid)
    if not token:
        return {"ok": False, "error": f"could not extract CODEBUDDY_GATEWAY_PASSWORD from pid {pid}"}

    endpoint = _gateway_endpoint(pid) or serve_info.get("endpoint")
    if not endpoint:
        return {"ok": False, "error": f"no gateway listener found for pid {pid}"}
    return _deliver_via_app_api(endpoint, sid, token, text)


def _sessions():
    out = []
    if SESS_DIR.is_dir():
        for f in SESS_DIR.glob("*.json"):
            try:
                d = json.loads(f.read_text())
                out.append((f, d))
            except Exception:
                pass
    if not out:
        for f in WB.glob("*/sidebar-list-snapshot.json"):
            try:
                d = json.loads(f.read_text())
                for it in d.get("items", []):
                    out.append((f, {"sessionId": it.get("id",""), "kind": it.get("kind","task"), "cwd": (it.get("space") or {}).get("name",""), "lastHeartbeat": it.get("lastActivityAt",0), "endpoint": "", "title": it.get("title",""), "state": it.get("state","")}))
            except Exception:
                pass
    out.sort(key=lambda x: x[1].get("lastHeartbeat", 0), reverse=True)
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


def _audit_lines(n=15, day=None):
    import datetime
    day = day or datetime.date.today().isoformat()
    p = AUDIT_DIR / f"{day}.jsonl"
    if not p.exists():
        return []
    lines = p.read_text(errors="replace").splitlines()
    return lines[-n:], p


# ── 子命令 ────────────────────────────────────────────────
def cmd_status():
    import datetime
    print("【WorkBuddy 分支 · 状态】")
    print(f"  App : /Applications/WorkBuddy.app")
    print(f"  版本: {_app_version()}")
    ps = subprocess.run(["pgrep", "-fl", "WorkBuddy"], capture_output=True, text=True).stdout
    n = len([l for l in ps.splitlines() if l.strip()])
    print(f"  进程: {n} 个 WorkBuddy 相关进程")
    sess = _sessions()
    print(f"  会话: {len(sess)} 条")
    for f, d in sess[:3]:
        hb = d.get("lastHeartbeat", 0) / 1000
        alive = "▶ 活着" if (datetime.datetime.now().timestamp() - hb) < 120 else "■ 心跳停"
        print(f"    {d.get('sessionId','')[:8]}…  {d.get('kind','')}  cwd={str(d.get('cwd','')).replace(str(HOME),'~')[:48]}")
        print(f"        心跳 {datetime.datetime.fromtimestamp(hb):%m-%d %H:%M:%S}  {alive}  端点 {d.get('endpoint','')}")
        discovered = _gateway_endpoint(d.get("pid", 0))
        if discovered:
            print(f"        API   {discovered}（PID {d.get('pid')} 监听）")
    return 0


def cmd_read(lines=15):
    print("【WorkBuddy · 最近审计流】")
    r = _audit_lines(lines)
    if not r:
        print("  （今天没有审计记录）")
    else:
        rows, p = r
        print(f"  来源: {p}（{len(rows)} 行）")
        for line in rows:
            try:
                d = json.loads(line)
                ev = d.get("eventType") or d.get("category", "")
                dec = d.get("decision", "")
                cmd = d.get("commandPreview") or d.get("target") or d.get("path") or ""
                cmd = re.sub(r"\s+", " ", str(cmd)).replace(str(HOME), "~")[:95]
                print(f"    {ev:<34} [{dec:<7}] {cmd}")
            except Exception:
                print(f"    {line[:100]}")
    return 0


def cmd_progress(sid=None, tail=2200):
    """收工检测（手工触发）：比对上次报告的审计行数。"""
    import datetime
    rows, p = _audit_lines(1)
    total = len(p.read_text(errors="replace").splitlines()) if p else 0
    stt = _load_state()
    key = f"workbuddy-audit:{p.name if p else 'none'}"
    prev = stt.get(key)
    print(f"【WorkBuddy · {p.name if p else '?'} · {total} 条审计记录】")
    if prev is None:
        print(f"  （首次登记基线：{total} 条）")
    elif total > prev:
        print(f"  ★ 收工通知：自上次报告（{prev} 条）以来，新增 {total - prev} 条动作")
    else:
        print(f"  ○ 无新动作（仍是上次报告的 {prev} 条）")
    sess = _sessions()
    if sess:
        d = sess[0][1]
        hb = d.get("lastHeartbeat", 0) / 1000
        idle = (datetime.datetime.now().timestamp() - hb) / 60
        titled = "▶ 仍在跑" if idle < 5 else f"■ 心跳停在 {idle:.0f} 分钟前"
        print(f"  活跃会话 {d.get('sessionId','')[:8]}…（{d.get('kind','')}）{titled}")
        print(f"  工作目录 {str(d.get('cwd','')).replace(str(HOME),'~')}")
    stt[key] = total
    _save_state(stt)
    print("\n  ── 最近 8 条动作 ──")
    cmd_read(8)
    return 0


def _watch_register(text, session=""):
    """投递成功后的盯梢登记（投递回执 = 登记凭证）；失败绝不影响投递结果。"""
    try:
        _p = os.path.expanduser("~/.hermes/skills/auto-cruise/bin")
        if _p not in sys.path:
            sys.path.insert(0, _p)
        from watch_registry import register_bridge_delivery
        return register_bridge_delivery(
            branch="workbuddy", session=str(session or ""), text=str(text or ""),
            source="bridge:workbuddy")
    except Exception:
        return None


def cmd_send(text, session_id=""):
    # 目标闸（2026-11-26 Owner 抓包·永久）：不带 --session 就发＝打进 App 当前打开的对话，
    # 而那常常是 Owner 自己在用的对话（当天三条派单落进两个非目标对话，其中一个是 Owner 的别的事）。
    # 结构性根治：不指定目标直接拒绝；确实要打当前对话必须显式 --active。
    if _ACTIVE_FLAG[0]:
        _ACTIVE_FLAG[0] = False
    elif not session_id:
        print("  ✗ 没指定目标对话：send 必须带 --session <会话id>（派单前先读目标会话 jsonl 尾部核席位）。")
        print("    确实要打进 App 当前打开的对话，显式加 --active（Owner 当面许可时才用）。")
        return 2
    r = cmd_send_api(session_id, text)
    if session_id and r.get("ok"):
        got = r.get("activeSessionId") or r.get("sessionId") or ""
        if got and got != session_id:
            print(f"  ✗ 打到了别的对话：目标 {session_id[:8]}，实际 {str(got)[:8]} —— 本次作废，按返回的 sid 追查")
            return 7
    if r.get("ok"):
        _watch_register(text, session_id)
        if r.get("confirmed"):
            lines = ",".join(str(n) for n in r.get("lineNumbers", []))
            print(f"  ✓ App API 已投递且回读确认；JSONL 行号 {lines}")
            print(f"    {r.get('path')}")
            print(f"    HTTP {r.get('status')} / queued={r.get('queued')}")
            return 0
        print("  ⚠ 已注入，但回读未在窗口内确认（可能排队中/延迟落盘）—— 不判死")
        print(f"    mode={r.get('mode')} · {r.get('warning', '')}")
        print("    ⇒ 退出码 6 = 已发出但未确认送达（≠ 没发出去）；稍后用 read 复核。")
        return 6
    print(f"  ✗ App API 投递失败：{json.dumps(r, ensure_ascii=False)[:1200]}")
    print("  已按 Owner 约束禁止回退 CLI。")
    return 1


def cmd_selftest():
    """零 token 自检：只验通道各环节就绪，不发任何消息。退出码 0 全绿 / 2 断链。"""
    fails = []
    print("  [1/4] WorkBuddy App 进程 …")
    try:
        n = len(set(subprocess.run(["pgrep", "-f", "WorkBuddy.app/Contents/MacOS"], capture_output=True, text=True).stdout.split())
                    | set(subprocess.run(["pgrep", "-f", "WorkBuddy"], capture_output=True, text=True).stdout.split())
                    | set(subprocess.run(["pgrep", "-x", "WorkBuddy"], capture_output=True, text=True).stdout.split()))
    except Exception:
        n = 0
    if n > 0:
        print(f"        ✓ {n} 个进程")
    else:
        print("        ✗ 未在跑"); fails.append("App 未运行")
    print("  [2/4] 网关/CLI 资源 …")
    cli = Path("/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/cli/bin/codebuddy")
    ok_cli = cli.exists()
    print(f"        {'✓' if ok_cli else '✗'} CLI {cli}")
    if not ok_cli: fails.append("CLI 缺失")
    print("  [3/4] 会话与审计目录 …")
    for d, nm in ((SESS_DIR, "sessions"), (AUDIT_DIR, "audit-log"), (LOG_DIR, "logs")):
        ex = d.exists()
        print(f"        {'✓' if ex else '✗'} {nm}  {d}")
        if not ex: fails.append(f"{nm} 目录缺")
    print("  [4/4] 活跃会话索引可读 …")
    js = sorted(SESS_DIR.glob("*.json")) if SESS_DIR.exists() else []
    if js:
        print(f"        ✓ {len(js)} 个会话索引，最新 {js[-1].name}")
    else:
        print("        ✗ 无会话索引"); fails.append("会话索引不可读")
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
    if a == "selftest":
        return cmd_selftest()
    if a == "status":
        return cmd_status()
    if a == "read":
        n = 15
        if "--lines" in sys.argv:
            try:
                n = int(sys.argv[sys.argv.index("--lines") + 1])
            except Exception:
                pass
        return cmd_read(n)
    if a == "progress":
        return cmd_progress(sys.argv[2] if len(sys.argv) > 2 else None)
    if a in {"send", "send-api", "deliver"} and len(sys.argv) > 2:
        args = sys.argv[2:]
        # ★ flag 守卫（2026-10-17 修）：未知 flag 曾被当成正文发出去
        #   （实测：`send --help` 真把字符串 "--help" 投进了会话）
        if any(x in ("-h", "--help", "help") for x in args):
            print("用法：workbuddy_bridge.py send [--session <会话id>] "
                  "[--file <正文文件> | --text <正文> | <正文>]")
            return 0
        sid = ""
        if "--session" in args:
            idx = args.index("--session")
            if idx + 1 >= len(args):
                print("--session requires a sessionId")
                return 2
            sid = args[idx + 1]
            args = args[:idx] + args[idx + 2:]
        # 目标闸配套：--active＝显式声明「就打 App 当前打开的对话」（Owner 当面许可时才用）
        if "--active" in args:
            _ACTIVE_FLAG[0] = True
            args = [x for x in args if x != "--active"]
        # ★ 支持 --file / --text（此前不支持，且不报错 ⇒ 把 flag 当正文发出）
        if "--file" in args:
            idx = args.index("--file")
            if idx + 1 >= len(args):
                print("--file requires a path")
                return 2
            try:
                text = open(args[idx + 1], encoding="utf-8").read()
            except Exception as e:
                print(f"--file 读取失败：{e}")
                return 2
        elif "--text" in args:
            idx = args.index("--text")
            if idx + 1 >= len(args):
                print("--text requires a value")
                return 2
            text = args[idx + 1]
        else:
            text = " ".join(args)
        if text.strip() in ("--text", "--file"):
            print("正文为空（flag 未带值）")
            return 2
        # 目标闸（2026-11-26 Owner 抓包·永久·与 cmd_send 同口径）：不带 --session 且未显式 --active ⇒ 拒发。
        # 当天实测：三条派单没指定目标，分别落进两个非目标对话（其中一个是 Owner 在用的）。
        if not sid and not _ACTIVE_FLAG[0]:
            print("  ✗ 没指定目标对话：send 必须带 --session <会话id>（派单前先读目标会话 jsonl 尾部核席位）。")
            print("    确实要打进 App 当前打开的对话，显式加 --active（Owner 当面许可时才用）。")
            return 2
        _ACTIVE_FLAG[0] = False
        r = cmd_send_api(sid, text)
        if sid and r.get("ok"):
            import re as _re
            m = _re.search(r'"activeSessionId"\s*:\s*"([^"]+)"', json.dumps(r, ensure_ascii=False))
            got = r.get("activeSessionId") or (m.group(1) if m else "")
            if got and got != sid:
                print(f"  ✗ 打到了别的对话：目标 {sid[:8]}，实际 {str(got)[:8]} —— 本次作废，按实际 sid 追查")
                return 7
        if r.get("ok"):
            _watch_register(text, sid)
        if a == "send-api":
            print(json.dumps(r, ensure_ascii=False))
            return 0 if (r.get("ok") or r.get("queued")) else 1
        # ★ 判据分层（2026-10-17 修）：此前 ok 只在「已回读确认」时为真，
        #   把【排队投递】（queued=True / delivered=true）误判为失败 ⇒ 假失败。
        if r.get("confirmed"):
            lines = ",".join(str(n) for n in r.get("lineNumbers", []))
            print(f"  ✓ App API 已投递且回读确认；JSONL 行号 {lines}")
            print(f"    {r.get('path')}")
            print(f"    HTTP {r.get('status')} / queued={r.get('queued')}")
            return 0
        delivered = (r.get("queued")
                     or (r.get("response", {}).get("body", {}).get("data", {}).get("delivered")))
        if delivered:
            print("  ✓ 已受理（排队投递）—— 回读未在窗口内确认，≠ 没送到")
            print(f"    HTTP {r.get('status')} / queued={r.get('queued')} / mode={r.get('mode')}")
            print(f"    {r.get('path', '')}")
            print("    ⇒ 退出码 0；稍后用 read 复核。")
            return 0
        print(json.dumps(r, ensure_ascii=False))
        if a == "send":
            print("已按 Owner 约束禁止回退 CLI。")
        return 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
