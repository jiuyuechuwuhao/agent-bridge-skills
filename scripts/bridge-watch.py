#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bridge-watch.py —— Agent Bridge · 兜底 watcher（方案 B）

作用：派单之后，即使对方【忘了回传】或【崩了】，引擎自己发现它收工，并【代它回传】，
      从而补上「派完就断」的裂缝。

设计铁律（门铃风暴的血泪）：
  ① 先落盘、再通知 —— 去重状态必须在通知之前写完，否则崩在通知后 ⇒ 每轮重报 ⇒ 风暴
  ② 一条任务只通知一次 —— 收工即报，之后静默
  ③ 零 token —— 纯本地读文件/RPC，不调模型

用法：
  bridge-watch.py add --branch codex --session <id> --task <任务号> [--artifact <路径>]
  bridge-watch.py once      # 扫一轮（供 cron 每分钟调用）
  bridge-watch.py status    # 看所有在飞任务

判据（各分支）：
  codex        rollout 尾行出现 task_complete，或文件 N 秒未增长
  antigravity  Connect RPC GetAllCascadeTrajectories → status=IDLE 且 stepCount 停滞
  workbuddy    audit-log 当日条数不变且会话心跳静默
  zcode        已有独立哨兵（cron cf9f70741e49），此处不重复
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
TASKS = HOME / ".hermes/cache/agent-bridge-tasks.json"
NOTIFY = HOME / ".agents/skills/agent-bridge/scripts/agent-bridge-notify.py"
IDLE_SECS = 90          # 文件静止多久算收工
STALL_ROUNDS = 2        # 连续 N 轮无进展才判收工（防抖）


def _load():
    try:
        return json.loads(TASKS.read_text())
    except Exception:
        return {"tasks": []}


def _save(d):
    TASKS.parent.mkdir(parents=True, exist_ok=True)
    TASKS.write_text(json.dumps(d, ensure_ascii=False, indent=1))


# ── 各分支判据 ────────────────────────────────────────────
def probe_codex(t):
    files = sorted(glob.glob(str(HOME / ".codex/sessions/*/*/*/rollout-*.jsonl")),
                   key=os.path.getmtime, reverse=True)
    if not files:
        return "unknown", 0, "无 rollout 文件"
    # 优先按 session_id 匹配
    f = None
    for x in files:
        if t.get("session") and t["session"][:20] in os.path.basename(x):
            f = x
            break
    f = f or t.get("_path") or files[0]
    if not os.path.exists(f):
        return "unknown", 0, "目标文件不存在"
    t["_path"] = f
    size = os.path.getsize(f)
    idle = time.time() - os.path.getmtime(f)
    done_flag = False
    try:
        with open(f, encoding="utf-8", errors="replace") as fh:
            lines = [l for l in fh.read().splitlines() if l.strip()]
        # 严格：取【最后一条非 token 统计类】事件，必须是 task_complete
        for l in reversed(lines[-6:]):
            try:
                d = json.loads(l)
            except Exception:
                continue
            pl = d.get("payload", {}) or {}
            if pl.get("type") in ("token_count",) or d.get("type") == "token_usage_record":
                continue
            done_flag = (pl.get("type") == "task_complete")
            break
    except Exception:
        pass
    if done_flag and idle > 15:
        return "done", size, f"尾行 task_complete 且静止 {int(idle)}s"
    if idle > IDLE_SECS:
        return "done", size, f"文件静止 {int(idle)}s（> {IDLE_SECS}s）"
    return "running", size, f"仍在活动（{int(idle)}s 前有写入）"


def probe_antigravity(t):
    try:
        r = subprocess.run(["python3", str(HOME / ".agents/skills/agent-bridge/branches/"
                                            "antigravity-ide/antigravity_bridge.py"), "traj"],
                           capture_output=True, text=True, timeout=90)
        out = r.stdout or ""
    except Exception as exc:
        return "unknown", 0, f"traj 失败 {exc}"
    cid = (t.get("session") or "")[:8]
    for line in out.splitlines():
        if cid and line.strip().startswith(cid):
            if "IDLE" in line:
                return "done", 0, "CASCADE_RUN_STATUS_IDLE"
            if "RUNNING" in line:
                return "running", 0, "CASCADE_RUN_STATUS_RUNNING"
    return "unknown", 0, "未在轨迹表里找到该会话"


