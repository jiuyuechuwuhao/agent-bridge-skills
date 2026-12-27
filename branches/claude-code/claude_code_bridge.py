#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Agent Bridge · 分支：Claude Code（官方 CLI `claude` · 非交互 -p 通道）

通道定型（2026-11-25 实测 · claude 2.1.332）：官方 CLI（通道等级 2）× 本地会话库
- 续会话投递：cd <会话工作目录> && claude -p --resume <会话id>
                                --dangerously-skip-permissions --output-format text -- "<正文>"
- 新会话：    cd <工作目录>   && claude -p --session-id <预生成uuid>
                                --dangerously-skip-permissions --output-format text -- "<正文>"
- 会话库：~/.claude/projects/<工作目录编码>/<会话id>.jsonl（一行一条记录，只追加）
- 读：type=user（真实输入）／type=assistant（text 块＝回复正文，tool_use 块＝动作）
- 送达判据（不认退出码）：目标会话 jsonl 里出现派单正文，且其后同一回合出现助手回复

⚠ --dangerously-skip-permissions＝免确认执行，只对可信派单使用（见同目录 SKILL.md）

用法：
  status  [--limit N]                  CLI 版本／会话库位置／最近会话
  read    <会话id> [--tail N] [--json] 读用户与助手消息尾部（默认 20 条，带 jsonl 行号）
  send    <会话id> "<正文>" [--wait 秒] 投递，不等回复；核实正文落盘即返回
  deliver <会话id> "<正文>" [--wait 秒] 投递＋有界轮询等回复落盘
  new     "<工作目录>" "<正文>" [--wait 秒] 新建会话并投首单（回显新会话 id）
  selftest                             零打扰自检（不起会话、不发消息；退出码 0=通 2=断链）

<会话id>：完整 UUID，或库内唯一的 ≥8 位十六进制前缀。

