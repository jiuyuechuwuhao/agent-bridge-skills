#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
antigravity_bridge.py —— Agent Bridge · 分支：Antigravity（APP 版）

★ 本分支对接的是 Antigravity.app（桌面 APP），不是 Antigravity IDE.app。
  两者是完全不同的 App（Owner 2026-10-18 裁决：IDE 通道弃用，统一走 APP 通道）。
  区分判据（零歧义）：LS 进程 argv 的 --app_data_dir
    APP  = antigravity      （本分支）
    IDE  = antigravity-ide  （已弃用分支 branches/antigravity-ide）

通道来源：Antigravity APP 自带的官方 agent 通道（非逆向）
  - Connect RPC（主通道）：https://127.0.0.1:<动态端口>/exa.language_server_pb.LanguageServerService/<Method>
  - agentapi（辅助）：~/.gemini/antigravity/bin/agentapi
  两把钥匙每次现取，不写死、不落盘：
    ① CSRF token：APP 的 language_server 进程 argv 的 --csrf_token
    ② 端口：该进程的 TCP LISTEN 端口（RPC 探测哪个能应答）

能力（搭建于 2026-10-18，验收记录见 SKILL.md）：
  traj           会话列表（含 summary/步数/状态）
  list-projects  项目空间探测（APP Project 注册表 + 会话反查 + 未注册空间）
  send           投递并回读（steps 增长 + 正文命中，不认 RPC 返回码）
  deliver        同 send，长等待版（派单首选）
  spawn          新建会话：绑定 APP 项目空间并回读校验（项目不符即失败）
  progress       收工检测（步骤计数 + RPC 状态 + 最后一段话；首访只记基线）
  delete         删除并校验（trajectory / DB / brain 全消失才算成功）
  status / selftest / read / steps / launch / make-visible

★ 项目空间铁律：folder 路径 ≠ APP 项目。会话只有带 trajectoryMetadata.projectId
  才归入 Sidebar 的 Projects；仅绑 workspaceUris 会落 Outside of Project。
  spawn 默认走项目模式，并回读 trajectory 的 projectId + workspaces 双校验。

用法：
  python3 antigravity_bridge.py status
  python3 antigravity_bridge.py traj
  python3 antigravity_bridge.py list-projects
  python3 antigravity_bridge.py send <conversation_id> "<正文>"
  python3 antigravity_bridge.py deliver <conversation_id> "<正文>"
  python3 antigravity_bridge.py spawn "<prompt>" [project-id|project-name|folder|none]
  python3 antigravity_bridge.py delete <conversation_id>
  python3 antigravity_bridge.py progress <conversation_id>
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import uuid
from pathlib import Path

HOME = Path.home()
APP_DIR = "/Applications/Antigravity.app"
AGENTAPI = HOME / ".gemini/antigravity/bin/agentapi"
CONV_DIR = HOME / ".gemini/antigravity/conversations"
BRAIN_DIR = HOME / ".gemini/antigravity/brain"
APPDATA_FLAG = "--app_data_dir"          # 进程区分键：antigravity vs antigravity-ide
APPDATA_VALUE = "antigravity"            # ★ 精确等于才认（正则防误配 antigravity-ide）
PROJECTS_DIR = HOME / ".gemini/config/projects"
DEFAULT_PROJECT_FILE = HOME / ".hermes/cache/agent-bridge-project-antigravity.json"
STATE = HOME / ".hermes/cache/agent-bridge-progress-antigravity-app.json"
# ★ 不再使用 workspaceStorage / 当前目录做 fallback：folder 路径 ≠ APP 项目空间
RPC_SVC = "exa.language_server_pb.LanguageServerService"

SPECIAL_PROJECT_IDS = {"outside-of-project", "default-cli-project"}
EMPTY_TARGETS = ("none", "empty", "null", "nil")
DEFAULT_MODEL = "MODEL_PLACEHOLDER_M320"
# ★ 模型偏好（2026-11-25 根治「派单把 Owner 在界面选的模型顶掉」）
# API 投递必须显式带模型键，而会话轨迹里读不到界面当前选的是哪个模型——
# 旧逻辑「取会话上次用过的键」会把 Owner 的新选择顶回旧模型（实测：Owner 切到
# Gemini 4 Hydrogen，Hermes 一投递即被打回 3.8 Low）。
# 现行口径：--model ＞ 环境变量 ANTIGRAVITY_MODEL ＞ 持久化偏好（set-model 写）
#           ＞ 会话上次用过的键 ＞ DEFAULT_MODEL。每次投递都打印本条实际指定的模型。
MODEL_PREF_FILE = HOME / ".hermes/cache/agent-bridge-model-antigravity.json"

STARTUP_ERR = ("not found", "invalid", "required", "unauthenticated", "unavailable", "error ID")
_PS_STATUS = "unknown"      # ok / unavailable:<Err> —— 供 status/selftest 如实标注通道来源


def _ls_processes():
    """列出【APP 的】language_server 进程：[(pid, argv)]。
    ★ 判据：--app_data_dir antigravity 精确匹配（词边界），排除 antigravity-ide；
      同时排除 IDE 安装路径，双保险。
    ★ 2026-12-13：本机 ps 被 TCC/EDR 拒绝（PermissionError: Operation not permitted）。
      这里**不再抛异常**，改为返回 []，由调用方走 daemon 发现文件降级路。
      真需要区分「ps 坏了」与「真没进程」时看 _PS_STATUS。"""
    global _PS_STATUS
    try:
        out = subprocess.run(["ps", "-axo", "pid=,command="],
                             capture_output=True, text=True, errors="replace").stdout
        _PS_STATUS = "ok"
    except (PermissionError, FileNotFoundError, OSError) as e:
        _PS_STATUS = f"unavailable: {type(e).__name__}"
        return []
    procs = []
    pat = re.compile(r"--app_data_dir\s+" + re.escape(APPDATA_VALUE) + r"(\s|$)")
    for line in out.splitlines():
        line = line.strip()
        if "language_server" not in line:
            continue
        if "Antigravity IDE.app" in line:      # IDE 进程一律排除
            continue
        m = re.match(r"(\d+)\s+(.*)", line)
        if m and pat.search(m.group(2)):
            procs.append((int(m.group(1)), m.group(2)))
    return procs


def _csrf(argv: str):
    m = re.search(r"--csrf_token\s+(\S+)", argv)
    return m.group(1) if m else None


# ── 2026-11-22 实测：App 2.34.0 起 LS 不再带 --csrf_token（改 --read_host_bridge_token_from_stdin），
#    token 改落盘发现文件 ~/.gemini/antigravity/daemon/hub_<httpPort>.json
#    （含 pid/httpsPort/httpPort/lsVersion/csrfToken）。argv 无 token 时从此兜底，勿删 argv 老路。──
DAEMON_DIR = HOME / ".gemini/antigravity/daemon"


def _pid_alive(pid):
    """pid 存活判据，不依赖 ps（本机 ps 被 TCC/EDR 拒绝：Operation not permitted）。"""
    try:
        os.kill(int(pid), 0)
        return True
    except (ProcessLookupError, ValueError, TypeError):
        return False
    except PermissionError:
        return True


def _daemon_hubs():
    """daemon 发现文件 → [{pid, httpsPort, httpPort, csrfToken, lsVersion}]，只留活 pid。
    ★ 2026-12-13：这是 ps 不可用时的唯一可靠钥匙来源（ps 被系统策略拒绝）。"""
    out = []
    if not DAEMON_DIR.is_dir():
        return out
    for f in sorted(DAEMON_DIR.glob("hub_*.json")):
        try:
            d = json.loads(f.read_text())
            pid = int(d.get("pid", 0))
            if not pid or not _pid_alive(pid):
                continue
            if not ((d.get("httpsPort") or d.get("httpPort")) and d.get("csrfToken")):
                continue
            out.append({"pid": pid,
                        "httpsPort": int(d.get("httpsPort") or d.get("httpPort")),
                        "httpPort": int(d["httpPort"]) if d.get("httpPort") else None,
                        "csrfToken": str(d["csrfToken"]),
                        "lsVersion": d.get("lsVersion") or "",
                        "file": str(f)})
        except Exception:
            continue
    # 新版本优先（2.40 > 2.39）
    def _ver(h):
        parts = re.findall(r"\d+", h.get("lsVersion") or "")
        return tuple(int(x) for x in parts[:3]) if parts else (0,)
    out.sort(key=_ver, reverse=True)
    return out


