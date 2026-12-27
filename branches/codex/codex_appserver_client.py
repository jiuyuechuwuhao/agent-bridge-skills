#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""codex_appserver_client.py —— 与 Codex App 的 app-server 直接对话（脚本级，零 GUI）。

通道：`codex app-server proxy` 把 stdio 代理到【正在运行的 app-server 控制 socket】
      （即 ~/.codex/ipc/ipc.sock，由 ChatGPT.app 持有）
协议：JSON-RPC（Codex app-server 协议，本机可自证：
      codex app-server generate-json-schema --out <dir>）

用法：
  python3 codex_appserver_client.py rpc <method> ['<json-params>']   # 单次调用
  python3 codex_appserver_client.py threads                          # 会话列表
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time

CODEX = os.path.expanduser("~/.npm-global/bin/codex")
SOCK = os.path.expanduser("~/.codex/ipc/ipc.sock")


class AppServer:
    """通过 `codex app-server proxy` 与运行中的 app-server 对话。"""

    def __init__(self):
        self.p = subprocess.Popen(
            [CODEX, "app-server", "proxy", "--sock", SOCK],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1,
        )
        self._id = 0
        self._lock = threading.Lock()

    def _write(self, obj):
        """LSP 分帧：Content-Length: N\\r\\n\\r\\n + JSON
        依据（本机自证）：App 的 main-C7cfj__D.js 内含 vscode-jsonrpc 的
        "Header must provide a Content-Length property." """
        body = json.dumps(obj, ensure_ascii=False)
        self.p.stdin.write(f"Content-Length: {len(body.encode('utf-8'))}\r\n\r\n{body}")
        self.p.stdin.flush()

    def _read_msg(self, timeout=25):
        deadline = time.time() + timeout
        headers = {}
        while time.time() < deadline:
            line = self.p.stdout.readline()
            if not line:
                time.sleep(0.03)
                continue
            line = line.strip()
            if not line and headers:
                break
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
                if "content-length" in headers:
                    n = int(headers["content-length"])
                    buf = self.p.stdout.read(n)
                    try:
                        return json.loads(buf)
                    except Exception:
                        return None
        return None

    def send(self, method, params=None, timeout=25):
        with self._lock:
            self._id += 1
            rid = self._id
        self._write({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
        deadline = time.time() + timeout
        notices = []
        while time.time() < deadline:
            m = self._read_msg(max(1, int(deadline - time.time())))
            if m is None:
                continue
            if m.get("id") == rid:
                return m, notices
            if "method" in m:
                notices.append(m)
        return {"error": {"code": "TIMEOUT", "message": f"{timeout}s 内无应答"}}, notices

    def close(self):
        try:
            self.p.terminate()
        except Exception:
            pass


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    a = sys.argv[1]
    s = AppServer()
    try:
        init, _ = s.send("initialize", {"clientInfo": {"name": "hermes-bridge", "version": "0.1"}})
        print("initialize →", json.dumps(init, ensure_ascii=False)[:220], "\n")
        if a == "threads":
            r, n = s.send("thread/list", {})
            print("thread/list →", json.dumps(r, ensure_ascii=False)[:1500])
            if n:
                print(f"\n（期间收到 {len(n)} 条通知）")
        elif a == "rpc" and len(sys.argv) > 2:
            params = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
            r, n = s.send(sys.argv[2], params)
            print(f"{sys.argv[2]} →", json.dumps(r, ensure_ascii=False)[:2000])
            for x in n[:5]:
                print("   通知:", json.dumps(x, ensure_ascii=False)[:200])
    finally:
        s.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())