退出码（对齐全套件约定）：0 成功／1 失败／2 通道不可用／3 未定位会话／6 已发出但未确认送达
本分支扩展：4 目标会话忙（已有回合在跑，禁并发续同一会话）／5 参数错误
"""
from __future__ import annotations

import calendar
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

# ── 常量 ────────────────────────────────────────────────────────────────────
HOME = os.path.expanduser("~")
CONFIG_DIR = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
PROJECTS = os.path.join(CONFIG_DIR, "projects")
# CLI 进程的原始输出（stdout＋stderr）落这里：按用户隔离的临时目录，不进技能目录
RUNTIME_DIR = os.path.join(tempfile.gettempdir(), "agent-bridge-claude-code")

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
PREFIX_RE = re.compile(r"^[0-9a-fA-F]{8,}$")

EXIT_OK, EXIT_FAIL, EXIT_CHANNEL, EXIT_NOSESSION = 0, 1, 2, 3
EXIT_BUSY, EXIT_ARGS, EXIT_UNCONFIRMED = 4, 5, 6

# 嵌套在另一个 Claude Code 会话里调用本桥时，必须从子进程环境里剥掉的「父会话／父进程」标记。
# CLI 用它们把子进程挂到父会话名下；不剥，桥起的会话会被记成调用方会话的子进程。
# 其余环境变量（含登录与模型配置）原样继承。
NEST_ENV_STRIP = (
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_CHILD_NOTES_DIR",
    "CLAUDE_CODE_LAUNCHED_BY_SESSION_IDS",
    "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_CODE_EXECPATH",
    "CLAUDE_PID",
    "CLAUDE_CODE_SESSION_ATTENDED",
)

# 本通道依赖的 CLI 参数；CLI 升级后若改名，selftest 在这里报断链
REQUIRED_FLAGS = ("-p, --print", "--output-format", "--resume", "--session-id", "--dangerously-skip-permissions")

CLI_FALLBACKS = (
    os.path.join(HOME, ".local", "bin", "claude"),
    "/opt/homebrew/bin/claude",
    os.path.join(HOME, ".npm-global", "bin", "claude"),
    "/usr/local/bin/claude",
)

DEFAULT_WAIT_REPLY = 300  # deliver／new 等回复的默认上限（秒）
DEFAULT_WAIT_LAND = 120   # send 等正文落盘的默认上限（秒）
POLL_INTERVAL = 1.0       # 轮询间隔（秒）

_EVENT_MARKS = ('"type":"user"', '"type":"assistant"', '"type": "user"', '"type": "assistant"')

Event = Dict[str, Any]
Doc = Tuple[int, Dict[str, Any]]


class _Usage(Exception):
    """参数用法错误。"""


def _die(code: int, msg: str) -> None:
    print(msg, file=sys.stderr)
    sys.exit(code)


# ── 环境与 CLI ──────────────────────────────────────────────────────────────
def child_env() -> Dict[str, str]:
    """子进程环境：原样继承，只剥掉嵌套调用时带过来的父会话标记。"""
    env = dict(os.environ)
    for key in NEST_ENV_STRIP:
        env.pop(key, None)
    return env


def find_cli() -> Optional[str]:
    """定位 claude CLI：PATH 优先，再试常见安装位。"""
    found = shutil.which("claude")
    if found:
        return found
    for cand in CLI_FALLBACKS:
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _cli_text(cli: str, flag: str) -> Tuple[Optional[int], str]:
    """跑一条只读的 CLI 命令（--version／--help），返回 (退出码, 合并输出)。跑不起来返回 (None, "")。"""
    try:
        r = subprocess.run([cli, flag], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, env=child_env())
    except (OSError, subprocess.SubprocessError):
        return None, ""
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def cli_version(cli: str) -> Optional[str]:
    code, out = _cli_text(cli, "--version")
    return out if code == 0 and out else None


def require_cli() -> str:
    cli = find_cli()
    if not cli:
        _die(EXIT_CHANNEL, "✗ CLI 不存在：PATH 与常见安装位都没有 claude")
    return cli


def cli_args(sid_args: List[str], text: str) -> List[str]:
    """组 CLI 参数表。正文一律放在 -- 之后：以 - 开头的正文（Markdown 列表等）才不会被当成参数。"""
    return ["-p"] + sid_args + ["--dangerously-skip-permissions", "--output-format", "text", "--", text]


# ── 会话库 ──────────────────────────────────────────────────────────────────
def _is_uuid_name(name: str) -> bool:
    return len(name) == 42 and name.endswith(".jsonl") and bool(UUID_RE.match(name[:-6]))


def all_sessions() -> List[Tuple[str, str, float]]:
    """会话库全量 [(会话id, 文件路径, mtime)]。只认 <uuid>.jsonl；子代理流水等别的文件名不算可续会话。"""
    out: List[Tuple[str, str, float]] = []
    try:
        projects = os.listdir(PROJECTS)
    except OSError:
        return out
    for proj in projects:
        d = os.path.join(PROJECTS, proj)
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for name in names:
            if not _is_uuid_name(name):
                continue
            path = os.path.join(d, name)
            try:
                out.append((name[:-6], path, os.path.getmtime(path)))
            except OSError:
                pass
    return out


def count_projects() -> int:
    try:
        return len([n for n in os.listdir(PROJECTS) if os.path.isdir(os.path.join(PROJECTS, n))])
    except OSError:
        return 0


def resolve_session(sid: str) -> Tuple[Optional[str], Optional[str]]:
    """会话 id → (文件路径, 规范id)。认完整 UUID，也认库内唯一的 ≥8 位十六进制前缀。
    找不到或格式不对返回 (None, None)；前缀有歧义抛 ValueError。"""
    sid = (sid or "").strip().lower()
    if not (UUID_RE.match(sid) or PREFIX_RE.match(sid)):
        return None, None
    sessions = all_sessions()
    if UUID_RE.match(sid):
        hits = [(s, p) for s, p, _ in sessions if s == sid]
    else:
        cands = sorted({s for s, _, _ in sessions if s.startswith(sid)})
        if len(cands) > 1:
            raise ValueError(f"会话 id 前缀有歧义（匹配 {len(cands)} 个会话）: {sid}")
        hits = [(s, p) for s, p, _ in sessions if cands and s == cands[0]]
    if not hits:
        return None, None
    # 同一会话在多个项目夹下都有文件时（少见），取最新修改的那份
    hits.sort(key=lambda h: os.path.getmtime(h[1]), reverse=True)
    return hits[0][1], hits[0][0]


def locate_session(sid: str) -> Tuple[str, str]:
    """定位会话文件。id 格式不对或前缀有歧义＝5；会话库里没有＝3。"""
    raw = (sid or "").strip()
    try:
        path, canonical = resolve_session(raw)
    except ValueError as e:
        _die(EXIT_ARGS, f"✗ {e}")
    if not (UUID_RE.match(raw.lower()) or PREFIX_RE.match(raw.lower())):
        _die(EXIT_ARGS, f"✗ 会话 id 格式不对: {raw!r}（应为完整 UUID，或库内唯一的 ≥8 位十六进制前缀）")
    if not path or not canonical:
        _die(EXIT_NOSESSION, f"✗ 未定位会话: {raw}（会话库 {PROJECTS} 下没有这个 <会话id>.jsonl）")
    return path, canonical


# ── jsonl 读取与解析 ────────────────────────────────────────────────────────
def _may_be_event(raw: Union[str, bytes]) -> bool:
    """预过滤：只放行可能是 user／assistant 记录的行（冒号后有无空格两种序列化形态都认）。
    只是省解析的优化；真正的类型判定仍以 JSON 解析结果为准。"""
    return any(m.encode() in raw for m in _EVENT_MARKS) if isinstance(raw, bytes) else any(m in raw for m in _EVENT_MARKS)


def _row_relevant(raw: str) -> bool:
    """回合归属分析只关心带 parentUuid 的行与消息行；api-request 这类巨行直接跳过不解析。"""
    return '"parentUuid"' in raw or _may_be_event(raw)


def _has_tool_result(content: Any) -> bool:
    return isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def _blocks_text(content: Any) -> str:
    """content（字符串或块列表）里的文字部分。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _starts_turn(d: Dict[str, Any]) -> bool:
    """开启新回合的 user 行：不是工具结果、不是 meta、不是子代理旁链流水。来源不限，系统注入的也算。"""
    if d.get("type") != "user" or d.get("isMeta") or d.get("isSidechain"):
        return False
    return not _has_tool_result((d.get("message") or {}).get("content"))


