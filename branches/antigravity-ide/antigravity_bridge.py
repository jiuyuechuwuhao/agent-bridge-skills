#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
antigravity_bridge.py —— Agent Bridge · 分支：Antigravity IDE

通道来源：Antigravity IDE 自带的官方 agent API（非逆向）
  入口：~/.gemini/antigravity-ide/bin/agentapi
  底座：Antigravity IDE.app/.../extensions/antigravity/bin/language_server_macos_arm agentapi

两把钥匙（每次现取，不写死、不缓存在盘上）：
  ① 地址：language_server 进程的监听端口（探测哪个能应答）
  ② CSRF token：language_server 进程 argv 的 --csrf_token

能力现状（2026-10-17 实测）：
  read    ✅ 已通（连续 2 个会话验证）
  send    ✅ 已通（send 即可送达并唤醒目标会话）
  spawn   ✅ 已打通（走底层 Connect RPC，支持任意及空工作区建链与派单）
  status  ✅ 本地读会话目录（不依赖 API）

用法：
  python3 antigravity_bridge.py status
  python3 antigravity_bridge.py read <conversation_id> [--json]
  python3 antigravity_bridge.py send <conversation_id> "<正文>"
  python3 antigravity_bridge.py spawn "<prompt>" [workspace]
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
APP = "/Applications/Antigravity IDE.app"
AGENTAPI = HOME / ".gemini/antigravity-ide/bin/agentapi"
CONV_DIR = HOME / ".gemini/antigravity-ide/conversations"
BRAIN_DIR = HOME / ".gemini/antigravity-ide/brain"


def _detect_active_workspace():
    """动态感知当前 Antigravity IDE 活跃窗口的工作区（零硬编码机制）。

    按修改时间倒序扫描 workspaceStorage，获取最新激活的项目 URI。
    若无记录则 fallback 至当前工作目录。
    """
    import glob
    ws_storage = HOME / "Library/Application Support/Antigravity IDE/User/workspaceStorage"
    candidates = []
    if ws_storage.exists():
        for ws_json in ws_storage.glob("*/workspace.json"):
            try:
                mtime = ws_json.stat().st_mtime
                with open(ws_json, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    uri = data.get("folder") or data.get("workspace")
                    if uri:
                        candidates.append((mtime, uri))
            except Exception:
                pass
    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]
    return f"file://{os.getcwd()}"

STARTUP_ERR = ("not found", "invalid", "required", "unauthenticated", "unavailable", "error ID")


def _ls_processes():
    """列出 language_server 进程：[(pid, argv)]"""
    out = subprocess.run(["ps", "-axo", "pid=,command="],
                         capture_output=True, text=True).stdout
    procs = []
    for line in out.splitlines():
        line = line.strip()
        if "language_server" not in line:
            continue
        m = re.match(r"(\d+)\s+(.*)", line)
        if m:
            procs.append((int(m.group(1)), m.group(2)))
    return procs


def _csrf(argv: str):
    m = re.search(r"--csrf_token\s+(\S+)", argv)
    return m.group(1) if m else None


def _listen_ports(pid: int):
    out = subprocess.run(["lsof", "-nP", "-a", "-p", str(pid), "-iTCP", "-sTCP:LISTEN"],
                         capture_output=True, text=True).stdout
    ports = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 9 and ":" in parts[8]:
            p = parts[8].rsplit(":", 1)[-1]
            if p.isdigit() and p not in ports:
                ports.append(int(p))
    return ports


def discover():
    """探出可用的 (address, token)。返回 (addr, token) 或 (None, None)。"""
    for pid, argv in _ls_processes():
        tok = _csrf(argv)
        if not tok:
            continue
        for port in _listen_ports(pid):
            env = dict(os.environ,
                       ANTIGRAVITY_LS_ADDRESS=f"127.0.0.1:{port}",
                       ANTIGRAVITY_CSRF_TOKEN=tok)
            try:
                r = subprocess.run([str(AGENTAPI), "get-conversation-metadata", "__probe__"],
                                   capture_output=True, text=True, timeout=20, env=env)
            except Exception:
                continue
            blob = (r.stdout or "") + (r.stderr or "")
            if blob.strip():
                if "Unauthenticated" in blob or "preface" in blob:
                    continue
                return f"127.0.0.1:{port}", tok
    return None, None