def probe_workbuddy(t):
    # 首选：该会话自己的 jsonl（真实工作信号）；audit-log 仅作兜底
    sid = (t.get("session") or "").strip()
    files = []
    if sid:
        files = sorted(glob.glob(str(HOME / ".workbuddy/projects" / "*" / f"{sid}*.jsonl")),
                       key=os.path.getmtime, reverse=True)
    if files:
        f = files[0]
        size = os.path.getsize(f)
        idle = time.time() - os.path.getmtime(f)
        prev = t.get("last_size") or 0
        grew = size > prev
        if idle > IDLE_SECS and not grew:
            return "done", size, f"会话 jsonl 静止 {int(idle)}s（{size} B）"
        return "running", size, f"会话 jsonl {'增长中' if grew else '活动'}（{int(idle)}s 前 / {size} B）"
    # 兜底：audit-log
    d = HOME / ".workbuddy/audit-log"
    af = sorted(glob.glob(str(d / "*.jsonl")), key=os.path.getmtime, reverse=True)
    if not af:
        return "unknown", 0, "无会话 jsonl、无 audit-log"
    n = sum(1 for _ in open(af[0], encoding="utf-8", errors="replace"))
    idle = time.time() - os.path.getmtime(af[0])
    if idle > IDLE_SECS:
        return "done", n, f"审计流静止 {int(idle)}s"
    return "running", n, f"审计流活动（{int(idle)}s 前）"


PROBES = {"codex": probe_codex, "antigravity-ide": probe_antigravity, "workbuddy": probe_workbuddy}


# ── 子命令 ────────────────────────────────────────────────
def cmd_add(a):
    d = _load()
    d.setdefault("tasks", []).append({
        "task": a.task, "branch": a.branch, "session": a.session or "",
        "artifact": a.artifact or "-", "text_hint": a.text or "-",
        "added_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "state": "running", "last_size": 0, "stall": 0, "notified": False,
    })
    _save(d)
    print(f"✓ 已登记任务 {a.task}（分支 {a.branch}）")
    return 0


def cmd_status(a):
    d = _load()
    ts = d.get("tasks", [])
    if not ts:
        print("（无任务）")
        return 0
    print(f"【Agent Bridge · 在飞任务 {len(ts)} 条】")
    for t in ts:
        flag = "已通知" if t.get("notified") else ("已完成" if t.get("state") == "done" else "在跑")
        print(f"  [{flag}] {t.get('task')} · {t.get('branch')} · {t.get('session','')[:16]} · {t.get('added_at')}")
    return 0


def cmd_once(a):
    d = _load()
    ts = d.get("tasks", [])
    n_done = 0
    for t in ts:
        if t.get("notified") or t.get("state") == "done" and t.get("notified"):
            continue
        fn = PROBES.get(t.get("branch"))
        if not fn:
            continue
        try:
            state, size, why = fn(t)
        except Exception as exc:
            state, size, why = "unknown", 0, f"判据异常 {exc}"
        t["state"] = state
        t["evidence"] = why
        # 防抖：连续两轮 running→done 才认
        if state == "done":
            t["stall"] = t.get("stall", 0) + 1
        else:
            t["stall"] = 0
        t["last_size"] = size
        if state == "done" and t.get("stall", 0) >= STALL_ROUNDS and not t.get("notified"):
            # ★ 铁律：先落盘，再通知
            t["notified"] = True
            t["done_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            _save(d)
            n_done += 1
            print(f"★ 判定收工：{t.get('task')}（{t.get('branch')}）— {why}")
            # 代它回传（走已通的 HMAC 通道）
            cmd = ["python3", str(NOTIFY), "--branch", t.get("branch", "codex"),
                   "--task", t.get("task", "-"), "--session", t.get("session", "-"),
                   "--status", "done",
                   "--text", f"[watcher 兜底] 检测到收工：{why}；对方未主动回传，本条由引擎代发。",
                   "--artifact", t.get("artifact", "-")]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                print("   " + (r.stdout or r.stderr or "").strip()[:200])
            except Exception as exc:
                print(f"   ✗ 代回传失败：{exc}")
    _save(d)
    if not n_done:
        print(f"（本轮无收工事件；在飞 {len([x for x in ts if not x.get('notified')])} 条）")
    return 0


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("add"); p1.add_argument("--branch", required=True)
    p1.add_argument("--session", default=""); p1.add_argument("--task", required=True)
    p1.add_argument("--artifact", default="-"); p1.add_argument("--text", default="-")
    p1.set_defaults(fn=cmd_add)
    sub.add_parser("once").set_defaults(fn=cmd_once)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())