def _is_prompt(d: Dict[str, Any]) -> bool:
    """真人或桥发来的用户输入：开启回合的 user 行，且不是系统注入（后台任务通知、定时触发等）。"""
    return _starts_turn(d) and d.get("promptSource") != "system"


def _tool_preview(inp: Any) -> str:
    """工具调用的一眼预览：优先 description，其次命令／路径／模式／提示词首段。"""
    if not isinstance(inp, dict):
        return ""
    for key in ("description", "command", "file_path", "pattern", "path", "prompt", "query", "url"):
        val = inp.get(key)
        if isinstance(val, str) and val.strip():
            return " ".join(val.split())[:120]
    return json.dumps(inp, ensure_ascii=False)[:120]


def _events_of(d: Dict[str, Any], lineno: int) -> List[Event]:
    """一条 jsonl 记录 → 实质事件（0～n 条）。thinking 块不产出事件。"""
    typ = d.get("type")
    if typ not in ("user", "assistant") or d.get("isSidechain"):
        return []
    msg = d.get("message")
    if not isinstance(msg, dict):
        return []
    content = msg.get("content")
    base: Event = {"line": lineno, "ts": d.get("timestamp"), "uuid": d.get("uuid"), "parent": d.get("parentUuid")}
    if typ == "user":
        if d.get("isMeta") or _has_tool_result(content):
            return []
        if d.get("promptSource") == "system":    # 系统注入：标成 SYSTEM，不冒充用户输入
            text = " ".join(_blocks_text(content).split())[:200]
            return [dict(base, role="SYSTEM", text=text, stop=None, tool=None)] if text else []
        text = _blocks_text(content).strip() or ("（无文字：图片或附件）" if isinstance(content, list) else "")
        if not text:
            return []
        return [dict(base, role="USER", text=text, stop=None, tool=None)]
    events: List[Event] = []
    if isinstance(content, list):
        for b in content:
            if not isinstance(b, dict):
                continue
            btype = b.get("type")
            if btype == "text":
                text = (b.get("text") or "").strip()
                if text:
                    events.append(dict(base, role="ASSISTANT", text=text, stop=msg.get("stop_reason"), tool=None))
            elif btype in ("tool_use", "mcp_tool_use"):
                name = str(b.get("name") or "?")
                events.append(
                    dict(base, role="TOOL", text=f"{name}: {_tool_preview(b.get('input'))}",
                         stop=msg.get("stop_reason"), tool=name)
                )
    return events


def parse_rows(rows: Sequence[Tuple[int, str]]) -> List[Event]:
    """[(行号, 原始行)] → 实质事件列表。坏行（半截 JSON 等）跳过。"""
    events: List[Event] = []
    for lineno, raw in rows:
        if not _may_be_event(raw):
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if isinstance(d, dict):
            events.extend(_events_of(d, lineno))
    return events


def parse_docs(rows: Sequence[Tuple[int, str]]) -> List[Doc]:
    """[(行号, 原始行)] → [(行号, 解析后的记录)]，只解析回合归属用得着的行。"""
    docs: List[Doc] = []
    for lineno, raw in rows:
        if not _row_relevant(raw):
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if isinstance(d, dict):
            docs.append((lineno, d))
    return docs


def fmt_ts(ts: Optional[str], with_date: bool = True) -> str:
    """ISO 时间（形如 2026-11-25T05:58:46.677Z，UTC）→ 本地时间。"""
    if not isinstance(ts, str) or len(ts) < 19:
        return "-"
    try:
        gm = time.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S")
        local = time.localtime(calendar.timegm(gm))
    except (ValueError, OverflowError):
        return "-"
    return time.strftime("%m-%d %H:%M" if with_date else "%H:%M", local)


def _count_complete_lines(path: str) -> Tuple[int, int, int]:
    """(完整行数, 文件字节数, 末尾半行的字节数)。只追加的文件，读一遍即可。"""
    lines, size, partial = 0, 0, 0
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            lines += chunk.count(b"\n")
            size += len(chunk)
            cut = chunk.rfind(b"\n")
            partial = partial + len(chunk) if cut == -1 else len(chunk) - cut - 1
    return lines, size, partial


class TailReader:
    """跟随一个只追加的 jsonl：记住已读到的字节偏移，每次只解析新增的完整行。"""

    def __init__(self, path: str, lines_before: int, offset: int) -> None:
        self.path = path
        self.lines_before = lines_before
        self.offset = offset
        self._rest = b""

    def read_new(self) -> List[Tuple[int, str]]:
        """自上次以来新增的完整行 [(行号, 原始行)]。文件变短＝被重写，基线作废从头读。"""
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return []
        if size < self.offset:
            self.offset, self.lines_before, self._rest = 0, 0, b""
            size = os.path.getsize(self.path)
        if size == self.offset:
            return []
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            data = self._rest + f.read()
        cut = data.rfind(b"\n")
        if cut == -1:
            self._rest = data
            return []
        self._rest = data[cut + 1:]
        self.offset += cut + 1
        raw_lines = data[:cut].split(b"\n")
        base = self.lines_before
        self.lines_before += len(raw_lines)
        return [(base + k, raw.decode("utf-8", errors="replace")) for k, raw in enumerate(raw_lines, 1)]


