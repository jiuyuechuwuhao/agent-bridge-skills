#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
agent-bridge-notify.py —— Agent Bridge · 入站回传（双向通道的"回"这一半）

任何智能体（Codex / Antigravity / WorkBuddy / Claude Code / ZCode …）在【收工】时
跑这一行，就能把"我干完了"推给 Hermes：Hermes 会被唤起、独立核验真产物、再推给 Owner。

用法：
  python3 agent-bridge-notify.py \
      --branch codex \
      --task   WB-APP-20261006-01 \
      --session <session-id> \
      --status done \
      --text   "已打通 WorkBuddy 写通道，验证回复 WB-OK" \
      --artifact "/path/to/deliverable"

可选：
  --branch   分支名（决定投到哪个订阅：<branch>-done；默认 codex）
  --url      直接指定完整 webhook URL（覆盖 --branch）
  --status   done | blocked | failed（默认 done）
  --dry      只打印不发送（自检用）

机制：POST http://127.0.0.1:8644/webhooks/<branch>-done
      HMAC-SHA256 签名放 X-Hub-Signature-256（格式 "sha256=<hex>"）
      secret 从 ~/.hermes/webhook_subscriptions.json 现读，不写死、不打印
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HOME = Path.home()
SUBS = HOME / ".hermes/webhook_subscriptions.json"
DEFAULT_HOST = "http://127.0.0.1:8644"


def _load_sub(name: str):
    """从订阅文件里取出该订阅的 secret 与其 route path。"""
    try:
        d = json.loads(SUBS.read_text())
    except Exception as exc:
        print(f"✗ 读不到订阅文件 {SUBS}: {exc}")
        return None, None
    items = d if isinstance(d, list) else d.get("subscriptions", d)
    if isinstance(items, dict):
        items = [dict(v, name=k) for k, v in items.items()]
    for it in (items or []):
        if it.get("name") == name:
            return it.get("secret"), it.get("path") or f"/webhooks/{name}"
    return None, None


def main() -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--branch", default="codex")
    ap.add_argument("--url", default=None)
    ap.add_argument("--task", default="-")
    ap.add_argument("--session", dest="session_id",
                    default=os.environ.get("AGENT_BRIDGE_SESSION_ID", "-"))
    ap.add_argument("--status", default="done")
    ap.add_argument("--text", default="-")
    ap.add_argument("--artifact", default="-")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    sub_name = f"{a.branch}-done"
    secret, route = _load_sub(sub_name)
    url = a.url or f"{DEFAULT_HOST}{route}"
    if not secret and not a.url:
        print(f"✗ 没找到订阅 {sub_name}（先 hermes webhook subscribe {sub_name} …）")
        return 2

    payload = {
        "branch": a.branch,
        "task": a.task,
        "session_id": a.session_id,
        "status": a.status,
        "text": a.text,
        "artifact": a.artifact,
        "at": time.strftime("%Y-%m-%d %H:%M:%S CST"),
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    hdrs = {"Content-Type": "application/json", "X-GitHub-Event": sub_name}
    if secret:
        hdrs["X-Hub-Signature-256"] = "sha256=" + hmac.new(
            secret.encode("utf-8"), body, hashlib.sha256).hexdigest()

    if a.dry:
        print("[dry] POST", url)
        print("[dry] payload:", json.dumps(payload, ensure_ascii=False))
        return 0

    req = urllib.request.Request(url, data=body, headers=hdrs, method="POST")
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                print(f"✓ 已回传（HTTP {resp.status}）→ {url}")
                print(f"  任务 {a.task} · 分支 {a.branch} · 状态 {a.status}")
                return 0
        except urllib.error.HTTPError as exc:
            print(f"⚠ 被拒（第 {attempt}/3）HTTP {exc.code} {exc.reason}")
        except Exception as exc:  # noqa: BLE001
            print(f"⚠ 失败（第 {attempt}/3）{type(exc).__name__}: {exc}")
        time.sleep(2 * attempt)
    print("✗ 三次都没投出去")
    return 1


if __name__ == "__main__":
    sys.exit(main())