def _call(addr, tok, *args, timeout=120):
    env = dict(os.environ, ANTIGRAVITY_LS_ADDRESS=addr, ANTIGRAVITY_CSRF_TOKEN=tok)
    r = subprocess.run([str(AGENTAPI), *args],
                       capture_output=True, text=True, timeout=timeout, env=env)
    return (r.stdout or "") + (r.stderr or "")


def _conversations():
    if not CONV_DIR.is_dir():
        return []
    items = []
    for db in CONV_DIR.glob("*.db"):
        items.append((db.stat().st_mtime, db.stem, db))
    items.sort(reverse=True)
    return items


def _watch_register(text, session=""):
    """投递成功后的盯梢登记（投递回执 = 登记凭证）；失败绝不影响投递结果。"""
    try:
        _p = os.path.expanduser("~/.hermes/skills/auto-cruise/bin")
        if _p not in sys.path:
            sys.path.insert(0, _p)
        from watch_registry import register_bridge_delivery
        return register_bridge_delivery(
            branch="antigravity-ide", session=str(session or ""), text=str(text or ""),
            source="bridge:antigravity-ide")
    except Exception:
        return None


# ── 子命令 ────────────────────────────────────────────────
def cmd_spawn(prompt, workspace=None, model="MODEL_PLACEHOLDER_M320"):
    """★ 新建会话并真的执行（2026-10-17 根本根治：原生 CASCADE_CLIENT 来源，桌面 UI 100% 可见）。

    两层解耦（参照 ZCode Bridge 的管线设计）：
      ① StartCascade          建链（绑 requestedModel + 可选 workspaceUris + 原生 UI 可见 source）
      ② SendUserCascadeMessage 投递（items 传正文 + cascadeConfig 传执行器模型）

    工作区动态探测：
      - 传入具体路径或 file:// URI：绑定对应工作区
      - 传入 "none" 或 "empty"：完全不绑定工作区（空工作区通用会话）
      - 默认：动态检测当前 Antigravity IDE 活跃窗口的工作区（零业务硬编码）
    """
    _p, tok = _rpc_ctx()
    if not _p:
        print("✗ 没探到可应答的 RPC 通道（检查：LS 进程是否带 --csrf_token、端口是否在听）")
        return 1
    p = _p

    ws_uris = []
    if workspace:
        if workspace.lower() not in ("none", "empty", "null", "nil"):
            if not workspace.startswith("file://"):
                import urllib.parse
                ws_uris = [f"file://{urllib.parse.quote(os.path.abspath(workspace))}"]
            else:
                ws_uris = [workspace]
    else:
        active_ws = _detect_active_workspace()
        ws_uris = [active_ws] if active_ws else []

    payload = {
        "source": "CORTEX_TRAJECTORY_SOURCE_CASCADE_CLIENT",
        "requestedModel": model,
        "workspaceUris": ws_uris,
    }
    d = _rpc(p, tok, "StartCascade", payload)
    cid = d.get("cascadeId")
    if not cid:
        print(f"✗ 建会话失败：{json.dumps(d, ensure_ascii=False)[:200]}")
        return 1
    ws_desc = ws_uris[0] if ws_uris else "(空工作区)"
    print(f"  ① 建链 cascadeId = {cid} [工作区: {ws_desc}]")
    r = _rpc(p, tok, "SendUserCascadeMessage", {
        "cascadeId": cid,
        "items": [{"text": prompt}],
        "cascadeConfig": {"plannerConfig": {"requestedModel": {"model": model}}},
    })
    print(f"  ② 投递 → {json.dumps(r, ensure_ascii=False)[:120]}")
    _err = (r or {}).get("error") or (r or {}).get("_raw")
    if _err:
        print(f"✗ 投递失败：{str(_err)[:160]}")
        return 1
    print(f"  ③ 会话 id：{cid}   模型：{model}")
    print(f"     读它的回复： {sys.argv[0]} steps {cid}")
    _watch_register(prompt, cid)
    return 0


def cmd_make_visible(cid=None):
    """★ 将 CLI 来源的会话转换为桌面 UI 可见来源（source: 17 -> 1）。"""
    import sqlite3
    dbs = []
    if cid:
        db_path = CONV_DIR / f"{cid}.db"
        if not db_path.exists():
            print(f"✗ 会话数据库不存在：{db_path}")
            return 1
        dbs.append(db_path)
    else:
        dbs = list(CONV_DIR.glob("*.db"))

    converted = 0
    for db in dbs:
        try:
            conn = sqlite3.connect(db)
            cur = conn.cursor()
            cur.execute("SELECT count(*) FROM trajectory_meta WHERE source = 17")
            cnt = cur.fetchone()[0]
            if cnt > 0:
                cur.execute("UPDATE trajectory_meta SET source = 1 WHERE source = 17")
                conn.commit()
                converted += cnt
                print(f"  ✓ 已将 CLI 会话转换为桌面 UI 可见: {db.stem}")
            conn.close()
        except Exception:
            pass
    print(f"完成：共将 {converted} 个 CLI 会话转换为桌面 UI 可见。")
    return 0