def open_tail_reader(path: str) -> TailReader:
    """以文件当前末尾为基线开一个跟随器：基线之前的半行不算新增。必须在投递之前开，免得漏掉先落盘的行。"""
    lines, size, partial = _count_complete_lines(path)
    return TailReader(path, lines, size - partial)


def _window_rows(path: str, window: int) -> Tuple[List[Tuple[int, str]], int]:
    """取文件尾部 window 字节里的完整行 [(行号, 原始行)]。"""
    size = os.path.getsize(path)
    lines, _, _ = _count_complete_lines(path)
    with open(path, "rb") as f:
        f.seek(max(0, size - window))
        data = f.read()
    parts = data.split(b"\n")
    if size > window:
        parts = parts[1:]      # 丢掉窗口开头的半行
    if parts:
        parts = parts[:-1]     # 丢掉末尾的空串或半行
    base = lines - len(parts) + 1
    return [(base + k, p.decode("utf-8", errors="replace")) for k, p in enumerate(parts)], lines


def read_tail_events(path: str, tail: int) -> Tuple[List[Event], int, int, str]:
    """流式读整个会话文件，返回 (尾部 tail 条事件, jsonl 总行数, 实质事件总数, 最近的工作目录)。"""
    events: "collections.deque[Event]" = collections.deque(maxlen=tail)
    total, last_line, cwd = 0, 0, ""
    with open(path, "rb") as f:
        for lineno, raw in enumerate(f, 1):
            last_line = lineno
            if not _may_be_event(raw):
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            if d.get("type") in ("user", "assistant") and isinstance(d.get("cwd"), str):
                cwd = d["cwd"]
            found = _events_of(d, lineno)
            total += len(found)
            events.extend(found)
    return list(events), last_line, total, cwd


def _cwd_in(path: str, backwards: bool) -> Optional[str]:
    """会话的工作目录：backwards＝最近一次运行的（从尾部按窗口渐进取），否则＝最早的（看文件头）。"""
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    window = 1 << 20
    while True:
        with open(path, "rb") as f:
            f.seek(max(0, size - window)) if backwards else None
            data = f.read(window)
        parts = data.split(b"\n")
        if backwards and size > window:
            parts = parts[1:]
        parts = parts[:-1] if parts else parts
        for raw in (reversed(parts) if backwards else parts):
            if not raw or b'"cwd"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if isinstance(d.get("cwd"), str) and d["cwd"]:
                return d["cwd"]
        if window >= size:
            return None
        window *= 16


def session_summary(path: str) -> Dict[str, str]:
    """一眼摘要：{cwd, title}。标题取尾部最后一条 ai-title，没有就用首条用户输入。"""
    size = os.path.getsize(path)
    head_bytes, tail_bytes = 1 << 16, 1 << 18
    with open(path, "rb") as f:
        head = f.read(head_bytes)
        if size > head_bytes + tail_bytes:
            f.seek(size - tail_bytes)
            tail = f.read()
        else:
            tail = b""
    cwd = title = first_prompt = None

    def lines_of(buf: bytes, skip_first: bool) -> List[bytes]:
        parts = buf.split(b"\n")
        if skip_first:
            parts = parts[1:]
        if parts:
            parts = parts[:-1]      # 丢掉末尾的空串或半行
        return [p for p in parts if p]

    for raw in lines_of(head, False):
        if b'"cwd"' not in raw and b'"type":"user"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if cwd is None and isinstance(d.get("cwd"), str) and d["cwd"]:
            cwd = d["cwd"]
        if first_prompt is None and _is_prompt(d):
            first_prompt = _blocks_text((d.get("message") or {}).get("content")).strip()
        if cwd and first_prompt:
            break
    for raw in lines_of(tail, size > head_bytes + tail_bytes):
        if b'"ai-title"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("type") == "ai-title" and isinstance(d.get("aiTitle"), str) and d["aiTitle"].strip():
            title = d["aiTitle"].strip()
    text = title or first_prompt or "（无标题）"
    return {"cwd": cwd or "?", "title": " ".join(text.split())[:40]}


# ── 回合归属与判据 ──────────────────────────────────────────────────────────
def _text_matches(logged: str, text: str) -> bool:
    return logged == text or text in logged


def analyze_turn(docs: Sequence[Doc], text: str) -> Dict[str, Any]:
    """在新增记录里找派单正文命中行，并归集「同一回合」的助手输出。
    归属判据：沿 parentUuid 链走——命中行及其全部后代（attachment 等非消息行也在链上，必须一并跟）。
    链缺失时退化为位置窗口：命中行之后、下一条真实用户输入之前。"""
    hit: Optional[Doc] = None
    for lineno, d in docs:
        if _is_prompt(d) and _text_matches(_blocks_text((d.get("message") or {}).get("content")), text):
            hit = (lineno, d)        # 同一正文重复出现时只认最新一条
    if hit is None:
        return {"hit": None, "hit_ts": None, "outputs": []}
    lineno, d = hit
    chain = {d.get("uuid")}
    linked = bool(d.get("uuid"))
    outputs: List[Event] = []
    for ln, r in docs:
        if ln <= lineno:
            continue
        if _starts_turn(r):          # 下一条 user 输入（含系统注入的任务通知）＝下一回合开始，本回合到此为止
            break
        if linked:
            if r.get("parentUuid") not in chain:
                continue              # 不在本回合链上＝别的进程或别的回合写的，不算
            if r.get("uuid"):
                chain.add(r["uuid"])
        if r.get("type") == "assistant":
            outputs.extend(_events_of(r, ln))
    return {"hit": lineno, "hit_ts": d.get("timestamp"), "outputs": outputs}


