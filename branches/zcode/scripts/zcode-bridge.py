#!/usr/bin/env python3
"""
zcode-bridge.py —— Hermes ↔ ZCode 会话桥

用途：不经人工转达，直接读 ZCode 的会话记录、直接向它投递指令。

机制（全部从 ZCode 本体 app.asar/glm/zcode.cjs 读源码得出，非猜测）：

  读  ← ~/.zcode/cli/rollout/model-io-<sessId>.jsonl
        每次 LLM 调用一条 JSONL（type=model_io）：
          request.body.messages  对话上下文
          response.text          助手正式文本
          response.reasoningText 助手推理（过程可见）
          response.toolCalls[]   工具调用（name + input）
          turnId / model.modelId / startedAt / durationMs

  写  → ~/.zcode/mailbox/<sessId>/unread/<任意>.json
        信封格式（源码 parseEnvelope 逐字段校验，缺失即拒收）：
          { "version": 1, "messageId": str, "fromSessionId": str,
            "toSessionId": str, "content": str, "createdAt": str }
        ZCode 在 UserPromptSubmit / PostToolUse / Stop 钩子上排空，
        注入为 <session-message source="mailbox" ...>，随后文件移入 read/。

  ⚠ 前置开关：ZCode 启动环境须有 ZCODE_MESSAGE_ENABLED=1（或 true）。
     源码门控：function Hzo(e){ return e.ZCODE_MESSAGE_ENABLED==="1" || ...==="true" }
     门控为假 → 根本不创建 sessionMailboxPort → unread/ 里的文件永远不会被读。
     检查本脚本 status 会直接报出来。

用法：
  python3 zcode-bridge.py status
  python3 zcode-bridge.py sessions
  python3 zcode-bridge.py read [--session ID] [--turns N] [--reasoning]
  python3 zcode-bridge.py send --text "..." [--session ID] [--dry]
  python3 zcode-bridge.py mailbox [--session ID]
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

import zcode_cdp

HOME = os.path.expanduser("~")
ROLLOUT_DIR = f"{HOME}/.zcode/cli/rollout"
MAILBOX_ROOT = os.environ.get("ZCODE_MAILBOX_ROOT", f"{HOME}/.zcode/mailbox")
LOG_DIR = f"{HOME}/.zcode/cli/log"
ZCODE_CLI = os.path.expanduser("~/.local/bin/zcode")
SESS_RE = re.compile(r"^sess_[A-Za-z0-9._-]+$")   # 与 ZCode 同款校验
CST = timezone(timedelta(hours=8))


def cst_iso(ts=None):
    """ts 可为 epoch 毫秒（int/float）或 ISO 字符串；None 取当前时间"""
    if isinstance(ts, str):
        try:
            d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            if d.tzinfo is None:
                d = d.replace(tzinfo=timezone.utc)
            return d.astimezone(CST).strftime("%Y-%m-%d %H:%M:%S CST")
        except ValueError:
            return ts
    if isinstance(ts, (int, float)):
        return datetime.fromtimestamp(ts / 1000, CST).strftime("%Y-%m-%d %H:%M:%S CST")
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S CST")


# ── 会话发现 ───────────────────────────────────────────────────────────
def session_rollout(sess):
    return f"{ROLLOUT_DIR}/model-io-{sess}.jsonl"


def latest_turn(sess):
    """读 rollout，返回 (turnId, startedAt) —— 判定「ZCode 真开了新回合」的唯一可靠判据。

    ★ 为什么必须换判据（2026-10-15 立 · 此前 SKILL 标「待修入脚本」）：
      旧判据 = unread/ 物理清零。但【信件可被取走却不搬文件】——
      清零可能只是它自己的钩子跑了一下、或用户顺手一敲，
      并不代表 ZCode 真的读了这封信并开始干活 ⇒ 判据本身不可靠（假绿）。

      唯一可靠判据 = App 侧出现【新 turnId】。rollout 是 ZCode 自己的
      model-io 记录：只要它真处理了这封信、开始调模型，就会出现一个新 turnId。
      （同一回合内多次 API 往返共享同一个 turnId ⇒ 比的是「ID 变新」而不是「行数变多」。）

    返回 (turnId, startedAt)；取不到返回 (None, None)。
    """
    p = session_rollout(sess)
    if not os.path.exists(p):
        return None, None
    turn, at = None, None
    try:
        with open(p, encoding="utf-8", errors="ignore") as f:
            for ln in f:
                if '"turnId"' not in ln:
                    continue
                try:
                    o = json.loads(ln)
                except Exception:
                    continue
                sid = str(o.get("sessionId") or "")
                # 保守：只认本会话的记录（sessionId 形如 sess_xxx，参数可能带/不带 sess_ 前缀）
                if sid and sid != sess and not sid.endswith(sess.lstrip("sess_")):
                    continue
                t = o.get("turnId")
                if t:
                    turn, at = t, o.get("startedAt")
    except Exception:
        return None, None
    return turn, at


def list_sessions():
    out = []
    for p in glob.glob(f"{ROLLOUT_DIR}/model-io-sess_*.jsonl"):
        sess = os.path.basename(p)[len("model-io-"):-len(".jsonl")]
        st = os.stat(p)
        out.append({"session": sess, "path": p, "mtime": st.st_mtime,
                    "size": st.st_size})
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out


def get_latest_session_from_log():
    """从 ~/.zcode/cli/log/ 倒序查找最近活跃的 session_id（秒级实时权威真理源）"""
    logs = sorted(glob.glob(f"{LOG_DIR}/*.jsonl"))
    if not logs:
        return None
    latest_log = logs[-1]
    try:
        size = os.path.getsize(latest_log)
        with open(latest_log, "rb") as f:
            # 读尾部 1MB
            f.seek(max(0, size - 1_000_000))
            lines = f.read().decode("utf-8", "ignore").splitlines()
        for line in reversed(lines):
            if '"sessionId":"sess_' in line:
                try:
                    data = json.loads(line)
                    sess = data.get("sessionId")
                    if sess and SESS_RE.match(sess):
                        return sess
                except Exception:
                    continue
    except Exception:
        pass
    return None


def active_session():
    """活跃会话判定：优先以运行时事件日志为实时真理源，若无则按 rollout mtime 兜底"""
    latest_sess = get_latest_session_from_log()
    if latest_sess:
        p = session_rollout(latest_sess)
        mtime = os.path.getmtime(p) if os.path.exists(p) else time.time()
        size = os.path.getsize(p) if os.path.exists(p) else 0
        return {"session": latest_sess, "path": p, "mtime": mtime, "size": size, "source": "log"}

    ss = list_sessions()
    if ss:
        s0 = ss[0]
        s0["source"] = "rollout"
        return s0
    return None


def resolve_session(arg):
    if arg:
        if not SESS_RE.match(arg):
            sys.exit(f"✗ 非法 session id（须匹配 sess_[A-Za-z0-9._-]+）：{arg}")
        return arg
    a = active_session()
    if not a:
        sys.exit("✗ 找不到任何 rollout 或日志会话记录")
    return a["session"]


# ── 读：rollout ────────────────────────────────────────────────────────
def tail_jsonl(path, max_bytes=12_000_000):
    """只读文件尾部，避免把上百 MB 全吞入内存"""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        seeked = max(0, size - max_bytes)
        f.seek(seeked)
        chunk = f.read().decode("utf-8", "ignore")
    parts = chunk.split("\n")
    # 只有真从文件中段截断（seeked>0）时，首元素才是半截行，需丢弃；
    # 文件小于窗口（seeked==0）时首行本就是完整记录，丢了就整条不见。
    # 踩过：rollout 可能是「单行巨记录」（一条几百 KB），旧写法把唯一那条丢掉，
    # read 直接报「尾部未取到完整记录」——文件明明只有 0.5 MB。
    body_parts = parts[1:] if seeked > 0 else parts
    lines = [p for p in body_parts if p.strip().startswith("{")]
    recs = []
    for l in lines:
        try:
            recs.append(json.loads(l))
        except json.JSONDecodeError:
            continue
    return recs


def summarize(rec, with_reasoning=False):
    r = rec.get("response") or {}
    req = rec.get("request") or {}
    body = req.get("body") or {}
    msgs = body.get("messages") or []
    last_user = ""
    for m in reversed(msgs):
        if isinstance(m, dict) and m.get("role") == "user":
            c = m.get("content")
            last_user = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)[:400]
            break
    tools = [
        {"name": t.get("name"), "input": json.dumps(t.get("input", {}), ensure_ascii=False)[:300]}
        for t in (r.get("toolCalls") or []) if isinstance(t, dict)
    ]
    d = {
        "turnId": rec.get("turnId"),
        "at": cst_iso(rec.get("startedAt")),
        "model": (rec.get("model") or {}).get("modelId"),
        "durationMs": rec.get("durationMs"),
        "finishReason": r.get("finishReason"),
        "text": (r.get("text") or "").strip(),
        "toolCalls": tools,
        "lastUserMessage": last_user[:400],
    }
    if with_reasoning:
        d["reasoning"] = (r.get("reasoningText") or "").strip()
    return d


# ── 写：mailbox ────────────────────────────────────────────────────────
def mailbox_dirs(sess):
    return (f"{MAILBOX_ROOT}/{sess}/unread", f"{MAILBOX_ROOT}/{sess}/read")


def mailbox_state(sess):
    u, r = mailbox_dirs(sess)
    return {
        "unread": sorted(os.listdir(u)) if os.path.isdir(u) else None,
        "read": sorted(os.listdir(r)) if os.path.isdir(r) else None,
    }


def message_enabled():
    """ZCode 是否在启用态。

    做法：扫整棵 ZCode 进程树（外壳 + 会话运行时 + 运行时派生的 MCP 子进程），
    只要有一个进程环境里带 ZCODE_MESSAGE_ENABLED=1/true 就算启用。

    ⚠ 坑（实测踩过）：`zcode-cli` / `zcode-host-*` 这类二进制会把 env 区清零，
      `ps eww` 读它们返回的 env 是空的 —— 据此判「未启用」是错的。
      要看它们**亲生的子进程**（MCP 服务器等）：子进程能读到，父进程必然也有。
      所以本函数只把「有 env 区可读」的进程当证据，"读不到 env"的进程一律跳过，
      绝不当作反证。
    """
    try:
        import subprocess
        keys = ("ZCODE_MESSAGE_ENABLED=1", "ZCODE_MESSAGE_ENABLED=true")
        pids = set()
        for pat in ("ZCode", "zcode-cli", "zcode-host", "zcode-node"):
            out = subprocess.run(["pgrep", "-f", pat], capture_output=True, text=True).stdout.split()
            pids.update(out)
        readable = 0
        for pid in pids:
            out = subprocess.run(["ps", "eww", "-o", "command=", "-p", pid],
                                 capture_output=True, text=True).stdout
            if "PATH=" not in out:      # 该进程 env 区不可读 → 跳过，不作反证
                continue
            readable += 1
            if any(k in out for k in keys):
                return True
        return False if readable else None
    except Exception:
        return None


def _watch_register(text, session=""):
    """投递成功后的盯梢登记（投递回执 = 登记凭证）；失败绝不影响投递结果。"""
    try:
        _p = os.path.expanduser("~/.hermes/skills/auto-cruise/bin")
        if _p not in sys.path:
            sys.path.insert(0, _p)
        from watch_registry import register_bridge_delivery
        return register_bridge_delivery(
            branch="zcode", session=str(session or ""), text=str(text or ""),
            source="bridge:zcode")
    except Exception:
        return None


def send(sess, text, dry=False):
    u, _ = mailbox_dirs(sess)
    mid = f"hermes-{uuid.uuid4().hex[:12]}"
    env = {
        "version": 1,
        "messageId": mid,
        "fromSessionId": "hermes",
        "toSessionId": sess,
        "content": text,
        "createdAt": datetime.now(CST).isoformat(timespec="seconds"),
    }
    fn = f"{u}/{mid}.json"
    if dry:
        print(f"[--dry] 将写入 {fn}\n{json.dumps(env, ensure_ascii=False, indent=2)}")
        return fn
    os.makedirs(u, exist_ok=True)
    with open(fn, "w", encoding="utf-8") as f:
        json.dump(env, f, ensure_ascii=False)
    print(f"✓ 已入队 {fn}")
    _watch_register(text, sess)
    me = message_enabled()
    if me is False:
        print("⚠ ZCode 进程环境未见 ZCODE_MESSAGE_ENABLED=1 —— 邮件箱未启用，本文件不会被读取。")
        print("  启用：让 ZCode 以 ZCODE_MESSAGE_ENABLED=1 启动后重启。")
    elif me is None:
        print("? 无法判定 ZCode 进程环境（可能未在运行）。")
    else:
        print("✓ ZCode 已启用邮件箱 —— 将在它下次 UserPromptSubmit/PostToolUse/Stop 钩子时排空。")
    return fn


def deliver(sess, text, idle_sec=45, tries=2, wait_sec=45):
    """投递 + 保证送达（2026-09-29 立 · 修「投递≠唤醒」断层）。

    断层原貌：ZCode 收工后，投信只进 unread；排空靠它自己的三个钩子，
    彻底闲置时无人取信 → 信永远躺着，用户以为发了、它其实没收到。
    本函数把「投递 → 判断忙闲 → 唤醒 → 验证排空 → 重试」串成一条，
    并以退出码表达结果：0=已送达 / 2=参数错误 / 3=重试后仍未送达。
    """
    fn = send(sess, text)
    u, _ = mailbox_dirs(sess)
    mid = os.path.basename(fn)
    # ★ 投递前先记下当前回合 ID（2026-10-15）：判"它真开了新回合"要拿投递前的 ID 做基准
    pre_turn, _pre_at = latest_turn(sess)
    print(f"✓ 任务已成功写盘入信箱：{mid}")

    # 1. 稍微等待 1 秒，若 ZCode 恰好在跑密集工具，钩子会即刻秒吸
    time.sleep(1.0)
    if not os.path.exists(f"{u}/{mid}"):
        print("✓ 已送达：ZCode 处于运行状态，信件已被现有钩子无缝排空开跑！")
        return 0

    # 2. 判断忙闲状态
    act = active_session()
    idle_for = (datetime.now(CST).timestamp() - act["mtime"]) if act else 1e9
    if idle_for <= idle_sec:
        print(f"… ZCode 正在活跃运行中（{int(idle_for)}s 前有活动），等待工具钩子自动排空...")
        t0 = time.time()
        while time.time() - t0 < 8:
            if not os.path.exists(f"{u}/{mid}"):
                print("✓ 已送达：运行中钩子已自动排空！")
                return 0
            time.sleep(1.0)

    # 3. 闲置状态下启动真正的物理原子唤醒
    print(f"… ZCode 处于闲置状态（静默 {int(idle_for)}s，无钩子自动触发），启动原生原子唤醒序列...")
    ret = wake_atomic(sess, DEFAULT_WAKE_PROMPT, wait=wait_sec, pre_turn=pre_turn)
    code, msg = _deliver_verdict(pre_turn, sess, u, mid)
    print(msg)
    if code == 0:
        return 0

    # 4. 自动重试一次
    print("… 正在执行第二次原子唤醒重试...")
    wake_atomic(sess, DEFAULT_WAKE_PROMPT, wait=wait_sec, pre_turn=pre_turn)
    code, msg = _deliver_verdict(pre_turn, sess, u, mid)
    print(msg)
    if code == 0:
        return 0

    print(f"✗ 警告：未取得「新回合」证据，信件安全保存在 {u}/{mid}，ZCode 下次活动时仍会取走。")
    return 3


def _deliver_verdict(pre_turn, sess, unread_dir, mid):
    """★ 回读判定（2026-10-15 立）：以 App 侧【新 turnId】为唯一可靠证据。

    旧判据只看「unread/ 是否清零」，但信件可被取走却不搬文件
    （它自己的钩子跑一下、或用户顺手一敲都能满足）⇒ 假绿。
    这里分级：
      0 = 已确认（出现新 turnId ⇒ 它真的读了信并开始调模型）
      2 = 疑似（信件已被取走，但未见新回合 —— 判据不充分，如实标明，不当成确认）
      3 = 未送达
    """
    now_turn, at = latest_turn(sess)
    if now_turn and now_turn != pre_turn:
        print(f"  （基准回合 {str(pre_turn)[:22]}… → 现回合 {str(now_turn)[:22]}… · {at}）")
        return 0, "✓ 已确认送达并唤醒：App 侧已开新回合（新 turnId 为证）"
    if not os.path.exists(f"{unread_dir}/{mid}"):
        return 2, ("⚠ 疑似送达：信件已被取走，但【未见新回合】"
                   "—— 判据不充分（可能只是钩子跑过/被顺手取走），不认作确认")
    return 3, "… 信件仍在 unread/，尚未被取走"


# ── 原生原子唤醒引擎（2026-10-01 升级 · 物理确定性执行） ───────────────
DEFAULT_WAKE_PROMPT = "请读 agent 信箱的新信。"
# ↑ 2026-10-12 Hermes 修：原值「请查看邮箱。」会与 ZCode 自带的飞书 lark-mail 技能撞车
#   （它把口令读成"查飞书邮箱"→ 跑 lark-cli mail → 挂起手上的正式任务，见 SKILL.md §五）。
#   改后口令指向"agent 信箱（session mailbox）"，语义唯一、不再歧义。


def _cua():
    """定位 cua-driver 可执行（glob 取最新版本，不写死路径）。"""
    hits = sorted(glob.glob(os.path.expanduser("~/.hermes/tools/cua-driver-*/cua-driver")))
    return hits[-1] if hits else None


def zcode_pid():
    """取 ZCode 主进程 pid（按进程名取，不写死数字）。"""
    for pat in ("ZCode", "DeepSeek Harness"):
        try:
            p = subprocess.run(["pgrep", "-f", pat], capture_output=True, text=True, timeout=20)
        except Exception:
            continue
        for line in p.stdout.split():
            line = line.strip()
            if line.isdigit():
                return int(line)
    return None


def wake_atomic(sess=None, prompt=DEFAULT_WAKE_PROMPT, wait=15, pre_turn=None):
    """基于 CDP 渲染进程通讯的原生唤醒（完全无视窗口、Space、焦点、输入法）：
    直接在当前 App 会话输入框注入唤醒口令并点击发送。
    """
    if not zcode_cdp.ensure_app_cdp(ready_timeout=30):
        print("✗ ZCode App / CDP 端口未就绪")
        return 3
    print(f"… 渲染进程唤醒注入: \"{prompt}\"")
    ok, err = zcode_cdp.type_and_send(prompt)
    if not ok:
        print(f"✗ 唤醒发送失败: {err}")
        return 3
    if wait:
        print(f"  验证新回合生成（限时 {wait}s）...")
        if zcode_cdp.wait_for_turn(timeout=wait):
            print("  ✓ App 侧已接收并产生新回合")
            return 0
        print("  ⚠ 等待新回合超时")
        return 2
    return 0


def deliver_app(workspace, text, timeout=60):
    """端到端 App 前端界面派单（CDP 驱动 · 真正 App UI 可视）：
    确保 App 启动并就绪 → 重置新建任务视图 → 匹配已有项目空间 → 渲染进程注入文本 → 发送 → 闭环验证。
    """
    proj_name = None
    if workspace:
        ws_clean = os.path.expanduser(workspace).rstrip("/")
        proj_name = os.path.basename(ws_clean) if "/" in ws_clean else ws_clean

    ok, msg, _ = zcode_cdp.deliver_to_app(proj_name, text, timeout=timeout)
    if not ok:
        print(f"✗ 派单失败: {msg}")
        return 3, None
    print(f"✓ {msg}")
    return 0, proj_name


def main():
    ap = argparse.ArgumentParser(description="Hermes ↔ ZCode 会话桥")
    ap.add_argument("action", choices=["status", "sessions", "read", "send", "deliver", "mailbox", "wake", "selftest"])
    ap.add_argument("--prompt", default=None, help="wake：唤醒口令（默认：请查看邮箱。）")
    ap.add_argument("--wait", type=int, default=0, help="wake：投递后回读验证秒数（0=不验）")
    ap.add_argument("--session", "-s")
    ap.add_argument("--workspace", "-w", help="deliver：工作区目录（新建会话/定位项目空间用，默认当前目录）")
    ap.add_argument("--no-app", action="store_true", help="deliver：不自动打开 App（纯后台）")
    ap.add_argument("--block", action="store_true", help="deliver：同步等任务完工（默认异步：确认新回合即返回）")
    ap.add_argument("--text", "-t")
    ap.add_argument("--file", "-f", help="从文件读正文（长消息用，与 --text 二选一）")
    ap.add_argument("--turns", "-n", type=int, default=3)
    ap.add_argument("--reasoning", action="store_true", help="附带推理过程")
    ap.add_argument("--json", action="store_true", help="输出原始 JSON")
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args()

    if a.action == "selftest":
        # 零 token 自检：只验通道各环节就绪，不发任何消息。退出码 0 全绿 / 2 断链。
        fails = []
        print("  [1/4] ZCode App 进程 …")
        # 多模式交叉探活（教训：探活不能只一处、模式写窄会假阴性）
        def _zc_procs():
            seen = set()
            for pat in ("ZCode.app", "ZCode$"):
                try:
                    r = subprocess.run(["pgrep", "-f", pat], capture_output=True, text=True).stdout.split()
                    r2 = subprocess.run(["pgrep", "-x", "ZCode"], capture_output=True, text=True).stdout.split()
                    seen |= set(r) | set(r2)
                except Exception:
                    pass
            return seen
        n = len(_zc_procs())
        if n > 0:
            print(f"        ✓ {n} 个进程（多模式交叉核对）")
        else:
            print("        · App 未运行（无头派单不依赖 App，不算断链）")
        print("  [1b] 无头 CLI 与默认模型 …")
        if os.path.exists(ZCODE_CLI) and os.access(ZCODE_CLI, os.X_OK):
            print(f"        ✓ {ZCODE_CLI}")
        else:
            print(f"        ✗ CLI 不可执行：{ZCODE_CLI}"); fails.append("CLI 缺失")
        try:
            pc = json.load(open(f"{HOME}/.zcode/v2/provider_config.json"))
            dm = pc["config"]["defaultModelSelection"]
            print(f"        ✓ 默认模型 {dm.get('providerId')} / {dm.get('modelId')}")
        except Exception as e:
            print(f"        ✗ 读不到默认模型配置：{e}"); fails.append("默认模型缺失")
        print("  [2/4] rollout 会话记录可读 …")
        ss = list_sessions()
        if ss:
            print(f"        ✓ {len(ss)} 个会话，最近 {ss[0]['session']}")
        else:
            print(f"        ✗ {ROLLOUT_DIR} 无记录"); fails.append("rollout 不可读")
        print("  [3/4] 信箱目录 …")
        if os.path.isdir(MAILBOX_ROOT):
            print(f"        ✓ {MAILBOX_ROOT}")
        else:
            print(f"        ✗ 缺 {MAILBOX_ROOT}"); fails.append("信箱根缺")
        print("  [4/4] 消息通道启用状态 …")
        me = message_enabled()
        if me is True:
            print("        ✓ ZCODE_MESSAGE_ENABLED=1")
        else:
            print("        · App 未运行或未启用信箱")
        print("  [5/5] CDP 渲染进程通道就绪状态 …")
        cdp_ok = zcode_cdp.cdp_alive()
        if cdp_ok:
            print(f"        ✓ CDP 端口 {zcode_cdp.CDP_PORT} 活跃且已绑定 ZCode 渲染页面")
        else:
            print(f"        · CDP 端口未连接（派单时自动以 --remote-debugging-port 拉起）")
        if fails:
            print("  ⇒ 断链：" + " · ".join(fails))
            return 2
        print("  ⇒ 通道就绪 ✓")
        return 0

    if a.action == "sessions":
        for s in list_sessions():
            print(f"  {s['session']}\n    最后活动 {cst_iso(s['mtime']*1000)}   {s['size']/1e6:.1f} MB")
        return

    if a.action == "status":
        act = active_session()
        if not act:
            sys.exit("✗ 无 rollout 记录")
        sess = act["session"]
        me = message_enabled()
        print(f"活跃会话   {sess}")
        print(f"最后活动   {cst_iso(act['mtime']*1000)}")
        print(f"记录大小   {act['size']/1e6:.1f} MB")
        print(f"邮件箱根   {MAILBOX_ROOT}")
        if me is True:
            print("启用状态   ✓ 已启用（进程环境带 ZCODE_MESSAGE_ENABLED）")
        elif me is False:
            print("启用状态   ✗ 未启用（进程环境无 ZCODE_MESSAGE_ENABLED=1）")
        else:
            print("启用状态   ? 无法判定（进程 env 区均不可读）")
        ms = mailbox_state(sess)
        print(f"unread     {ms['unread'] if ms['unread'] is not None else '(目录不存在)'}")
        print(f"read       {ms['read'] if ms['read'] is not None else '(目录不存在)'}")
        logs = sorted(glob.glob(f"{LOG_DIR}/*.jsonl"))
        if logs:
            print(f"最新日志   {logs[-1].split('/')[-1]}")
        return

    if a.action == "mailbox":
        sess = resolve_session(a.session)
        ms = mailbox_state(sess)
        print(json.dumps(ms, ensure_ascii=False, indent=2) if a.json
              else f"unread: {ms['unread']}\nread:   {ms['read']}")
        return

    if a.action == "read":
        sess = resolve_session(a.session)
        p = session_rollout(sess)
        if not os.path.exists(p):
            sys.exit(f"✗ 无记录文件：{p}")
        recs = tail_jsonl(p)
        if not recs:
            sys.exit("✗ 尾部未取到完整记录（试试增大窗口）")
        picked = recs[-a.turns:]
        if a.json:
            print(json.dumps([summarize(r, a.reasoning) for r in picked],
                             ensure_ascii=False, indent=2))
            return
        print(f"会话 {sess}   共取最近 {len(picked)} 条模型调用\n")
        for i, r in enumerate(picked, 1):
            s = summarize(r, a.reasoning)
            print(f"── [{i}] {s['at']}  {s['model']}  {s['durationMs']}ms  {s['finishReason']}")
            if s["text"]:
                print("   文本: " + s["text"][:700].replace("\n", "\n         "))
            for t in s["toolCalls"]:
                print(f"   工具: {t['name']}  {t['input'][:200]}")
            if a.reasoning and s.get("reasoning"):
                print("   推理: " + s["reasoning"][:900].replace("\n", "\n         "))
            print()
        return

    if a.action == "wake":
        sess = resolve_session(a.session)
        sys.exit(wake_atomic(sess, a.prompt or DEFAULT_WAKE_PROMPT, a.wait))

    if a.action == "send":
        text = a.text
        if not text and getattr(a, "file", None):
            try:
                with open(os.path.expanduser(a.file), encoding="utf-8") as fh:
                    text = fh.read()
            except OSError as e:
                sys.exit(f"✗ 读不了 --file：{e}")
        if not text:
            sys.exit("✗ send 需要 --text 或 --file")
        sess = resolve_session(a.session)
        send(sess, text, a.dry)
        return

    if a.action == "deliver":
        text = a.text
        if not text and getattr(a, "file", None):
            try:
                with open(os.path.expanduser(a.file), encoding="utf-8") as fh:
                    text = fh.read()
            except OSError as e:
                sys.exit(f"✗ 读不了 --file：{e}")
        if not text:
            sys.exit("✗ deliver 需要 --text 或 --file")
        rc, proj = deliver_app(a.workspace, text)
        print(f"PROJECT={proj}")
        if rc == 0:
            _watch_register(text, a.session or "")
        sys.exit(rc)


if __name__ == "__main__":
    main()