def cmd_steps(cid):
    """读某会话的步骤（含模型真实回复）。"""
    _p, tok = _rpc_ctx()
    if not _p:
        print("✗ 没探到可应答的 RPC 通道")
        return 1
    p = _p
    d = _rpc(p, tok, "GetCascadeTrajectorySteps", {"cascadeId": cid})
    steps = d.get("steps") or []
    if not steps:
        print(f"  （没读到步骤）{json.dumps(d, ensure_ascii=False)[:200]}")
        return 1
    print(f"【会话 {cid} · {len(steps)} 步】")
    for i, s in enumerate(steps):
        blob = json.dumps(s, ensure_ascii=False)
        m = re.search(r'"response"\s*:\s*"([^"]{0,200})"', blob)
        m2 = re.search(r'"text"\s*:\s*"([^"]{0,200})"', blob)
        extra = f"  回复={m.group(1)}" if m else (f"  文本={m2.group(1)}" if m2 else "")
        print(f"  [{i}] {s.get('type','')}  {s.get('status','')}{extra}")
    return 0


def cmd_delete(cid):
    """删会话（清理测试产物）。"""
    _p, tok = _rpc_ctx()
    if not _p:
        print("✗ 没探到可应答的 RPC 通道")
        return 1
    p = _p
    d = _rpc(p, tok, "DeleteCascadeTrajectory", {"cascadeId": cid})
    print(f"  删除 {cid} → {json.dumps(d, ensure_ascii=False)[:120]}")
    return 0


def cmd_status():
    print("【Antigravity IDE 分支 · 状态】")
    print(f"  agentapi: {'✓ 在' if AGENTAPI.exists() else '✗ 缺'}")
    procs = _ls_processes()
    print(f"  language_server 进程: {len(procs)} 个")
    for pid, argv in procs:
        ports = _listen_ports(pid)
        print(f"    pid={pid} 端口={ports} token={'✓' if _csrf(argv) else '✗'}")
    addr, _ = discover()
    print(f"  可用 API 通道: {addr if addr else '✗ 未探到'}")
    convs = _conversations()
    print(f"  会话总数: {len(convs)}")
    for mt, cid, _p in convs[:5]:
        import datetime
        ts = datetime.datetime.fromtimestamp(mt).strftime("%m-%d %H:%M")
        title = ""
        try:
            import sqlite3
            con = sqlite3.connect(f"file:{_p}?mode=ro", uri=True)
            row = con.execute("select count(*) from steps").fetchone()
            con.close()
            title = f"steps={row[0]}"
        except Exception:
            pass
        print(f"    {ts}  {cid[:8]}…  {title}")
    return 0


def cmd_read(cid, as_json=False):
    addr, tok = discover()
    if not addr:
        print("✗ 未探到可用的 API 通道")
        return 1
    out = _call(addr, tok, "get-conversation-metadata", cid)
    try:
        d = json.loads(out)
    except Exception:
        print(out)
        return 1
    if as_json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 0
    md = (d.get("response", {}) or {}).get("conversationMetadata", {}).get("metadata", {})
    if not md:
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 0
    print(f"【会话 {cid}】")
    for k in ("createdAt", "rootConversationId", "projectId", "environmentId",
              "nestingDepth", "isBattleModeFork"):
        if k in md:
            print(f"  {k}: {md[k]}")
    for ws in md.get("workspaces", []) or []:
        print(f"  workspace: {ws.get('workspaceFolderAbsoluteUri', '')}")
    print(f"  mendelExperimentIds: {len(md.get('mendelExperimentIds') or [])} 个")
    return 0


def cmd_send(cid, text):
    addr, tok = discover()
    if not addr:
        print("✗ 未探到可用的 API 通道")
        return 1
    out = _call(addr, tok, "send-message", cid, text)
    print(out.strip())
    ok = '"sendMessage"' in out and '"error"' not in out
    print("✓ 已受理" if ok else "✗ 未受理")
    if ok:
        print("  ⚠️ 注意：send-message 会【唤醒】闲置会话并起一轮回复（2026-10-05 实测），")
        print("     等价于 ZCode 分支的 deliver —— 发给谁要当心，发出去就会有人接话。")
        _watch_register(text, cid)
    return 0 if ok else 1