def final_text(outputs: Sequence[Event]) -> Optional[Event]:
    """本回合的终答文本：带终结性 stop_reason 的最后一个 assistant text 块。"""
    for e in reversed(outputs):
        if e["role"] == "ASSISTANT" and e.get("stop") not in (None, "tool_use"):
            return e
    return None


# ── 进程表 ──────────────────────────────────────────────────────────────────
_RESUME_RE = re.compile(
    r"(?:--resume|--session-id|-r)[ =]+([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})"
)


def running_pids(sids: Sequence[str]) -> Dict[str, List[int]]:
    """进程表里正在续／起这些会话的 claude CLI 进程：{会话id: [pid,…]}。只读 ps，不发任何信号。"""
    want = {s.lower(): [] for s in sids}
    if not want:
        return want
    try:
        out = subprocess.run(
            ["ps", "-axww", "-o", "pid=,command="], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return want
    for line in out.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) < 2 or not parts[0].isdigit() or int(parts[0]) == os.getpid():
            continue
        if "claude" not in parts[1][:200].lower():
            continue
        for m in _RESUME_RE.finditer(parts[1]):
            sid = m.group(1).lower()
            if sid in want:
                want[sid].append(int(parts[0]))
    return want


# ── 投递 ────────────────────────────────────────────────────────────────────
def launch(cli: str, args: List[str], cwd: str) -> Tuple["subprocess.Popen[bytes]", str]:
    """后台起一个 CLI 进程：脱离调用方的终端会话，输出进日志文件。
    桥超时或被中断都不会杀它——对 claude -p 来说，进程就是正在干活的执行体。"""
    os.makedirs(RUNTIME_DIR, mode=0o700, exist_ok=True)
    log = os.path.join(RUNTIME_DIR, f"claude-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log")
    fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        proc = subprocess.Popen(  # type: ignore[call-overload]
            [cli] + args,
            cwd=cwd,
            env=child_env(),
            stdin=subprocess.DEVNULL,
            stdout=fd,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    finally:
        os.close(fd)
    return proc, log


def _log_tail(log: str, limit: int = 600) -> str:
    try:
        with open(log, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 8192))
            data = f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return data.strip()[-limit:]


def await_turn(
    sid: str,
    text: str,
    wait: int,
    need_reply: bool,
    proc: "subprocess.Popen[bytes]",
    reader: Optional[TailReader],
) -> Dict[str, Any]:
    """轮询会话文件，直到判据成立或截止。到点不杀进程，如实报「仍在跑」。"""
    t0 = time.monotonic()
    deadline = t0 + wait
    docs: List[Doc] = []
    res: Dict[str, Any] = {"hit": None, "hit_ts": None, "outputs": []}

    def absorb() -> None:
        """把新增行解析进 docs（每行只解析一次）。"""
        nonlocal reader
        if reader is None:                   # new：会话文件要等 CLI 首次落盘才出现
            found = [p for s, p, _ in all_sessions() if s == sid]
            if found:
                reader = TailReader(found[0], 0, 0)
                print(f"会话文件：{found[0]}", flush=True)
        if reader is not None:
            docs.extend(parse_docs(reader.read_new()))

    while True:
        absorb()
        res = analyze_turn(docs, text)
        if res["hit"] is not None and (not need_reply or final_text(res["outputs"]) is not None):
            break
        if proc.poll() is not None:          # 进程已退出：读完收尾字节再判一次
            absorb()
            res = analyze_turn(docs, text)
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(POLL_INTERVAL)
    res["docs"] = docs
    res["elapsed"] = time.monotonic() - t0
    res["reader"] = reader
    return res


def _judge(res: Dict[str, Any], need_reply: bool, proc: "subprocess.Popen[bytes]") -> Tuple[int, str]:
    """按 jsonl 证据定结论（不认退出码）。返回 (退出码, 状态)。"""
    alive = proc.poll() is None
    has_text = any(e["role"] == "ASSISTANT" for e in res["outputs"])
    if res["hit"] is None:
        if not alive and proc.returncode != 0:
            return EXIT_FAIL, "cli_failed"
        return EXIT_UNCONFIRMED, "not_landed"
    if not need_reply:
        return EXIT_OK, "sent"
    if final_text(res["outputs"]) is not None or (not alive and has_text):
        return EXIT_OK, "delivered"         # 进程已收尾且本回合有文本：没有 stop_reason 的老格式也认
    if res["outputs"]:
        return EXIT_UNCONFIRMED, "working"  # 已落盘、对方已开工，尚无文本回复
    return EXIT_UNCONFIRMED, "no_reply"     # 已落盘，但还没有任何助手动作