def _daemon_tokens():
    """读 daemon 发现文件 → {pid: (httpsPort, csrfToken)}。只认活着的 APP LS 进程的 pid。"""
    try:
        live = {pid for pid, _ in _ls_processes()}
    except Exception:
        # ps 不可用（本机 TCC 限制）→ 直接按 daemon 文件里的 pid 判活
        live = None
    out = {}
    if not DAEMON_DIR.is_dir():
        return out
    for f in DAEMON_DIR.glob("hub_*.json"):
        try:
            d = json.loads(f.read_text())
            pid, port, tok = int(d.get("pid", 0)), (d.get("httpsPort") or d.get("httpPort")), d.get("csrfToken")
            if not port or not tok:
                continue
            if live is None:
                ok = _pid_alive(pid)
            else:
                ok = pid in live
            if ok:
                out[pid] = (int(port), str(tok))
        except Exception:
            continue
    return out


def _token_for(pid: int, argv: str):
    """token 双路：argv 老路优先，缺失时走 daemon 发现文件（App 2.34+）。"""
    tok = _csrf(argv)
    if tok:
        return tok
    return _daemon_tokens().get(pid, (None, None))[1]


def _listen_ports(pid: int):
    out = subprocess.run(["lsof", "-nP", "-a", "-p", str(pid), "-iTCP", "-sTCP:LISTEN"],
                         capture_output=True, text=True, errors="replace").stdout
    ports = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 9 and ":" in parts[8]:
            p = parts[8].rsplit(":", 1)[-1]
            if p.isdigit() and p not in ports:
                ports.append(int(p))
    return ports


def _rpc(addr_port, token, method, payload, timeout=25):
    """直调 LS 的 Connect RPC（JSON POST over HTTPS）。"""
    for scheme in ("https", "http"):
        url = f"{scheme}://127.0.0.1:{addr_port}/{RPC_SVC}/{method}"
        r = subprocess.run([
        "curl", "-sk", "--max-time", str(timeout), "-X", "POST", url,
        "-H", "Content-Type: application/json",
        "-H", f"x-codeium-csrf-token: {token}",
        "-d", json.dumps(payload, ensure_ascii=True),
        ], capture_output=True, text=True, errors="replace")
        if r.stdout.strip():
            break
    try:
        return json.loads(r.stdout or "{}")
    except Exception:
        return {"_raw": (r.stdout or "")[:400]}


def _rpc_port_for_proc(pid, token):
    """为指定 LS 进程探出能应答 Connect RPC 的 https 端口。
    2026-10-24 修正：改用 GetCascadeModelConfigData（模型清单，永不为空）做探测判据。
    旧判据 GetAllCascadeTrajectories 要求响应含 trajectorySummaries——APP 升级 2.26 后
    空会话状态下返回裸 `{}`（无该键），导致探测永远失败、桥件假死（实测踩坑）。"""
    for port in _listen_ports(pid):
        d = _rpc(port, token, "GetCascadeModelConfigData", {})
        if isinstance(d, dict) and d.get("clientModelConfigs"):
            return port
    return None


def _rpc_ctx():
    """返回 (port, token)：遍历 APP 的 LS 进程，端口与 token 严格对应，杜绝错配。
    2026-11-22：token 支持双路（argv 老路 / daemon 发现文件兜底）。
    ★ 2026-12-13：ps 被本机 TCC/EDR 拒绝（Operation not permitted）⇒ 整条链曾直接抛异常。
      现行三级降级：①ps+argv 老路 → ②daemon 发现文件（pid+httpsPort+csrfToken 自带）
      → ③daemon httpPort（明文 HTTP，供 agentapi 用）。探测判据仍是
      GetCascadeModelConfigData 非空，确保探到的是真能应答的端口。"""
    daemon = _daemon_tokens()
    try:
        procs = _ls_processes()
    except Exception:
        procs = []                      # ps 不可用 → 纯走 daemon 文件
    for pid, argv in procs:
        tok = _csrf(argv) or daemon.get(pid, (None, None))[1]
        if not tok:
            continue
        p = _rpc_port_for_proc(pid, tok)
        if p:
            return p, tok
    # ── daemon 降级路（ps 全灭时唯一出路）──
    for h in _daemon_hubs():
        d = _rpc(h["httpsPort"], h["csrfToken"], "GetCascadeModelConfigData", {})
        if isinstance(d, dict) and d.get("clientModelConfigs"):
            return h["httpsPort"], h["csrfToken"]
    return None, None


def _now_iso():
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


def _rpc_path(addr_port, token, path, payload, timeout=30):
    """直调任意 REST 风格路径（不走 exa...Service 前缀）。
    ★ 2.26+ 的会话索引迁到了 product.v1.ConversationService，路径不带 exa 前缀。"""
    for scheme in ("https", "http"):
        url = f"{scheme}://127.0.0.1:{addr_port}/{path.lstrip('/')}"
        r = subprocess.run([
        "curl", "-sk", "--max-time", str(timeout), "-X", "POST", url,
        "-H", "Content-Type: application/json",
        "-H", f"x-codeium-csrf-token: {token}",
        "-d", json.dumps(payload, ensure_ascii=True),
    ], capture_output=True, text=True, errors="replace")
    try:
        return json.loads(r.stdout or "{}")
    except Exception:
        return {"_raw": (r.stdout or "")[:400]}


# ★ 2026-12-13 实测（APP 2.40.0 / lsVersion 2.40.0）：
#   GetAllCascadeTrajectories 仍被路由注册但恒返回裸 {}——2.26 起它只吐「内存驻留集」，
#   而 LS 会把会话索引落盘后卸出驻留（日志 reconcile_summaries.go:127 实证:
#   "checked 155 conversations, restricted 0, cached 155"，即 0 条驻留）。
#   会话全量索引改在 product.v1.ConversationService/ListConversations（分页）。
CONV_LIST_PATH = "product.v1.ConversationService/ListConversations"
CONV_META_PATH = "product.v1.ConversationService/GetConversation"
_LEGACY_TRAJ_EMPTY = [False]     # 一次性告警旗标：避免每条命令都刷屏


def _conv_pages(p, tok, page_size=200, max_pages=50):
    """product.v1 ListConversations 翻页取全量。返回原始 conversation 记录列表。"""
    out, token_seen, page = [], None, 0
    while page < max_pages:
        payload = {"pageSize": page_size}
        if token_seen:
            payload["pageToken"] = token_seen
        d = _rpc_path(p, tok, CONV_LIST_PATH, payload)
        if not isinstance(d, dict) or "_raw" in d or d.get("code"):
            return out if out else None
        out.extend(d.get("conversations") or [])
        token_seen = d.get("nextPageToken")
        page += 1
        if not token_seen:
            break
    return out


def _conv_meta(p, tok, cid):
    """单会话元数据（轻量，2.5KB 量级）：workspaces / projectId / numSteps。
    ★ 不能拿 GetCascadeTrajectory 代替：大会话返回 97MB，逐条拉会打爆内存与超时。"""
    d = _rpc(p, tok, "GetConversationMetadata", {"conversationId": cid})
    if not isinstance(d, dict) or d.get("code") or "_raw" in d:
        return {}
    return d


def _conv_to_summary(rec, meta=None):
    """product.v1 conversation → 旧 trajectorySummary 形状（保持下游零改动）。
    旧形状消费点：summary / stepCount / status / lastModifiedTime /
                  trajectoryMetadata.projectId / workspaces[]。"""
    md = rec.get("metadata") or {}
    an = rec.get("annotations") or {}
    st = rec.get("state") or {}
    mm = (meta or {}).get("metadata") or {}
    workspaces = mm.get("workspaces") or []
    if not workspaces:
        # 兜底：workspaceUris 是纯 URI 列表，拼成旧结构
        workspaces = [{"workspaceFolderAbsoluteUri": u}
                      for u in (mm.get("workspaceUris") or []) if u]
    proj = md.get("projectId") or mm.get("projectId")
    return {
        "summary": st.get("summary") or an.get("title") or "",
        "title": an.get("title") or "",
        "stepCount": (meta or {}).get("numSteps"),
        "status": st.get("runState") or "",
        "lastModifiedTime": st.get("updateTime") or md.get("createTime") or "",
        "createdAt": md.get("createTime") or "",
        "workspaces": workspaces,
        "trajectoryMetadata": {"projectId": proj} if proj else {},
        "projectId": proj,
        "_source": "product.v1",
    }