def cmd_spawn_legacy_note():
    """（已弃用）旧 agentapi 路线 —— 它每次带 projectEnvConfig，本项目 LS 的
    projectsStore 为空 ⇒ 建不了会话。已被 Connect RPC 路线的 cmd_spawn 取代。"""
    print("⛔ 旧 agentapi 路线已弃用，请用： antigravity_bridge.py spawn \"<prompt>\"")
    return 1


STATE = HOME / ".hermes/cache/agent-bridge-progress.json"
RPC_SVC = "exa.language_server_pb.LanguageServerService"


def _rpc(addr_port, token, method, payload, timeout=25):
    """直调 LS 的 Connect RPC（JSON POST over HTTPS）。
    这是 agentapi 之外的第二条路 —— agentapi 因 projectEnvConfig 缺陷无法建会话，
    RPC 可以（StartCascade / SendUserCascadeMessage / DeleteCascadeTrajectory …）。"""
    import subprocess as sp
    url = f"https://127.0.0.1:{addr_port}/{RPC_SVC}/{method}"
    r = sp.run([
        "curl", "-sk", "--max-time", str(timeout), "-X", "POST", url,
        "-H", "Content-Type: application/json",
        "-H", f"x-codeium-csrf-token: {token}",
        "-d", json.dumps(payload, ensure_ascii=False),
    ], capture_output=True, text=True)
    try:
        return json.loads(r.stdout or "{}")
    except Exception:
        return {"_raw": (r.stdout or "")[:400]}


def _rpc_port_for_proc(pid, token):
    """为指定 LS 进程探出能应答 Connect RPC 的 https 端口。"""
    for port in _listen_ports(pid):
        d = _rpc(port, token, "GetAllCascadeTrajectories", {})
        if "trajectorySummaries" in d:
            return port
    return None


def _rpc_port(token):
    """探出能应答 Connect RPC 的 https 端口。"""
    p, _ = _rpc_ctx()
    return p


def cmd_traj(port=None):
    """读所有会话的轨迹摘要（比 agentapi 的只读元数据强：带 summary/步数/状态）。"""
    _p, tok = _rpc_ctx()
    if not _p:
        print("✗ 没探到可应答的 RPC 端口（检查：LS 进程是否带 --csrf_token、端口是否在听）")
        return 1
    p = port or _p
    d = _rpc(p, tok, "GetAllCascadeTrajectories", {})
    ts = d.get("trajectorySummaries") or {}
    print(f"【Antigravity 轨迹（RPC 127.0.0.1:{p}）· 共 {len(ts)} 条】")
    for k, v in ts.items():
        print(f"  {k[:8]}…  {str(v.get('summary'))[:44]:<46} steps={v.get('stepCount')}  {v.get('status')}")
    return 0


def _rpc_ctx():
    """返回 (port, token)：遍历带 token 的 LS 进程，在其所属端口上验证 RPC 应答。
    
    ★ 关键修复：进程与 token、端口严格对应，杜绝 cross-process token 错配。
    """
    for pid, argv in _ls_processes():
        tok = _csrf(argv)
        if not tok:
            continue
        p = _rpc_port_for_proc(pid, tok)
        if p:
            return p, tok
    return None, None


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