def _evidence_lines(res: Dict[str, Any]) -> List[str]:
    texts = [e for e in res["outputs"] if e["role"] == "ASSISTANT"]
    tools = [e for e in res["outputs"] if e["role"] == "TOOL"]
    hit = res["hit"]
    lines = ["- 派单正文命中：" + (f"L{hit}（user，{fmt_ts(res['hit_ts'])}）" if hit else "未命中")]
    if texts:
        lines.append("- 助手文本命中：" + "、".join(f"L{e['line']}" for e in texts))
    if tools:
        lines.append("- 本回合工具调用：" + "、".join(f"L{e['line']} {e['tool']}" for e in tools[-8:]))
    lines.append(f"- 本回合助手输出：文本 {len(texts)} 条 · 工具调用 {len(tools)} 次")
    return lines


def _report(
    sid: str,
    res: Dict[str, Any],
    status: str,
    proc: "subprocess.Popen[bytes]",
    log: str,
    path: Optional[str],
    cwd: str,
) -> None:
    texts = [e for e in res["outputs"] if e["role"] == "ASSISTANT"]
    if status == "delivered":
        print(f"✓ 已送达：{sid}")
        for line in _evidence_lines(res):
            print(line)
        final = final_text(res["outputs"]) or (texts[-1] if texts else None)
        if final:
            shown = final["text"]
            print(f"- 回复：{shown[:400]}" + (f"…（共 {len(shown)} 字）" if len(shown) > 400 else ""))
    elif status == "sent":
        print(f"✓ 已投递（未等回复）：{sid}")
        for line in _evidence_lines(res):
            print(line)
    elif status == "cli_failed":
        print(f"✗ 投递失败（CLI 已退出且正文未落盘）：{sid}")
    else:
        print(f"✗ 未确认送达（已发出，禁因本结果重发）：{sid}")
        for line in _evidence_lines(res):
            print(line)
        if status == "working":
            print("- 状态：正文已落盘，对方已开工，尚无文本回复——稍后用 read 复核，或加长 --wait")
        elif status == "no_reply":
            print("- 状态：正文已落盘，但尚无任何助手动作")
        else:
            print("- 状态：派单正文尚未落盘（CLI 可能仍在启动）")
            for _, d in res["docs"]:
                if _is_prompt(d):
                    logged = _blocks_text((d.get("message") or {}).get("content")).strip()
                    print(f"  · 新增行里的用户输入：{logged[:80]!r}")
    if proc.poll() is None:
        print(f"- CLI 进程：仍在跑（PID {proc.pid}）——桥不杀它")
    else:
        print(f"- CLI 进程：已退出，退出码 {proc.returncode}（仅参考；判据只认 jsonl 命中）")
    print(f"- 工作目录：{cwd}")
    if path:
        print(f"- 会话文件：{path}")
    print(f"- 用时：{res['elapsed']:.0f}s")
    print(f"- 原始输出日志：{log}")
    if status == "cli_failed":
        tail = _log_tail(log)
        if tail:
            print(f"- 日志尾部：{tail}")


def _parse_int(opts: Dict[str, str], key: str, default: int, minimum: int) -> int:
    val = opts.get(key)
    if val is None:
        return default
    if not val.isdigit() or int(val) < minimum:
        _die(EXIT_ARGS, f"✗ --{key} 要 ≥{minimum} 的整数，收到: {val!r}")
    return int(val)


def _resume_cwd(path: str) -> str:
    """续会话用的工作目录＝会话最近一次运行的目录。
    直接在调用方目录里 --resume，新回合的 cwd 就会记成调用方目录——对方会在错误的目录里干活。"""
    last = _cwd_in(path, backwards=True)
    if last and os.path.isdir(last):
        return last
    first = _cwd_in(path, backwards=False)
    if first and os.path.isdir(first) and first != last:
        print(f"⚠ 会话最近的工作目录已不存在（{last}），退回它最早的目录：{first}", file=sys.stderr)
        return first
    print(
        f"⚠ 会话工作目录取不到或已不存在（{last}），退回调用方当前目录——对方将在 {os.getcwd()} 里干活",
        file=sys.stderr,
    )
    return os.getcwd()


def _finish(sid: str, res: Dict[str, Any], status: str, proc: "subprocess.Popen[bytes]", log: str,
            path: Optional[str], cwd: str, code: int) -> None:
    if status == "delivered":
        try:
            proc.wait(timeout=20)      # 终答已落盘；等进程自然收尾，好如实报退出码
        except subprocess.TimeoutExpired:
            pass
    _report(sid, res, status, proc, log, path, cwd)
    sys.exit(code)


def _dispatch_resume(sess: str, text: str, wait: int, need_reply: bool) -> None:
    path, sid = locate_session(sess)
    cli = require_cli()
    pids = running_pids([sid]).get(sid, [])
    if pids:
        _die(
            EXIT_BUSY,
            f"✗ 目标会话忙：{sid} 已有回合在跑（PID {', '.join(map(str, pids))}）——禁并发续同一会话，攒单稍后再发",
        )
    cwd = _resume_cwd(path)
    reader = open_tail_reader(path)    # 先取基线再投递，免得漏掉先落盘的行
    proc, log = launch(cli, cli_args(["--resume", sid], text), cwd)
    res = await_turn(sid, text, wait, need_reply, proc, reader)
    code, status = _judge(res, need_reply, proc)
    _finish(sid, res, status, proc, log, path, cwd, code)