def _traj_all(p, tok, with_meta=False):
    """全量会话索引 → {cid: summary}。
    ★ 2.26+ 主源＝product.v1 ListConversations（全量分页，归一化成旧 summary 形状）。
      GetAllCascadeTrajectories **只作最后回退**——它只吐「内存驻留集」，
      驻留数随 GC 变化（实测同一进程内从 0 条变 3 条），当主源会漏会话。
    2026-12-13 实证：本机 106 条会话，legacy 只给 3 条（今日新开的 3 条驻留中）。

    with_meta=False（默认）：不逐条拉元数据 —— 列表接口已带 projectId/title/步数
      （步数除外），够 status/traj/删会话/进度用，107 条约 0.5s。
    with_meta=True：逐条补 GetConversationMetadata 拿 workspaces/numSteps，
      107 条约 6s。只有 list-projects、spawn 绑定校验需要。"""
    recs = _conv_pages(p, tok)
    if recs:
        out = {}
        for rec in recs:
            cid = rec.get("id")
            if not cid:
                continue
            meta = _conv_meta(p, tok, cid) if with_meta else None
            out[cid] = _conv_to_summary(rec, meta)
        return out
    # 回退：product.v1 不可用（更老版本 APP）时用 legacy
    legacy = _rpc(p, tok, "GetAllCascadeTrajectories", {})
    legacy_map = legacy.get("trajectorySummaries") if isinstance(legacy, dict) else None
    return legacy_map or {}


def _traj_workspaces(v):
    return [w.get("workspaceFolderAbsoluteUri")
            for w in (v.get("workspaces") or [])
            if w.get("workspaceFolderAbsoluteUri")]


def _traj_project_id(v):
    md = v.get("trajectoryMetadata") or {}
    return md.get("projectId") or v.get("projectId")


def _uri_key(uri):
    """URI 归一化比较键：解码 + 去尾斜杠（防 %20 编码差异）。"""
    if not uri:
        return ""
    try:
        sp = urllib.parse.urlsplit(uri)
        if sp.scheme == "file":
            return "file://" + os.path.normpath(urllib.parse.unquote(sp.path))
        return uri.rstrip("/")
    except Exception:
        return uri.rstrip("/")


def _folder_uri(spec):
    """把路径 / file:// URI 统一成 file:// 文件夹 URI。"""
    s = os.path.expanduser(spec.strip())
    if s.startswith("file://"):
        return s.rstrip("/")
    return "file://" + urllib.parse.quote(os.path.abspath(s))


def _resource_folders(res):
    """从单个 projectResource 里取文件夹 URI，兼容 2.26 两种嵌套。
    ★ 2026-12-13 实测（APP 2.40.0）：folderUri 从资源顶层下沉到子对象
        {"gitFolder": {"folderUri": "file://..."}}（另有 plainFolder/fileFolder 同形）。
      只读顶层会让项目 folders 恒为空 ⇒ spawn 的「workspaces⊆期望」校验必假红
      （2026-12-13 实测踩到：校验打印「期望 workspaces⊆[]」而实际绑定完全正确）。"""
    if not isinstance(res, dict):
        return []
    out = []
    if res.get("folderUri"):
        out.append(res["folderUri"])          # 2.25 及更早：顶层
    for key in ("gitFolder", "plainFolder", "fileFolder", "folder"):
        sub = res.get(key)
        if isinstance(sub, dict) and sub.get("folderUri"):
            out.append(sub["folderUri"])
    # 去重但保序：一个资源可能同时带顶层与子对象（实测顶层与 gitFolder 同 URI）
    seen, uniq = set(), []
    for u in out:
        if u and u not in seen:
            seen.add(u)
            uniq.append(u)
    return uniq


def _project_records(p, tok):
    """ListProjects + ReadProject → 项目记录列表（APP 项目注册表）。"""
    ids = (_rpc(p, tok, "ListProjects", {}) or {}).get("projectIds") or []
    out = []
    for pid in ids:
        r = ((_rpc(p, tok, "ReadProject", {"id": pid}) or {}).get("project")) or {}
        if not r:
            continue
        folders = []
        for res in ((r.get("projectResources") or {}).get("resources") or []):
            for u in _resource_folders(res):
                if u not in folders:
                    folders.append(u)
        out.append({"id": r.get("id") or pid,
                    "name": r.get("name") or pid,
                    "folders": folders,
                    "isWorkspaceOnly": bool(r.get("isWorkspaceOnly"))})
    out.sort(key=lambda x: (x["id"] in SPECIAL_PROJECT_IDS, x["name"].lower()))
    return out


def _project_usage(trajs):
    """projectId → {sessions, last}：用于同目录多项目时挑最近在用的。"""
    usage = {}
    for v in trajs.values():
        pid = _traj_project_id(v)
        if not pid:
            continue
        u = usage.setdefault(pid, {"sessions": 0, "last": ""})
        u["sessions"] += 1
        u["last"] = max(u["last"], str(v.get("lastModifiedTime") or ""))
    return usage


def _match_project(projects, spec):
    """按 完整id / id前缀 / 名称精确 / 名称唯一子串 匹配项目。"""
    s = (spec or "").strip()
    if not s:
        return None, None
    for x in projects:
        if x["id"] == s:
            return x, "id"
    pref = [x for x in projects if len(s) >= 8 and x["id"].startswith(s)]
    if len(pref) == 1:
        return pref[0], "id-prefix"
    exact = [x for x in projects if x["name"] == s]
    if len(exact) == 1:
        return exact[0], "name"
    exact_ci = [x for x in projects if x["name"].lower() == s.lower()]
    if len(exact_ci) == 1:
        return exact_ci[0], "name"
    sub = [x for x in projects if s.lower() in x["name"].lower()]
    if len(sub) == 1:
        return sub[0], "name-substr"
    if len(sub) > 1:
        raise RuntimeError("项目名匹配到多个：" +
                           " / ".join(f"{x['name']}({x['id'][:8]})" for x in sub))
    return None, None


def _check_target_project(rec):
    """spawn 目标项目守卫：拒绝特殊项目 / workspace-only / 无资源项目。"""
    if rec["id"] in SPECIAL_PROJECT_IDS:
        raise RuntimeError(f"拒绝绑定特殊项目「{rec['name']}」；"
                           "要空工作区请显式传 none（会落 Outside of Project）")
    if rec.get("isWorkspaceOnly"):
        raise RuntimeError(f"项目「{rec['name']}」是 workspace-only 项目，不会出现在 Projects；"
                           "请指定普通项目或文件夹路径")
    if not rec.get("folders"):
        raise RuntimeError(f"项目「{rec['name']}」没有文件夹资源，无法作为项目空间")
    return rec


def _create_project(p, tok, folder_uri):
    """为文件夹自动注册 APP 项目（folder 路径 ≠ 项目，必须补这一步）。"""
    path = urllib.parse.unquote(urllib.parse.urlsplit(folder_uri).path)
    name = os.path.basename(os.path.normpath(path)) or "project"
    pid = str(uuid.uuid4())
    payload = {"project": {
        "id": pid,
        "name": name,
        "projectResources": {"resources": [{"folderUri": folder_uri}]},
        "isWorkspaceOnly": False,
        "settings": {},
    }}
    _rpc(p, tok, "CreateProject", payload)
    rec = ((_rpc(p, tok, "ReadProject", {"id": pid}) or {}).get("project")) or None
    if not rec:
        raise RuntimeError(f"CreateProject 后读不到项目 {pid}（注册失败）")
    folders = []
    for res in ((rec.get("projectResources") or {}).get("resources") or []):
        for u in _resource_folders(res):
            if u not in folders:
                folders.append(u)
    print(f"  ＋ 已自动注册 APP 项目「{name}」（{pid[:8]}…）→ {folder_uri}")
    return {"id": pid, "name": rec.get("name") or name, "folders": folders,
            "isWorkspaceOnly": bool(rec.get("isWorkspaceOnly"))}


def _load_default_project():
    try:
        return json.loads(DEFAULT_PROJECT_FILE.read_text())
    except Exception:
        return None


def _save_default_project(rec):
    try:
        DEFAULT_PROJECT_FILE.parent.mkdir(parents=True, exist_ok=True)
        DEFAULT_PROJECT_FILE.write_text(json.dumps({
            "projectId": rec["id"], "name": rec["name"],
            "folders": rec["folders"], "updatedAt": _now_iso(),
        }, ensure_ascii=False, indent=1))
    except Exception:
        pass


def _resolve_folder_project(p, tok, projects, spec, usage):
    furi = _folder_uri(spec)
    path = urllib.parse.unquote(urllib.parse.urlsplit(furi).path)
    if not os.path.isdir(path):
        raise RuntimeError(f"文件夹不存在：{path}")
    key = _uri_key(furi)
    matches = [x for x in projects
               if x["id"] not in SPECIAL_PROJECT_IDS
               and not x.get("isWorkspaceOnly")
               and any(_uri_key(f) == key for f in x["folders"])]
    if matches:
        matches.sort(key=lambda x: (usage.get(x["id"], {}).get("last", ""),
                                    usage.get(x["id"], {}).get("sessions", 0)),
                     reverse=True)
        return _check_target_project(matches[0]), "folder-match", False
    return _check_target_project(_create_project(p, tok, furi)), "folder-new-project", True