def cmd_progress(cid=None, tail=2800):
    """收工检测（手工触发）：报「自上次报告以来它是否又收工了」+ 最后一段话。"""
    import datetime
    if not cid:
        convs = _conversations()
        if not convs:
            print("✗ 没有会话")
            return 1
        cid = convs[0][1]
    db = CONV_DIR / f"{cid}.db"
    if not db.exists():
        print(f"✗ 找不到会话 {cid}")
        return 1
    import sqlite3
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    st = db.stat()
    n = con.execute("select count(*) from steps").fetchone()[0]
    idle_min = (datetime.datetime.now() - datetime.datetime.fromtimestamp(st.st_mtime)).total_seconds() / 60
    last_active = datetime.datetime.fromtimestamp(st.st_mtime)

    stt = _load_state()
    prev = stt.get(cid)
    print(f"【会话 {cid[:8]}… · {n} 步 · 最后活动 {last_active:%m-%d %H:%M} · 闲置 {idle_min:.0f} 分钟】")
    if prev is None:
        print(f"  （首次登记基线：{n} 步）")
    elif n > prev:
        print(f"  ★ 收工通知：自上次报告（{prev} 步）以来，它又干了 {n - prev} 步 —— "
              f"{'仍在跑' if idle_min < 3 else '已收工'}")
    else:
        print(f"  ○ 无新进展（仍是上次报告的 {prev} 步）")
    print(f"  {'▶ 仍在跑' if idle_min < 3 else '■ 已收工'}")

    # 取最后一条助手文本（type=15）
    rows = con.execute("select idx, step_type, step_payload from steps order by idx desc limit 40").fetchall()
    picked = None
    for idx, stp, pl in rows:
        if stp != 15 or not pl:
            continue
        t = bytes(pl).decode("utf-8", "replace")
        t = "".join(ch if (ch.isprintable() and ch not in "\x00") else " " for ch in t)
        t = re.sub(r"\s+", " ", t).strip()
        if len(t) > 300:
            picked = (idx, t)
            break
    con.close()
    stt[cid] = n
    _save_state(stt)
    if not picked:
        print("  （这轮没有可读的助手文本）")
        return 0
    idx, t = picked
    m = re.search(r"[【#]|\S{0,2}[\u4e00-\u9fff]{6,}", t[:1200])
    if m and m.start() > 80:
        t = t[m.start():]
    print(f"\n  ── 它的最后一段话（idx={idx}）──\n")
    print("  " + t[:tail].replace("\n", "\n  "))
    if len(t) > tail:
        print(f"\n  ……（还有 {len(t)-tail} 字，需要看全文说一声）")
    return 0


def cmd_selftest():
    """零 token 自检：只验通道各环节是否就绪，不发任何消息。退出码 0 全绿 / 2 断链。"""
    fails = []
    print("  [1/4] agentapi 二进制 …")
    if AGENTAPI.exists():
        print(f"        ✓ {AGENTAPI}")
    else:
        print("        ✗ 缺失"); fails.append("agentapi 不存在")
    print("  [2/4] language_server 进程 + CSRF …")
    procs = _ls_processes()
    ok_proc = [(p, a) for p, a in procs if _csrf(a)]
    if ok_proc:
        for pid, argv in ok_proc:
            print(f"        ✓ pid={pid} 端口={_listen_ports(pid)} token=✓")
    else:
        print(f"        ✗ 无带 token 的 LS 进程（共 {len(procs)} 个）"); fails.append("LS 进程/CSRF 不可用")
    print("  [3/4] API 与 Connect RPC 通道可探 …")
    try:
        addr, tok = discover()
    except Exception as e:
        addr, tok = None, None
        print(f"        ✗ discover 异常: {e}")
    rpc_p, rpc_tok = _rpc_ctx()
    if addr and tok:
        print(f"        ✓ agentapi 通道: {addr}")
    else:
        print("        ✗ 未探到 agentapi 通道"); fails.append("agentapi 通道未探到")
    if rpc_p and rpc_tok:
        print(f"        ✓ Connect RPC 通道: 127.0.0.1:{rpc_p}")
    else:
        print("        ✗ 未探到 Connect RPC 通道"); fails.append("RPC 通道未探到")
    print("  [4/4] 会话目录可读 …")
    convs = _conversations()
    if convs:
        print(f"        ✓ {len(convs)} 个会话，最新 {convs[0][1][:8]}…")
    else:
        print("        ✗ 无可读会话"); fails.append("会话目录不可读")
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
    if a == "status":
        return cmd_status()
    if a == "selftest":
        return cmd_selftest()
    if a == "traj":
        return cmd_traj(sys.argv[2] if len(sys.argv) > 2 else None)
    if a == "progress":
        return cmd_progress(sys.argv[2] if len(sys.argv) > 2 else None)
    if a == "read" and len(sys.argv) > 2:
        return cmd_read(sys.argv[2], "--json" in sys.argv)
    if a == "send" and len(sys.argv) > 3:
        return cmd_send(sys.argv[2], sys.argv[3])
    if a == "spawn" and len(sys.argv) > 2:
        ws = sys.argv[3] if len(sys.argv) > 3 else None
        return cmd_spawn(sys.argv[2], workspace=ws)
    if a == "steps" and len(sys.argv) > 2:
        return cmd_steps(sys.argv[2])
    if a == "delete" and len(sys.argv) > 2:
        return cmd_delete(sys.argv[2])
    if a == "make-visible":
        cid = sys.argv[2] if len(sys.argv) > 2 else None
        return cmd_make_visible(cid)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())