def cmd_send(sess: str, text: str, wait: int) -> None:
    _dispatch_resume(sess, text, wait, need_reply=False)


def cmd_deliver(sess: str, text: str, wait: int) -> None:
    _dispatch_resume(sess, text, wait, need_reply=True)


def cmd_new(workspace: str, text: str, wait: int) -> None:
    workspace = os.path.abspath(os.path.expanduser(workspace))
    if not os.path.isdir(workspace):
        _die(EXIT_ARGS, f"✗ 工作目录不存在: {workspace}")
    cli = require_cli()
    existing = {s for s, _, _ in all_sessions()}
    sid = str(uuid.uuid4())
    while sid in existing:
        sid = str(uuid.uuid4())
    print(f"会话id：{sid}", flush=True)
    proc, log = launch(cli, cli_args(["--session-id", sid], text), workspace)
    res = await_turn(sid, text, wait, True, proc, None)
    code, status = _judge(res, True, proc)
    if status == "delivered":
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            pass
    _report(sid, res, status, proc, log, res["reader"].path if res.get("reader") else None, workspace)
    print(f"SESSION_ID={sid}", flush=True)
    sys.exit(code)


# ── 只读命令 ────────────────────────────────────────────────────────────────
def cmd_status(limit: int) -> int:
    ok = True
    cli = find_cli()
    if cli:
        ver = cli_version(cli)
        print(f"CLI: {ver or '✗ 版本取不到'}  路径: {cli}")
        ok = ver is not None
    else:
        print("CLI: ✗ 未找到 claude 可执行文件")
        ok = False
    sessions: List[Tuple[str, str, float]] = []
    if not os.path.isdir(PROJECTS):
        print(f"会话库: ✗ 目录缺失 {PROJECTS}")
        ok = False
    else:
        sessions = all_sessions()
        print(f"会话库: {PROJECTS}  （{count_projects()} 个项目夹 · {len(sessions)} 个会话）")
    if sessions:
        sessions.sort(key=lambda s: s[2], reverse=True)
        top = sessions[:limit]
        running = running_pids([s[0] for s in top])
        print(f"最近会话（新→旧，前 {len(top)} 条）：")
        for sid, path, mt in top:
            info = session_summary(path)
            flag = "在跑" if running.get(sid) else "-"
            print(f"  {sid}  [{time.strftime('%m-%d %H:%M', time.localtime(mt))}]  {flag}  {info['title']}  @ {info['cwd']}")
    return EXIT_OK if ok else EXIT_CHANNEL


def cmd_read(sess: str, tail: int, as_json: bool) -> int:
    path, sid = locate_session(sess)
    events, last_line, total, cwd = read_tail_events(path, tail)
    running = running_pids([sid]).get(sid, [])
    if as_json:
        print(
            json.dumps(
                {"session_id": sid, "file": path, "cwd": cwd, "running_pids": running, "lines": last_line,
                 "events_total": total, "events": events},
                ensure_ascii=False,
                indent=1,
            )
        )
        return EXIT_OK
    print(f"会话 {sid} · 实质事件 {total} 条 · 显示尾部 {len(events)} 条（jsonl 共 {last_line} 行）")
    print(f"文件: {path}")
    print(f"cwd: {cwd or '?'}")
    print("状态: " + (f"在跑（PID {', '.join(map(str, running))}）" if running else "无在跑的续会话进程"))
    for e in events:
        shown = e["text"]
        print(f"[L{e['line']} {e['role']} {fmt_ts(e['ts'], False)}] {shown[:400]}"
              + (f" …（共 {len(shown)} 字，--json 看全文）" if len(shown) > 400 else ""))
    return EXIT_OK


def _parser_selfcheck() -> Optional[Dict[str, Any]]:
    """解析器自检：拿近期会话文件的尾部，比对「预过滤快路径」与「逐行全解析」的事件是否逐条一致。
    返回 None＝近期会话尾部都没有实质事件，没有样本可比。"""
    sessions = sorted(all_sessions(), key=lambda s: s[2], reverse=True)[:10]
    for _, path, _ in sessions:
        rows, _ = _window_rows(path, 1 << 18)
        fast = parse_rows(rows)
        if len(fast) < 4:
            continue
        naive: List[Event] = []
        for lineno, raw in rows:
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if isinstance(d, dict):
                naive.extend(_events_of(d, lineno))
        same = [(e["line"], e["role"]) for e in fast] == [(e["line"], e["role"]) for e in naive]
        tally = collections.Counter(e["role"] for e in naive)
        return {"path": path, "rows": len(rows), "same": same, "user": tally.get("USER", 0),
                "assistant": tally.get("ASSISTANT", 0), "tool": tally.get("TOOL", 0)}
    return None


