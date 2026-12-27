#!/usr/bin/env python3
"""Kiro Crew bridge — 终端优先（HTTP Gateway API），不用 CDP。

通道原理（2026-12-11 实测）：
  KiroCrew.app 内置 gateway 监听 127.0.0.1:5476，`kirocrew token` 打印带 token 的仪表盘 URL。
  所有会话操作都有 HTTP 接口，token 用 ?token= 传：
    GET  /api/chat/slots                        → 会话列表（key 形如 chat-3-1796512144，agent=kirocrew）
    GET  /api/sessions/dashboard_<slot>         → 该会话全部消息 [{role, content}]
    POST /api/chat  {"agent":"kirocrew","message":"..."}            → 新建会话并发言
    POST /api/chat  {"slot":"chat-3-...","agent":"kirocrew","message":"..."} → 投进指定会话
  发送返回 SSE 流，最后一条 type=assistant 即回复。

用法：
  kiro_crew_bridge.py status
  kiro_crew_bridge.py slots
  kiro_crew_bridge.py new "正文"                 → 新建会话，打印 slot
  kiro_crew_bridge.py send <slot> "正文"          → 投进指定会话
  kiro_crew_bridge.py read <slot> [N]            → 读最近 N 条（默认 10）
  kiro_crew_bridge.py selftest                   → 只读自检（不发送）
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:5476"
AGENT = "kirocrew"

# ── 容错参数（2026-12-13 t-wb-wave4）──────────────────────────────────────────
# 背景：本脚本原实现在三处按固定下标取 argv（sys.argv[2]/[3]），缺参直接抛
# IndexError: list index out of range —— 报错形态是「脚本崩」而不是「用法提示」，
# 调用方（Hermes 的 shell 管道 tail -2）只能看到残缺 traceback，会被误读成
# gateway 故障，而 gateway 本身 HTTP 200 健康。故三处收口：
#   ① argv 安全取参（缺参给用法 + exit 2，不再 traceback）
#   ② token 获取加重试（gateway 刚起/忙时第一次可能拿不到）
#   ③ SSE 流解析逐行加固（非 data: 行、坏 JSON、空行一律跳过而非崩）
TOKEN_RETRIES = int(os.environ.get("KIRO_TOKEN_RETRIES", "3"))
TOKEN_RETRY_SLEEP = float(os.environ.get("KIRO_TOKEN_RETRY_SLEEP", "1.5"))
POST_RETRIES = int(os.environ.get("KIRO_POST_RETRIES", "2"))


def _token_once():
    out = subprocess.run(["kirocrew", "token"], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    stdout = (out.stdout or "").strip()
    if not stdout:
        return None, _err_hint(out.stderr)
    lines = stdout.splitlines()
    if not lines:
        return None, "kirocrew token 输出为空"
    line = lines[-1].strip()
    if "token=" not in line:
        return None, "kirocrew token 最后一行无 token=：%s" % line[:200]
    tok = line.split("token=", 1)[1].strip()
    return (tok or None), (None if tok else "token 为空串")


def _err_hint(stderr: str) -> str:
    """从 kirocrew 的 stderr 里挑出真正的原因行（前面常有一长串 config WARNING）。"""
    keep = []
    for ln in (stderr or "").splitlines():
        t = ln.strip()
        if not t:
            continue
        if "superseded default" in t or "config defaults" in t:
            continue
        if t.startswith("❌") or "refused" in t or "code " in t or "Error" in t:
            keep.append(t)
    return " | ".join(keep)[:300] if keep else "kirocrew token 无输出（可能不在 PATH）"


def _token():
    """取 gateway token；优先环境变量（Python 子进程无 tty 时 kirocrew CLI 会挂死），
    否则退回 CLI 取（shell 有 tty 场景）。失败重试 TOKEN_RETRIES 次后给出可操作提示。"""
    import os
    env_tok = (os.environ.get("KIROCREW_GATE_TOKEN") or "").strip()
    if env_tok:
        return env_tok
    last = None
    for i in range(max(1, TOKEN_RETRIES)):
        tok, err = _token_once()
        if tok:
            return tok
        last = err
        if i < TOKEN_RETRIES - 1:
            time.sleep(TOKEN_RETRY_SLEEP)
    raise SystemExit(
        "拿不到 gateway token（已重试 %d 次，末次原因：%s）\n"
        "  先确认 KiroCrew 在跑：kirocrew status\n"
        "  若 status 正常而本脚本仍 403，属 gateway 的 owner 进程校验拒绝（沙箱内进程），"
        "需在 gateway 宿主进程内取 token。" % (TOKEN_RETRIES, last)
    )


def _get(path, timeout=20):
    """GET 一个 gateway 接口；连接抖动/5xx 重试一次，4xx 直接抛出（不掩盖鉴权错误）。"""
    url = f"{BASE}{path}{'&' if '?' in path else '?'}token={_token()}"
    last = None
    for i in range(2):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                pass
            if e.code < 500:
                raise SystemExit(f"gateway {path} 返回 HTTP {e.code}：{body or e.reason}")
            last = f"HTTP {e.code} {body}"
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last = f"{type(e).__name__}: {e}"
        if i == 0:
            time.sleep(1.0)
    raise SystemExit(f"gateway {path} 请求失败（已重试 2 次）：{last}")


def _slot_running(slot):
    """该会话当前是否在跑（running 字段），用来决定「排队」还是「插话」。"""
    try:
        for s in _get("/api/chat/slots"):
            if s.get("key") == slot:
                return bool(s.get("running"))
    except Exception:
        pass
    return False


def _parse_sse(r, state):
    """把 SSE 响应体解析进 state（原地累加）。返回 True 表示收到 assistant 终结帧。

    加固点（2026-12-13）：原实现假设每行都是合法 `data: {json}`，遇到
    ① 末尾无换行的截断行 ② 非 data 前缀的心跳/注释行 ③ `data:` 后为空
    都与正常帧同路径处理；本函数把它们全部降级为「跳过」，
    并在收集到 assistant 时立即返回，避免继续读已关闭的流触发异常。
    """
    for raw in r:
        line = raw.decode("utf-8", "replace").strip()
        if not line or line.startswith(":"):
            continue
        if line.startswith("data:"):
            body = line[5:].strip()
        elif line.startswith("event:"):
            state["events"].append(line[6:].strip())
            continue
        else:
            # 非 SSE 行（可能是纯文本报错或代理插入内容），留证但不中断
            state["noise"].append(line[:200])
            continue
        if not body or body == "[DONE]":
            continue
        try:
            ev = json.loads(body)
        except json.JSONDecodeError:
            state["noise"].append("BADJSON:" + body[:160])
            continue
        if not isinstance(ev, dict):
            state["noise"].append("NONDICT:" + body[:160])
            continue
        t = ev.get("type")
        if t == "chunk":
            state["chunks"].append(str(ev.get("content") or ""))
        elif t == "assistant":
            state["assistant"] = str(ev.get("content") or "")
            return True
        elif t in ("receipt", "done", "queued", "steered"):
            state["receipt"] = ev
        elif t == "error":
            raise SystemExit(f"KiroCrew 返回错误：{ev.get('content')}")
    return False


def _post_chat(payload, timeout=180):
    """POST /api/chat。busy 时两种语义：
       steer=True  → 插进当前轮（引导，不排队）
       steer=False → 排在该轮之后（默认）

    返回 (text, state)。state 里带 chunk/assistant/receipt 与 noise（加固留证）。
    失败重试 POST_RETRIES 次；每次重建 token（token 短时效，重试旧 token 必 403）。
    """
    payload = dict(payload)
    last_err = None
    state_prev_noise = []  # 上一轮的 noise（跨轮保留·防重复投递判据）
    for attempt in range(max(1, POST_RETRIES)):
        state = {"chunks": [], "assistant": None, "receipt": {}, "noise": [], "events": []}
        # 12-14 痛批根治：上一轮 noise 里若已有网关受理回执（ok/queued/steered），
        # 说明消息服务器已收下，重试会造成同文重复排队（曾致"已插入+排队中"双份）。
        # 受理判据成立时禁止重试，直接以回读作为送达验证。
        if any(('\"ok\": true' in n or '\"queued\": true' in n or '\"steered\": true' in n) for n in state_prev_noise):
            break
        try:
            url = f"{BASE}/api/chat?token={_token()}"
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                done = _parse_sse(r, state)
            if done or state["assistant"] is not None or state["chunks"]:
                break
            last_err = "SSE 流结束但未收到 assistant/chunk 帧（noise=%s）" % (state["noise"][:4],)
        except SystemExit:
            raise
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                pass
            last_err = f"HTTP {e.code} {body or e.reason}"
            if e.code < 500 and e.code != 429:
                break
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
        if attempt < max(1, POST_RETRIES) - 1:
            state_prev_noise = list(state["noise"])
            time.sleep(2.0)
    else:
        # 12-14 根治：无 assistant 帧但网关已受理（ok/queued/steered）＝消息已进会话，
        # 不算失败，禁抛错（送达以回读为准）；真正未受理才抛错。
        if not any(('\"ok\": true' in n or '\"queued\": true' in n or '\"steered\": true' in n) for n in state_prev_noise):
            raise SystemExit(f"POST /api/chat 失败（已重试 {POST_RETRIES} 次）：{last_err}")
        print("[accepted-no-frames] 网关已受理（见 noise 回执）·无 assistant 帧·以回读验证送达")

    text = (state["assistant"] if state["assistant"] is not None else "".join(state["chunks"])).strip()
    receipt = state["receipt"] if isinstance(state["receipt"], dict) else {}
    if receipt.get("steered") or receipt.get("queued"):
        tag = "已插入当前轮（steer）" if receipt.get("steered") else "已排队（queued）"
        return f"[{tag}] {text}".strip(), state
    return text, state


def cmd_status():
    token = _token()
    health = _get("/api/health")
    slots = _get("/api/chat/slots")
    print("【Kiro Crew 桥 · 状态】")
    print(f"  gateway : {BASE}  ok={health.get('ok')}  v{health.get('version')}")
    print(f"  token   : 已取到（{len(token)} 字符，不明文回显）")
    print(f"  会话数  : {len(slots)}")


def cmd_slots():
    for s in _get("/api/chat/slots"):
        print(f"{s.get('key')}\t{s.get('agent')}\tmessages={s.get('messages')}\t{(s.get('title') or '')[:40]}")


def cmd_new(text, steer=False):
    reply, state = _post_chat({"agent": AGENT, "message": text, "steer": steer})
    print(reply)
    if state.get("noise"):
        print(f"[SSE 噪声 {len(state['noise'])} 行，已跳过] {state['noise'][:3]}")
    slots = _get("/api/chat/slots")
    if slots:
        print(f"[slot] {slots[0].get('key')}")


def cmd_send(slot, text, steer=None):
    """steer 缺省固定 True（Owner 2026-12-14 钉：所有派单一律 steer·空闲时网关按普通发处理·
    忙时插当前轮·插不进由网关转排队必达）。显式传 queue 才排队；传 auto 恢复自动判断。"""
    busy = _slot_running(slot)
    if steer is None:
        steer = True
    use = bool(steer)
    print(f"[{'busy' if busy else 'idle'}] steer={use}")
    reply, state = _post_chat({"slot": slot, "agent": AGENT, "message": text, "steer": use})
    print(reply)
    if state.get("noise"):
        print(f"[SSE 噪声 {len(state['noise'])} 行，已跳过] {state['noise'][:3]}")
    if not reply.strip():
        raise SystemExit("⚠ 已投出但未取到正文（可能仍在生成）；用 read <slot> 回读确认")


def cmd_read(slot, n=10):
    rows = _get("/api/sessions/dashboard_" + urllib.parse.quote(slot))
    for m in rows[-int(n):]:
        role = m.get("role") or "?"
        content = str(m.get("content") or "").replace("\n", " ")
        print(f"[{role}] {content[:600]}")


def cmd_selftest():
    cmd_status()
    slots = _get("/api/chat/slots")
    if not slots:
        raise SystemExit("✗ 没有任何会话")
    key = slots[0]["key"]
    rows = _get("/api/sessions/dashboard_" + urllib.parse.quote(key))
    print(f"✓ 只读自检通过：会话 {key} 可读，{len(rows)} 条消息")


def _argv(n, usage):
    """安全取参数：缺参给用法并 exit 2，不再抛 IndexError（2026-12-13 修）。"""
    if len(sys.argv) <= n:
        print(f"用法：{usage}\n\n{__doc__}", file=sys.stderr)
        sys.exit(2)
    return sys.argv[n]


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    c = sys.argv[1]
    try:
        if c == "status":
            cmd_status()
        elif c == "slots":
            cmd_slots()
        elif c == "new":
            cmd_new(_argv(2, "kiro_crew_bridge.py new \"正文\""))
        elif c == "send":
            slot = _argv(2, "kiro_crew_bridge.py send <slot> \"正文\" [steer|queue]")
            text = _argv(3, "kiro_crew_bridge.py send <slot> \"正文\" [steer|queue]")
            mode = sys.argv[4] if len(sys.argv) > 4 else None
            cmd_send(slot, text, None if mode is None else (mode == "steer"))
        elif c == "read":
            slot = _argv(2, "kiro_crew_bridge.py read <slot> [N]")
            cmd_read(slot, sys.argv[3] if len(sys.argv) > 3 else 10)
        elif c == "selftest":
            cmd_selftest()
        else:
            raise SystemExit(f"未知命令：{c}\n\n{__doc__}")
    except KeyboardInterrupt:
        raise SystemExit("已中断")