def _resolve_project(p, tok, spec=None, trajs=None):
    """解析 spawn 要绑定的 APP 项目（不硬编码任何路径）。

    显式 spec：项目 id / 项目名 / 文件夹路径（未注册则自动 CreateProject）。
    缺省：ANTIGRAVITY_PROJECT 环境变量 → 持久化默认 → 最近的在项目会话反查 → 报错。
    ★ 绝不回落到 workspaceStorage / 当前目录；解析不了就失败。
    返回 (project, source, created)。
    """
    projects = _project_records(p, tok)
    if trajs is None:
        trajs = _traj_all(p, tok)
    usage = _project_usage(trajs)

    if spec:
        s = spec.strip()
        if s.lower() in EMPTY_TARGETS:
            raise RuntimeError("none 是显式空工作区模式，不走项目解析")
        is_path = s.startswith("file://") or os.path.isdir(os.path.expanduser(s))
        if is_path:
            return _resolve_folder_project(p, tok, projects, s, usage)
        rec, how = _match_project(projects, s)
        if rec:
            return _check_target_project(rec), f"explicit-{how}", False
        raise RuntimeError(f"找不到项目 {s!r}；用 list-projects 查看，"
                           "或直接传文件夹路径（会自动注册为 APP 项目）")

    env = os.environ.get("ANTIGRAVITY_PROJECT", "").strip()
    if env:
        rec, src, created = _resolve_project(p, tok, env, trajs)
        return rec, "env:" + src, created

    saved = _load_default_project() or {}
    if saved.get("projectId") or saved.get("name"):
        rec, _how = _match_project(projects, saved.get("projectId") or saved.get("name") or "")
        if rec and rec["id"] not in SPECIAL_PROJECT_IDS and not rec.get("isWorkspaceOnly"):
            return rec, "saved-default", False
        print(f"  ⚠ 持久化默认项目已失效（{saved.get('projectId') or saved.get('name')}），继续反查")

    best = None
    for cid, v in trajs.items():
        pid = _traj_project_id(v)
        if not pid or pid in SPECIAL_PROJECT_IDS:
            continue
        rec = next((x for x in projects if x["id"] == pid), None)
        if not rec or rec.get("isWorkspaceOnly"):
            continue
        lm = str(v.get("lastModifiedTime") or "")
        if best is None or lm > best[0]:
            best = (lm, rec, cid)
    if best:
        return _check_target_project(best[1]), f"latest-project-session:{best[2][:8]}", False

    names = " / ".join(f"{x['name']}({x['id'][:8]})"
                       for x in projects if x["id"] not in SPECIAL_PROJECT_IDS)
    raise RuntimeError("无法确定项目空间：请显式指定 "
                       "(spawn \"...\" <项目id|项目名|文件夹路径>)，"
                       f"或用 list-projects 探测。已注册：{names or '无'}")


def _conversations():
    if not CONV_DIR.is_dir():
        return []
    items = [(db.stat().st_mtime, db.stem, db) for db in CONV_DIR.glob("*.db")]
    items.sort(reverse=True)
    return items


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


# ── 冷启动 + 原子派单（2026-10-18 · 举一反三自 workbuddy launch / zcode deliver）──
_ENSURE_MODE = "unknown"      # already-running / cold-started / cold-timeout / unreachable


def ensure_running(wait_s=90):
    """★ 冷启动保障：APP 关着也能派单。
    已就绪 → 立即返回（幂等分支，不算冷启动）；否则 `open -a Antigravity` 拉起
    → 轮询 LS 进程 + RPC 就绪。返回 (port, token) 或 (None, None)。
    调用后可读 _ENSURE_MODE 区分「本来就在跑」与「真冷启动」。"""
    global _ENSURE_MODE
    p, tok = _rpc_ctx()
    if p:
        _ENSURE_MODE = "already-running"
        return p, tok
    print("  ⚡ APP 未运行 → 冷启动拉起 Antigravity …")
    subprocess.run(["open", "-a", APP_DIR], capture_output=True)
    deadline = time.time() + wait_s
    while time.time() < deadline:
        time.sleep(3)
        p, tok = _rpc_ctx()
        if p:
            _ENSURE_MODE = "cold-started"
            print(f"  ✓ APP 已就绪（RPC 127.0.0.1:{p}）")
            return p, tok
    _ENSURE_MODE = "cold-timeout"
    print("  ✗ 冷启动超时：APP 拉起但 LS/RPC 未就绪")
    return None, None


def _steps_count(cid):
    """DB 侧步数（辅助证据；RPC 读不到时兜底）。"""
    db = CONV_DIR / f"{cid}.db"
    if not db.exists():
        return None
    try:
        import sqlite3
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        n = con.execute("select count(*) from steps").fetchone()[0]
        con.close()
        return n
    except Exception:
        return None


def _steps_rpc(p, tok, cid):
    """RPC 侧步骤列表；读失败返回 None（成功但为空返回 []）。"""
    d = _rpc(p, tok, "GetCascadeTrajectorySteps", {"cascadeId": cid})
    if "_raw" in d or "code" in d or "message" in d:
        return None
    return d.get("steps") or []


def _norm_ws(t):
    return re.sub(r"\s+", " ", t or "").strip()


def _user_texts(step):
    ui = step.get("userInput") or {}
    return [((it or {}).get("text") or "") for it in (ui.get("items") or [])]


def _session_model(p, tok, cid):
    """从已有步骤反查该会话实际使用的模型（发送时需随 cascadeConfig 带上）。"""
    steps = _steps_rpc(p, tok, cid) or []
    for s in reversed(steps):
        md = s.get("metadata") or {}
        mu = md.get("modelUsage") or {}
        if mu.get("model"):
            return mu["model"]
        if md.get("generatorModel"):
            return md["generatorModel"]
        pr = s.get("plannerResponse") or {}
        if pr.get("generatorModel"):
            return pr["generatorModel"]
    return None


def _model_catalog(p, tok):
    """模型目录：[{key, label, modelId, left}]（left＝额度余量 0~1）。"""
    d = _rpc(p, tok, "GetCascadeModelConfigData", {})
    out = []
    for x in ((d.get("clientModelConfigs") or []) if isinstance(d, dict) else []):
        mo = x.get("modelOrAlias")
        key = mo.get("model") if isinstance(mo, dict) else (mo if isinstance(mo, str) else None)
        if key:
            out.append({"key": key, "label": x.get("label") or "",
                        "modelId": x.get("modelId") or "",
                        "left": (x.get("quotaInfo") or {}).get("remainingFraction")})
    return out


def _load_model_pref():
    try:
        return json.loads(MODEL_PREF_FILE.read_text(encoding="utf-8")).get("model") or None
    except Exception:
        return None


def _save_model_pref(key, label):
    MODEL_PREF_FILE.parent.mkdir(parents=True, exist_ok=True)
    MODEL_PREF_FILE.write_text(
        json.dumps({"model": key, "label": label, "setAt": _now_iso()}, ensure_ascii=False, indent=2),
        encoding="utf-8")


def _take_model_flag(argv):
    """取出任意位置的 --model X / --model=X；返回 (剩余参数, X)。"""
    out, got, i = [], None, 0
    while i < len(argv):
        if argv[i] == "--model" and i + 1 < len(argv):
            got = argv[i + 1]
            i += 2
            continue
        if argv[i].startswith("--model="):
            got = argv[i].split("=", 1)[1]
            i += 1
            continue
        out.append(argv[i])
        i += 1
    return out, got


def _norm_model_key(cat, x):
    """把「键／modelId／标签全文／标签片段」规范成 (键, 标签)；认不出按原样返回。"""
    if not x:
        return None, None
    for c in cat:
        if x in (c["key"], c["modelId"], c["label"]):
            return c["key"], c["label"]
    hit = [c for c in cat if x.lower() in c["label"].lower() or x.lower() == c["modelId"].lower()]
    if len(hit) == 1:
        return hit[0]["key"], hit[0]["label"]
    if len(hit) > 1:
        return None, "AMBIGUOUS:" + " / ".join(h["label"] for h in hit)
    return x, "（不在模型目录里·按键名原样使用）"


