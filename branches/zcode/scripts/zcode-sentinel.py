#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ZCode 收工哨兵 —— 零 token 的本地事件源（效仿 Bloome 的「消息即事件」，但不接 Bloome）。

职责：盯 ~/.zcode/cli/rollout/ 下的会话记录，一旦某个回合以 finishReason=stop 收尾
      （= ZCode 干完了一轮活），立刻 POST 给本机 Hermes webhook，由 Hermes 起一次 agent 任务。

设计约束：
  · 空闲时零 token、零模型调用、零外网 —— 只做本机文件事件等待
  · 事件驱动（kqueue），不是轮询；30 秒兜底重扫以防漏事件
  · 签名为 GitHub 式 X-Hub-Signature-256: sha256=<hmac>（算法读自 gateway/platforms/webhook.py:259）
  · URL 与密钥从 ~/.hermes/webhook_subscriptions.json 现读（单一真源，本脚本不复制密钥）
  · 去重：记住已触发的 turnId，同一回合绝不重复触发

用法：
  python3 zcode-sentinel.py            # 常驻
  python3 zcode-sentinel.py --once     # 只扫一遍就退出（自检用）
  python3 zcode-sentinel.py --dry      # 扫一遍，只打印将要 POST 的内容，不真发
"""

import argparse
import hashlib
import hmac
import json
import os
import select
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))
ROLLOUT = os.path.expanduser("~/.zcode/cli/rollout")
SUBS_FILE = os.path.expanduser("~/.hermes/webhook_subscriptions.json")
STATE_FILE = os.path.expanduser("~/.hermes/cache/zcode-sentinel.state.json")
LOG_FILE = os.path.expanduser("~/.hermes/logs/zcode-sentinel.log")
ROUTE = "zcode-done"
RESCAN_SECONDS = 30
TEXT_LIMIT = 1200
MAILBOX_ROOT = os.path.expanduser("~/.zcode/mailbox")
BRIDGE_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "zcode-bridge.py")
IDLE_SECONDS = 60   # 该会话静默超过这么久 = 已闲置，此时钩子不会再来，必须唤醒

# ★ 静默闸门（Owner 2026-10-01 定：「只在真出问题时才推，否则纯耗 token」）
#   判据 = 本回合有没有"实质动作"。纯文本回合（报告/探活/答疑）不可能产出可核验的
#   东西，起核验 agent 只是烧 token —— 这类一律静默。
#
# ★ 2026-10-12 修正（Owner 反馈：同一个收工汇报被反复推、纯只读回合也推）：
#   病灶 = 下面这个集合里含 "Bash"。哨兵只数【工具名】、拿不到命令行，
#   于是「跑了一条 grep 查文件」与「改了一个文件」在判据眼里完全一样 ⇒
#   任何碰过 shell 的回合都算"有实质动作" ⇒ 每个回合都起核验 agent 发飞书。
#   修法 = 把 "Bash" 从写类集合里移除：
#     · 真正改文件的回合必用 Edit/Write/MultiEdit/NotebookEdit —— 这一类照样触发
#     · 真出错由 ERROR_MARKERS 兜底 —— 失败回合不会被漏
#     · 纯只读回合（grep/cat/ls/wc 查证）⇒ 静默（这才是 Owner 要的"不要时不时都在汇报"）
#   若将来要更精细（区分 sed -i / rm / git commit 这类写型 shell），
#   需要 App 事件流带 tool 参数 —— 当前事件流不提供，故按工具名先做粗粒度收敛。
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
ERROR_MARKERS = ("失败", "报错", "错误", "Error", "error", "EXIT=1", "exit 1", "exit=1", "Traceback")
TURN_TOOLS_CAP = 400   # turnId 累计表上限，防常驻进程内存膨胀

# ★ App 侧第二条通道（Owner 2026-10-01：「哨兵要两侧兼顾，App 侧当主」）
#   App 回合**不写** cli/rollout，所以旧版只看 rollout 会漏掉 App 上的全部收工。
#   判据改用结构化事件流：~/.zcode/cli/log/zcode-<YYYY-MM-DD>.jsonl 的 "turn.completed"
#   （实测该流覆盖 App 会话：sess_7c3f35ae 当日 1684 行；日志不收回合正文 ⇒ 只带 id 与计数）
APP_LOG_DIR = os.path.expanduser("~/.zcode/cli/log")


def now_cst() -> str:
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S CST")


def log(msg: str) -> None:
    line = f"{now_cst()}  {msg}"
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def load_route() -> tuple:
    """从订阅文件现读 URL 与密钥（不复制密钥到本脚本）。"""
    if not os.path.exists(SUBS_FILE):
        raise SystemExit(f"✗ 找不到订阅文件：{SUBS_FILE}（先跑 hermes webhook subscribe {ROUTE}）")
    with open(SUBS_FILE, encoding="utf-8") as fh:
        subs = json.load(fh)
    for name, sub in subs.items():
        if name == ROUTE or (isinstance(sub, dict) and sub.get("route") == ROUTE):
            url = sub.get("url") or f"http://127.0.0.1:8644/webhooks/{ROUTE}"
            secret = sub.get("secret", "")
            if not secret:
                raise SystemExit("✗ 订阅存在但没有 secret，无法签名")
            return url, secret
    raise SystemExit(f"✗ 订阅文件里没有 {ROUTE} 这条")


def load_state() -> dict:
    try:
        with open(STATE_FILE, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"offsets": {}, "fired": []}


def save_state(state: dict) -> None:
    state["fired"] = state.get("fired", [])[-300:]  # 只留最近 300 个 turnId
    try:
        os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False)
        os.replace(tmp, STATE_FILE)
    except OSError as exc:
        log(f"⚠ 状态写不进去：{exc}")


def rollout_files() -> list:
    try:
        names = [n for n in os.listdir(ROLLOUT) if n.startswith("model-io-") and n.endswith(".jsonl")]
    except OSError:
        return []
    return [os.path.join(ROLLOUT, n) for n in sorted(names)]


def post_event(url: str, secret: str, payload: dict, dry: bool) -> bool:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    sig = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    if dry:
        log(f"[dry] 将 POST {url}  turnId={payload.get('turn_id')}")
        return False  # 干跑绝不能返回 True：否则调用方会把它记入 fired，常驻守护随后认为已投递，事件被整条吞掉
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Hub-Signature-256": sig,
            "X-GitHub-Event": "zcode-done",
        },
        method="POST",
    )
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                log(f"✓ 已投递 {payload.get('turn_id')}  HTTP {resp.status}")
                return True
        except urllib.error.HTTPError as exc:
            log(f"⚠ 投递被拒（第 {attempt}/3 次）HTTP {exc.code} {exc.reason}")
        except Exception as exc:  # noqa: BLE001 — 任何网络异常都重试
            log(f"⚠ 投递失败（第 {attempt}/3 次）{type(exc).__name__}: {exc}")
        time.sleep(2 * attempt)
    log(f"✗ 三次都没投出去，放弃本回合 {payload.get('turn_id')}（事件未丢，记录在此）")
    return False


def pending_mail(session_id: str) -> list:
    """该会话信箱里未读的信（文件名列表）。"""
    d = os.path.join(MAILBOX_ROOT, session_id, "unread")
    try:
        return sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return []


def active_session_id() -> str:
    """当前活跃会话（最新写入的 rollout）。"""
    files = rollout_files()
    if not files:
        return ""
    try:
        newest = max(files, key=os.path.getmtime)
    except OSError:
        return ""
    return os.path.basename(newest).split("model-io-")[-1].replace(".jsonl", "")


def idle_seconds(session_id: str) -> float:
    """该会话多久没动静了。"""
    try:
        return time.time() - os.path.getmtime(os.path.join(ROLLOUT, f"model-io-{session_id}.jsonl"))
    except OSError:
        return 1e9


def rescue_pending(session_id: str) -> None:
    """收工瞬间的兜底取信 —— 「投递 != 唤醒」断层的本地闭环。
    安全护栏（2026-10-17 升级）：
      1. 判目标会话活跃度：死会话（长时间无动静且非最新活跃会话）跳过，防止空转烧额度；
      2. 单轮内同一 session 绝不重复触发唤醒；
      3. 唤醒失败记录清晰日志。
    """
    mail = pending_mail(session_id)
    if not mail:
        return

    act_id = active_session_id()
    idle = idle_seconds(session_id)
    if session_id != act_id and idle > 300:
        log(f"会话 {session_id} 已闲置 {int(idle)}s 且非活跃会话（活跃：{act_id}），跳过兜底唤醒以防空转")
        return

    log(f"检测到未读信 {len(mail)} 封（{', '.join(mail[:3])}{'…' if len(mail) > 3 else ''}）→ 触发兜底唤醒")
    try:
        p = subprocess.run(
            [sys.executable, BRIDGE_SCRIPT, "wake", "-s", session_id, "--prompt", "请读 agent 信箱的新信。", "--wait", "15"],
            capture_output=True, text=True, timeout=60,
        )
    except Exception as exc:  # noqa: BLE001 — 常驻进程不许因此退出
        log(f"⚠ 兜底唤醒调用失败：{type(exc).__name__}: {exc}")
        return
    for line in p.stdout.strip().splitlines():
        log(f"  ▸ {line}")
    left = pending_mail(session_id)
    if left:
        log(f"✗ 兜底唤醒后仍有 {len(left)} 封未读（rc={p.returncode}）")
    else:
        log("✓ 兜底唤醒成功：信箱已排空，信已真正送达")


def app_log_files() -> list:
    """App 侧结构化事件流：~/.zcode/cli/log/zcode-<YYYY-MM-DD>.jsonl

    App 回合不写 cli/rollout，但共享日志模块会把 turn.completed / tool.call.* 写进这份
    事件流（实测覆盖 App 会话）。日期取自 now_cst() 前 10 位，避免新增 import。
    """
    day = now_cst()[:10]
    p = os.path.join(APP_LOG_DIR, f"zcode-{day}.jsonl")
    return [p] if os.path.exists(p) else []


def scan(url: str, secret: str, state: dict, dry: bool) -> int:
    """扫一遍所有 rollout 文件的新增行，命中收工就触发。返回触发数。"""
    fired = set(state.get("fired", []))
    offsets = state.setdefault("offsets", {})
    turn_tools = state.setdefault("turn_tools", {})   # turnId -> {工具名: 次数}
    new_offsets = dict(offsets)
    new_fired = set(fired)
    rescued_sessions = set()
    # ★ 同会话只报一次（Owner 2026-10-17 明令：同一单简报禁止连发多遍）
    #   briefed_sessions: "cli:<sid>"/"app:<sid>" -> "YYYY-MM-DD"；非当天的条目过期清除。
    briefed = state.setdefault("briefed_sessions", {})
    today = now_cst()[:10]
    for k in [k for k, v in briefed.items() if v != today]:
        briefed.pop(k, None)
    hits = 0        # ★ 防御性初始化：原代码从未初始化（潜伏雷），App 侧段无 CLI 活动时会 UnboundLocalError
    silenced = 0

    for path in rollout_files():
        key = os.path.basename(path)
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        start = offsets.get(key, 0)
        if size < start:          # 文件被截断/重建
            start = 0
        if size == start:
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                fh.seek(start)
                chunk = fh.read()
                new_offsets[key] = fh.tell()
        except OSError as exc:
            log(f"⚠ 读不了 {key}：{exc}")
            continue
        for line in chunk.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue          # 半截行：下次全量扫到时再处理
            resp = rec.get("response") or {}
            turn_id = rec.get("turnId") or ""
            # 跨记录按 turnId 聚合本回合的工具调用 —— 「收工」那条记录自身 toolCalls
            # 恒为空，只看它会永远数成 0（这正是旧版 tool_calls 恒 0 的根因）。
            if turn_id:
                for tc in (resp.get("toolCalls") or []):
                    name = str(tc.get("name") or "?")
                    bucket = turn_tools.setdefault(turn_id, {})
                    bucket[name] = bucket.get(name, 0) + 1
                if len(turn_tools) > TURN_TOOLS_CAP:
                    for k in list(turn_tools)[: len(turn_tools) - TURN_TOOLS_CAP]:
                        turn_tools.pop(k, None)
            if resp.get("finishReason") != "stop":
                continue          # 只有收工才触发；中间回合是 tool-calls，不打扰
            if not turn_id or turn_id in fired:
                continue
            text = (resp.get("text") or "").strip()
            # ★ 静默闸门：本回合没有写类动作、收工文本也无错误标记 → 不值得起核验 agent
            tools = turn_tools.get(turn_id) or {}
            write_hits = sum(c for n, c in tools.items() if n in WRITE_TOOLS)
            err_hit = any(k in text for k in ERROR_MARKERS)
            if not write_hits and not err_hit:
                fired.add(turn_id)          # 记为已处理，但不投递、不起 agent
                turn_tools.pop(turn_id, None)
                silenced += 1
                continue
            sid_cli = rec.get("sessionId") or os.path.basename(path).split("model-io-")[-1].replace(".jsonl", "")
            if briefed.get("cli:" + sid_cli) == today:
                # 同会话当天已发过简报 → 静默记档，不再起核验 agent（Owner 2026-10-17 明令）
                fired.add(turn_id)
                turn_tools.pop(turn_id, None)
                silenced += 1
                continue
            payload = {
                "session_id": sid_cli,
                "at": rec.get("completedAt") or now_cst(),
                "model": ((rec.get("model") or {}).get("modelId")) or resp.get("modelId") or "?",
                "tool_calls": sum(tools.values()),   # 按 turnId 聚合后的真实次数（旧版恒 0）
                "duration_ms": rec.get("durationMs"),
                "turn_id": turn_id,
                "text": text[:TEXT_LIMIT] + ("…（已截断）" if len(text) > TEXT_LIMIT else ""),
                "source": "zcode-sentinel",
            }
            if post_event(url, secret, payload, dry):
                new_fired.add(turn_id)
                briefed["cli:" + sid_cli] = today   # ★ 同会话只报一次
                hits += 1
                if not dry and payload["session_id"] not in rescued_sessions:
                    rescued_sessions.add(payload["session_id"])
                    rescue_pending(payload["session_id"])
    # ── App 侧通道（第二条）─────────────────────────────────────────────
    # 判据 = 事件流里的 "turn.completed"；静默闸门 = 本回合 tool.call.started == 0 则丢弃。
    app_turn_tools = state.setdefault("app_turn_tools", {})   # turnId -> {"_calls": n}
    for path in app_log_files():
        key = "app:" + os.path.basename(path)
        try:
            size = os.path.getsize(path)
        except OSError:
            continue
        start = offsets.get(key, 0)
        if size < start:
            start = 0
        if size == start:
            continue
        try:
            with open(path, encoding="utf-8", errors="ignore") as fh:
                fh.seek(start)
                chunk = fh.read()
                new_offsets[key] = fh.tell()
        except OSError as exc:
            log(f"⚠ 读不了 {key}：{exc}")
            continue
        for line in chunk.splitlines():
            if '"turnId"' not in line:
                continue          # 事件流噪音大，先做零成本预筛
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            turn_id = str(ev.get("turnId") or "")
            if not turn_id:
                continue
            name = str(ev.get("event") or "")
            if name == "tool.call.started":
                bucket = app_turn_tools.setdefault(turn_id, {"_calls": 0})
                bucket["_calls"] = bucket.get("_calls", 0) + 1
                if len(app_turn_tools) > TURN_TOOLS_CAP:
                    for k in list(app_turn_tools)[: len(app_turn_tools) - TURN_TOOLS_CAP]:
                        app_turn_tools.pop(k, None)
                continue
            if name != "turn.completed" or turn_id in fired:
                continue
            calls = (app_turn_tools.get(turn_id) or {}).get("_calls", 0)
            # ★ 2026-10-12 修正（Owner 反馈：「收工汇报只需要汇报一次，为什么老是时不时都在汇报」）
            #   原判据 = "工具调用数 == 0 才静默" ⇒ 只要那个回合调过任何一个工具
            #   （哪怕只是 grep 查个文件）就推送 ⇒ 派 4 单 = 4 个回合 = 4 次飞书汇报。
            #   ★ 改为「只在真出问题时才推」（这正是 Owner 2026-10-01 定的原规则）：
            #     App 侧事件流【不带工具名】，无法区分"改了文件"与"查了文件"，
            #     所以这里不靠工具数，只看收工文本有没有错误标记。
            #     正常干活的收工汇报由 Hermes 自己发（它在跟 agent 协作，产出它来汇报），
            #     机制只在"失败/报错"时叫人 —— 这才是"不要时不时都在汇报"。
            app_text = str(ev.get("text") or ev.get("summary") or "")
            err_hit_app = any(k in app_text for k in ERROR_MARKERS)
            if not err_hit_app:
                fired.add(turn_id)
                app_turn_tools.pop(turn_id, None)
                silenced += 1
                continue
            sid_app = str(ev.get("sessionId") or "")
            if briefed.get("app:" + sid_app) == today:
                # 同会话当天已发过简报 → 静默记档（Owner 2026-10-17 明令）
                fired.add(turn_id)
                app_turn_tools.pop(turn_id, None)
                silenced += 1
                continue
            payload = {
                "session_id": sid_app,
                "at": now_cst(),
                "model": "?",
                "tool_calls": calls,
                "duration_ms": ev.get("durationMs"),
                "turn_id": turn_id,
                "text": (f"（App 侧回合 · 事件流不收回合正文）本回合工具调用 {calls} 次。"
                         f"核验请走产物/commit/UI 实况，勿采信自述。"),
                "source": "zcode-sentinel/app",
                "side": "app",
            }
            if dry:
                log(f"[dry] 将 POST {url}  turnId={turn_id}（App 侧 · 工具 {calls} 次）")
            else:
                # 旧代码写 `ok, code = post(...)`，但本模块从未定义 post()（只有 post_event）
                # ⇒ App 侧一旦命中就 NameError → scan() 抛异常 → --once 分支崩在 save_state 之前
                # ⇒ 状态文件永不落盘 ⇒ fired/offsets 冻结 ⇒ 每轮重复投递同一批回合。
                ok = post_event(url, secret, payload, False)
                log(f"{'✓' if ok else '✗'} POST {url}  turnId={turn_id}（App 侧）")
                if ok:
                    briefed["app:" + sid_app] = today   # ★ 同会话只报一次
            new_fired.add(turn_id)
            app_turn_tools.pop(turn_id, None)
            hits += 1

    # 事务提交：只有全流程成功完成后才更新外部 state
    state["offsets"] = new_offsets
    state["fired"] = sorted(new_fired)
    if len(state["fired"]) > 2000:          # 静默闸门后条目增长快，必须封顶
        state["fired"] = state["fired"][-2000:]
    if silenced:
        log(f"静默跳过 {silenced} 个无实质动作的回合（不投递、不起核验 agent）")
    return hits


def main() -> None:
    ap = argparse.ArgumentParser(description="ZCode 收工哨兵（本地事件源，零 token）")
    ap.add_argument("--once", action="store_true", help="只扫一遍就退出")
    ap.add_argument("--dry", action="store_true", help="只打印，不真发")
    args = ap.parse_args()

    url, secret = load_route()
    state = load_state()
    log(f"哨兵启动 | 盯 {ROLLOUT} | 投 {url} | 兜底重扫 {RESCAN_SECONDS}s")

    if args.once or args.dry:
        try:
            n = scan(url, secret, state, args.dry)
        except Exception as exc:
            log(f"⚠ 扫描过程中断：{exc}")
            if not args.dry:
                save_state(state)
            raise
        if args.dry:
            log("[dry] 状态未落盘（干跑无副作用）")
        else:
            save_state(state)
        log(f"单次扫描完成，触发 {n} 个收工事件")
        return

    kq = select.kqueue()
    dirfd = os.open(ROLLOUT, os.O_RDONLY)
    ev = select.kevent(
        dirfd,
        filter=select.KQ_FILTER_VNODE,
        flags=select.KQ_EV_ADD | select.KQ_EV_ENABLE,
        fflags=select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND | select.KQ_NOTE_RENAME | select.KQ_NOTE_DELETE,
    )
    kq.control([ev], 0, 0)
    log("kqueue 已挂上（事件驱动，非轮询）")

    while True:
        try:
            kq.control(None, 1, RESCAN_SECONDS)   # 有事件立刻醒，否则 30s 兜底
        except OSError as exc:
            log(f"⚠ kqueue 异常，退化为定时重扫：{exc}")
            time.sleep(RESCAN_SECONDS)
        try:
            n = scan(url, secret, state, False)
            if n:
                save_state(state)
                log(f"本次触发 {n} 个收工事件")
            # ★ 每轮都查一次信箱（纯本地 ls，零 token 零模型调用）。
            #   断层的真实形态是：它已停住 → 信才投进来 → 不会再有收工事件，
            #   只靠"事件触发"必然漏。这里改为每轮兜底：有未读且它确实闲置 → 唤醒。
            sid = active_session_id()
            if sid and pending_mail(sid) and idle_seconds(sid) > IDLE_SECONDS:
                rescue_pending(sid)
        except Exception as exc:  # noqa: BLE001 — 常驻进程不许因单次异常退出
            log(f"⚠ 扫描期异常（已吞，继续跑）：{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)