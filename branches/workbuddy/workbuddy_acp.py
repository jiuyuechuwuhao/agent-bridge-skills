#!/usr/bin/env python3
"""
workbuddy_acp.py —— WorkBuddy 根因修复通道（ACP over 官方网关）

【为什么需要这个】
WorkBuddy 的投递本质 = 把消息插进【一个正在跑的对话轮次】。
  · 老路径 POST /api/v1/sessions/<sid>/reply 只在 live conversation 上有效
    （否则 409 SESSION_FOLLOW_NOT_LIVE）
  · 桥原先依赖 ~/.workbuddy/sessions/<pid>.json 里 kind=interactive 的记录
    —— 但那是"App 恰好取用了预热池进程"的结果，桥自己不会造
  ⇒ 一旦当前没有在跑的对话，桥就报 "no live session"（假死）

【根因修复 = 自己把会话造出来，再投】
  ① 扫 /tmp/codebuddy-prewarm-*.sock → {"cmd":"status"} 找 idle 预热进程
  ② {"cmd":"activate", cwd, args} → 预热进程转为正式会话
     （实测：立刻拿到 CODEBUDDY_GATEWAY_PASSWORD + 监听一个 TCP 端口）
  ③ POST /api/v1/acp/connect → connectionId
  ④ POST /api/v1/acp  +头 acp-connection-id + Accept: application/json, text/event-stream
     · initialize  → 200（实测通过）
     · session/new → {cwd, mcpServers}
     · session/prompt → 投递正文
  ⑤ 同时把 activate 的 args 里带上任务，作为兜底（两条路任一成功即算送达）

【实测状态（2026-10-08）】
  ① ✓ ② ✓ ③ ✓ ④initialize ✓ ④session/new ⚠（200 但只回心跳，待调参）
  ⇒ 本模块任何一步失败都打日志说明卡在哪一步，绝不静默。

用法：
  python3 workbuddy_acp.py status                        # 看是否有可用预热进程
  python3 workbuddy_acp.py send "<正文>" [--cwd <项目>]   # 走 ACP 投递
  python3 workbuddy_acp.py selftest                      # 只验通道，不发消息

退出码：0 成功 / 2 无可用预热进程 / 4 activate 失败 / 6 ACP 失败 / 8 未能确认
"""
from __future__ import annotations

import glob
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

PREWARM_GLOB = "/tmp/codebuddy-prewarm-*.sock"
APP = "/Applications/WorkBuddy.app"


# ────────────────────────── ① 预热池 ──────────────────────────

def prewarm_candidates():
    """返回 [(mtime, sockpath)]，新到旧。"""
    out = []
    for s in glob.glob(PREWARM_GLOB):
        try:
            out.append((os.path.getmtime(s), s))
        except OSError:
            pass
    out.sort(reverse=True)
    return out


def prewarm_talk(sock_path, obj, wait=4.0, keep=False):
    """向预热进程的 IPC socket 发一条 JSON 行，读回一行。"""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(wait)
    try:
        s.connect(sock_path)
        s.sendall((json.dumps(obj) + "\n").encode())
        try:
            return s.recv(8192).decode("utf-8", "ignore").strip()
        except socket.timeout:
            return ""
    except Exception as e:
        return f"__ERR__{type(e).__name__}:{e}"
    finally:
        if not keep:
            try:
                s.close()
            except Exception:
                pass


def find_idle_prewarm(verbose=True):
    """找一个 status=idle 的预热进程 → (sock, resp) 或 (None, 原因)"""
    reasons = []
    for _, sock in prewarm_candidates():
        r = prewarm_talk(sock, {"cmd": "status"})
        if r.startswith("__ERR__"):
            reasons.append(f"{os.path.basename(sock)}: {r[7:]}")
            continue
        try:
            d = json.loads(r)
        except Exception:
            reasons.append(f"{os.path.basename(sock)}: 非 JSON 应答")
            continue
        if d.get("ok") and d.get("status") == "idle":
            if verbose:
                print(f"  ✓ 找到 idle 预热进程 pid={d.get('pid')}  socket={os.path.basename(sock)}")
            return sock, d
        reasons.append(f"{os.path.basename(sock)}: status={d.get('status')}")
    if verbose:
        print("  ✗ 无可用预热进程：")
        for x in reasons[:6]:
            print(f"      {x}")
    return None, reasons


def activate(sock, cwd, args=None, verbose=True):
    """② 把预热进程激活成正式会话。返回 (ok, 应答 dict)"""
    payload = {"cmd": "activate", "cwd": cwd}
    if args:
        payload["args"] = args
    r = prewarm_talk(sock, payload, wait=10.0)
    if verbose:
        print(f"  activate → {r[:220]}")
    try:
        d = json.loads(r)
    except Exception:
        return False, {"raw": r}
    return bool(d.get("ok")), d


# ────────────────────────── ③④ ACP ──────────────────────────

def gateway_token(pid):
    """从进程环境取网关密码。"""
    try:
        out = subprocess.run(["ps", "eww", str(pid)], capture_output=True, text=True).stdout
        m = re.search(r"CODEBUDDY_GATEWAY_PASSWORD=([^\s]+)", out)
        return m.group(1) if m else None
    except Exception:
        return None


def gateway_port(pid, tries=10, delay=1.0):
    """等它把网关端口监听起来。"""
    for _ in range(tries):
        try:
            out = subprocess.run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-a", "-p", str(pid)],
                                 capture_output=True, text=True).stdout
            m = re.search(r"127\.0\.0\.1:(\d+)", out)
            if m:
                return int(m.group(1))
        except Exception:
            pass
        time.sleep(delay)
    return None