def _resolve_model(p, tok, explicit=None, cid=None, require=False):
    """模型解析，返回 (键, 来源说明)。顺序见 MODEL_PREF_FILE 注释。"""
    if not require and explicit in (None,"none","ui","follow-ui") and not os.environ.get("ANTIGRAVITY_MODEL"):
        return None, "不带模型·跟随UI选择（解耦）"
    cat = _model_catalog(p, tok)
    for x, src in ((explicit, "--model"), (os.environ.get("ANTIGRAVITY_MODEL"), "环境变量 ANTIGRAVITY_MODEL"),
                   (_load_model_pref(), "持久化偏好（set-model）")):
        if not x:
            continue
        k, lab = _norm_model_key(cat, x)
        if k is None:
            print(f"  ✗ 模型「{x}」对不上唯一一个模型：{lab}")
            sys.exit(2)
        return k, f"{src} {lab}"
    if cid:
        k = _session_model(p, tok, cid)
        if k:
            _, lab = _norm_model_key(cat, k)
            return k, f"会话上次用过的键 {lab}"
    if require:
        for c in cat:
            if isinstance(c.get("left"), (int, float)) and c["left"] > 0.5:
                return c[chr(107)] if False else (c["key"], "目录首个有额度模型 " + c["label"])
        return None, "目录无有额度模型"
    return DEFAULT_MODEL, "内置默认"


def _wait_cascade_binding(p, tok, cid, project=None, timeout=30):
    """轮询新会话的 projectId + workspaces，直到与期望一致或超时。
    project=None = 显式空工作区模式（要求无 projectId、无 workspaces）。
    返回 (ok, detail, last_state_text)。"""
    expect_keys = {_uri_key(f) for f in project["folders"]} if project else set()
    last = "会话尚未出现在轨迹列表"
    deadline = time.time() + timeout
    while time.time() < deadline:
        v = _traj_all(p, tok, with_meta=True).get(cid)
        if v:
            ws = _traj_workspaces(v)
            ws_keys = {_uri_key(u) for u in ws}
            pid = _traj_project_id(v)
            last = f"projectId={pid or '(无)'} workspaces={ws or '[]'}"
            if project:
                # 项目 id 必须一致；工作区非空且全部属于该项目资源
                if pid == project["id"] and ws_keys and ws_keys <= expect_keys:
                    return True, {"projectId": pid, "workspaces": ws}, last
            else:
                if not pid and not ws:
                    return True, {"projectId": None, "workspaces": []}, last
        time.sleep(2)
    return False, {"projectId": None, "workspaces": []}, last


def _watch_register(text, session=""):
    """投递成功后的盯梢登记（投递回执 = 登记凭证）；失败绝不影响投递结果。"""
    try:
        _p = os.path.expanduser("~/.hermes/skills/auto-cruise/bin")
        if _p not in sys.path:
            sys.path.insert(0, _p)
        from watch_registry import register_bridge_delivery
        return register_bridge_delivery(
            branch="antigravity", session=str(session or ""), text=str(text or ""),
            source="bridge:antigravity")
    except Exception:
        return None


def _send_and_verify(cid, text, wait_s=90, p=None, tok=None, model=None,
                     strict_agent=False):
    """投递 + 回读闭环：只认【steps 增长 + 新步骤正文命中】，不认 RPC 返回码。
    model：新建会话必须带（否则 executor 报 plan model not specified）。
    strict_agent：新步骤出现 ERROR_MESSAGE 时判失败（spawn 用）。
    返回 0=已确认送达；1=未送达/未确认/执行报错。"""
    text = str(text).encode('utf-8', errors='replace').decode('utf-8')
    if not p:
        p, tok = ensure_running()
    if not p:
        print("✗ 未探到可用的 RPC 通道")
        return 1
    trajs = _traj_all(p, tok)
    if cid not in trajs:
        # ★ 2026-12-13 修：product.v1 列表只给「部分索引」——实测本机 summaries.db 有 157 条，
        #   列表只吐 108 条，缺的 49 条（2026-07~12）**DB 仍在且可读**（meta/steps 都通）。
        #   老逻辑在此直接「拒绝盲投」⇒ 历史会话一律投不进（回归缺陷，实测 85a2d8e6 被拒）。
        #   正解：列表缺席不等于会话不存在，改用「能否读到 steps」做真实存在性判据。
        probe = _steps_rpc(p, tok, cid)
        if probe is None:
            print(f"✗ 目标会话既不在索引、也读不到 steps：{cid}（拒绝盲投）")
            return 1
        print(f"  ⚠ 该会话不在产品层索引（已知部分索引），但 steps 可读（{len(probe)} 步）⇒ 放行")
    before_steps = _steps_rpc(p, tok, cid)
    if before_steps is None:
        print("✗ 读不到目标会话 steps，拒绝盲投")
        return 1
    before_n = len(before_steps)
    db_before = _steps_count(cid)
    print(f"  ① 投递前：RPC steps={before_n}（DB={db_before}）")

    # ★ 发送必须带 planner model（API 建链的会话不保存模型；缺了会报
    #   "failed to construct executor: plan model not specified"）
    resolved_model, model_src = _resolve_model(p, tok, explicit=model, cid=cid)
    print(f"  · 本条指定模型：{model_src}（键 {resolved_model}）")
    payload = {"cascadeId": cid, "items": [{"text": text}]}
    if resolved_model:
        payload["cascadeConfig"] = {
            "plannerConfig": {"requestedModel": {"model": resolved_model}},
        }
    d = _rpc(p, tok, "SendUserCascadeMessage", payload)
    if "_raw" in d or "code" in d or "message" in d:
        print(f"  ✗ RPC 投递被拒：{json.dumps(d, ensure_ascii=False)[:200]}")
        return 1
    print("  ② RPC 已受理（仅受理，不作送达依据；开始回读）")

    marker = _norm_ws(text)
    if len(marker) > 120:
        marker = marker[:120]
    last = "steps 未增长"
    deadline = time.time() + wait_s
    while time.time() < deadline:
        time.sleep(3)
        after = _steps_rpc(p, tok, cid)
        if after is None:
            last = "回读 steps 失败"
            continue
        if len(after) > before_n:
            new = after[before_n:]
            hit = any(marker and marker in _norm_ws(t)
                      for s in new for t in _user_texts(s))
            if hit:
                err = next((s for s in new
                            if s.get("type") == "CORTEX_STEP_TYPE_ERROR_MESSAGE"), None)
                if err:
                    em = ((err.get("errorMessage") or {}).get("error") or {})
                    msg = em.get("shortError") or em.get("userErrorMessage") or "未知错误"
                    print(f"  ⚠ 消息已送达，但新步骤出现 ERROR_MESSAGE：{msg}")
                    if strict_agent:
                        print("  ✗ agent 未正常接单（strict）")
                        return 1
                print(f"  ✓ 回读确认：steps {before_n} → {len(after)}，正文命中")
                _watch_register(text, cid)
                return 0
            last = f"steps {before_n} → {len(after)}，但新步骤未命中本条正文"
    print(f"  ✗ {wait_s}s 内回读未确认：{last} —— 按未送达处理（RPC 返回码不算数）")
    return 1


def cmd_deliver(cid, text, wait_s=120, model=None):
    """派单首选：投递 + 回读闭环（steps 增长 + 正文命中）。"""
    return _send_and_verify(cid, text, wait_s=wait_s, model=model)


def cmd_send(cid, text, wait_s=90, model=None):
    """投递消息并回读（会唤醒闲置会话；发给谁要当心）。"""
    return _send_and_verify(cid, text, wait_s=wait_s, model=model)


def cmd_models():
    """列出模型目录，并标出当前持久化偏好。"""
    p, tok = ensure_running()
    if not p:
        print("✗ 未探到可用的 RPC 通道")
        return 1
    pref = _load_model_pref()
    print("【Antigravity 模型目录】（★＝持久化偏好，即今后每次投递指定的模型）")
    for c in _model_catalog(p, tok):
        left = f"{c['left']:.2f}" if isinstance(c.get("left"), (int, float)) else "-"
        print(f"  {'★' if c['key'] == pref else ' '} {c['label'].ljust(28)} 键={c['key'].ljust(34)} 额度余量={left}")
    if not pref:
        print("  （尚未设置持久化偏好：set-model "<模型名>" 设置）")
    return 0


def cmd_set_model(spec):
    """set-model "<模型名片段|键|modelId>"：持久化今后投递用的模型；set-model --none 取消。"""
    if spec in ("--none", "none"):
        try:
            MODEL_PREF_FILE.unlink()
        except FileNotFoundError:
            pass
        print("✓ 已取消持久化偏好（下次投递回落到会话上次用过的键）")
        return 0
    p, tok = ensure_running()
    if not p:
        print("✗ 未探到可用的 RPC 通道")
        return 1
    k, lab = _norm_model_key(_model_catalog(p, tok), spec)
    if k is None:
        print(f"✗ 「{spec}」对不上唯一一个模型：{lab}")
        return 2
    _save_model_pref(k, lab)
    print(f"✓ 今后投递指定模型：{lab}（键 {k}）· 已写入 {MODEL_PREF_FILE}")
    return 0