def cmd_selftest() -> int:
    """零打扰自检：CLI 在位可跑／通道参数面没漂／会话库可读／解析器没走样。不起会话、不发消息。"""
    ok = True
    if sys.version_info < (3, 8):
        print(f"✗ Python 版本过低：{sys.version.split()[0]}（需 3.8+）")
        ok = False
    cli = find_cli()
    if not cli:
        print("✗ CLI 缺失：PATH 与常见安装位都没有 claude")
        return _exit_selftest(False)
    print(f"✓ CLI 在位: {cli}")
    ver = cli_version(cli)
    if ver:
        print(f"✓ CLI 版本: {ver}")
    else:
        print("✗ CLI 跑不起来（--version 无输出或非 0 退出）")
        ok = False
    code, help_text = _cli_text(cli, "--help")
    missing = [f for f in REQUIRED_FLAGS if code != 0 or f not in help_text]
    if missing:
        print(f"✗ 通道参数面漂移：--help 里找不到 {', '.join(missing)}（CLI 升级改了参数名？）")
        ok = False
    else:
        print(f"✓ 通道参数面: {'、'.join(REQUIRED_FLAGS)} 均在位")
    if not os.path.isdir(PROJECTS):
        print(f"✗ 会话库目录缺失: {PROJECTS}")
        ok = False
    else:
        sessions = all_sessions()
        print(f"✓ 会话库可读: {PROJECTS}（{count_projects()} 个项目夹 · {len(sessions)} 个会话）")
        if not sessions:
            print("⚠ 会话库是空的：还没有任何会话——read/deliver 无靶子，new 可用")
        check = _parser_selfcheck()
        if check is None:
            print("⚠ 解析器自检无样本：近期会话文件尾部都没有实质事件，未能比对")
        elif check["same"]:
            print(
                f"✓ 解析器自检: {os.path.basename(check['path'])} 尾部 {check['rows']} 行，"
                f"快路径与逐行解析一致（USER {check['user']}／ASSISTANT {check['assistant']}／TOOL {check['tool']}）"
            )
        else:
            print(f"✗ 解析器走样：{check['path']} 的预过滤快路径与逐行解析结果不一致（jsonl 序列化格式变了？）")
            ok = False
    return _exit_selftest(ok)


def _exit_selftest(ok: bool) -> int:
    print("自检通过（零打扰：未起会话、未发消息）" if ok else "自检未过（见上 ✗ 行）")
    sys.exit(EXIT_OK if ok else EXIT_CHANNEL)


# ── 入口 ────────────────────────────────────────────────────────────────────
def _split_opts(argv: List[str], int_opts: Sequence[str], flag_opts: Sequence[str]) -> Tuple[List[str], Dict[str, str]]:
    """摘出已知选项（--k v 与 --k=v 都认），其余按原序作为位置参数。"""
    pos: List[str] = []
    opts: Dict[str, str] = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        key = a[2:].split("=", 1)[0] if a.startswith("--") else ""
        if a.startswith("--") and "=" in a and key in int_opts:
            opts[key] = a[2:].split("=", 1)[1]
        elif a.startswith("--") and key in int_opts and i + 1 < len(argv):
            opts[key] = argv[i + 1]
            i += 1
        elif a.startswith("--") and key in flag_opts and "=" not in a:
            opts[key] = "1"
        else:
            pos.append(a)
        i += 1
    return pos, opts


def _require_text(parts: List[str]) -> str:
    """位置参数里会话 id 之后的全部内容拼成正文（与 kimi 分支同习）。空正文直接拒。"""
    text = " ".join(parts)
    if not text.strip():
        raise _Usage("正文不能为空")
    return text


def main(argv: Optional[List[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):   # 被 launchd／非 UTF-8 终端拉起时也不因编码报错
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")   # type: ignore[attr-defined]
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__)
        return EXIT_OK if args else EXIT_ARGS
    cmd, rest = args[0], args[1:]
    try:
        if cmd == "status":
            pos, opts = _split_opts(rest, ["limit"], [])
            if pos:
                raise _Usage("status 不收位置参数")
            return cmd_status(_parse_int(opts, "limit", 10, 1))
        if cmd == "read":
            pos, opts = _split_opts(rest, ["tail"], ["json"])
            if len(pos) != 1:
                raise _Usage("read <会话id> [--tail N] [--json]")
            return cmd_read(pos[0], _parse_int(opts, "tail", 20, 1), opts.get("json") == "1")
        if cmd in ("send", "deliver"):
            pos, opts = _split_opts(rest, ["wait"], [])
            if len(pos) < 2:
                raise _Usage(f'{cmd} <会话id> "<正文>" [--wait 秒]')
            wait = _parse_int(opts, "wait", DEFAULT_WAIT_LAND if cmd == "send" else DEFAULT_WAIT_REPLY, 1)
            text = _require_text(pos[1:])
            _dispatch_resume(pos[0], text, wait, need_reply=(cmd == "deliver"))
        elif cmd == "new":
            pos, opts = _split_opts(rest, ["wait"], [])
            if len(pos) < 2:
                raise _Usage('new "<工作目录>" "<正文>" [--wait 秒]')
            cmd_new(pos[0], _require_text(pos[1:]), _parse_int(opts, "wait", DEFAULT_WAIT_REPLY, 1))
        elif cmd == "selftest":
            if rest:
                raise _Usage("selftest 不收参数")
            cmd_selftest()
        else:
            raise _Usage(f"未知子命令: {cmd}")
    except _Usage as e:
        print(f"✗ {e}。完整用法：python3 claude_code_bridge.py --help", file=sys.stderr)
        return EXIT_ARGS
    except KeyboardInterrupt:
        print("✗ 桥被中断；已起的 CLI 进程不受影响，仍在跑（用 status 看在跑会话）", file=sys.stderr)
        return 130
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