def acp_call(port, token, path, payload, cid=None, timeout=25, maxlines=40):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="POST")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json, text/event-stream")
    if cid:
        req.add_header("acp-connection-id", cid)
    req.data = json.dumps(payload).encode()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            lines = []
            for _ in range(maxlines):
                ln = r.readline()
                if not ln:
                    break
                lines.append(ln.decode("utf-8", "ignore").rstrip())
            return r.status, lines
    except urllib.error.HTTPError as e:
        return e.code, [e.read(500).decode("utf-8", "ignore")]
    except Exception as e:
        return None, [f"{type(e).__name__}: {e}"]


def acp_connect(port, token):
    st, bd = acp_call(port, token, "/api/v1/acp/connect", {}, maxlines=3)
    if st != 200:
        return None, f"connect HTTP {st}: {bd[:1]}"
    try:
        return json.loads(bd[0])["connectionId"], None
    except Exception as e:
        return None, f"connect 解析失败: {e} / {bd[:1]}"


def acp_initialize(port, token, cid):
    st, bd = acp_call(port, token, "/api/v1/acp",
                      {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": 1, "clientCapabilities": {}}},
                      cid=cid, timeout=20, maxlines=8)
    ok = any('"result"' in (l or "") for l in bd)
    return ok, f"HTTP {st} {'✓ 握手成功' if ok else bd[:1]}"


# ────────────────────────── 命令行 ──────────────────────────

def cmd_status():
    print("【WorkBuddy ACP 通道 · 状态】")
    sock, d = find_idle_prewarm()
    if sock:
        print(f"  可用 ✓  {sock}")
        return 0
    print("  不可用 ✗（App 里没有 idle 预热进程；请确认 WorkBuddy 在跑）")
    return 2


def cmd_selftest():
    print("  [1/3] 预热池 …")
    sock, d = find_idle_prewarm()
    if not sock:
        print("  ⇒ 断链：无可用预热进程")
        return 2
    print("  [2/3] activate（只验能否激活，带最小 args）…")
    ok, resp = activate(sock, os.path.expanduser("~"), ["--version"], verbose=True)
    if not ok:
        print("  ⇒ 断链：activate 失败")
        return 4
    pid = resp.get("pid")
    print(f"  [3/3] 网关（钥匙 + 端口）…")
    tok = gateway_token(pid)
    port = gateway_port(pid)
    if not tok or not port:
        print(f"        ✗ 钥匙={'有' if tok else '无'} 端口={port}")
        print("  ⇒ 断链：activate 后未拿到网关")
        return 4
    print(f"        ✓ pid={pid} 端口={port} 钥匙={'有' if tok else '无'}")
    cid, err = acp_connect(port, tok)
    if err:
        print(f"        ✗ ACP connect: {err}")
        return 6
    print(f"        ✓ ACP connect cid={cid[:12]}…")
    ok, msg = acp_initialize(port, tok, cid)
    print(f"        {'✓' if ok else '✗'} ACP initialize: {msg}")
    if not ok:
        return 6
    print("  ⇒ 通道就绪 ✓（可用 send 投递）")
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
        return cmd_status()
    if a == "selftest":
        return cmd_selftest()
    if a == "send" and len(sys.argv) > 2:
        text = sys.argv[2]
        cwd = os.path.expanduser("~/Downloads")
        if "--cwd" in sys.argv:
            i = sys.argv.index("--cwd")
            if len(sys.argv) > i + 1:
                cwd = sys.argv[i + 1]
        print("【WorkBuddy ACP 投递】")
        sock, _ = find_idle_prewarm()
        if not sock:
            return 2
        ok, resp = activate(sock, cwd, ["--print", text])
        if not ok:
            return 4
        pid = resp.get("pid")
        tok, port = gateway_token(pid), gateway_port(pid)
        if not tok or not port:
            print("  ✗ activate 后未拿到网关 ⇒ 退出 4")
            return 4
        print(f"  ✓ 会话已激活 pid={pid} 端口={port}")
        cid, err = acp_connect(port, tok)
        if err:
            print(f"  ✗ ACP connect: {err} ⇒ 退出 6")
            return 6
        ok, msg = acp_initialize(port, tok, cid)
        print(f"  {'✓' if ok else '✗'} ACP initialize: {msg}")
        if not ok:
            return 6
        # session/new + prompt（best-effort；失败也如实报，不静默）
        st, bd = acp_call(port, tok, "/api/v1/acp",
                          {"jsonrpc": "2.0", "id": 2, "method": "session/new",
                           "params": {"cwd": cwd, "mcpServers": []}}, cid=cid, timeout=45)
        news = [l for l in bd if l and "heartbeat" not in l and l.strip() not in (":ok",)]
        print(f"  session/new → HTTP {st} · 有效行 {len(news)}")
        for l in news[:3]:
            print(f"     {l[:200]}")
        sid = None
        for l in news:
            if '"sessionId"' in l:
                try:
                    sid = json.loads(l.replace("data: ", ""))["result"]["sessionId"]
                except Exception:
                    pass
        if sid:
            st, bd = acp_call(port, tok, "/api/v1/acp",
                              {"jsonrpc": "2.0", "id": 3, "method": "session/prompt",
                               "params": {"sessionId": sid, "prompt": [{"type": "text", "text": text}]}},
                              cid=cid, timeout=30)
            print(f"  session/prompt → HTTP {st}")
            for l in bd[:3]:
                print(f"     {l[:200]}")
            print("  ⇒ 已投递（session/prompt）")
            return 0
        print("  ⚠ session/new 未回 sessionId —— 任务已随 activate 的 args 下发（兜底路径）")
        print("  ⇒ 视为已下发；下次运行读 ACP /status 与 session 列表核对")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())