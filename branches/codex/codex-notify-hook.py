#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""codex-notify-hook.py —— Agent Bridge · Codex「回合结束」事件钩子（脚本级入站）

原理：Codex 支持 `notify = ["<可执行>", "<arg>"]`（~/.codex/config.toml 顶层），
      每个回合结束时会调用它，并把事件信息传给该进程。
      ⇒ 这就是【事件驱动】的收工信号，比轮询更根正。

本脚本做三件事（并且【不破坏现有 computer-use】）：
  ① 无条件把原始载荷追加到 ~/.hermes/cache/codex-notify.log（留证据，便于日后核对参数形状）
  ② 转发给原来那个客户端（透传，保持 Codex Computer Use 不变）
  ③ 若这次收工命中 Agent Bridge 在飞任务（bridge-watch 登记表）且尚未通知，
     则调 agent-bridge-notify.py 回传给 Hermes（HMAC 通道）

安装（需 Owner 同意后执行）：
  把 ~/.codex/config.toml 里的
    notify = ["…/SkyComputerUseClient", "turn-ended"]
  换成
    notify = ["/usr/bin/python3", "~/.agents/skills/agent-bridge/branches/codex/codex-notify-hook.py"]
  本脚本会自动把原客户端再调一遍（见 ORIGINAL），所以功能不丢。
"""
from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
LOG = HOME / ".hermes/cache/codex-notify.log"
TASKS = HOME / ".hermes/cache/agent-bridge-tasks.json"
NOTIFY = HOME / ".agents/skills/agent-bridge/scripts/agent-bridge-notify.py"

# 原来的客户端（透传用）—— 若配置里换了，改这里
ORIGINAL = [
    str(HOME / ".codex/computer-use/Codex Computer Use.app/Contents/SharedSupport/"
                "SkyComputerUseClient.app/Contents/MacOS/SkyComputerUseClient"),
    "turn-ended",
]


def _log(entry: dict):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _capture_payload():
    """Codex 可能用 stdin 或 argv 传事件信息 —— 两种都收。"""
    argv = sys.argv[1:]
    stdin_data = ""
    try:
        if not sys.stdin.isatty():
            stdin_data = sys.stdin.read()
    except Exception:
        pass
    return argv, stdin_data


def _active_tasks():
    try:
        d = json.loads(TASKS.read_text())
        return [t for t in d.get("tasks", []) if not t.get("notified")]
    except Exception:
        return []


def _handle_turn_end(payload_text: str):
    """把这次回合结束，收敛到在飞任务上（若有）。"""
    tasks = _active_tasks()
    if not tasks:
        return None
    sid = ""
    try:
        d = json.loads(payload_text) if payload_text.strip().startswith("{") else {}
        sid = str(d.get("session_id") or d.get("thread_id") or d.get("conversation_id") or "")
    except Exception:
        pass
    # 匹配：会话号命中，或只有一个在飞任务（保守：单任务时才自动认）
    hit = None
    for t in tasks:
        if sid and t.get("session") and sid.startswith(t["session"][:12]):
            hit = t
            break
    if not hit and len(tasks) == 1:
        hit = tasks[0]
    if not hit:
        return None
    cmd = ["python3", str(NOTIFY), "--branch", hit.get("branch", "codex"),
           "--task", hit.get("task", "-"), "--session", hit.get("session", "-"),
           "--status", "done",
           "--text", f"[notify 钩子] Codex 回合结束事件触发（会话 {sid or '未知'}）",
           "--artifact", hit.get("artifact", "-")]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        return (r.stdout or r.stderr or "").strip()[:200]
    except Exception as exc:
        return f"回传失败 {exc}"


def main():
    argv, stdin_data = _capture_payload()
    entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "argv": argv,
             "stdin": stdin_data[:2000]}
    relay = _handle_turn_end(stdin_data or " ".join(argv))
    entry["relayed"] = relay
    _log(entry)
    # 透传给原客户端（保持原功能）
    if os.path.exists(ORIGINAL[0]):
        try:
            subprocess.run(ORIGINAL, input=stdin_data, capture_output=True,
                           text=True, timeout=20)
            entry["original_ok"] = True
        except Exception as exc:
            entry["original_ok"] = f"err {exc}"
    if relay:
        print(f"✓ 已回传：{relay}")
    return 0


if __name__ == "__main__":
    sys.exit(main())