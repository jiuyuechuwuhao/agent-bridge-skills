#!/usr/bin/env python3
"""
patrol.py —— Agent Bridge · 主动巡查分支（机制内置，非临时脚本）

【它解决什么】
派单之后靠"口头盯着"必然漏。本机制把"盯人"固化成三件事：
  ① 台账（task-ledger.json）：派单那一刻写下"谁·目标·主线·交付判据·可写区·禁区"
  ② 三轴巡查：进度轴（有没有新活动）/ 方向轴（动的对不对）/ 红线轴（禁区有没有被动）
  ③ 自动动作：偏离→督促（走分支 send，无需请示）；停摆→催办（同一偏差只催一次）；全绿→出小结

【停摆判定是双条件（2026-10-19 修）】
  产物静默达 STALL_MIN 时，不再直接判停摆，而是先只读探测会话活性（分支桥 probe）：
    · 会话 RPC RUNNING / 近 LIVE_WINDOW_MIN 分钟有活动 / 步数较上轮增长 → 长任务正常静默，不督促
    · 探测不到会话（无 probe 能力的分支）→ 保持原产物静默判定
  督促发出后再复查一次：若会话活跃，本条记为误报（state.false_positives），撤销去重键。
  历史误报：SEARCH-FIX（antigravity 全量重建索引，17:01 被误判静默 49 分钟）。

【用法】
  python3 patrol.py init                      # 建立/重置台账（会问当前在跑的分支）
  python3 patrol.py add --branch X ...        # 登记一个任务
  python3 patrol.py status                    # 只读盘点（人看）
  python3 patrol.py tick                      # 跑一轮巡查（cron 用；静默，只在有话说时输出）
  python3 patrol.py tick --dry                # 跑一轮，不真督促
  python3 patrol.py digest                    # 出小结（进展图 + 剩余 + 需调整）
  python3 patrol.py dispatch --id X --branch Y --goal Z   # ★正式派单（登记+巡航+投递+自检一体）
  python3 patrol.py selftest                  # 双条件停摆/误报自检（临时目录，零真实消息）

【退出码】0 全绿 / 2 有偏离或停摆 / 3 台账缺失（selftest：0 通过 / 1 失败）
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime

H = os.path.expanduser("~")
ROOT = os.path.join(H, ".agents/skills/agent-bridge")
DATA = os.path.join(ROOT, "data")
LEDGER = os.path.join(DATA, "task-ledger.json")
PATROL_STATE = os.path.join(DATA, "patrol-state.json")
BRANCHES = os.path.join(ROOT, "branches")
AUTO_CRUISE_BIN = os.path.join(H, ".hermes/skills/auto-cruise/bin")


def _watch_registry():
    """共享盯梢注册表层（auto-cruise/bin/watch_registry.py）。

    跨技能依赖：缺失时返回 None，由调用方决定降级或报错。
    本模块不缓存 import —— watch_registry 是热部署的，进程内重试成本极低。
    """
    try:
        if AUTO_CRUISE_BIN not in sys.path:
            sys.path.insert(0, AUTO_CRUISE_BIN)
        import watch_registry
        return watch_registry
    except Exception:
        return None


def _contract_for(task_id):
    wr = _watch_registry()
    if wr is None or not task_id:
        return {}
    try:
        return wr.get_contract(str(task_id)) or {}
    except Exception:
        return {}

DEFAULT_INTERVAL_MIN = 5
# ★ 观察期轮数（2026-10-15 · COMBINED-20261015-01）
#   "交付物齐 + 已静" 但【无终件信号】时，不立即落定，连续这么多轮都如此才认收工。
#为什么需要：交付物落了 ≠ 任务收工（可能只是阶段产物）。
#   2026-10-15 事故：MHR 单 10:06 被判交付 → 全线退出 → 10:53 的新交付无人盯。
#   取 2：默认 5 分钟间隔 ⇒ 观察期约 10 分钟。取 1 等于没观察，取 3 太久会拖慢真收工。
SUSPECT_ROUNDS = 2
STALL_MIN = 12           # 超过这么久没有任何活动 ⇒ 判停摆（有界观察，不是一次采样）
CONFIRM_MIN = 15         # 停摆要连续两轮都停才判死（防"在思考"误判）
# ★ 会话活性判定（2026-10-19 · PATROL-FALSE-POSITIVE）
#   病因：产物文件静默 ≠ 会话停摆。长任务（如全量重建索引）可能几十分钟不落中间产物，
#   但会话 RPC 仍在 RUNNING、步数仍在涨。只看产物 ⇒ 误督促正在干活的 agent。
#   修法：产物静默达阈值时，先问分支桥「会话还在跑吗」；在跑 ⇒ 记「长任务正常静默」，不督促。
LIVE_WINDOW_MIN = 5          # 近 N 分钟有活动 ⇒ 活跃（与既有"复查 2 分钟"相比更宽，覆盖长工具调用）
RUNNING_IDLE_MAX_MIN = 30    # RPC 仍 RUNNING 且最后活动在 30 分钟内 ⇒ 认可为在跑；更久视为陈旧状态
PROBE_TIMEOUT_SEC = 12       # 桥 probe 单次超时（秒）


# ─────────────────────── 分支活动源（各分支自己的证据） ───────────────────────

def _mtime(p):
    try:
        return os.path.getmtime(p)
    except OSError:
        return 0


def _newest(pattern, key=os.path.getmtime):
    fs = glob.glob(pattern)
    if not fs:
        return 0, None
    f = max(fs, key=key)
    return _mtime(f), f


def activity_trae_cn():
    """TraeWork：renderer.log 最后事件时间。

    ★ 路径修正（2026-10-15）：应用在 10-11 前后把数据目录从
      「TRAE SOLO」改名为「TRAE SOLO CN」，但 【logs/ 留在了旧目录】，
      新目录里只有 Crashpad ⇒ 旧写法只找 CN ⇒ 恒报「无日志」（假断源）。
      修法：两个目录都找，取最新的一份 —— 改名/回退都不会再断源。
    """
    cands = []
    for app in ("TRAE SOLO", "TRAE SOLO CN"):
        base = f"{H}/Library/Application Support/{app}/logs"
        cands += glob.glob(f"{base}/*/window*/renderer.log")
    cands = [f for f in cands if os.path.exists(f)]
    if not cands:
        return 0, "无日志（两个应用目录都没有 renderer.log）"
    f = max(cands, key=lambda p: os.path.getmtime(p))
    return os.path.getmtime(f), f"renderer.log {os.path.basename(os.path.dirname(os.path.dirname(f)))[:16]}"


def activity_antigravity():
    """Antigravity IDE：会话库 mtime。"""
    t, f = _newest(f"{H}/.gemini/antigravity-ide/conversations/*.db")
    return t, (f"会话 {os.path.basename(f)[:12]}…" if f else "无会话库")


def activity_antigravity_app():
    """Antigravity APP：会话库 mtime（与 IDE 分属两个数据目录，不能混用）。"""
    t, f = _newest(f"{H}/.gemini/antigravity/conversations/*.db")
    return t, (f"APP 会话 {os.path.basename(f)[:12]}…" if f else "无会话库")


def activity_zcode():
    """ZCode：rollout jsonl mtime。"""
    t, f = _newest(f"{H}/.zcode/cli/rollout/*.jsonl")
    return t, (f"rollout {os.path.basename(f)[:28]}" if f else "无 rollout")


def activity_workbuddy():
    """WorkBuddy：项目会话 jsonl mtime（agent 真干活的落盘）。"""
    t, f = _newest(f"{H}/.workbuddy/projects/*/*.jsonl")
    return t, (f"project jsonl {os.path.basename(f)[:12]}…" if f else "无项目会话")


def activity_codex():
    t, f = _newest(f"{H}/.codex/sessions/*/*/*/rollout-*.jsonl")
    return t, (f"rollout {os.path.basename(f)[:26]}" if f else "无 rollout")


def activity_qoder():
    t, f = _newest(f"{H}/.qoder-cn/projects/*/*.jsonl")
    return t, (f"会话 {os.path.basename(f)[:12]}…" if f else "无会话")


def activity_opencode():
    """OpenCode：storage/session_diff/*.json（实测=会话真实活动）+ opencode.db 兜底。

    ⚠ 2026-10-08 实测教训：早先写的 storage/message/*/*.json 会命中年久失修的
    古董文件（379212 分钟前）⇒ 进度轴必然误判"停摆"。判据必须取【真最新】。
    """
    t, f = _newest(f"{H}/.local/share/opencode/storage/session_diff/*.json")
    if not f:
        t, f = _newest(f"{H}/.local/share/opencode/opencode.db")
    return t, (f"session_diff {os.path.basename(f)[:22]}" if f else "无会话")


def activity_doubao():
    t, f = _newest(f"{H}/Library/Application Support/DoubaoWork/**/*.json")
    return t, (f"{os.path.basename(f)[:24]}" if f else "无")


def activity_hermes_local():
    """Hermes 本地任务的活动源：取 scratch / Downloads 暂存 / 巡检日志 的最新写入。"""
    cands = []
    for pat in [f"{H}/.hermes/cache/scratch/*", f"{H}/Downloads/_staging/*/*",
                f"{H}/.agents/skills/agent-bridge/data/*.log"]:
        for f in glob.glob(pat):
            if os.path.isfile(f):
                cands.append((os.path.getmtime(f), f))
    if not cands:
        return 0, "无本地活动"
    ts, f = max(cands)
    return ts, f"本地 {os.path.basename(f)[:26]}"


# ═══ 活动源可信度（2026-10-08 事故后立）═══
# 教训：trae-cn 的 renderer.log 是【应用级心跳】被后台服务恒热（30-60s 一条），
#      hermes-local 的活动源含 patrol.log 自身（自指）⇒ 两者都【不能用于判"活着"】。
# 判活必须用【分支专属的、只有真干活才写】的信号；不可信源一律降级为"不参与判活"。
SOURCE_TRUST = {
    "trae-cn":        "unreliable:renderer.log 应用级心跳恒热（MCPOauth/ModelService 后台写）",
    "hermes-local":   "unreliable:含 patrol.log 自身 ⇒ 自指假活",
}


def source_trust(branch):
    """返回 (可信?, 说明)。不可信源不得作为'停摆/在跑'的判据。"""
    note = SOURCE_TRUST.get(branch)
    return (False, note) if note else (True, "专属信号")


ACTIVITY = {
    "hermes-local": activity_hermes_local,
    "trae-cn": activity_trae_cn,
    "antigravity": activity_antigravity_app,
    "antigravity-ide": activity_antigravity,
    "zcode": activity_zcode,
    "workbuddy": activity_workbuddy,
    "codex": activity_codex,
    "qoder-cn": activity_qoder,
    "opencode": activity_opencode,
    "doubao-work": activity_doubao,
}


# ─────────────── 会话活体探测（桥 progress 能力复用） ───────────────
# 约定：桥的 `probe` 子命令【只读、不推进 progress 基线】，输出单行 JSON：
#   {ok, branch, session, status?, steps?, last_activity_ts, idle_min, source}
# 为什么要专用 probe 而不是直接跑 progress：
#   progress 会推进"自上次以来"的基线；巡查每 5 分钟跑一次会把人的增量吃掉。
PROGRESS_PROBE = {
    "antigravity": ["python3", "{BR}/antigravity/antigravity_bridge.py",
                    "probe", "{session}"],
    "qoder-cn":    ["python3", "{BR}/qoder-cn/qoder_cn_bridge.py",
                    "probe", "--session", "{session}"],
    "trae-cn":     ["python3", "{BR}/trae-cn/trae_cn_bridge.py", "probe"],
}

_PROBE_CACHE = {}


def _probe_cache_clear():
    _PROBE_CACHE.clear()


def probe_session(branch, task=None, force=False):
    """跑分支桥的只读 probe。返回 dict；分支无 probe 能力 ⇒ None。"""
    tpl = PROGRESS_PROBE.get(branch)
    if not tpl:
        return None
    session = str((task or {}).get("session") or "").strip()
    if any("{session}" in x for x in tpl) and not session:
        return {"ok": False, "branch": branch, "error": "no_session"}
    key = (branch, session)
    if not force and key in _PROBE_CACHE:
        return _PROBE_CACHE[key]
    argv = [x.replace("{BR}", BRANCHES).replace("{session}", session) for x in tpl]
    try:
        r = subprocess.run(argv, capture_output=True, text=True,
                           timeout=PROBE_TIMEOUT_SEC)
        lines = [ln for ln in (r.stdout or "").strip().splitlines() if ln.strip()]
        d = json.loads(lines[-1]) if lines else {}
        if not isinstance(d, dict):
            d = {}
        d.setdefault("ok", r.returncode == 0)
        d["returncode"] = r.returncode
        if r.returncode != 0 and not d.get("error"):
            d["error"] = (r.stderr or "probe rc≠0").strip()[:200]
    except Exception as e:
        d = {"ok": False, "branch": branch,
             "error": f"{type(e).__name__}: {e}"}
    _PROBE_CACHE[key] = d
    return d


def session_activity(branch, task=None, st=None, force=False):
    """会话级活体判定：桥 probe 优先，可信文件活动兜底。

    返回 {active, known, note, source}。
      active=True  → 会话在跑（RUNNING / 近 LIVE_WINDOW_MIN 分钟有活动 / 步数增长）
      known=False  → 查不到任何会话活动（按原逻辑升级督促）
    ★ 产物静默只是【本单文件轴】的证据；本函数补的是【会话轴】。
    """
    notes, active, known, source = [], False, False, ""
    probe = probe_session(branch, task, force=force)
    probe_ok = bool(probe is not None and probe.get("ok"))
    if probe is not None:
        if probe.get("ok"):
            known = True
            source = probe.get("source") or "bridge-probe"
            status = str(probe.get("status") or "")
            try:
                idle_f = float(probe.get("idle_min"))
            except (TypeError, ValueError):
                idle_f = None
            if idle_f is not None and idle_f <= LIVE_WINDOW_MIN:
                active = True
                notes.append(f"{source} · {idle_f:.0f} 分钟前有活动")
            elif "RUNNING" in status.upper() and (
                    idle_f is None or idle_f <= RUNNING_IDLE_MAX_MIN):
                active = True
                notes.append("RPC RUNNING"
                             + (f" · 最后活动 {idle_f:.0f} 分钟前" if idle_f is not None else ""))
            # 跨 tick 步数增长：比单次 idle 更硬的"仍在推进"证据
            steps = probe.get("steps")
            if st is not None and steps is not None:
                try:
                    steps_i = int(steps)
                    skey = f"{branch}:{probe.get('session') or ''}"
                    seen = st.setdefault("bridge_steps", {})
                    prev = seen.get(skey)
                    seen[skey] = steps_i
                    if isinstance(prev, int) and steps_i > prev:
                        active = True
                        known = True
                        notes.append(f"步数 +{steps_i - prev}")
                    if len(seen) > 80:
                        st["bridge_steps"] = dict(list(seen.items())[-80:])
                except (TypeError, ValueError):
                    pass
            if not active and idle_f is not None:
                notes.append(f"{source} · 已静默 {idle_f:.0f} 分钟")
        else:
            notes.append(f"会话探测不可用（{probe.get('error') or 'unknown'}）")

    # 文件活动兜底：仅可信源，且只在 probe 不可用时使用。
    # ★ probe 可用就以会话专属结果为准；否则 agent 级文件活动可能被"同 agent 的
    #   另一单/另一会话"带热，造成假活（把真停摆盖掉）。
    trusted, trust_note = source_trust(branch)
    fn = ACTIVITY.get(branch)
    if fn and trusted and not probe_ok:
        try:
            t, note = fn()
        except Exception:
            t, note = 0, ""
        if t:
            known = True
            idle_f = (time.time() - t) / 60
            if idle_f <= LIVE_WINDOW_MIN:
                active = True
                notes.append(f"{note} · {idle_f:.0f} 分钟前（文件活动）")
            elif not active:
                notes.append(f"{note} · 文件已静默 {idle_f:.0f} 分钟")
    elif fn and not trusted and not probe_ok:
        notes.append(f"文件源不可信（{trust_note}）不参与判活")

    return {"active": active, "known": known,
            "note": "；".join(notes) or "查不到会话活动",
            "source": source}


# ─────────────────────────────── 台账 ───────────────────────────────

def load_ledger():
    if not os.path.exists(LEDGER):
        return None
    try:
        return json.load(open(LEDGER, encoding="utf-8"))
    except Exception:
        return None


def save_ledger(d):
    os.makedirs(DATA, exist_ok=True)
    json.dump(d, open(LEDGER, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


# ─────────────────── ★ 自动收口：主台账只留在飞的 ───────────────────

ARCHIVE_DIR = os.path.join(DATA, "archive")


def archive_settled(led, dry=False):
    """把【已落定】的任务从主台账移出到归档 —— 让"收口"自动发生。

    病因（2026-10-15 立 · 用户指出"昨天的遗留留到今天，今天做的又留到明天"）：
      「完成任务」原本是一个【需要人记住去做】的动作（mark --status delivered）。
      没人记住 ⇒ 昨天做完没落定的单留到今天 ⇒ 巡查连报假停摆 ⇒ 误督促
      ⇒ 今天忙着修 ⇒ 今天修完的又留到明天。债必然累积。

    根治：不再依赖人记得收口 —— 主台账【只保留未落定条目】，
    已落定的一律移进 data/archive/task-ledger-<YYYY-MM>.json（按月分卷，只增不改）。
    这样"在飞清单"永远只有真正在飞的，历史不会污染当下。

    返回 (移出条数, 剩余条数, 归档文件路径)。
    """
    tasks = led.get("tasks", []) or []
    settled = [t for t in tasks if is_settled(t)]
    remain = [t for t in tasks if not is_settled(t)]
    if not settled:
        return 0, len(remain), None
    if dry:
        return len(settled), len(remain), None

    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    ap = os.path.join(ARCHIVE_DIR, f"task-ledger-{datetime.now():%Y-%m}.json")
    # 归档文件按月累积：读旧 + 追加 + 写回（按 id 去重，重复归档不叠加）
    old = {"archived": []}
    if os.path.exists(ap):
        try:
            old = json.load(open(ap, encoding="utf-8"))
        except Exception:
            old = {"archived": []}
    have = {x.get("id") for x in old.get("archived", [])}
    for t in settled:
        t["_archived_at"] = datetime.now().isoformat(timespec="seconds")
        if t.get("id") not in have:
            old["archived"].append(t)
    json.dump(old, open(ap, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    led["tasks"] = remain
    # 已落定的 strike / nudge 记录一并清掉（否则状态文件也会长胖）
    try:
        st = load_state()
        ids = {t.get("id") for t in settled}
        st["strikes"] = {k: v for k, v in (st.get("strikes") or {}).items() if k not in ids}
        st["nudged"] = [k for k in (st.get("nudged") or [])
                        if not any(k.endswith(x) for x in ids) and k not in
                        {f"stall:{t.get('agent')}" for t in settled}]
        json.dump(st, open(PATROL_STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    except Exception:
        pass
    return len(settled), len(remain), ap


def load_state():
    if os.path.exists(PATROL_STATE):
        try:
            return json.load(open(PATROL_STATE, encoding="utf-8"))
        except Exception:
            pass
    return {"strikes": {}, "nudged": [], "history": []}


def save_state(s):
    os.makedirs(DATA, exist_ok=True)
    json.dump(s, open(PATROL_STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


# ─────────────────────────── 三轴判据 ───────────────────────────

def activity_task(task):
    """★ 该【单】专属的活动锚点（不是 agent 级）。

    背景（2026-10-15 修 · 用户指出「巡航的是上一个任务」）：
      进度轴原先取 f(agent) —— 一个 agent 一个活动源。而同一 agent 的多个单
      【共用同一个会话文件】⇒ 它们的活动状态永远一模一样，巡航分不清
      "它现在在做哪一单"；旧单还在台账里 running，就会跟新单一起被报，
      交付即报也会被旧单抢话。
    正解：先看【本单自己的】产物有没有动 ——
      技能铁律（long-task-liveness）：判活的活动源必须是【该任务专属】的，
      应用级恒热日志在增长，也不能证明它在干活。

    判据顺序：
      ① deliverables 里 glob 命中的文件，取最新 mtime
      ② writes 目录下最近被写的文件（递归，带数量上限防慢）
    返回 (ts, note)；取不到 → (None, None)，交上层退回 agent 级。
    """
    H = os.path.expanduser("~")
    cands = []
    for pat in (task.get("deliverables") or []):
        s = str(pat).strip()
        if not s:
            continue
        try:
            for f in glob.glob(os.path.expanduser(s), recursive=True):
                if os.path.isfile(f):
                    cands.append((_mtime(f), os.path.basename(f)))
        except Exception:
            pass
    if not cands:
        for d in (task.get("writes") or [])[:4]:
            d = os.path.expanduser(str(d))
            if not os.path.isdir(d):
                continue
            try:
                seen = 0
                for f in glob.glob(os.path.join(d, "**", "*"), recursive=True):
                    if os.path.isfile(f):
                        cands.append((_mtime(f), os.path.basename(f)))
                        seen += 1
                        if seen >= 400:      # 上限：产物树可能很大，防每轮扫描变慢
                            break
            except Exception:
                pass
            if cands:
                break
    if not cands:
        return None, None
    ts, nm = max(cands)
    return ts, f"本单产物 {nm[:26]}"


def _looks_finished(task):
    """★ 活已干完、但台账还挂 running —— 应【自动落定】，不该继续督促。

    背景（2026-10-15 · 用户指出"你把一个废的单发去督促，结果它真去做起来了"）：
      R1 单的两件活早已完成（C11 在自检器里、畸形URL 归零），但台账仍是 running；
      其登记的第一件交付物又被后续重跑替代并归档 ⇒ 那条路径永不更新
      ⇒ 巡查连报 359 分钟"停摆" ⇒ 误发督促 ⇒ 执行方被骗去干一件已废的活。

    判据（缺一不可）：
      ① 本单 deliverables 里至少有一件【真实存在且非空】
      ② 该件的 mtime ≥ 本单派发时间（= 它是【本单】产出的，不是派单前就有的旧文件）
    命中 ⇒ 视为"做完待落定"，返回 (True, 证据说明)。
    """
    dels = task.get("deliverables") or []
    if not dels:
        return False, ""
    base = task.get("started_ts") or task.get("dispatched_at") or 0
    for d in dels:
        s = str(d).strip()
        if not s:
            continue
        try:
            for f in glob.glob(os.path.expanduser(s), recursive=True):
                if not os.path.isfile(f):
                    continue
                if os.path.getsize(f) <= 0:
                    continue
                if base and _mtime(f) < base:
                    continue          # 派单前就有的旧文件，不算本单产出
                return True, f"本单产物已就位（{os.path.basename(f)} · " \
                             f"{datetime.fromtimestamp(_mtime(f)).strftime('%H:%M')}）"
        except Exception:
            pass
    return False, ""


def _latest_unsettled_for_agent(led, agent):
    """同一 agent【最新派出的未落定单】的 id。

    ★ 共享会话时的归因规则：一个 agent 一次只做一单，最新派出的那单就是
      正在被做的。更早的未落定单属于【排队】，不该被判停摆、更不该被督促。
    """
    if not led or not agent:
        return None
    cands = [t for t in led.get("tasks", [])
             if t.get("agent") == agent and not is_settled(t)]
    if not cands:
        return None
    cands.sort(key=lambda t: t.get("started_ts") or t.get("dispatched_at") or 0)
    return cands[-1].get("id")


def axis_progress(branch, task=None, led=None, st=None):
    """进度轴：它最近有没有活动。返回 (状态, 说明, 静默分钟数)。

    ★ 三层判据（2026-10-15 修：原先只看 agent 级，多单共会话时分不清在做哪单）：
      ① 本单产物（最强 —— 本单专属证据）
      ② 本单无证据但同 agent 有更新派出的未落定单 ⇒ 本单【排队中】(waiting)，
         不是停摆、不督促
      ③ 退回 agent 级活动（保底；标注为"同 agent 活动"以示非本单专属）
    ★ 2026-10-19 补第四层：以上证据都"静默达阈值"时，再问会话本身
      （桥 probe：RPC RUNNING / 近 N 分钟有活动 / 步数仍在涨）。
      在跑 ⇒ 判 running 并注明「长任务正常静默」；查不到 ⇒ 才维持 stalled。
    """
    # ① 本单专属证据
    if task is not None:
        ts_own, note_own = activity_task(task)
        if ts_own:
            idle = (time.time() - ts_own) / 60
            if idle <= STALL_MIN:
                return "running", f"{note_own} · {idle:.0f} 分钟前有活动", idle
            live = session_activity(branch, task, st=st)
            if live.get("active"):
                return ("running",
                        f"长任务正常静默（{note_own} · 产物已静默 {idle:.0f} 分钟；"
                        f"{live.get('note', '')}）", idle)
            return "stalled", f"{note_own} · 已静默 {idle:.0f} 分钟", idle
        # ② 本单还没产物：看它是不是排在别的单后面
        if led is not None:
            latest = _latest_unsettled_for_agent(led, task.get("agent"))
            if latest and latest != task.get("id"):
                return "waiting", f"排队中（{task.get('agent')} 一次做一单，当前在做 {latest}）", -1

    # ③ 退回 agent 级（非本单专属 ⇒ 说明里写明，供人分辨）
    fn = ACTIVITY.get(branch)
    if not fn and branch not in PROGRESS_PROBE:
        return "unknown", f"未登记活动源（分支 {branch}）", -1
    if fn:
        t, note = fn()
    else:
        t, note = 0, ""
    if not t:
        live = session_activity(branch, task, st=st)
        if live.get("active"):
            return "running", f"长任务正常静默（{live.get('note', '')}）", -1
        return "stalled", f"找不到活动证据（{note or '无会话活动'}）", 99999
    idle = (time.time() - t) / 60
    if idle <= STALL_MIN:
        return "running", f"{note}（同 agent 活动）· {idle:.0f} 分钟前", idle
    live = session_activity(branch, task, st=st)
    if live.get("active"):
        return ("running",
                f"长任务正常静默（{note}（同 agent 活动）· 已静默 {idle:.0f} 分钟；"
                f"{live.get('note', '')}）", idle)
    return "stalled", f"{note}（同 agent 活动）· 已静默 {idle:.0f} 分钟", idle


def axis_direction(task, led=None):
    """方向轴：它动的东西是不是它的活（用可写区/禁区判）。返回 (状态, 说明)"""
    writes = task.get("writes") or []
    forbidden = task.get("forbidden") or []
    base = _baseline(task, led)
    problems = []
    for f in forbidden:
        # ⚠ 必须 recursive=True：否则 `**` 不展开，禁区若含子目录（如 stage-1/vN/）会成盲区
        # （2026-10-08 实证：旧写法对 stage-1/v9/*.md 完全不可见，21 件越权写会漏判）
        for pat in glob.glob(os.path.expanduser(f), recursive=True):
            if os.path.isfile(pat) and _mtime(pat) > base:
                problems.append(f"禁区文件近期被写: {os.path.basename(pat)}")
    if problems:
        return "deviated", "；".join(problems[:3])
    # 正向：有没有在可写区产生新东西（弱信号，仅供参考）
    touched = 0
    for f in writes:
        for pat in glob.glob(os.path.expanduser(f), recursive=True):
            if os.path.isfile(pat) and _mtime(pat) > base:
                touched += 1
    return "ok", (f"可写区已落 {touched} 件" if touched else "可写区暂无新落盘（可能仍在思考）")


def axis_redline(ledger):
    """红线轴：全局比对送审产物 md5（对台账里的 baseline）。"""
    base = ledger.get("artifact_baseline") or {}
    if not base:
        return "unknown", "无产物基线（未设 artifact_baseline）"
    bad = []
    for rel, md5 in base.items():
        p = os.path.expanduser(rel)
        if not os.path.exists(p):
            bad.append(f"缺: {os.path.basename(p)}")
            continue
        now = hashlib.md5(open(p, "rb").read()).hexdigest()
        if now != md5:
            bad.append(f"被改: {os.path.basename(p)}")
    if bad:
        return "violated", "；".join(bad[:4])
    return "ok", f"产物 {len(base)} 件全等 ✓"


# ─────────────────────────── 督促（走分支 send） ───────────────────────────

SEND_TEMPLATE = {
    # 模板占位：{text} 正文 / {session} 会话 id / {tmpfile} 落盘文件 / {space} 项目空间
    "workbuddy":       ["python3", "{BR}/workbuddy/workbuddy_bridge.py", "send", "--file", "{tmpfile}"],
    "antigravity-ide": ["python3", "{BR}/antigravity-ide/antigravity_bridge.py", "send", "{session}", "{text}"],
    "zcode":           ["python3", "{Z}/scripts/zcode-bridge.py", "deliver", "-s", "{session}", "-f", "{tmpfile}"],
    "trae-cn":         ["python3", "{BR}/trae-cn/trae_cn_bridge.py", "send", "{text}"],
    "codex":           ["python3", "{BR}/codex/codex_bridge.py", "send", "{text}"],
    "qoder-cn":        ["python3", "{BR}/qoder-cn/qoder_cn_bridge.py", "send", "--session", "{session}", "{text}"],
    "opencode":        ["python3", "{BR}/opencode/opencode_bridge.py", "send", "{text}", "{space_arg}"],
    "doubao-work":     ["python3", "{BR}/doubao-work/doubao_work_bridge.py", "send", "{text}"],
    # muse 的收件人是显式 thread_id，绝不默认当前线程；正文走 --file 防长文本被 shell 截断
    "muse":            ["python3", "{BR}/muse/muse_bridge.py", "deliver", "--thread", "{session}", "--file", "{tmpfile}"],
    # antigravity APP：deliver 是位置参数正文，不能走 --file；收件人必须是显式 cascadeId
    "antigravity":     ["python3", "{BR}/antigravity/antigravity_bridge.py", "deliver", "{session}", "{text}"],
}

# 这些分支的收件人不能默认当前会话，必须显式给 --session <thread_id>
# antigravity：deliver 会唤醒指定会话并起一轮回复；缺 session 必须拒绝，绝不盲投当前会话。
SESSION_REQUIRED = {"muse", "antigravity"}


def _send_argv(task, text):
    """按模板拼出该分支的督促命令（占位符全部由台账字段驱动，无硬编码项目名）。"""
    br = task.get("branch", "")
    tpl = SEND_TEMPLATE.get(br)
    if not tpl:
        return None
    if br in SESSION_REQUIRED and not (task.get("session") or "").strip():
        return None
    tmp = "/tmp/patrol-nudge.txt"
    try:
        open(tmp, "w", encoding="utf-8").write(text)
    except Exception:
        pass
    space = task.get("space")
    rep = {
        "{BR}": BRANCHES,
        "{Z}": f"{H}/.agents/skills/zcode-bridge",
        "{text}": text,
        "{session}": task.get("session", "") or "",
        "{tmpfile}": tmp,
        "{space_arg}": (f"--space {space}" if space else "--space"),
    }
    argv = []
    for a in tpl:
        for k, v in rep.items():
            a = a.replace(k, v)
        if a:                     # 空占位（如无 space）直接丢弃
            argv.append(a)
    # opencode 的 --space 无值时丢弃该 flag
    if br == "opencode" and not space:
        argv = [x for x in argv if x != "--space"]
    return argv


def _deliverable_problem(d):
    """判定一条 deliverables 是不是"可解析的路径/glob"，返回 (ok, 原因)。

    ★ 判据收紧（2026-10-15 · BRIDGE-BUNDLE-20261015-01-A1）：
      旧判据是 `if "/" not in d` —— 等于没有判据：
        · "dispatch 入口（patrol.py 或 scripts/dispatch.py）" 含 "/" → 判过（假绿）
        · 描述性文字被 glob 拿去当模式，永远命中不到 → 交付轴失明，任务早交完台账还挂 running
      新判据（两条件同时满足，缺一即不可解析）：
        ① isabs(expanduser(d))：必须是绝对路径或 ~ 家目录路径。
           —— 只看"有没有斜杠"会把「产物 A/B 两个」这类描述放过。
        ② 路径必须是【可信的目标】：glob 命中 || 父目录已存在。
           ★ 修正（2026-10-15 · MHR-RERUN 派单被拦）：原写法要求"必须已有文件"，
             把【合法的新交付物】也一起拦了 —— 派单时产物本来就还没生成，
             这是最常见的情形。于是"防描述文字"的护栏异化成了"新单全派不出去"。
             改为：glob 命中 或 父目录存在 ⇒ 通过（路径可信即可，不要求已落文件）。
             仍保留：非绝对路径、含叙述性连接词 ⇒ 硬拒（那才是真正的失明源）。
    """
    s = str(d).strip()
    if not s:
        return False, "空值"
    if any(w in s for w in ("或", "以及", "等文件", "见 ", "和 ")):
        return False, "含叙述性连接词，疑似描述性文字"
    p_ = os.path.expanduser(s)
    if not os.path.isabs(p_):
        return False, f"非绝对路径（isabs=False）：{s[:34]}"
    if glob.glob(p_, recursive=True) or os.path.exists(p_):
        return True, ""
    # 文件尚未生成：只要父目录存在（=路径可信的目标），照样受理
    parent = os.path.dirname(p_) or "/"
    if os.path.isdir(parent):
        return True, ""          # 新产物：登记时未落，交付时由 detect_delivery 判
    return False, f"路径不可解析（glob 零命中且父目录不存在）：{s[:34]}"


def nudge(task, reason, dry=False):
    """派一条督促（走该分支自己的 send 通道）。返回 (是否发出, 说明)"""
    branch = task.get("branch", "")
    agent = task.get("agent") or branch
    text = (f"【Hermes 巡查提醒 · 单号 {task.get('id','?')}】\n"
            f"检测到：{reason}\n\n"
            f"★ 你的主线任务：{task.get('mainline','（未登记）')}\n"
            f"目标：{task.get('goal','（未登记）')}\n\n"
            f"若已偏离，请回到主线；若已完成，请交出交付物与实测证据（附真输出）。")
    if dry:
        return False, f"[dry] 将督促 {agent}：{reason}"
    argv = _send_argv(task, text)
    if not argv:
        return False, f"{agent} 未登记督促通道 ⇒ 需人工督促"
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=150)
        ok = r.returncode == 0
        return ok, (f"{'已督促' if ok else '督促失败'} {agent}（rc={r.returncode}）"
                    + ("" if ok else f"：{(r.stderr or r.stdout or '')[-90:]}"))
    except Exception as e:
        return False, f"督促异常 {agent}: {type(e).__name__}"


# ─────────────────────────── 巡查主循环 ───────────────────────────



# ═══════════════════════ 播报符号标志体系（单一真源） ═══════════════════════
# 设计原则：形状大小 = 报的粒度（小方块<大菱形<旗帜）；事件类用语义符号。
# 每条播报【开头必须是其中之一】，一眼可辨类型。改动只改这里。
SIG = {
    "small":  ("🔹", "巡查小报",  "5 分钟 · 谁在跑/谁停/谁交 · ~50 字"),
    "big":    ("🔷", "巡查大报",  "10 分钟 · 进展/剩余/红线 · ~100 字"),
    "final":  ("🏁", "全线收工",  "全部交付 · 完整进展图（终局汇报）"),
    "deliver":("✅", "交付即报",  "某家刚交付 · 立刻通知（好消息）"),
    "install":("📦", "归位完成",  "验收通过 → 装到正式路径"),
    "live":   ("🔗", "接回管线",  "已被调用 + 跑通验证"),
    "deviate":("⚠️", "偏离告警",  "它在动，但动的不是它的活"),
    "stall":  ("🔴", "停摆告警",  "连续两轮无活动"),
    "redline":("🚨", "红线被破",  "送审产物被改"),
    "action": ("⚡", "巡查动作",  "已自动督促（无需请示）"),
}


def _content_sig(text):
    """★ 复读机闸门（2026-10-08 用户钉死）：内容与上次一字不差 ⇒ 不发。
       价值 = 变化。重复的"平安播报"每 5 分钟发一遍就是垃圾。"""
    import hashlib as _h
    return _h.md5(text.encode("utf-8")).hexdigest()[:12]


def tag(kind, extra=""):
    """生成统一前缀：<符号> 巡查小报 · 21:05  ← 一眼可辨"""
    s, name, _ = SIG[kind]
    ts = datetime.now().strftime("%H:%M")
    return f"{s} {name} · {ts}" + (f" · {extra}" if extra else "")


# ─────────────── 自动交付检测（交付即报的核心） ───────────────

def _baseline(task, led=None):
    """判定基线时刻：优先本单 started_ts；补登单（无 started_ts）退到台账创建时刻。
    两者皆无 ⇒ 0（"无有效基线"，不得据此判"新产物"）。"""
    ts = task.get("started_ts") or 0
    if ts > 0:
        return ts
    c = (led or {}).get("created")
    if c:
        try:
            return datetime.fromisoformat(c).timestamp()
        except Exception:
            return 0
    return 0


def _deliver_fingerprint(task):
    """交付物指纹：路径+mtime 的稳定摘要。用于判断"落定后是否真变了"。"""
    fps = []
    for d in (task.get("deliverables") or []):
        pat = os.path.expanduser(d)
        hits = glob.glob(pat, recursive=True) or ([pat] if os.path.exists(pat) else [])
        for h in sorted(hits):
            try:
                fps.append(f"{h}:{int(os.path.getmtime(h))}")
            except OSError:
                fps.append(f"{h}:?")
    return hashlib.sha256("|".join(sorted(fps)).encode("utf-8")).hexdigest()[:16]


def is_settled(task):
    """已落定（视为已完成、不再巡查）：status ∈ {delivered, installed} 或已有 install 归位记录。

    ⚠ 铁律（2026-10-08 修）：状态机是三态 running→delivered→installed，旧代码处处只认
    "delivered" ⇒ installed 态被当未交：误判停摆→误发督促（真花钱）、"全员交付⇒退出"永不触发、
    大报/小结口径与状态分裂。故所有"已交"判定一律走本函数，保持单一口径。

    ⚠ 补（2026-10-24 修）：cancelled（撤单）也是落定态 —— 旧代码不认 cancelled，
    撤掉的单被当"停摆"连报 70+ 轮误告警（ARJ-P2-T4/T5 实证）。撤单 = 不再巡查。
    """
    return task.get("status") in ("delivered", "installed", "cancelled") or bool(task.get("install"))


def _literal_root(pat):
    """把 glob 模式归约成"最长非通配前缀"，用来判断两个模式是否指向同一目录。

    用途（2026-10-15 立）：台账自检里比 forbidden 与 writes 是否重叠 —— 重叠即
    "同一目录既授权可写又被当禁区" ⇒ 每次合法动作都报假偏离。
    兼容历史上用 ';' 把多条模式挤进一个字符串的错误写法（只取第一段判前缀）。
    """
    p = os.path.expanduser(str(pat or "")).strip()
    for sep in (";", "；"):
        if sep in p:
            p = p.split(sep)[0].strip()
            break
    return re.split(r"[*?\[]", p, maxsplit=1)[0].rstrip("/")


def detect_delivery(task, led=None):
    """自动判"已交付"：交付物全部命中【且确为本轮新产物】 且 该分支活动已停 >3 分钟。
    命中则返回 (True, 说明)；否则 (False, 原因)。不改台账，由调用方决定。

    ⚠ 判据加固（2026-10-08）：'交付物存在' ≠ '本轮做了'。
    若交付物是【登记时就已存在、此后未被改动】的旧文件，不得据此判交付 ——
    否则任务方一停摆（活动轴变红）就被误判成 ✅交，等于给"没干活"发合格证。
    故要求：交付物 mtime > 基线（started_ts；补登单退到台账 created）才算数。
    ⚠ 若【无有效基线】（started_ts 缺失且无 ledger.created）⇒ 不得判交付：
    否则 started_ts=0 使 `mtime > 0` 恒真，把补登的旧交付当成"刚交付"重报。
    """
    dels = task.get("deliverables") or []

    # ★★ 标记优先 —— 必须放在最前（2026-10-15 合并 · 第一次放错了位置）
    #   放错的后果（实测抓到）：标记检查在 `if not dels: return` 之后，
    #   于是"执行方只写标记、不登记交付物路径"这种最常见的情形永远读不到标记
    #   ⇒ 合并白做。故移到最前：标记是【最强信号】，优先于一切文件判据。
    #   合并前：系统有【两套并行】的通知机制，互不知道对方：
    #     A 套 auto-cruise/done_watcher：执行方写 .done.json → FSEvents 立刻唤醒
    #     B 套 agent-bridge/patrol  ：巡查去找交付物文件 → 轮询判交付
    #   两套各盯各的 ⇒ 一单走 A 就 B 哑，走 B 就 A 哑 ⇒ "修了 800 遍还是不响"。
    #   合并后：一个监视器、两种信号、同一份台账。
    #   标记语义：执行方【声明】做完了；只表示"做完"，不表示"做对"（质检照旧独立做）。
    _tid = str(task.get("id", ""))
    if _tid:
        # ★ 2026-10-19：标记目录不再只看 legacy state/markers。
        #   注册表契约里的 marker_dir 可能指向工程项目自己的 markers/（如 arjudge）。
        _mc = _contract_for(_tid)
        _dirs = []
        for _d in ((_mc.get("marker_dir") or ""), MARKER_DIR):
            if _d:
                _p = os.path.expanduser(str(_d))
                if _p not in _dirs:
                    _dirs.append(_p)
        _candidates = [os.path.join(_d, f"{_tid}.done.json") for _d in _dirs]
        if _mc.get("marker_path"):
            _candidates.insert(0, str(_mc["marker_path"]))
        for _mk in _candidates:
            if not os.path.exists(_mk):
                continue
            try:
                _m = json.load(open(_mk, encoding="utf-8"))
                if str(_m.get("status", "")).lower() in ("done", "completed", "finished"):
                    _sum = str(_m.get("summary", ""))[:40]
                    return True, (f"执行方写了完工标记 {os.path.basename(_mk)}"
                                  + (f"（{_sum}）" if _sum else "")
                                  + f" —— 判为收工（{os.path.dirname(_mk)}）")
            except Exception:
                pass          # 坏标记 ⇒ 优雅忽略，退回证据判据

    if not dels:
        return False, "未登记交付物"

    if task.get("install"):
        return False, "已归位（install 在册）不重报"
    started = _baseline(task, led)
    if started <= 0:
        return False, "无有效基线（started_ts 缺失）—— 需人工 mark"
    missing, stale = [], []
    for d in dels:
        pat = os.path.expanduser(d)
        # recursive=True：交付物若登记成 `dir/**/*.ext` 类模式，非递归写法会永远判"未落"
        hits = glob.glob(pat, recursive=True) or ([pat] if os.path.exists(pat) else [])
        if not hits:
            missing.append(os.path.basename(pat)[:28])
            continue
        if not any(_mtime(h) > started for h in hits):
            stale.append(os.path.basename(pat)[:28])
    if missing:
        return False, f"交付物未落 {len(missing)} 件"
    if stale:
        return False, f"交付物 {len(stale)} 件为登记前旧物（本轮未改）"
    # ★ 交付完成的【更强判据】：交付物里含"报告类终件"（REGRESSION/施工记录/report/总结）
    #   报告是任务的最后一件产物 —— 它落了就说明活干完了，不必再看活动轴。
    #   为什么必须加这条（2026-10-08 事故）：trae-cn 的活动源 renderer.log 是【应用级心跳】
    #   被后台服务恒热（30-60s 一条）⇒ idle 永远≈0 ⇒ "已静 3 分钟"永远不成立
    #   ⇒ 收笔了也判不出交付 ⇒ 台账永远 running ⇒ 巡查永远不退出、每 5 分钟空报。
    # ★ 终件判据重写（2026-10-15 · BRIDGE-BUNDLE-20261015-01）
    #   旧写法只在【非 glob】的 deliverables 里查终件词，等于
    #   「凡是把交付物写成 glob（最常见、最推荐）就永远拿不到终件判据」——
    #   只能退化到 idle 弱判据，于是"阶段产物落了 + 活动静了"就判收工。
    #   2026-10-15 事故即此：MHR 单两条 deliver 全是 glob ⇒ 终件判据被跳过
    #   ⇒ 10:00 产物落、10:06 判交付 ⇒ 全线退出 ⇒ 10:53 的新交付无人盯。
    #   新写法：先 glob 展开，再对【命中的每个文件】查终件词。
    REPORT_HINT = ("regression", "report", "施工记录", "总结", "收尾", "验收",
                           "终稿", "终件", "说明书", "readme", "交付说明",
                           # ★ 补漏（2026-10-15 · MHR-RERUN 事故）：原词表全是英文/特定词，
                           #   偏偏漏了最常用的中文终件名 —— 于是「交付-调研报告.md」
                           #   这种最典型的交付件竟判不出终件信号 ⇒ 退到观察期 ⇒
                           #   收工了也不发交付即报（用户原话：它交付了你这边没动静）。
                           "报告", "调研报告", "研究报告", "研究发现", "对照",
                           "数据收集", "文献检索", "研究设计", "工作流")
    all_hits = []
    for d in dels:
        pat = os.path.expanduser(d)
        all_hits += glob.glob(pat, recursive=True) or ([pat] if os.path.exists(pat) else [])
    final_files = [h for h in all_hits
                   if any(x in os.path.basename(h).lower() for x in REPORT_HINT)]
    if final_files:
        return True, f"交付物齐（含终件：{os.path.basename(final_files[0])[:24]}）—— 判为收工"

    t_act, _ = (ACTIVITY.get(task.get("branch", "")) or (lambda: (0, "")))()
    idle = (time.time() - t_act) / 60 if t_act else 999
    if idle <= 3:
        return False, f"交付物齐但仍在写（{idle:.0f} 分钟前）"
    # ★ 无终件信号 ⇒ 只能判"疑似完工"，交观察期裁决，**不得直接落定**。
    #   这就是"阶段性产物落了 ≠ 任务收工"的落点。
    return "suspect", (f"交付物齐 + 已静 {idle:.0f} 分钟，但无终件信号"
                       f"（{len(all_hits)} 件中无报告/终稿/总结类）")


def running_digest(task, led):
    """★ 在跑分支的【实质进展】——回答"它干到哪了"，而不是"它还活着"。

    输出（最多 3 行）：
      第1行：N 个产出目录 · 共 M 件 · 最后写入 X′前
      第2行（有才给）：近 5 分钟新增 K 件：<文件名…>
    """
    rows = []
    for pat in (task.get("deliverables") or []):
        raw = os.path.expanduser(pat)
        base = raw.split("*")[0].rstrip("/") or os.path.dirname(raw)
        roots = []
        if os.path.isdir(base):
            # 若 base 下有多个赛道子目录，逐个算
            subs = [os.path.join(base, d) for d in sorted(os.listdir(base))
                    if os.path.isdir(os.path.join(base, d))]
            roots = subs or [base]
        for root in roots:
            n_md, recent, ts = 0, [], []
            for dp, _, fs in os.walk(root):
                for f in fs:
                    fp = os.path.join(dp, f)
                    try:
                        mt = os.path.getmtime(fp)
                    except Exception:
                        continue
                    ts.append(mt)
                    if f.endswith(".md"):
                        n_md += 1
                    if mt > time.time() - 300:
                        recent.append(f)
            if not ts:
                continue
            age = (time.time() - max(ts)) / 60
            rows.append((root, n_md, recent, age))
    if not rows:
        return []
    n_md = sum(r[1] for r in rows)
    newest = min(r[3] for r in rows)
    out = [f"{len(rows)} 个产出区 · 共 {n_md} 件 md · 最后写入 {newest:.0f}′前"]
    rec = sorted({f for r in rows for f in r[2]})
    if rec:
        out.append(f"近5分钟新增 {len(rec)} 件：{', '.join(rec[:4])}")
    return out


def short_report(led, st):
    """5 分钟小报 —— ★ 只报【在跑的】+【有变化的】，不再复读已交付的。

    价值判据（2026-10-08 用户钉死）：
      · 已交付的 → 折叠成一行计数（不逐个复读"✅交")
      · 在跑的   → 报【实质进展】（几阶段/几件/最后写入多久前/近5分钟产出）
      · 异常     → 停摆/偏离/红线 必须显式报（这是唯一必须立刻看到的）
    """
    tasks = led.get("tasks", [])
    settled = [x for x in tasks if is_settled(x)]
    running = [x for x in tasks if not is_settled(x)]

    parts = []
    # 在跑的重点报（含实质进展）
    for task in running:
        agent = (task.get("agent") or task.get("branch") or "?")[:12]
        if detect_delivery(task, led)[0]:
            parts.append(f"{agent} 刚交")
            continue
        p_state, p_note, idle = axis_progress(task.get("branch", ""), task, led)
        icon = {"running": "🟢", "stalled": "🔴", "idle": "⚪"}.get(p_state, "⚪")
        head = f"{agent}{icon}"
        dg = running_digest(task, led)
        if dg:
            head += " " + dg[0]
            if len(dg) > 1:
                head += "；" + dg[1]
        parts.append(head)
    if not running:
        parts.append("无在跑分支")
    # 已交付的只给计数（不逐个复读）
    if settled:
        parts.append(f"（{len(settled)}家已交，不再逐一巡查）")
    red, rnote = axis_redline(led)
    rr = "红线✓" if red == "ok" else ("🚨红线破" if red == "violated" else "红线—")
    return f"{tag('small')}\n" + "\n".join(parts) + f"\n{rr}"


def big_report(led, st):
    """10 分钟大报 —— 同口径：只讲在跑的干到哪了 + 异常 + 红线。

    砍掉三样废物（2026-10-08 用户钉死）：
      ✗ 逐个复读"✅某某已交"（已交付的折叠成计数）
      ✗ "近期：22:03告警0 / 22:08告警0"（全 0 的告警历史毫无信息量）
      ✗ "🟢某家 主线文字"（主线是派单时就写死的，不是进展）
    """
    tasks = led.get("tasks", [])
    settled = [x for x in tasks if is_settled(x)]
    running = [x for x in tasks if not is_settled(x)]
    lines = [tag("big")]

    if not running:
        lines.append(f"无在跑分支 · {len(settled)} 家已交付（终局汇报后收工）")
    for task in running:
        agent = task.get("agent") or task.get("branch") or "?"
        if detect_delivery(task, led)[0]:
            lines.append(f"✅ {agent} 刚交付（待独立核验）")
            continue
        p_state, p_note, idle = axis_progress(task.get("branch", ""), task, led)
        icon = {"running": "🟢", "stalled": "🔴", "idle": "⚪"}.get(p_state, "⚪")
        dg = running_digest(task, led)
        lines.append(f"{icon} {agent}：{dg[0] if dg else f'无产出信号（{idle:.0f}′）'}")
        if len(dg) > 1:
            lines.append(f"   {dg[1]}")
        if p_state == "stalled":
            lines.append(f"   🔴 停摆 {idle:.0f}′ —— 这是异常，必须处理")
    if settled:
        lines.append(f"（{len(settled)} 家已交付，不再复读）")
    red, rnote = axis_redline(led)
    lines.append(f"{'🔒' if red == 'ok' else SIG['redline'][0]} 红线：{rnote}")
    return "\n".join(lines)


def tick(dry=False, quiet=True):
    _probe_cache_clear()
    led = load_ledger()
    if not led:
        print("【巡查】台账不存在 —— 先 patrol.py init 或 add")
        return 3
    st = load_state()
    lines, alerts = [], 0
    red_state, red_note = axis_redline(led)
    rows = []
    for task in led.get("tasks", []):
        if is_settled(task):
            rows.append((task, "delivered", "已交付", "ok", "—"))
            continue
        branch = task.get("branch", "")
        p_state, p_note, idle = axis_progress(branch, task, led, st=st)
        d_state, d_note = axis_direction(task, led)
        # 停摆需连续两轮确认（防"在思考"误判）
        strike = st["strikes"].get(task.get("id", ""), 0)
        if p_state == "stalled":
            strike += 1
            st["strikes"][task.get("id", "")] = strike
        else:
            st["strikes"][task.get("id", "")] = 0
            strike = 0
        final = p_state
        if p_state == "stalled" and strike < 2:
            final = "running"
            p_note += f"（首次采样，待下轮确认 {strike}/2）"
        rows.append((task, final, p_note, d_state, d_note))

        # ★ 长任务正常静默：写巡查日志（每个 episode 只记一次，防每 5 分钟刷屏）。
        #   tick 在"无告警"时静默返回，若不显式落日志，这条关键判据就看不见。
        if "长任务正常静默" in p_note:
            _logged = st.setdefault("longtask_logged", {})
            if not _logged.get(task.get("id")):
                _log(f"⏳ {task.get('id')} / {task.get('agent')} · {p_note}")
                _logged[task.get("id")] = True
                if len(_logged) > 100:
                    st["longtask_logged"] = dict(list(_logged.items())[-100:])
        else:
            st.setdefault("longtask_logged", {}).pop(task.get("id"), None)

        # 动作
        if d_state == "deviated":
            key = f"{task.get('id')}:direction"
            if key not in st["nudged"]:
                ok, msg = nudge(task, f"方向偏离：{d_note}", dry)
                st["nudged"].append(key)
                lines.append(f"  {SIG['deviate'][0]} {task.get('agent')}: 方向偏离 —— {d_note}")
                lines.append(f"     → {msg}")
                alerts += 1
        if final == "stalled":
            # ★★ 去重粒度必须＝信号粒度（2026-10-15 修 · 一次停摆被催三遍）
            #   停摆信号来自 activity_<agent>()，是【agent 级】的（同一 agent 的多个任务
            #   共用一个会话文件，该函数取的是该 agent 全局最新那一份）。
            #   旧 key 写成 f"{task_id}:stall" ⇒ 3 个单共用一个会话时，
            #   同一个停摆被算 3 次、催 3 遍 = 【3 倍真唤醒 = 3 倍花费】。
            #   实测证据（data/patrol-state.json）：
            #     COMBINED-...-R1:stall / MHR-RERUN-...-02:stall / PERF-MATERIAL-...-01:stall
            #   三个 key 指向同一个会话、同一时刻、同一个 19 分钟空窗。
            #   ⇒ 改成 agent 级：一次停摆 · 一个 agent · 只催一次。
            key = f"stall:{task.get('agent')}"
            # ★★ 先判：活是不是已经干完了、只是台账没落定（2026-10-15 补）
            #   若不判这一步，就会像 R1 那样：产物早已完成，巡查却连报 359 分钟"停摆"，
            #   最终【把一个已废的单督促给执行方，害它去干废活】。
            _fin, _fin_note = _looks_finished(task)
            if _fin:
                task["status"] = "delivered"
                task["delivered_ts"] = task.get("delivered_ts") or time.time()
                task.setdefault("audit", []).append({
                    "at": datetime.now().isoformat(timespec="seconds"),
                    "by": "patrol/auto-settle",
                    "note": f"自动落定：{_fin_note} —— 台账未标已交，巡查据产物证据代为落定，避免误督促"})
                st["nudged"] = [k for k in st["nudged"] if k != key]
                lines.append(f"  🟡 {task.get('agent')}: 产物已就位但台账未落定 ⇒ 自动落定为已交付（{_fin_note}）")
                alerts += 1
                continue
            # ★★ 督促前先【确认它没在跑】（技能铁律：别抢跑）
            #   2026-10-19 修：旧版只查 ACTIVITY 文件源；antigravity APP 根本没有登记，
            #   _fn=None ⇒ _live 恒 False ⇒ 长任务被误督促。现在查【会话轴】：
            #   桥 probe（RPC RUNNING / 近 N 分钟活动 / 步数增长）+ 可信文件活动兜底。
            _pre = session_activity(branch, task, st=st)
            _live = bool(_pre.get("active"))
            if _live:
                st["nudged"] = [k for k in st["nudged"] if k != key]
                st["strikes"][task.get("id", "")] = 0
                _log(f"⏸ {task.get('id')} 曾判停摆，但复查会话仍在跑"
                     f"（{_pre.get('note', '')}）⇒ 撤下，不督促")
                lines.append(f"  ⏸ {task.get('agent')}: 曾判停摆，但复查会话仍在跑"
                             f"（{_pre.get('note', '')}）⇒ 撤下，不督促")
            elif key not in st["nudged"]:
                ok, msg = nudge(task, f"停摆：{p_note}", dry)
                st["nudged"].append(key)
                lines.append(f"  {SIG['stall'][0]} {task.get('agent')}: 停摆 —— {p_note}")
                lines.append(f"     → {msg}")
                alerts += 1
                # ★ 督促后再查一次：若会话此时活跃 ⇒ 本条记为误报（selftest 覆盖）。
                #   已经发出的督促无法撤回，但必须如实记账并撤销去重键，
                #   避免"误报一次就永久挡住下一次真停摆"。
                if ok and not dry:
                    _after = session_activity(branch, task, st=st, force=True)
                    if _after.get("active"):
                        st.setdefault("false_positives", []).append({
                            "ts": datetime.now().isoformat(timespec="seconds"),
                            "task_id": task.get("id"),
                            "agent": task.get("agent"),
                            "branch": branch,
                            "reason": "督促后复查会话仍在跑",
                            "evidence": _after.get("note", ""),
                            "nudge_reason": p_note,
                        })
                        st["false_positives"] = st["false_positives"][-100:]
                        st["nudged"] = [k for k in st["nudged"] if k != key]
                        st["strikes"][task.get("id", "")] = 0
                        lines.append("  ⚠ 督促后复查：会话仍在跑 ⇒ 本条记为误报，撤销去重键")
    if red_state in ("violated",):
        lines.append(f"  {SIG['redline'][0]} 红线被破 —— {red_note}")
        alerts += 1

    st["history"].append({"ts": datetime.now().isoformat(timespec="seconds"),
                          "alerts": alerts, "rows": len(rows)})
    st["history"] = st["history"][-200:]
    save_state(st)

    # ★ 自动收口（2026-10-15 立）：把已落定的移出主台账，让"完成"不再需要人记得。
    #   不这么做，昨天的单会留到今天、今天的又留到明天 ⇒ 债必然累积。
    if not dry:
        try:
            n_moved, n_left, _ap = archive_settled(led)
            if n_moved:
                save_ledger(led)
                lines.append(f"  🧹 自动收口：{n_moved} 条已落定移入归档 · 主台账剩 {n_left} 条在飞")
        except Exception as _e:
            lines.append(f"  ⚠ 自动收口失败：{type(_e).__name__}（不影响巡查）")

    out = []
    out.append(f"【主动巡查 · {datetime.now().strftime('%m-%d %H:%M')}】"
               f"在册 {len(rows)} 家 · 红线 {red_state}")
    for task, final, p_note, d_state, d_note in rows:
        icon = {"running": "🟢", "delivered": "✅", "stalled": "🔴", "deviated": "🟠"}.get(final, "⚪")
        out.append(f"  {icon} {task.get('agent','?'):<16} {task.get('goal','')[:34]}")
        out.append(f"      {p_note}")
    if lines:
        out.append("  ── 巡查动作 ──")
        out.extend(lines)
    txt = "\n".join(out)
    if quiet and alerts == 0:
        return 0     # 静默：全绿时不输出（cron 用）
    print(txt)
    return 0 if alerts == 0 else 2


def digest():
    """阶段小结：进展图 + 剩余 + 需调整项。"""
    led = load_ledger()
    if not led:
        print("台账不存在")
        return 3
    st = load_state()
    print(f"【阶段小结 · {datetime.now().strftime('%Y-%m-%d %H:%M')}】轮次 {led.get('round','?')}")
    print("─" * 70)
    total = len(led.get("tasks", []))
    done = sum(1 for t in led["tasks"] if is_settled(t))
    rows = []
    for t in led.get("tasks", []):
        p_state, p_note, idle = axis_progress(t.get("branch", ""), t, led)
        d_state, d_note = axis_direction(t, led)
        if is_settled(t):
            p_state = "delivered"
        rows.append((t, p_state, p_note, d_state))
    bar = "█" * int(done / total * 18) + "░" * (18 - int(done / total * 18)) if total else ""
    print(f"  总进度 {bar} {done}/{total} 已交")
    print()
    for t, p_state, p_note, d_state in rows:
        icon = {"running": "🟢 进行", "delivered": "✅ 已交", "stalled": "🔴 停摆"}.get(p_state, "⚪ 未知")
        print(f"  {icon}  {t.get('agent','?'):<16} 单号 {t.get('id','?')}")
        print(f"        主线：{t.get('mainline','—')}")
        print(f"        状态：{p_note}")
        if d_state == "deviated":
            print(f"        🟠 方向告警：{d_note}")
    r_state, r_note = axis_redline(led)
    print()
    print(f"  🔒 红线：{r_note}")
    recent = st.get("history", [])[-6:]
    if recent:
        print()
        print("  最近巡查轨迹：")
        for h in recent:
            print(f"    {h['ts'][11:16]}  在册 {h['rows']} · 告警 {h['alerts']}")
    print("─" * 70)
    print(f"  剩余：{total - done} 家未交")
    return 0



def doctor():
    t0 = open(os.path.abspath(__file__), encoding='utf-8').read()
    """自检：让"覆盖缺口"自动暴露（分支表 / 督促通道 / 台账 / 基线）。"""
    print(f"【巡查机制自检 · {datetime.now().strftime('%Y-%m-%d %H:%M')}】")
    print("─" * 68)
    problems = []

    # ① 活动源覆盖
    print("① 分支活动源（进度轴凭据）")
    for br, fn in ACTIVITY.items():
        try:
            ts, note = fn()
        except Exception as e:
            ts, note = 0, f"异常 {type(e).__name__}"
        if ts:
            print(f"   ✓ {br:<18} {(time.time()-ts)/60:6.0f} 分钟前 · {note}")
        else:
            print(f"   ✗ {br:<18} 取不到证据 —— {note}")
            problems.append(f"{br} 活动源取不到（检查路径）")

    # ② 督促通道覆盖
    print("\n② 督促通道（偏离/停摆时自动派单）")
    EXEMPT_NUDGE = {"hermes-local"}   # 本体任务无需自我督促
    miss = [b for b in ACTIVITY if b not in SEND_TEMPLATE and b not in EXEMPT_NUDGE]
    for br in sorted(ACTIVITY):
        if br in EXEMPT_NUDGE:
            print(f"   ─ {br:<18} 本体任务（无需督促）✓")
            continue
        tpl = SEND_TEMPLATE.get(br)
        if not tpl:
            print(f"   ✗ {br:<18} 未登记模板 ⇒ 偏离时只能人工督促")
            problems.append(f"{br} 无督促通道")
            continue
        # 校验脚本是否真存在
        sc = [a for a in tpl if a.endswith((".py", ".mjs"))]
        sc = [a.replace("{BR}", BRANCHES).replace("{Z}", f"{H}/.agents/skills/zcode-bridge") for a in sc]
        bad = [a for a in sc if not os.path.exists(a)]
        if bad:
            print(f"   ✗ {br:<18} 脚本不存在: {bad[0]}")
            problems.append(f"{br} 督促脚本缺失")
        else:
            print(f"   ✓ {br:<18} {os.path.basename(sc[0]) if sc else '?'}")

    # ③ 台账完整性
    print("\n③ 台账")
    led = load_ledger()
    if not led:
        print("   ✗ 台账不存在（跑 patrol.py init）")
        problems.append("台账缺失")
    else:
        n = len(led.get("tasks", []))
        incomplete = [t2.get("id") for t2 in led.get("tasks", [])
                      if not t2.get("goal") or not t2.get("mainline")]
        print(f"   ✓ 轮次 {led.get('round')} · {n} 家·间隔 {led.get('interval_min')} 分钟")
        if incomplete:
            print(f"   ✗ 缺 goal/mainline 的条目: {incomplete}")
            problems.append("台账条目不完整")

    # ③b ★ 判据自洽性（2026-10-15 立 · 防"合法动作被报偏离"）
    #   事故：把「被任务授权改造的目录」同时写进 forbidden ⇒ 每做一次合法反哺，方向轴都报
    #         "禁区文件被写" + 触发一次（错误的）自动督促。判据必须与任务授权逐字对齐。
    #   同源事故：deliverables 写成描述性文字（不含路径）⇒ 交付轴永远判不出交付，
    #         任务早交完了台账还挂 running、巡查一直空转。
    if led:
        print("\n③b 判据自洽性（禁区不得与可写区重叠 / 交付物须为真路径）")
        bad = 0
        for t2 in led.get("tasks", []):
            tid = t2.get("id")
            roots_w = [r for r in (_literal_root(x) for x in (t2.get("writes") or [])) if r]
            for f in (t2.get("forbidden") or []):
                rf = _literal_root(f)
                if any(rf.startswith(w) or w.startswith(rf) for w in roots_w):
                    print(f"   ✗ {tid}: 禁区与可写区重叠 → {f}")
                    problems.append(f"{tid} 禁区与可写区重叠（每次合法动作必假报偏离）")
                    bad += 1
            for d in (t2.get("deliverables") or []):
                dok, why = _deliverable_problem(d)
                if not dok:
                    # running单交付物不可解析 ⇒ 交付轴失明（比"非路径"更严重）
                    sev = ("【交付轴失明】" if t2.get("status") == "running"
                           and not is_settled(t2) else "")
                    print(f"   ✗ {tid}: {sev}交付物不可解析 → {why}")
                    problems.append(f"{tid} 交付物不可解析（{why}）"
                                    +("· running单交付轴失明，交付了也判不出、巡查会误下班"
                                      if sev else ""))
                    bad += 1
        print("   ✓ 判据自洽（无重叠 / 交付物均可解析）" if not bad else f"   ✗ {bad} 处不自洽")

    # ③c ★ 台账卫生（2026-10-15 立 · 防"废单被反复督促 / 路径失效导致假停摆"）
    #   事故：R1 单的活早已干完（C11 在自检器里、畸形URL归零），但台账仍挂 running；
    #        它登记的第一件交付物又被后续重跑取代并归档 ⇒ 该路径永不更新
    #        ⇒ 巡查连报 359 分钟"停摆" ⇒ 误发督促 ⇒ 把执行方骗去干一件已废的活。
    #   体检目的：这两类脏条目必须在【造成误督促之前】就被诊断出来。
    if led:
        print("\n③c 台账卫生（干完未落定 / 交付物路径失效）")
        n_fin = n_dead = 0
        for t2 in led.get("tasks", []):
            tid = t2.get("id")
            settled = is_settled(t2)
            # (a) 干完未落定：产物在派发后已就位，但状态还挂 running
            if not settled:
                fin, note = _looks_finished(t2)
                if fin:
                    print(f"   ✗ {tid}: ★干完未落定 —— {note}")
                    print(f"      ⇒ 巡查会持续判停摆并误督促（已废的单会把执行方骗去干废活）")
                    problems.append(f"{tid} 干完未落定（{note}）—— 需 patrol.py mark --status delivered")
                    n_fin += 1
            # (b) 交付物路径失效：glob 命中不到（含"已被归档/取代"的情形）
            for d in (t2.get("deliverables") or []):
                try:
                    hit = bool(glob.glob(os.path.expanduser(str(d)), recursive=True))
                except Exception:
                    hit = False
                if not hit:
                    print(f"   ✗ {tid}: 交付物路径失效 → {os.path.basename(str(d))[:44]}")
                    problems.append(f"{tid} 交付物路径失效（{os.path.basename(str(d))[:36]}）"
                                    "—— 若已被后续重跑取代，应改登记存活产物或标 superseded")
                    n_dead += 1
        if not (n_fin or n_dead):
            print("   ✓ 台账卫生（无干完未落定 / 无失效路径）")

    # ②b ★ 活动源可信度（判活的凭据必须只有真干活才写）
    print("\n②b 活动源可信度（不可信源不得用于判活）")
    _led2 = load_ledger() or {}
    _bad = [x.get("branch","") for x in _led2.get("tasks", []) if not source_trust(x.get("branch",""))[0]]
    for b in _bad:
        print(f"   ⚠ {b:<16} {SOURCE_TRUST.get(b,'')[:70]}")
    if not _bad:
        print("   ✓ 全部在册分支的活动源均可信")

    # ③a daemon 睡眠守卫（★ 2026-10-08 事故：loop 里 sleep 被删 ⇒ 100% CPU 热循环）
    if "time.sleep(max(60" not in t0:
        print("   ✗ daemon_loop 里没有 time.sleep ⇒ 会变成 CPU 热循环")
        problems.append("daemon_loop 缺 sleep（严禁无 sleep 的死循环）")
    else:
        print("   ✓ daemon_loop 有 sleep（不会热循环）")

    # ③b CLI 完整性（★ 2026-10-08 事故：文件被截断，CLI 全丢，命令全静默退出）
    need = ["tick", "digest", "doctor", "cmd_init", "cmd_add", "cmd_status", "cmd_mark",
            "cmd_start", "cmd_stop", "cmd_run_status", "cmd_install", "cmd_rollback",
            "cmd_staging", "daemon_loop", "main"]
    have = set(re.findall(r"^def (\w+)", open(os.path.abspath(__file__), encoding="utf-8").read(), re.M))
    lack = [n for n in need if n not in have]
    if lack:
        print(f"   ✗ CLI 不完整，缺 {len(lack)} 个：{lack}")
        problems.append(f"CLI 函数缺失 {lack}（文件可能被截断）")
    else:
        print(f"   ✓ CLI 完整（{len(need)} 个入口函数齐备）")

    # ④ 基线
    print("\n④ 送审产物红线基线")
    led = led or {}
    base = led.get("artifact_baseline") or {}
    if base:
        ex = sum(1 for k in base if os.path.exists(k))
        print(f"   ✓ {len(base)} 件（{ex} 件当前存在）")
        if ex < len(base):
            problems.append(f"{len(base)-ex} 件基线文件已不存在")
    else:
        print("   ⚠ 无基线（红线轴将跳过）—— 跑 patrol.py baseline --dir <产物目录>")

    print("─" * 68)
    if problems:
        print(f"  发现问题 {len(problems)} 条：")
        for x in problems:
            print(f"    · {x}")
        return 2
    print("  自检全绿 ✓")
    return 0


def cmd_baseline(a):
    """登记送审产物 md5 基线（显式指定目录，无硬编码）。"""
    d = os.path.expanduser(a.dir)
    if not os.path.isdir(d):
        print(f"✗ 目录不存在 {d}")
        return 3
    base = {}
    pats = a.glob or ["**/*.md"]
    for pat in pats:
        for f in glob.glob(os.path.join(d, pat), recursive=True):
            if os.path.isfile(f):
                base[f] = hashlib.md5(open(f, "rb").read()).hexdigest()
    os.makedirs(DATA, exist_ok=True)
    json.dump(base, open(os.path.join(DATA, "artifact-baseline.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    led = load_ledger()
    if led:
        led["artifact_baseline"] = base
        save_ledger(led)
    print(f"✓ 基线已登记 {len(base)} 件 → {DATA}/artifact-baseline.json")
    return 0




# ─────────────────── 产物归位（三段式：staging → 验收 → install） ───────────────────

def cmd_install(a):
    """把【验收合格】的交付物从临时区归位到正式路径，并留可回滚记录。

    前置：该单必须是 delivered（已交付），且我（Hermes）已独立核验通过。
    行为：copy（不 move，保留源件便于回滚）→ 目标；记录 src/dst/md5/ts 到台账。
    """
    led = load_ledger()
    if not led:
        print("台账不存在"); return 3
    task = next((x for x in led.get("tasks", []) if x.get("id") == a.id), None)
    if not task:
        print(f"✗ 台账无此单 {a.id}"); return 3
    if task.get("status") not in ("delivered", "installed"):
        print(f"✗ {a.id} 尚未交付（status={task.get('status')}）⇒ 不得归位"); return 2
    if not a.confirm_verified:
        print("✗ 归位前必须显式声明已完成独立核验：加 --verified"); return 2
    dst_dir = os.path.expanduser(a.to or task.get("install_to") or "")
    if not dst_dir:
        print("✗ 未给归位目标（--to 或台账 install_to）"); return 3
    os.makedirs(dst_dir, exist_ok=True)
    srcs = []
    for d in (task.get("deliverables") or []):
        srcs += glob.glob(os.path.expanduser(d))
    srcs = [s for s in srcs if os.path.isfile(s)]
    if not srcs:
        print("✗ 找不到交付物源件"); return 3
    recs = []
    for s in srcs:
        base = os.path.basename(s)
        dst = os.path.join(dst_dir, base)
        if os.path.exists(dst) and not a.force:
            print(f"  ⚠ 目标已存在，跳过（要覆盖加 --force）：{dst}")
            continue
        import shutil as _sh
        _sh.copy2(s, dst)
        md5 = hashlib.md5(open(dst, "rb").read()).hexdigest()
        recs.append({"src": s, "dst": dst, "md5": md5,
                     "ts": datetime.now().isoformat(timespec="seconds"), "by": "Hermes"})
        print(f"  ✓ 归位 {base} → {dst}  (md5 {md5[:8]}…)")
    if recs:
        task["install"] = (task.get("install") or []) + recs
        task["status"] = "installed"
        save_ledger(led)
        print(f"✓ 归位记录已写台账（{len(recs)} 件，可回滚）")
    return 0


def cmd_rollback(a):
    """按归位记录回滚（把目标文件删掉；源件一直在原地不动）。"""
    led = load_ledger()
    if not led:
        print("台账不存在"); return 3
    task = next((x for x in led.get("tasks", []) if x.get("id") == a.id), None)
    if not task or not task.get("install"):
        print("✗ 无归位记录"); return 3
    for r in task["install"]:
        d = r.get("dst", "")
        if os.path.exists(d):
            os.remove(d)
            print(f"  ✓ 已移除 {d}")
            print(f"    （源件仍在 {r.get('src')}，可重新归位）")
    task["install"] = []
    if task.get("status") == "installed":
        task["status"] = "delivered"
    save_ledger(led)
    print("✓ 回滚完成")
    return 0


def cmd_staging(a):
    """检查临时交付区：哪些单交了件、哪些该归位了。"""
    led = load_ledger() or {}
    print("【产物归位盘点】")
    for task in led.get("tasks", []):
        st = task.get("staging"); it = task.get("install_to")
        inst = task.get("install") or []
        print(f"  · {task.get('id')}  [{task.get('status')}]")
        print(f"      临时区：{st or '—（原地施工，无 staging）'}")
        print(f"      归位目标：{it or '—'}")
        if inst:
            print(f"      已归位 {len(inst)} 件：" + ", ".join(os.path.basename(x['dst']) for x in inst))
        elif task.get("status") == "delivered" and it:
            print("      ⚠️ 已交付但【未归位】⇒ 核验通过后跑 patrol.py install --id "
                  f"{task.get('id')} --verified")
    return 0

# ─────────────────── 常驻巡查服务（机制自带，非 cron） ───────────────────

PIDFILE = os.path.join(DATA, "patrol.pid")
LOGFILE = os.path.join(DATA, "patrol.log")
WEBHOOK = "http://127.0.0.1:8644/webhooks/agent-patrol"            # 事件通道：唤醒 agent 独立核验
WEBHOOK_FEED = "http://127.0.0.1:8644/webhooks/agent-patrol-feed"  # 例行播报通道：deliver-only·零 LLM

# ★ 2026-10-15 新增：以【用户身份】投递到主对话（唤醒主会话）
#   为什么需要（实证根因）：webhook 事件通道唤醒的是【独立的 webhook 会话】，
#   不是用户与 Hermes 的主对话 —— 所以主会话（= 用户正在对话的那个）
#   永远不知道有事件发生。用户原话："自动巡航是以我的身份发信息，触发你。"
#   实测（2026-10-15 11:54）：lark-cli --as user 发出的消息会作为【入站消息】
#   进入主对话并唤醒主会话，message_id 与 lark-cli 回执一致，链路成立。
LARK_CLI = "lark-cli"
LARK_CHAT = os.environ.get("AGENT_BRIDGE_FEISHU_CHAT_ID", "").strip()  # 飞书主对话 id，本地实际值与 export 方法见 local-config.md

# ★ 例行播报开关（2026-10-15 Owner 定：小报/大报"毫无意义，没有作用"）
#   False = 关（默认）。只保留【事件】：交付即报 / 告警 / 督促 / 终局汇报。
#   理由：小报/大报是"谁在跑/谁停"的例行刷新，Owner 实际不读；
#         真正有价值的是"收工了没有"和"出事没有"这两个信号。
#   设 True 可恢复旧行为（整合非替换：留开关，不删代码）。
ROUTINE_REPORTS = False

# ★ 完工标记目录（2026-10-15 合并）—— 与 auto-cruise/done_watcher 同一约定
#   执行方完工时写 <task_id>.done.json；巡查把它当【最强交付信号】。
#   这一步把"两套各自为政的通知"合并成"一个监视器、两种信号"。
MARKER_DIR = os.path.expanduser("~/.hermes/skills/auto-cruise/state/markers")


def _push_user(text):
    """【事件】以【用户身份】投递到主对话 ⇒ 唤醒主会话（Hermes）。

    这是 2026-10-15 补上的关键一环：走 webhook 只能唤醒独立 webhook 会话，
    主会话收不到；走 lark-cli --as user 才是"以用户身份发进对话"，
    网关会按【入站消息】处理 ⇒ 主会话被真正唤醒。

    失败不炸循环，记日志并返回 False（调用方可回退 webhook）。
    """
    if not LARK_CHAT:
        _log("push_user 未配置 AGENT_BRIDGE_FEISHU_CHAT_ID，跳过飞书直推并回退 webhook。配置方法见 local-config.md")
        return False
    try:
        import subprocess
        p = subprocess.run(
            [LARK_CLI, "im", "+messages-send", "--as", "user",
             "--chat-id", LARK_CHAT, "--text", text],
            capture_output=True, text=True, timeout=40)
        ok = (p.returncode == 0) and ('"ok": true' in (p.stdout or "").lower()
                                      or '"message_id"' in (p.stdout or ""))
        if not ok:
            _log(f"push_user 失败 rc={p.returncode}: {(p.stderr or p.stdout)[:200]}")
        return ok
    except Exception as e:
        _log(f"push_user 异常: {type(e).__name__}: {e}")
        return False


def _push(text):
    """【事件】推送 —— 先走【用户身份进主对话】（唤醒主会话），失败回退 webhook。

    适用：交付即报 / 偏离·停摆·红线告警 / 巡查动作（督促）。
    ★ 2026-10-08 分流铁律（monitoring-alert-hygiene §一）：例行播报【不得】走此通道 ——
      例行小报/大报/终局 ⇒ 走 _push_feed（deliver-only·零 LLM 直投）。
    """
    if _push_user(text):
        return True
    return _post_webhook(WEBHOOK, "agent-patrol", text)
SUB_FILE = os.path.join(H, ".hermes/webhook_subscriptions.json")


def _post_webhook(url, route, text):
    """把文本 POST 到某条 webhook 路由（HMAC 签名）。失败只记日志，不炸循环。"""
    try:
        import hmac as _hmac
        import urllib.request
        sub = json.load(open(SUB_FILE, encoding="utf-8")).get(route, {})
        secret = sub.get("secret", "")
        body = json.dumps({"text": text}).encode()
        sig = _hmac.new(secret.encode(), body, "sha256").hexdigest()
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("X-Hub-Signature-256", f"sha256={sig}")
        with urllib.request.urlopen(req, timeout=15) as r:
            # ★ 实测教训：网关对 webhook 回 202 Accepted（不是 200）。
            # 早先只认 200 ⇒ 推送明明成功却报"失败"，把通的说成断的。
            return r.status in (200, 202, 204)
    except Exception as e:
        _log(f"push({route}) 失败: {type(e).__name__}: {e}")
        return False


def _push_feed(text):
    """【例行播报】→ deliver-only 直投通道（零 LLM）。

    适用：小报 / 大报 / 全线收工终局 / 台账空退出。
    用户要看结果（是他的要求，不得静默掉），但不需要 agent 推理 ⇒ 直投飞书即可，
    不唤醒任何模型。这是"按类型分流"的落点（不是"降噪降到不推"）。
    """
    return _post_webhook(WEBHOOK_FEED, "agent-patrol-feed", text)


def _log(msg):
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(LOGFILE, "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now().isoformat(timespec='seconds')}  {msg}\n")
    except Exception:
        pass


def _state_sig(led, st=None):
    """状态签名：红线态 + 各任务进度态（running/stalled/delivered）。

    ★ 用途 = 「全绿静默」闸门：签名不变 ⇒ 无新事发生 ⇒ 不推报告。
      铁律：巡检的价值在【异常暴露】，不在天天报平安。
      （依赖"最新文件"或"有无应答"做判据都会误报，唯"状态签名"稳。）
    """
    parts = [f"red:{axis_redline(led)[0]}"]
    for t in led.get("tasks", []):
        if is_settled(t):
            parts.append(f"{t.get('id')}:delivered")
            continue
        p, _n, _i = axis_progress(t.get("branch", ""), t, led)
        parts.append(f"{t.get('id')}:{p}")
    return hashlib.md5("|".join(parts).encode()).hexdigest()


def lifecycle_decision(led):
    """★ 巡查的生命周期判据（2026-10-08 立 · 根治"该停不停、该起不起"）。

    返回 (action, reason)：
      "stop"   —— 该停：没有任何 running 任务（全部落定或台账空）
      "run"    —— 该跑：有 running 任务
    规则：由【台账状态】驱动，不由用户口头话驱动。
    """
    tasks = led.get("tasks", [])
    if not tasks:
        return "stop", "台账为空"
    running = [x for x in tasks if not is_settled(x)]
    if not running:
        return "stop", f"{len(tasks)} 家全部落定"
    # ★ 观察期中的单同样算"在跑"（2026-10-15 · COMBINED-20261015-01）
    #   is_settled 只看 status，而 suspect 单 status 仍是 running，本就命中上面；
    #   这里额外兜一层：万一路径把 suspect 写进别的 status，也不许它触发退出。
    sus = [x for x in running if x.get("suspect")]
    if sus:
        return "run", (f"{len(running)} 家在跑（其中 {len(sus)} 家处观察期："
                       f"{', '.join(x.get('id', '?')[:16] for x in sus[:3])}）")
    return "run", f"{len(running)} 家在跑"


def daemon_loop(interval_min=None, keep=False):
    """常驻巡查循环（桥自带）。

    ★ 价值判据（2026-10-08 用户钉死，全部出口一律遵守）：
      1. 已交付的分支 → 折叠成计数，绝不逐个复读（复读=垃圾）
      2. 在跑的分支   → 报【实质进展】"干到哪了"（阶段/件数/最后写入/近5分钟产出），
                        不报"🟢0′"这种没有信息量的状态
      3. 内容与上次一字不差 → 一字不发（复读机闸门 _content_sig）
      4. 只有【异常】才必须立刻报：停摆 / 偏离 / 红线被破
      5. 全员落定 → 推一次 🏁 终局汇报，然后退出（不做无意义的循环）
    """
    led = load_ledger() or {}
    interval = interval_min or led.get("interval_min", 5)
    _log(f"巡查服务启动 · 间隔 {interval} 分钟 · keep={keep} · pid={os.getpid()}")
    st = load_state()
    st["running_interval_min"] = interval
    st["daemon_pid"] = os.getpid()
    # 启动即记当前内容指纹 ⇒ 首轮若内容未变则不推（杜绝"一重启就报一次平安"）
    st.setdefault("last_small_sig", _content_sig(short_report(led, st)))
    st.setdefault("last_big_sig", _content_sig(big_report(led, st)))
    save_state(st)
    known_delivered = {x.get("id") for x in led.get("tasks", []) if is_settled(x)}
    rounds = 0
    try:
        while True:
            rounds += 1
            led = load_ledger() or {}
            tasks = led.get("tasks", [])
            if not tasks:
                _log("台账为空 ⇒ 退出")
                break

            # ① 自动交付检测 → 交付即报（这是"好消息"，必须单推）
            st = load_state()
            newly = []
            revived = []
            # ── ★ 观察期状态（2026-10-15 立· COMBINED-20261015-01）────────────
            #  问题：交付物落了 ≠ 任务收工（可能是阶段产物）。
            #  方案：detect_delivery 返回 "suspect" 时**不落定**，只记一次"疑似完工"，
            #        进入观察期；连续 SUSPECT_ROUNDS 轮都是 suspect 且期间无新活动，
            #        才允许落定。任一轮出现新活动 ⇒ 立刻清零回running（它还在干）。
            #  为什么要观察期（事故）：MHR 单两条 deliver 全是 glob ⇒ 旧终件判据被跳过
            #        ⇒ 落到 idle 弱判据 ⇒ 10:06 判交付 ⇒ 全线退出 ⇒ 10:53 新交付无人盯。
            for task in tasks:
                if is_settled(task) or task.get("status") in ("delivered", "installed"):
                    # ★ 问题3 后半段：已落定的单，交付物【真变了】才复活。
                    #   指纹比对 ⇒ 别的单改了共用文件（mtime 变）会触发，
                    #   所以指纹只认"本单交付物自身是否被改"，不认"是否被别人连坐"。
                    #   实操上以 deliver_fp 比对：落定时存一次，之后变没变一目了然。
                    fp0 = task.get("deliver_fp")
                    if fp0 and _deliver_fingerprint(task) != fp0:
                        task["status"] = "running"
                        task.pop("deliver_fp", None)
                        task.pop("delivered_ts", None)
                        task["revived_ts"] = time.time()
                        known_delivered.discard(task.get("id"))
                        revived.append((task, "落定后交付物被改动 ⇒ 自动复活重盯"))
                    continue
                verdict, why = detect_delivery(task, led)
                if verdict == "suspect":
                    obs = task.setdefault("suspect", {})
                    obs["rounds"] = obs.get("rounds", 0) + 1
                    obs["since"] = obs.get("since", time.time())
                    obs["why"] = why
                    if obs["rounds"] >= SUSPECT_ROUNDS:
                        # 观察期满仍无终件、无新活动 ⇒ 认可收工
                        task["status"] = "delivered"
                        task["delivered_ts"] = time.time()
                        task["deliver_fp"] = _deliver_fingerprint(task)
                        obs["confirmed"] = True
                        if task.get("id") not in known_delivered:
                            known_delivered.add(task.get("id"))
                            newly.append((task, why + f"（观察期 {obs['rounds']} 轮确认）"))
                    continue
                # 判定为真交付、或仍在写 ⇒ 有新活动 ⇒ 观察期清零
                if task.get("suspect"):
                    task.pop("suspect", None)
                if verdict and task.get("id") not in known_delivered:
                    known_delivered.add(task.get("id"))
                    task["status"] = "delivered"
                    task["delivered_ts"] = time.time()
                    task["deliver_fp"] = _deliver_fingerprint(task)
                    newly.append((task, why))
            save_ledger(led)
            for task, why in newly:
                msg = (f"{tag('deliver', task.get('agent'))}\n"
                       f"单号 {task.get('id')}\n"
                       f"判据：{why}\n"
                       f"交付物：{', '.join(os.path.basename(os.path.expanduser(x)) for x in (task.get('deliverables') or []))}\n"
                       f"⚠️ 请立刻独立核验（不认自述）")
                _push(msg)
                _log(f"交付即报 {task.get('id')} · {why}")

            # ② 全员落定 ⇒ 🏁 终局汇报后退出
            if tasks and all(is_settled(x) for x in tasks):
                fin = [tag("final"), f"在册 {len(tasks)} 家全部落定 · 用时 {rounds * interval} 分钟"]
                for task in tasks:
                    ds = task.get("deliverables") or []
                    names = ", ".join(os.path.basename(os.path.expanduser(x)) for x in ds[:2])
                    icon = SIG["install"][0] if (task.get("install")) else SIG["deliver"][0]
                    line = f"  {icon} {task.get('agent')} · {names}"
                    if task.get("install"):
                        line += f"  → {SIG['live'][0]} 已接回管线"
                    fin.append(line)
                red, rnote = axis_redline(led)
                fin.append(f"  {'🔒' if red == 'ok' else SIG['redline'][0]} 红线：{rnote}")
                _push_feed("\n".join(fin))
                _log("全线收工 ⇒ 退出（已推终局汇报）")
                break

            # ③ 播报（★ 只报在跑的实质进展；内容没变 ⇒ 一字不发）
            #   ★ 2026-10-15 Owner 定：小报/大报无意义 ⇒ 默认关（ROUTINE_REPORTS=False）。
            #   关掉后仍【记日志】（便于事后追查），但不推飞书。
            st = load_state()
            small, big = short_report(led, st), big_report(led, st)
            cs, bs = _content_sig(small), _content_sig(big)
            if cs != st.get("last_small_sig"):
                if ROUTINE_REPORTS:
                    _push_feed(small)
                _log(f"第{rounds}轮小报（变化 {cs}）{'[已关·仅记日志]' if not ROUTINE_REPORTS else ''}\n{small}")
                st["last_small_sig"] = cs
                save_state(st)
            if rounds % 2 == 1 and bs != st.get("last_big_sig"):
                if ROUTINE_REPORTS:
                    _push_feed(big)
                _log(f"第{rounds}轮大报（变化 {bs}）{'[已关·仅记日志]' if not ROUTINE_REPORTS else ''}\n{big}")
                st["last_big_sig"] = bs
                save_state(st)
            else:
                _log(f"第{rounds}轮内容未变 ⇒ 一字不发")
            # ④ 三轴告警 → 自动督促（偏离 / 停摆连续两轮）—— 唯一"必须立刻看到"的
            import io as _io, contextlib as _ctx
            buf = _io.StringIO()
            with _ctx.redirect_stdout(buf):
                tick(dry=False, quiet=True)
            out = buf.getvalue().strip()
            if out:
                _push(f"{tag('action')}\n{out}")
                _log(f"第{rounds}轮动作\n{out}")

            # ④b ★ 生命周期自查（防僵尸空转：判据驱动，不靠人喊停）
            act, why = lifecycle_decision(led)
            if act == "stop":
                fin2 = [tag("final"), f"巡查自动收工 —— {why}"]
                for x in led.get("tasks", []):
                    ds = x.get("deliverables") or []
                    nm = ", ".join(os.path.basename(os.path.expanduser(d)) for d in ds[:1])
                    fin2.append(f"  {SIG['deliver'][0]} {x.get('agent')} · {nm}")
                red2, rn2 = axis_redline(led)
                fin2.append(f"  {'🔒' if red2 == 'ok' else SIG['redline'][0]} 红线：{rn2}")
                _push_feed("\n".join(fin2))
                _log(f"生命周期判据触发收工：{why}")
                break

            # ⑤ 必须睡（2026-10-08 事故：loop 里 sleep 被删 ⇒ 100% CPU 热循环）
            time.sleep(max(60, int(interval) * 60))
    finally:
        try:
            if os.path.exists(PIDFILE):
                os.remove(PIDFILE)
        except Exception:
            pass


# ─────────────────────────── CLI ───────────────────────────

def cmd_init():
    """按当前在跑的分支生成台账骨架（人工补目标/判据）。"""
    led = {"round": datetime.now().strftime("%Y%m%d-%H%M"),
           "created": datetime.now().isoformat(timespec="seconds"),
           "interval_min": DEFAULT_INTERVAL_MIN,
           "reports_always": True,
           "artifact_baseline": {},
           "tasks": []}
    bf = os.path.join(DATA, "artifact-baseline.json")
    if os.path.exists(bf):
        try:
            led["artifact_baseline"] = json.load(open(bf, encoding="utf-8"))
        except Exception:
            pass
    save_ledger(led)
    print(f"✓ 台账已建 {LEDGER}（{len(led['artifact_baseline'])} 件产物基线）")
    return 0


def cmd_add(a):
    led = load_ledger() or {"round": datetime.now().strftime("%Y%m%d-%H%M"),
                            "created": datetime.now().isoformat(timespec="seconds"),
                            "interval_min": DEFAULT_INTERVAL_MIN,
                            "reports_always": True, "artifact_baseline": {}, "tasks": []}
    task = {
        "id": a.id, "branch": a.branch, "agent": a.agent or a.branch,
        "session": a.session or "",
        "goal": a.goal, "mainline": a.mainline or a.goal,
        "deliverables": a.deliver or [],
        "writes": a.writes or [], "forbidden": a.forbidden or [],
        "staging": a.staging or "",
        "install_to": a.install_to or "",
        "install": None,
        "status": "running", "started_ts": time.time(),
    }
    led["tasks"] = [t for t in led.get("tasks", []) if t.get("id") != a.id] + [task]
    # ★ 起算点守卫：派单时刻作为交付判定的基线（防把旧物当新交付）
    led["created_ts"] = led.get("created_ts") or time.time()
    save_ledger(led)
    print(f"✓ 已登记 {a.agent or a.branch} · {a.id}")
    return 0


def cmd_status():
    led = load_ledger()
    if not led:
        print("台账不存在")
        return 3
    print(f"【台账】轮次 {led.get('round')} · 间隔 {led.get('interval_min')} 分钟 · {len(led.get('tasks',[]))} 家")
    for t in led.get("tasks", []):
        if is_settled(t):
            st = f"[{t.get('status')}]"
            note = "已落定"
        else:
            p_state, note, idle = axis_progress(t.get("branch", ""), t, led)
            st = f"[{p_state}]"
        print(f"  {st:<12} {t.get('agent'):<16} {t['id']:<32} {t.get('mainline','')[:30]}")
    return 0


def cmd_mark(a):
    led = load_ledger()
    if not led:
        return 3
    for t in led.get("tasks", []):
        if t.get("id") == a.id:
            t["status"] = a.status
            if a.status in ("delivered", "installed"):
                t["delivered_ts"] = t.get("delivered_ts") or time.time()
    save_ledger(led)
    print(f"✓ {a.id} → {a.status}")
    return 0


def cmd_start(a):
    """启动常驻巡查（后台，脱离当前会话）。"""
    if os.path.exists(PIDFILE):
        try:
            pid = int(open(PIDFILE).read().strip())
            os.kill(pid, 0)
            print(f"✓ 巡查已在跑（pid={pid}）")
            return 0
        except Exception:
            os.remove(PIDFILE)
    args = [sys.executable, os.path.abspath(__file__), "daemon"]
    if getattr(a, "interval", None):
        args += ["--interval", str(a.interval)]
    if getattr(a, "keep", False):
        args += ["--keep"]
    with open(LOGFILE, "a", encoding="utf-8") as lf:
        proc = subprocess.Popen(args, stdout=lf, stderr=lf, start_new_session=True)
    open(PIDFILE, "w").write(str(proc.pid))
    print(f"✓ 巡查服务已启动 pid={proc.pid} · 日志 {LOGFILE}")
    return 0


# ══════════════════════════════════════════════════════════════════
#★ dispatch —— 派单·巡航一体化入口（2026-10-15 立· BRIDGE-BUNDLE-20261015-01）
#
# 【为什么存在】2026-10-15 事故：Hermes 10:45 投递返修单，10:53 交付完成，
#   直到 11:16 用户问"它是不是收工了"才发现—— 中间 23 分钟无人盯。
#   根因不是"忘了看"，而是【结构缺陷】：
#     · 派单路径（branches/*/ 的 send/deliver）完全不碰台账
#     · 巡航生命周期由台账状态驱动（lifecycle_decision：有 running 才跑）
#     · 于是"派单"与"巡航"是两套互不知道的系统，全靠人记得"投递完还要登记+起巡航"
#   同类问题此前已两次（deliver-probe-cron.sh 半小时唠叨一次、daemon 无条件唤醒agent）。
#   第三次出现 ⇒ 在结构上根治：把四个动作绑成【唯一入口】，缺一即失败。
#
# 【四步捆绑】
#   ① 登记台账（status=running · goal/mainline/deliver/writes/forbidden/session）
#   ② 确保巡航在跑（幂等 · 已有不重复起）
#   ③ 投递到目标分支（走该分支既有通道，见 SEND_TEMPLATE；不回退 CLI）
#   ④ ★ 事后自检：不认脚本自报 ok，回读台账 + 探测进程 + 核验投递产物
#
# 【退出码】（分层的意义：调用方能据此决定要不要重试、报给谁）
#   0= 四步全成   1= 投递失败   2= 巡航未起   3= 台账未写   4= 自检未通过
#   5= 参数错误（分支不存在 / 缺必填）
#   6= 盯梢契约未登记（watches.json 写失败 —— 拒绝半成功派单）
# ══════════════════════════════════════════════════════════════════

DISPATCH_STEPS = ("① 登记台账", "② 确保巡航", "③ 投递分支", "④ 事后自检")


def _dispatch_probe_alive():
    """探测巡查进程是否真的活着（不认 PID 文件独言独语）。"""
    if not os.path.exists(PIDFILE):
        return False, "无 PID 文件"
    try:
        pid = int(open(PIDFILE).read().strip())
    except Exception as e:
        return False, f"PID 文件不可读: {e}"
    try:
        os.kill(pid, 0)
        return True, f"pid={pid}"
    except Exception:
        return False, f"pid={pid} 已死"


def _dispatch_verify_ledger(task_id):
    """回读台账，确认该单真的在册且状态为 running。"""
    led = load_ledger() or {}
    for t in led.get("tasks", []):
        if t.get("id") == task_id:
            return True, t
    return False, None


def _dispatch_send(task, body, contract=None):
    """走该分支既有通道投递派单正文。返回 (是否发出, 说明, 回传sessionId)。

    与 nudge 的区别：
      · nudge 发的是【巡查提醒】（带"检测到/若偏离请回到主线"），不适合当派单正文
      · 本函数发的是【派单正文】本身
      · 顺带抓通道回传的 activeSessionId（CDP 类通道靠它定位会话）
    通道一律取自 SEND_TEMPLATE —— 不回退 CLI，不另造链路。

    ★ 2026-10-15 补齐：派单正文【末尾自动追加「完工硬性要求」块】。
      为什么必须自动加（今天的事故）：
        系统有【两个派单入口】—— auto-cruise/bin/dispatch.sh 与 本入口。
        该块一度只加在 dispatch.sh 上，而实际派单走的是本入口
        ⇒ 执行方从没被告知要写 .done.json
        ⇒ A 套（done_watcher 声明式唤醒）收不到信号
        ⇒ 只剩 B 套（巡查轮询）能响，B 套又有判据 bug ⇒ 两套同时哑。
      现在两边都自动追加，不依赖 Hermes 手写、不依赖 agent 自觉。
    """
    br = task.get("branch", "")
    tpl = SEND_TEMPLATE.get(br)
    if not tpl:
        return False, f"分支 {br} 无投递通道", None
    if br in SESSION_REQUIRED and not (task.get("session") or "").strip():
        return False, f"分支 {br} 必须用 --session <thread_id> 指定目标线程（拒绝默认当前线程）", None
    # ★ 完工硬性要求（2026-10-19 改为契约驱动：目录/文件名取自 watches.json）
    _tid = task.get("id", "")
    _wr = _watch_registry()
    _contract = contract if isinstance(contract, dict) and contract else _contract_for(_tid)
    _md = str(_contract.get("marker_dir") or "") or MARKER_DIR
    _exp = str(_contract.get("expected_filename") or "") or f"{_tid}.done.json"
    if _tid and "完工硬性要求" not in body:
        if _wr is not None:
            body = body.rstrip() + _wr.render_completion_requirement(_tid, _md, _exp)
        else:
            # 注册表层缺失时的最小兼容块（目录仍是 legacy，不阻断派单）
            body = body.rstrip() + (
                "\n\n---\n"
                "## 完工硬性要求（不写 = 没交）\n"
                f"任务完成后，必须在 `{_md}/` 写一个 `{_exp}`：\n"
                "`{\"task_id\": \"" + str(_tid) + "\", \"status\": \"done\", \"round\": 1, "
                "\"completedAt\": \"<ISO8601时间>\", \"summary\": \"一句话\", "
                "\"artifacts\": [\"产物路径\"]}`\n"
                "没写这个文件 = 系统不知道你做完了 = 不会触发质检收口。\n"
            )
    tmp = "/tmp/patrol-dispatch.txt"
    try:
        open(tmp, "w", encoding="utf-8").write(body)
    except Exception:
        pass
    space = task.get("space")
    rep = {
        "{BR}": BRANCHES,
        "{Z}": f"{H}/.agents/skills/zcode-bridge",
        "{text}": body,
        "{session}": task.get("session", "") or "",
        "{tmpfile}": tmp,
        "{space_arg}": (f"--space {space}" if space else "--space"),
    }
    argv = []
    for a_ in tpl:
        for k, v in rep.items():
            a_ = a_.replace(k, v)
        if a_:
            argv.append(a_)
    if br == "opencode" and not space:
        argv = [x for x in argv if x != "--space"]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=150)
    except Exception as e:
        return False, f"投递异常 {type(e).__name__}: {e}", None
    if r.returncode != 0:
        return False, (f"投递失败（rc={r.returncode}）："
                       f"{(r.stderr or r.stdout or '')[-120:]}"), None
    # 抓 activeSessionId（workbuddy_deliver.mjs 会回传）
    sid = None
    blob = (r.stdout or "") + (r.stderr or "")
    ms = re.search(r'"activeSessionId"\s*:\s*"([^"]+)"', blob)
    if not ms:
        ms = re.search(r'activeSessionId[^\w]{1,10}([A-Za-z0-9_\-]{6,})', blob)
    if ms:
        sid = ms.group(1)
    # ★ 投递成功 = 登记凭证（与各分支桥共用同一函数；桥内也会登记一次，幂等）
    if _wr is not None and _tid:
        try:
            _wr.register_bridge_delivery(
                branch=br, session=sid or task.get("session", "") or "",
                text=body, task_id=_tid,
                marker_dir=_md if _contract else "",
                expected_filename=_exp, source="patrol:dispatch")
        except Exception as _e:
            print(f"  ⚠ 投递后盯梢登记异常（不改变投递结果）：{type(_e).__name__}")
    return True, f"rc=0{(' · session=' + sid) if sid else ''}", sid


def cmd_dispatch(a):
    """派单 = 登记 + 架巡航 + 投递 + 自检。四步缺一即失败，绝不静默半成功。"""
    # ── 前置校验 0a：分支必须存在且有投递通道 ────────────────
    if a.branch not in SEND_TEMPLATE:
        print(f"✗ 第0a步 参数错误：分支 '{a.branch}' 没有可用投递通道", file=sys.stderr)
        print(f"  可用分支: {', '.join(sorted(SEND_TEMPLATE))}", file=sys.stderr)
        return 5

    # ── 前置校验 0a-2：必须显式收件人的分支（muse）────────────
    if a.branch in SESSION_REQUIRED and not (a.session or "").strip():
        print(f"✗ 第0a步 参数错误：分支 '{a.branch}' 必须用 --session <thread_id> 指定目标线程",
              file=sys.stderr)
        print("  （该分支不会默认投当前线程；先用 threads / status 拿 thread_id）", file=sys.stderr)
        return 5

    # ── 前置校验 0c：盯梢注册表层必须在位（派单即登记是硬约束）────
    _wr = _watch_registry()
    if _wr is None:
        print("✗ 第0c步 参数错误：找不到 auto-cruise/bin/watch_registry.py —— "
              "无法登记盯梢契约，拒绝派单（否则完工信号会失明）", file=sys.stderr)
        return 5

    # ── 前置校验 0b：★ 交付物必须可解析（不许写进一个"失明"的单）
    #   事故（BRIDGE-BUNDLE-20261015-01-A1）：deliverables 写成描述性文字，
    #   detect_delivery 拿它当 glob 永远命中不到 ⇒ 永不判交付 ⇒ 永不触发交付即报，
    #   巡查还会因"全员落定"提前下班 ⇒ 派出去就失明。
    #   拦在这里比事后 doctor 报更早：坏单根本进不了台账。
    bad_d = []
    for d_ in (a.deliver or []):
        dok, why = _deliverable_problem(d_)
        if not dok:
            bad_d.append(f"{why}")
    if bad_d:
        print(f"✗ 第0b步 参数错误：--deliver 不可解析，拒绝登记（否则交付轴失明）", file=sys.stderr)
        for b_ in bad_d:
            print(f"    - {b_}", file=sys.stderr)
        print("  正确写法：--deliver 必须是绝对路径或 ~ 开头的 glob，"
              "且至少命中一个已存在的文件；", file=sys.stderr)
        print("           描述性说明请放 --mainline/--text，不要放--deliver。", file=sys.stderr)
        return 5

    task = {
        "id": a.id, "branch": a.branch, "agent": a.agent or a.branch,
        "session": a.session or "",          # ★ 台账必须存 sessionId，否则巡航定位不到会话
        "goal": a.goal, "mainline": a.mainline or a.goal,
        "deliverables": a.deliver or [],
        "writes": a.writes or [], "forbidden": a.forbidden or [],
        "staging": a.staging or "", "install_to": a.install_to or "",
        "install": None, "status": "running", "started_ts": time.time(),
        "dispatched_ts": time.time(), "via": "dispatch",
    }
    _log(f"dispatch 启动 {a.id} → {a.branch}")

    # ── ① 登记台账（幂等：同 id 先删后加）──────────────────
    try:
        rc = cmd_add(argparse.Namespace(
            id=a.id, branch=a.branch, agent=a.agent, session=a.session,
            goal=a.goal, mainline=a.mainline, deliver=a.deliver,
            writes=a.writes, forbidden=a.forbidden,
            staging=a.staging, install_to=a.install_to))
    except Exception as e:
        print(f"✗ {DISPATCH_STEPS[0]} 失败：{e}", file=sys.stderr)
        return 3
    ok, got = _dispatch_verify_ledger(a.id)
    if not ok or got.get("status") != "running":
        print(f"✗ {DISPATCH_STEPS[0]} 失败：回读台账未见 {a.id} /状态非 running", file=sys.stderr)
        return 3
    # 回填 dispatch 溯源字段（cmd_add 不认识这两个，dispatch 自己补）
    if not (got or {}).get("via"):
        led2 = load_ledger() or {}
        for t2 in led2.get("tasks", []):
            if t2.get("id") == a.id:
                t2["via"] = "dispatch"
                t2["dispatched_ts"] = time.time()
                save_ledger(led2)
                got = t2
                break
    print(f"✓ {DISPATCH_STEPS[0]} {a.id} · status=running · session={task['session'] or '(未指定)'}")

    # ── ①.5 ★ 派单即登记盯梢契约（watches.json）─────────────
    #   依据 --deliver / --writes / --install-to / --mainline 推导工程自己的
    #   markers 目录；推导不到则先落 pending 契约（task_id/branch/session 先登记，
    #   marker_dir 留待桥正文解析或 watch_audit --repair 补登）。
    body = a.text
    if not body:
        body = f"【派单 {a.id}】{a.goal}"
    _md, _md_src = "", "pending"
    if getattr(a, "marker_dir", ""):
        _md, _md_src = _wr.normalize_dir(a.marker_dir), "explicit"
    else:
        try:
            _md, _md_src = _wr.derive_marker_dir(
                text=body, deliver=a.deliver or [], writes=a.writes or [],
                install_to=a.install_to or "", mainline=a.mainline or "")
        except Exception as _e:
            print(f"  ⚠ ①.5 marker 目录推导异常（落 pending）：{type(_e).__name__}")
    try:
        _contract = _wr.register_contract(
            a.id, branch=a.branch, session=a.session or "",
            marker_dir=_md, marker_dir_source=_md_src,
            deliver=((a.deliver or [""])[0] or ""), goal=a.goal or "",
            source="patrol:dispatch", new_dispatch=True,
            ledger_path=LEDGER)
    except Exception as _e:
        print(f"✗ ①.5 盯梢契约登记失败：{type(_e).__name__}: {_e}", file=sys.stderr)
        print("  契约不落盘 ⇒ 完工标记会被守护当未知任务忽略。拒绝半成功派单。",
              file=sys.stderr)
        print(f"  ⚠ 单已写台账（{a.id}）：修好注册表后重跑 dispatch 即可。", file=sys.stderr)
        return 6
    if _md:
        print(f"✓ ①.5 盯梢契约已登记：{_md}/{_contract.get('expected_filename')}"
              f"（目录来源: {_md_src}）")
    else:
        print("✓ ①.5 盯梢契约已登记（marker_dir=pending："
              "按完工正文/桥回执补登，不阻断派单）")

    # ── ② 确保巡航在跑（幂等）─────────────────────────
    try:
        rc2 = cmd_start(argparse.Namespace(interval=a.interval, keep=a.keep))
    except Exception as e:
        print(f"✗ {DISPATCH_STEPS[1]} 失败：{e}", file=sys.stderr)
        return 2
    # ★ 不认 cmd_start 自报——探进程
    time.sleep(0.3)
    alive, why = _dispatch_probe_alive()
    if not alive:
        print(f"✗ {DISPATCH_STEPS[1]} 失败：进程探测未通过（{why}）", file=sys.stderr)
        print("  ⚠ 半成功风险：单已登记但无巡航 ⇒ 请立刻 patrol.py start", file=sys.stderr)
        return 2
    print(f"✓ {DISPATCH_STEPS[1]} 巡查在跑（{why}）")

    # ── ②.5 派生监视目标（从 dispatch.sh 并入 · 2026-10-15 合并）──────────
    #   为什么并入：原 dispatch.sh 有这一步（register-watch.sh），
    #   而本入口没有 ⇒ 两套派单的能力不对等。
    #   合并后统一在本体做：派单即注册监视目录，A 套的"证据轨"才有人盯。
    #   找不到脚本不致命（跨技能依赖，允许缺失）：记一行提示，不中断派单。
    _rw = os.path.expanduser("~/.hermes/skills/auto-cruise/bin/register-watch.sh")
    if os.path.exists(_rw):
        try:
            _p = subprocess.run(["bash", _rw], capture_output=True, text=True, timeout=60)
            _tail = (_p.stdout or "").strip().splitlines()
            print(f"✓ ②.5 派生监视目标（派单即注册）"
                  + (f"：{_tail[-1][:60]}" if _tail else ""))
        except Exception as _e:
            print(f"  ⚠ ②.5 派生监视未完成（不致命）：{type(_e).__name__}")
    else:
        print("  ⚠ ②.5 未找到 register-watch.sh（跳过，不影响派单）")

    # ── ③ 投递到目标分支（走该分支既有通道）──────────────
    #   body 已在 ①.5 生成（含 id/goal），此处不再重复覆盖，避免契约推导与投递正文分叉。
    task_for_send = dict(task)
    # 巡查看的是台账，这里用同一份任务对象，确保 session/space 口径一致
    led = load_ledger() or {}
    for t in led.get("tasks", []):
        if t.get("id") == a.id:
            task_for_send = t
            break
    sent, msg, got_sid = _dispatch_send(task_for_send, body, contract=_contract)
    if not sent:
        print(f"✗ {DISPATCH_STEPS[2]} 失败：{msg}", file=sys.stderr)
        print("  ⚠ 半成功：单已登记 + 巡航已起，但未投递 ⇒ 任务没出去，速手工补投", file=sys.stderr)
        return 1
    print(f"✓ {DISPATCH_STEPS[2]} 已投递 → {a.branch} · {msg}")

    # ★ 自检发现的真实缺口：CDP 类通道靠激活当前会话定位，sessionId 缺了巡航就跟丢。
    #   调用方没显式给--session 时，从通道回传值补写台账。
    if not (got or {}).get("session") and got_sid:
        led2 = load_ledger() or {}
        for t2 in led2.get("tasks", []):
            if t2.get("id") == a.id:
                t2["session"] = got_sid
                save_ledger(led2)
                print(f"↩ 已从投递通道回填 sessionId={got_sid}（巡航靠它定位会话）")
                break


    # ── ④ 事后自检（三项独立复核，不认上面任何自报）──────
    problems = []
    ok2, t2 = _dispatch_verify_ledger(a.id)
    if not ok2:
        problems.append("台账回读：单不见了")
    elif t2.get("status") != "running":
        problems.append(f"台账状态异常：{t2.get('status')}")
    if not (t2 or {}).get("session"):
        problems.append("台账缺 sessionId：巡航无法定位会话。"
                        "该分支通道未回传 activeSessionId，请显式传 --session")
    _c2 = _contract_for(a.id)
    if not _c2:
        problems.append("盯梢契约未落注册表（watches.json）—— 完工标记会被忽略")
    alive2, why2 = _dispatch_probe_alive()
    if not alive2:
        problems.append(f"巡航进程已死：{why2}")
    if problems:
        print(f"✗ {DISPATCH_STEPS[3]} 未通过：", file=sys.stderr)
        for pb in problems:
            print(f"    - {pb}", file=sys.stderr)
        return 4
    print(f"✓ {DISPATCH_STEPS[3]} 台账/巡航/投递 三项独立复核通过")
    print()
    print(f"🎯 派单完成：{a.id} → {a.branch}")
    print(f"   台账已登记（running）· 巡航 pid={why2} · 已投递")
    return 0


def cmd_stop(_a=None):
    if not os.path.exists(PIDFILE):
        print("– 巡查未在跑")
        return 0
    try:
        pid = int(open(PIDFILE).read().strip())
        os.kill(pid, 15)
        os.remove(PIDFILE)
        _log(f"巡查服务手动停止 pid={pid}")
        print(f"✓ 已停 pid={pid}")
    except Exception as e:
        try:
            os.remove(PIDFILE)
        except Exception:
            pass
        print(f"✗ 停止失败: {e}")
    return 0


def cmd_run_status(_a=None):
    print("【巡查服务状态】")
    if not os.path.exists(PIDFILE):
        print("  ⚪ 未运行")
        return 0
    try:
        pid = int(open(PIDFILE).read().strip())
        os.kill(pid, 0)
        led = load_ledger() or {}
        st = load_state()
        hist = st.get("history", [])
        print(f"  🟢 运行中 pid={pid} · 间隔 {st.get('running_interval_min', led.get('interval_min', DEFAULT_INTERVAL_MIN))} 分钟")
        print(f"     在册 {len(led.get('tasks', []))} 家 · 已巡 {len(hist)} 轮 · 告警累计 {sum(h.get('alerts',0) for h in hist)}")
        if hist:
            print(f"     最近一轮：{hist[-1]['ts'][11:16]} 告警 {hist[-1]['alerts']}")
        print(f"     reports_always={led.get('reports_always')} · 日志 {LOGFILE}")
    except Exception:
        print("  🔴 pid 文件存在但进程已死（僵尸 pidfile）⇒ 清掉即可重建")
    return 0


def cmd_selftest(_a=None):
    """零 token 自检：验证停摆双条件，不发真实消息、不碰生产台账/状态。

    覆盖：
      ① 产物静默但会话 RUNNING/近活动 ⇒ 不督促，记「长任务正常静默」
      ② 产物静默且会话确实静默 ⇒ 连续两轮后督促一次
      ③ 分支无会话 probe 能力 ⇒ 保持产物静默判定（原行为）
      ④ 督促后复查会话活跃 ⇒ 记 false_positive 并撤销去重键
    """
    import contextlib
    import io
    import shutil
    import tempfile

    fails = []
    tmp = tempfile.mkdtemp(prefix="patrol-selftest-")
    saved = {k: globals().get(k) for k in
             ("LEDGER", "PATROL_STATE", "DATA", "LOGFILE", "nudge",
              "archive_settled", "probe_session")}

    product = os.path.join(tmp, "product.txt")
    with open(product, "w", encoding="utf-8") as fh:
        fh.write("x")
    old = time.time() - 50 * 60
    os.utime(product, (old, old))

    def write_case(branch="selftest", agent="selftest-agent", session="s1"):
        led = {"tasks": [{
            "id": "SELFTEST-STALL", "branch": branch, "agent": agent,
            "session": session, "goal": "selftest", "status": "running",
            "deliverables": [product], "writes": [], "forbidden": [],
            "started_ts": time.time() - 40 * 60,
        }]}
        with open(globals()["LEDGER"], "w", encoding="utf-8") as fh:
            json.dump(led, fh, ensure_ascii=False)
        try:
            os.remove(globals()["PATROL_STATE"])
        except OSError:
            pass

    def run_ticks(n=2):
        buf = io.StringIO()
        rc = 0
        with contextlib.redirect_stdout(buf):
            for _ in range(n):
                rc = tick(dry=False, quiet=False)
        return rc, buf.getvalue()

    globals()["LEDGER"] = os.path.join(tmp, "task-ledger.json")
    globals()["PATROL_STATE"] = os.path.join(tmp, "patrol-state.json")
    globals()["DATA"] = tmp
    globals()["LOGFILE"] = os.path.join(tmp, "patrol.log")
    globals()["archive_settled"] = lambda led, dry=False: (
        0, len(led.get("tasks", [])), "")

    nudges = []

    def fake_nudge(task, reason, dry=False):
        nudges.append((task.get("id"), reason))
        return True, "selftest-nudged"

    globals()["nudge"] = fake_nudge

    try:
        # ① RUNNING + 近活动 ⇒ 不督促
        def probe_running(branch, task=None, force=False):
            return {"ok": True, "branch": branch,
                    "session": (task or {}).get("session", ""),
                    "status": "CASCADE_RUN_STATUS_RUNNING",
                    "steps": 100, "idle_min": 2, "source": "selftest"}

        globals()["probe_session"] = probe_running
        nudges.clear()
        write_case()
        rc, out = run_ticks(2)
        st = load_state()
        if rc not in (0, 2):
            fails.append(f"① tick rc={rc}")
        if nudges:
            fails.append(f"① 会话在跑却督促了：{nudges}")
        if "长任务正常静默" not in out:
            fails.append("① 未记录「长任务正常静默」")
        if st.get("strikes", {}).get("SELFTEST-STALL") != 0:
            fails.append("① 在跑时 strike 未清零")
        print(f"  [1/4] 会话活跃+产物静默 ⇒ 不督促 … {'✓' if not fails else '✗'}")

        # ② 会话确实静默 ⇒ 两轮后督促一次
        def probe_idle(branch, task=None, force=False):
            return {"ok": True, "branch": branch,
                    "session": (task or {}).get("session", ""),
                    "status": "CASCADE_RUN_STATUS_IDLE",
                    "steps": 100, "idle_min": 60, "source": "selftest"}

        globals()["probe_session"] = probe_idle
        nudges.clear()
        write_case()
        rc, out = run_ticks(2)
        st = load_state()
        if rc not in (0, 2):
            fails.append(f"② tick rc={rc}")
        if len(nudges) != 1:
            fails.append(f"② 会话静默应督促 1 次，实际 {len(nudges)} 次")
        if "停摆" not in out:
            fails.append("② 未记录停摆")
        if st.get("false_positives"):
            fails.append("② 误把真实停摆记成误报")
        print(f"  [2/4] 会话静默 ⇒ 两轮后督促一次 … {'✓' if len(nudges) == 1 else '✗'}")

        # ③ 无 probe 能力 ⇒ 保持产物静默判定
        globals()["probe_session"] = lambda branch, task=None, force=False: None
        nudges.clear()
        write_case(branch="selftest-no-probe")
        rc, out = run_ticks(2)
        if rc not in (0, 2):
            fails.append(f"③ tick rc={rc}")
        if len(nudges) != 1:
            fails.append(f"③ 无 probe 分支应保持原判定并督促 1 次，实际 {len(nudges)} 次")
        print(f"  [3/4] 无 probe 能力 ⇒ 原判定不变 … {'✓' if len(nudges) == 1 else '✗'}")

        # ④ 督促后复查活跃 ⇒ 记误报
        flip = {"active": False, "steps": 100}

        def probe_flip(branch, task=None, force=False):
            if flip["active"]:
                return {"ok": True, "branch": branch,
                        "session": (task or {}).get("session", ""),
                        "status": "CASCADE_RUN_STATUS_RUNNING",
                        "steps": flip["steps"], "idle_min": 1,
                        "source": "selftest"}
            return {"ok": True, "branch": branch,
                    "session": (task or {}).get("session", ""),
                    "status": "CASCADE_RUN_STATUS_IDLE",
                    "steps": flip["steps"], "idle_min": 60,
                    "source": "selftest"}

        def nudge_then_active(task, reason, dry=False):
            nudges.append((task.get("id"), reason))
            flip["active"] = True
            flip["steps"] += 1
            return True, "selftest-nudged"

        globals()["probe_session"] = probe_flip
        globals()["nudge"] = nudge_then_active
        nudges.clear()
        write_case()
        rc, out = run_ticks(2)
        st = load_state()
        fps = st.get("false_positives") or []
        if rc not in (0, 2):
            fails.append(f"④ tick rc={rc}")
        if len(nudges) != 1:
            fails.append(f"④ 应先督促 1 次，实际 {len(nudges)} 次")
        if len(fps) != 1 or fps[-1].get("task_id") != "SELFTEST-STALL":
            fails.append(f"④ 未记误报：{fps}")
        if "stall:selftest-agent" in (st.get("nudged") or []):
            fails.append("④ 误报后未撤销去重键")
        if "记为误报" not in out:
            fails.append("④ 未在输出中标注误报")
        print(f"  [4/4] 督促后会话活跃 ⇒ 记误报 … {'✓' if len(fps) == 1 else '✗'}")
    finally:
        for k, v in saved.items():
            globals()[k] = v
        shutil.rmtree(tmp, ignore_errors=True)

    if fails:
        print("  ⇒ 自检失败：")
        for f in fails:
            print(f"     ✗ {f}")
        return 1
    print("  ⇒ 停摆双条件自检全绿 ✓")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Agent Bridge · 主动巡查")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("init")
    sub.add_parser("status")
    sub.add_parser("digest")
    sub.add_parser("doctor")
    sub.add_parser("selftest")
    sub.add_parser("staging")
    t = sub.add_parser("tick"); t.add_argument("--dry", action="store_true"); t.add_argument("--verbose", action="store_true")
    ar = sub.add_parser("archive"); ar.add_argument("--dry", action="store_true")
    ar.add_argument("--list", action="store_true", help="只看有哪些已落定，不真移")
    ad = sub.add_parser("add")
    ad.add_argument("--id", required=True); ad.add_argument("--branch", required=True)
    ad.add_argument("--agent"); ad.add_argument("--session"); ad.add_argument("--goal", required=True)
    ad.add_argument("--mainline"); ad.add_argument("--deliver", nargs="*"); ad.add_argument("--writes", nargs="*")
    ad.add_argument("--forbidden", nargs="*")
    ad.add_argument("--staging", help="临时交付区（派单期先落这）")
    ad.add_argument("--install-to", dest="install_to", help="验收合格后的归位目标目录")
    mk = sub.add_parser("mark"); mk.add_argument("--id", required=True); mk.add_argument("--status", required=True)
    bl = sub.add_parser("baseline"); bl.add_argument("--dir", required=True); bl.add_argument("--glob", nargs="*")
    dm = sub.add_parser("daemon"); dm.add_argument("--interval", type=int); dm.add_argument("--keep", action="store_true")
    sp = sub.add_parser("start"); sp.add_argument("--interval", type=int); sp.add_argument("--keep", action="store_true")
    sub.add_parser("stop"); sub.add_parser("running")
    ins = sub.add_parser("install"); ins.add_argument("--id", required=True)
    ins.add_argument("--to"); ins.add_argument("--force", action="store_true")
    ins.add_argument("--verified", dest="confirm_verified", action="store_true")
    rb = sub.add_parser("rollback"); rb.add_argument("--id", required=True)
    #★ dispatch：派单·巡航一体化（唯一正式派单入口）
    dp = sub.add_parser("dispatch", help="派单一站式：登记台账 + 架巡航 + 投递 + 自检")
    dp.add_argument("--id", required=True); dp.add_argument("--branch", required=True)
    dp.add_argument("--goal", required=True)
    dp.add_argument("--agent"); dp.add_argument("--session")
    dp.add_argument("--mainline"); dp.add_argument("--deliver", nargs="*")
    dp.add_argument("--writes", nargs="*"); dp.add_argument("--forbidden", nargs="*")
    dp.add_argument("--staging"); dp.add_argument("--install-to", dest="install_to")
    dp.add_argument("--marker-dir", dest="marker_dir",
                    help="显式指定完工标记目录（缺省从 --deliver/--writes 推导）")
    dp.add_argument("--text", help="投递正文；缺省用【派单 id】+ goal")
    dp.add_argument("--interval", type=int); dp.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    if a.cmd == "init": return cmd_init()
    if a.cmd == "add": return cmd_add(a)
    if a.cmd == "status": return cmd_status()
    if a.cmd == "mark": return cmd_mark(a)
    if a.cmd == "digest": return digest()
    if a.cmd == "doctor": return doctor()
    if a.cmd == "selftest": return cmd_selftest()
    if a.cmd == "baseline": return cmd_baseline(a)
    if a.cmd == "daemon": return daemon_loop(a.interval, a.keep)
    if a.cmd == "start": return cmd_start(a)
    if a.cmd == "stop": return cmd_stop(a)
    if a.cmd == "running": return cmd_run_status(a)
    if a.cmd == "install": return cmd_install(a)
    if a.cmd == "rollback": return cmd_rollback(a)
    if a.cmd == "dispatch": return cmd_dispatch(a)
    if a.cmd == "staging": return cmd_staging(a)
    if a.cmd == "tick": return tick(dry=a.dry, quiet=not a.verbose)
    if a.cmd == "archive":
        led = load_ledger()
        if not led:
            print("台账不存在（跑 patrol.py init）"); return 3
        settled = [t for t in led.get("tasks", []) if is_settled(t)]
        if getattr(a, "list", False):
            print(f"已落定 {len(settled)} 条（将被收口移出主台账）：")
            for t in settled:
                print(f"  · {t.get('id')}  [{t.get('status')}]")
            return 0
        n, left, arc_path = archive_settled(led, dry=getattr(a, "dry", False))
        if getattr(a, "dry", False):
            print(f"[dry] 将移出 {n} 条已落定 · 主台账剩 {left} 条在飞"); return 0
        if n:
            save_ledger(led)
        print(f"✓ 已收口：移出 {n} 条已落定 → {arc_path or '（无）'}")
        print(f"  主台账剩 {left} 条在飞")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