def cmd_launch():
    """冷启动/幂等拉起。明确区分分支，不把幂等冒充冷启动。"""
    p, tok = _rpc_ctx()
    if p:
        print(f"  ✓ 幂等分支：APP 已在运行且 RPC 可用（127.0.0.1:{p}），未发生冷启动")
        return 0
    print("  ▶ 冷启动分支：APP 未运行，开始拉起 …")
    p, tok = ensure_running()
    if p:
        print("  ✓ 冷启动完成：APP 已拉起且 RPC 就绪")
        return 0
    print("  ⚠ 冷启动失败：请手动打开 Antigravity.app 后重试")
    return 1


# ── 子命令 ────────────────────────────────────────────────
def cmd_status():
    print("【Antigravity APP 分支 · 状态】")
    print(f"  App 安装: {'✓' if os.path.isdir(APP_DIR) else '✗'} {APP_DIR}")
    print(f"  agentapi: {'✓ 在' if AGENTAPI.exists() else '✗ 缺'}")
    print(f"  会话库: {'✓' if CONV_DIR.is_dir() else '✗'} {CONV_DIR}")
    procs = _ls_processes()
    # ★ 2026-12-13：ps 不可用不再静默算「0 个进程」，必须如实标注通道来源
    if procs:
        print(f"  APP language_server 进程（app_data_dir=antigravity）: {len(procs)} 个")
        daemon = _daemon_tokens()
        for pid, argv in procs:
            ports = _listen_ports(pid)
            has_tok = bool(_csrf(argv) or daemon.get(pid, (None, None))[1])
            print(f"    pid={pid} 端口={ports} token={'✓' if has_tok else '✗'}")
    elif _PS_STATUS != "ok":
        hubs = _daemon_hubs()
        print(f"  APP LS 进程枚举: ps {_PS_STATUS} ⇒ 降级走 daemon 发现文件 "
              f"（活 hub {len(hubs)} 个）")
        for h in hubs:
            print(f"    pid={h['pid']} ls={h['lsVersion'] or '?'} "
                  f"https={h['httpsPort']} http={h['httpPort']} token=✓")
    else:
        print("  APP language_server 进程（app_data_dir=antigravity）: 0 个")
    p, tok = _rpc_ctx()
    print(f"  Connect RPC 通道: {f'127.0.0.1:{p}' if p else '✗ 未探到'}")
    saved = _load_default_project() or {}
    if saved.get("projectId"):
        print(f"  默认项目: {saved.get('name')} ({saved.get('projectId')})")
    else:
        print("  默认项目: 未设置（spawn 缺省时按 env→默认→最近在项目会话反查）")
    convs = _conversations()
    print(f"  会话总数（DB 落盘）: {len(convs)}")
    if not p:
        return 2
    trajs = _traj_all(p, tok)
    print(f"  会话总数（产品层索引）: {len(trajs)}")
    import datetime
    today = datetime.date.today().isoformat()
    todays = [(k, v) for k, v in trajs.items()
              if str(v.get("lastModifiedTime") or v.get("createdAt") or "").startswith(today)]
    todays.sort(key=lambda kv: str(kv[1].get("lastModifiedTime") or ""), reverse=True)
    print(f"  今日（{today}）有活动的会话: {len(todays)} 条")
    for cid, v in todays[:10]:
        lm = str(v.get("lastModifiedTime") or "")[:16].replace("T", " ")
        label = (v.get("title") or v.get("summary") or "")[:38]
        # ★ 列表接口不带步数（实测），只对今日这几条现拉，避免为 108 条全量补元数据
        n = v.get("stepCount")
        if n is None:
            n = _conv_meta(p, tok, cid).get("numSteps")
        print(f"    {cid[:8]}…  {lm}  steps={n}  {v.get('status')}  {label}")
    return 0


def cmd_selftest():
    """零打扰自检：只验通道各环节是否就绪，不发任何消息。退出码 0 全绿 / 2 断链。"""
    fails = []
    print("  [1/4] App 安装 + agentapi …")
    ok1 = os.path.isdir(APP_DIR) and AGENTAPI.exists()
    print(f"        {'✓' if ok1 else '✗'} {APP_DIR} / {AGENTAPI.name}")
    if not ok1:
        fails.append("App/agentapi 缺失")
    print("  [2/4] APP 的 language_server 进程（antigravity 数据域）+ CSRF …")
    procs = _ls_processes()
    daemon = _daemon_tokens()
    ok_proc = [(p_, a) for p_, a in procs if (_csrf(a) or daemon.get(p_, (None, None))[1])]
    if ok_proc:
        for pid, argv in ok_proc:
            src = "argv" if _csrf(argv) else "daemon文件"
            print(f"        ✓ pid={pid} 端口={_listen_ports(pid)} token=✓({src})")
    elif _PS_STATUS != "ok":
        # ★ 2026-12-13：ps 被拒 ≠ 链路断。改判 daemon 发现文件是否给出活 hub 钥匙。
        hubs = _daemon_hubs()
        if hubs:
            for h in hubs:
                print(f"        ✓ pid={h['pid']} ls={h['lsVersion'] or '?'} "
                      f"https={h['httpsPort']} http={h['httpPort']} token=✓(daemon文件)")
            print(f"        （ps {_PS_STATUS} ⇒ 进程枚举降级，非断链）")
        else:
            print(f"        ✗ ps {_PS_STATUS} 且 daemon 发现文件无活 hub")
            fails.append("APP LS/CSRF 不可用")
    else:
        print(f"        ✗ 无带 token 的 APP LS 进程（共 {len(procs)} 个）")
        fails.append("APP LS/CSRF 不可用")
    print("  [3/4] Connect RPC 通道可探 …")
    p, tok = _rpc_ctx()
    if p and tok:
        print(f"        ✓ 127.0.0.1:{p}")
    else:
        print("        ✗ 未探到")
        fails.append("RPC 通道未探到")
    print("  [4/4] 会话目录可读 …")
    convs = _conversations()
    if convs:
        print(f"        ✓ {len(convs)} 个会话，最新 {convs[0][1][:8]}…")
    else:
        print("        ✗ 无可读会话")
        fails.append("会话目录不可读")
    if fails:
        print("  ⇒ 断链：" + " · ".join(fails))
        return 2
    print("  ⇒ 通道就绪 ✓")
    return 0


def cmd_traj(port=None):
    """读所有会话的轨迹摘要（带 summary/步数/状态）。
    ★ 2026-12-13：改走 _traj_all（内部已切 product.v1 双源），不再直调老接口。"""
    p, tok = _rpc_ctx()
    if not p:
        print("✗ 没探到可应答的 RPC 端口（检查：APP 是否在跑、LS 是否带 --csrf_token）")
        return 1
    ts = _traj_all(p, tok)
    print(f"【Antigravity APP 轨迹（RPC 127.0.0.1:{p}）· 共 {len(ts)} 条】")
    rows = []
    for k, v in ts.items():
        rows.append((str(v.get("lastModifiedTime") or ""), k, v))
    rows.sort(reverse=True)
    for lm, k, v in rows:
        label = (v.get("summary") or v.get("title") or "")[:44]
        when = lm[:16].replace("T", " ")
        print(f"  {k[:8]}…  {when:<17} {label:<46} steps={v.get('stepCount')}  {v.get('status')}")
    return 0


def cmd_steps(cid):
    """读某会话的步骤（含模型真实回复）。"""
    p, tok = _rpc_ctx()
    if not p:
        print("✗ 没探到可应答的 RPC 通道")
        return 1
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


def cmd_list_projects():
    """项目空间探测：注册表项目 + 会话反查 + 有会话但未注册的文件夹。"""
    p, tok = _rpc_ctx()
    if not p:
        print("✗ 没探到可应答的 RPC 通道（先 launch）")
        return 1
    projects = _project_records(p, tok)
    trajs = _traj_all(p, tok, with_meta=True)   # 要 workspaces 反查未注册文件夹
    usage = _project_usage(trajs)
    saved = _load_default_project() or {}
    saved_id = saved.get("projectId")

    print(f"【Antigravity APP 项目空间 · 注册 {len(projects)} 项】")
    if saved_id:
        print(f"  持久化默认: {saved.get('name', '')} ({saved_id})")
    else:
        print("  持久化默认: 未设置（spawn 缺省时按 env→默认→最近在项目会话反查）")
    for x in projects:
        special = " [特殊]" if x["id"] in SPECIAL_PROJECT_IDS else ""
        if x.get("isWorkspaceOnly"):
            special += " [workspace-only]"
        star = " ★默认" if x["id"] == saved_id else ""
        u = usage.get(x["id"], {})
        last = (u.get("last") or "")[:16].replace("T", " ")
        print(f"  {x['id']}{special}{star}")
        print(f"    name={x['name']!r}  会话={u.get('sessions', 0)}  最后活动={last or '-'}")
        for f in x["folders"] or []:
            print(f"    folder={f}")

    # 有会话但尚未注册为项目的文件夹 → spawn 传路径会自动建项目
    project_keys = {_uri_key(f) for x in projects for f in x["folders"]}
    observed = {}
    for cid, v in trajs.items():
        for ws in _traj_workspaces(v):
            observed.setdefault(_uri_key(ws), {"uri": ws, "sessions": 0, "last": ""})
            observed[_uri_key(ws)]["sessions"] += 1
            observed[_uri_key(ws)]["last"] = max(observed[_uri_key(ws)]["last"],
                                                 str(v.get("lastModifiedTime") or ""))
    unregistered = {k: v for k, v in observed.items() if k and k not in project_keys}
    if unregistered:
        print("\n  有会话但未注册为项目的文件夹（spawn 传该路径会自动建项目）：")
        for k, v in sorted(unregistered.items(), key=lambda kv: kv[1]["last"], reverse=True):
            print(f"    会话={v['sessions']}  最后活动={v['last'][:16].replace('T', ' ')}")
            print(f"    folder={v['uri']}")
    return 0


def cmd_spawn(prompt, target=None, model=None):
    """★ 新建会话并投递，绑定 APP 项目空间 + 双重回读校验。

    target: 项目 id / 项目名 / 文件夹路径（未注册则自动建项目）；
            none = 显式空工作区（Outside of Project，APP Projects 不可见）。
    缺省：ANTIGRAVITY_PROJECT → 持久化默认 → 最近的在项目会话反查。
    ★ 校验失败即删除新会话并报错，绝不静默落外部。
    """
    p, tok = ensure_running()
    if not p:
        print("✗ 没探到可应答的 RPC 通道")
        return 1

    explicit_empty = bool(target) and target.strip().lower() in EMPTY_TARGETS
    project = None
    source = ""
    created = False
    if explicit_empty:
        print("  ⚠ 显式空工作区模式：会话会落 Outside of Project（APP Projects 不可见）")
    else:
        try:
            project, source, created = _resolve_project(p, tok, target)
        except RuntimeError as e:
            print(f"✗ {e}")
            return 1
        print(f"  ① 目标项目：{project['name']}（{project['id']}）[来源: {source}]")
        for f in project["folders"]:
            print(f"     资源: {f}")

    model, _model_src = _resolve_model(p, tok, explicit=model, require=True)
    if not model:
        print("✗ 新会话模型解析为空，建会话前中止，不建空对话")
        return 2
    print(f"  · 新会话指定模型：{_model_src}（键 {model}）")
    payload = {
        "source": "CORTEX_TRAJECTORY_SOURCE_CASCADE_CLIENT",
        "requestedModel": model,
        "workspaceUris": [],
    }
    if project:
        # ★ 关键：项目模式必须走 projectEnvConfig（只传 workspaceUris 会落外部）
        payload["projectEnvConfig"] = {
            "projectId": project["id"],
            "defaultProjectEnvironment": {},
        }
    d = _rpc(p, tok, "StartCascade", payload)
    cid = d.get("cascadeId")
    if not cid:
        print(f"✗ 建会话失败：{json.dumps(d, ensure_ascii=False)[:240]}")
        if created:
            _rpc(p, tok, "DeleteProject", {"id": project["id"]})
            print("  ↳ 已清理本次自动注册的空项目")
        return 1
    print(f"  ② 建链 cascadeId={cid}（RPC 返回，开始回读校验）")

    ok, detail, last = _wait_cascade_binding(p, tok, cid, project=project, timeout=30)
    if not ok:
        print(f"  ✗ 项目空间校验失败：{last}")
        if project:
            print(f"     期望 projectId={project['id']}，workspaces⊆{project['folders']}")
        else:
            print("     期望：无 projectId 且无 workspaces")
        _rpc(p, tok, "DeleteCascadeTrajectory", {"cascadeId": cid})
        print("  ↳ 已清理未通过校验的会话（不静默落外部）")
        if created:
            _rpc(p, tok, "DeleteProject", {"id": project["id"]})
            print("  ↳ 已清理本次自动注册的空项目")
        return 1
    if project:
        print(f"  ✓ 项目空间校验：projectId={detail['projectId']}")
        print(f"     workspaces={detail['workspaces']}")
    else:
        print("  ✓ 空工作区校验：无 projectId / 无 workspaces")

    rc = _send_and_verify(cid, prompt, wait_s=120, p=p, tok=tok,
                          model=model, strict_agent=True)
    if rc != 0:
        print(f"  ✗ 投递未确认或 agent 报错；保留会话供排查：{cid}")
        return 1
    if project:
        _save_default_project(project)
    print(f"  ③ 会话 id：{cid}")
    print(f"     读它的回复： {sys.argv[0]} progress {cid}")
    return 0


def cmd_make_visible(cid=None):
    """将 CLI 来源的会话转换为桌面 UI 可见（source: 17 -> 1）。"""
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


def cmd_delete(cid):
    """删会话并回读验证：trajectory 列表 / DB(-wal/-shm) / brain 目录全消失才算成功。"""
    p, tok = _rpc_ctx()
    if not p:
        print("✗ 没探到可应答的 RPC 通道")
        return 1
    db = CONV_DIR / f"{cid}.db"
    brain = BRAIN_DIR / cid
    db_files = [db, Path(str(db) + "-wal"), Path(str(db) + "-shm")]
    had_brain = brain.exists()
    before_in_traj = cid in _traj_all(p, tok)
    # ★ 2026-12-13：产品层索引是「部分索引」（实测 157 条仅列 108 条），
    #   不在索引的会话 DB 仍在。删除后的终态判据不能只看索引，须并上 DB/brain 落盘。
    before_readable = _steps_rpc(p, tok, cid) is not None
    print(f"  删除前：索引={'在' if before_in_traj else '不在'}，"
          f"可读={'是' if before_readable else '否'}，"
          f"DB={'在' if db.exists() else '不在'}，brain={'在' if had_brain else '不在'}")
    d = _rpc(p, tok, "DeleteCascadeTrajectory", {"cascadeId": cid})
    print(f"  RPC 返回 {json.dumps(d, ensure_ascii=False)[:120]}"
          "（不作为成功依据，开始回读）")

    deadline = time.time() + 30
    remaining = []
    while time.time() < deadline:
        remaining = []
        if cid in _traj_all(p, tok):
            remaining.append("trajectory")
        for f in db_files:
            if f.exists():
                remaining.append(f.name)
        if had_brain and brain.exists():
            remaining.append("brain/")
        if not remaining:
            break
        time.sleep(2)
    if remaining:
        print(f"  ✗ 删除未完成，残留：{', '.join(remaining)}")
        return 1
    print("  ✓ 已确认真删：trajectory 列表 / DB(-wal/-shm) / brain 均消失")
    return 0


def _agentapi_addr(p, tok):
    """给 agentapi 拼 LS 地址。
    ★ 2026-12-13 实测（APP 2.40.0）：agentapi 走 **plaintext HTTP/2**，
      指向 https 端口（61496）会 "error reading server preface: EOF"；
      必须指 daemon 文件里的 **httpPort（61497）+ 显式 http:// 前缀** 才通。
      返回 [(addr, env_dict)] 候选序列，调用方按序试。"""
    cands = []
    # ① 从 daemon 文件里找与 httpsPort 配对的 httpPort（首选、实测唯一可用形态）
    for h in _daemon_hubs():
        if h["httpsPort"] == p and h.get("httpPort"):
            cands.append(f"http://127.0.0.1:{h['httpPort']}")
    # ② httpsPort-1（daemon 的惯例配对：61496/61497），实测有效
    if isinstance(p, int) and p > 1:
        cands.append(f"http://127.0.0.1:{p-1}")
    # ③ 老形态兜底
    cands.append(f"127.0.0.1:{p}")
    env = dict(os.environ, ANTIGRAVITY_CSRF_TOKEN=tok)
    seen, out = set(), []
    for a in cands:
        if a not in seen:
            seen.add(a)
            out.append((a, dict(env, ANTIGRAVITY_LS_ADDRESS=a)))
    return out


def cmd_read(cid, as_json=False):
    """经 agentapi 读会话元数据。
    ★ 2026-12-13：地址形态由 _agentapi_addr 给出多候选（httpPort 优先），
      逐个试到通为止；全不通才报错，并说明试过哪些形态。"""
    if not AGENTAPI.exists():
        print(f"✗ agentapi 缺失：{AGENTAPI}")
        return 1
    p, tok = _rpc_ctx()
    if not p or not tok:
        print("✗ 未探到可用的 RPC 通道（agentapi 也需要地址+token）")
        return 1
    tried, d, ok_addr = [], None, None
    for addr, env in _agentapi_addr(p, tok):
        r = subprocess.run([str(AGENTAPI), "get-conversation-metadata", cid],
                           capture_output=True, text=True, errors="replace",
                           timeout=30, env=env)
        out = (r.stdout or "") + (r.stderr or "")
        tried.append(addr)
        try:
            cand = json.loads(out)
        except Exception:
            continue
        if isinstance(cand, dict) and cand.get("response"):
            d, ok_addr = cand, addr
            break
        d = cand if d is None else d
    if d is None:
        print(f"✗ agentapi 各地址形态均无有效 JSON；试过 {tried}")
        return 1
    if not d.get("response"):
        print(f"✗ agentapi 读不到会话；试过 {tried}")
        print(f"  最后错误：{d.get('error')}")
        return 1
    if as_json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 0
    md = (d.get("response", {}) or {}).get("conversationMetadata", {}).get("metadata", {})
    if not md:
        print(json.dumps(d, ensure_ascii=False, indent=2))
        return 0
    print(f"【会话 {cid}】")
    for k in ("createdAt", "rootConversationId", "projectId", "environmentId"):
        if k in md:
            print(f"  {k}: {md[k]}")
    for ws in md.get("workspaces", []) or []:
        print(f"  workspace: {ws.get('workspaceFolderAbsoluteUri', '')}")
    return 0


def cmd_progress(cid=None, tail=2800):
    """收工检测：首访只登记基线、不作判定；之后结合 RPC status + steps 增量 + 闲置时间。"""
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

    status = None
    in_traj = False
    p, tok = _rpc_ctx()
    if p:
        v = _traj_all(p, tok).get(cid)
        if v:
            in_traj = True
            status = v.get("status")
        elif _steps_rpc(p, tok, cid) is not None:
            # ★ 2026-12-13：产品层索引是部分索引（实测 157 条只列 108 条），
            #   老会话缺席但可读。旧文案「会话可能已删除」会误判活会话。
            status = "(部分索引未收录·会话仍可读)"
    stt = _load_state()
    prev = stt.get(cid)
    if isinstance(prev, dict):
        prev = prev.get("steps")
    first_time = prev is None
    # ★ 2026-12-13：2.26+ 的 status 词表是 RUN_STATE_RUNNING / RUN_STATE_IDLE，
    #   老词表是 CASCADE_RUN_STATUS_RUNNING / _IDLE。两者都算 RUNNING，且 IDLE 必须能压过
    #   「近 3 分钟有活动」——否则刚投递完就永远显示「仍在跑」（实测踩到）。
    st_up = (status or "").upper()
    rpc_running = "RUNNING" in st_up and "IDLE" not in st_up
    rpc_idle = "IDLE" in st_up
    running = rpc_running if (rpc_running or rpc_idle) else (idle_min < 3)

    print(f"【会话 {cid[:8]}… · {n} 步 · 最后活动 {last_active:%m-%d %H:%M} · 闲置 {idle_min:.0f} 分钟】")
    print(f"  RPC 状态: {status or '(未在轨迹列表)'}"
          f"{'' if in_traj or (status or '').startswith('(部分索引') else ' —— 会话可能已删除'}")
    if first_time:
        # ★ 首访只建立基线：没有「上次」可比，不能判定收工/仍在跑
        print(f"  （首次登记基线：{n} 步；本次仅记基线，不作收工判定）")
    else:
        delta = n - prev
        if delta > 0:
            print(f"  ★ 自上次报告（{prev} 步）以来新增 {delta} 步")
        else:
            print(f"  ○ 无新进展（仍为上次报告的 {prev} 步）")
        if running:
            print("  ▶ 仍在跑（RPC RUNNING 或近 3 分钟有新活动）")
        else:
            print("  ■ 已收工（RPC IDLE 且近 3 分钟无新活动）")

    # 优先用 RPC 的 plannerResponse（干净文本）；APP 不可用再回退 DB 解码
    picked = None
    rpc_steps = _steps_rpc(p, tok, cid) if p else None
    if rpc_steps:
        for i in range(len(rpc_steps) - 1, -1, -1):
            s = rpc_steps[i]
            if s.get("type") != "CORTEX_STEP_TYPE_PLANNER_RESPONSE":
                continue
            pr = s.get("plannerResponse") or {}
            t = _norm_ws(pr.get("response") or pr.get("modifiedResponse") or "")
            if t:
                picked = (f"rpc#{i}", t)
                break
    if not picked:
        rows = con.execute("select idx, step_type, step_payload from steps order by idx desc limit 40").fetchall()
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


def cmd_probe(cid=None):
    """只读活体探测（不写 progress 基线）：供 patrol 判「长任务正常静默」。

    输出单行 JSON：ok / session / status / steps / last_activity_ts / idle_min。
    ★ 与 progress 的区别：progress 会推进基线（供人看"自上次以来"）；
      本命令必须幂等无副作用，巡查每轮调用不得消耗人的进度差。
    """
    import datetime
    import sqlite3
    if not cid:
        convs = _conversations()
        if not convs:
            print(json.dumps({"ok": False, "branch": "antigravity",
                              "error": "no_session"}, ensure_ascii=False))
            return 1
        cid = convs[0][1]
    db = CONV_DIR / f"{cid}.db"
    if not db.exists():
        print(json.dumps({"ok": False, "branch": "antigravity", "session": cid,
                          "error": "no_session"}, ensure_ascii=False))
        return 1
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        n = con.execute("select count(*) from steps").fetchone()[0]
    finally:
        con.close()
    st = db.stat()
    idle_min = (datetime.datetime.now()
                - datetime.datetime.fromtimestamp(st.st_mtime)).total_seconds() / 60
    status = ""
    in_traj = False
    p, tok = _rpc_ctx()
    if p:
        v = _traj_all(p, tok).get(cid)
        if v:
            in_traj = True
            status = v.get("status") or ""
    print(json.dumps({
        "ok": True, "branch": "antigravity", "session": cid,
        "steps": n,
        "last_activity_ts": st.st_mtime,
        "last_activity": datetime.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
        "idle_min": round(idle_min, 1),
        "status": status, "in_traj": in_traj, "source": "rpc+sqlite",
    }, ensure_ascii=False))
    return 0


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    a = sys.argv[1]
    _argv, _model_flag = _take_model_flag(sys.argv[2:])
    if a == "models":
        return cmd_models()
    if a == "set-model" and len(sys.argv) > 2:
        return cmd_set_model(sys.argv[2])
    if a == "status":
        return cmd_status()
    if a == "selftest":
        return cmd_selftest()
    if a == "traj":
        return cmd_traj()
    if a in ("list-projects", "projects"):
        return cmd_list_projects()
    if a == "progress":
        return cmd_progress(sys.argv[2] if len(sys.argv) > 2 else None)
    if a == "probe":
        return cmd_probe(sys.argv[2] if len(sys.argv) > 2 else None)
    if a == "read" and len(sys.argv) > 2:
        return cmd_read(sys.argv[2], "--json" in sys.argv)
    if a == "launch":
        return cmd_launch()
    if a == "deliver" and len(_argv) > 1:
        return cmd_deliver(_argv[0], _argv[1], model=_model_flag)
    if a == "send" and len(_argv) > 1:
        return cmd_send(_argv[0], _argv[1], model=_model_flag)
    if a == "spawn" and len(_argv) >= 1:
        # spawn "正文" [项目id|项目名|文件夹|none]：_argv[0]=正文 _argv[1]=target
        # 旧版错位取 _argv[1] 作正文、_argv[2] 作 target，target 被吞回退 saved-default（2026-12-19 修）
        if _argv[0].startswith("--") or len(_argv[0].strip()) < 4:
            print("✗ spawn 正文疑似参数或过短，拒绝建对话。用法: spawn 正文 项目路径 [--model 名]")
            return 2
        if len(_argv) < 2:
            print("✗ spawn 必须显式给项目空间，禁裸 spawn 回退默认空间")
            return 2
        target = _argv[1]
        return cmd_spawn(_argv[0], target=target, model=_model_flag)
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
