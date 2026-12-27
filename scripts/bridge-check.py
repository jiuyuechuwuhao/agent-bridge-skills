#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bridge-check.py —— Agent Bridge · 统一体检（所有分支一个入口）

为什么需要它：
  每条分支都【怕更新】，只是怕的点不同 ——
    zcode        逆向信箱 + rollout 格式 + 钩子约定
    antigravity  官方 agent API：language_server 端口 + argv 里的 --csrf_token
    codex        CDP + DOM 选择器（输入框/发送按钮）
    workbuddy    本地 HTTP API + 进程环境变量里的网关密码
    qoder-cn     CDP + DOM 选择器（div.loop-rich-editor / 发送 aria-label）+ 启动开关
    claude       3p 配置 schema + 模型白名单（★ 会「静默失效」：ConfigHealth 报 healthy 但 picker=0）

  所以体检分四层，每层回答一个不同的问题：
    ① env   环境就绪？   App 进程在跑吗？调试端口在听吗？
    ② deps  依赖还在？   会话目录 / 配置 / agentapi 还在吗？
    ③ soft  语义还灵？   ★ 配置字段对不对 / 模型清单几条 / UI 选择器在不在 App 包里
    ④ live  真能送到？   发一条 + 回读校验（唯一硬判据）

用法：
  python3 bridge-check.py                  # 全部静态体检（env + deps + soft）
  python3 bridge-check.py --branch codex   # 只看一条分支
  python3 bridge-check.py --live           # 追加真投递（能自动探的分支各投一次）
  python3 bridge-check.py --matrix         # 只输出一行一行的矩阵
  python3 bridge-check.py --json           # 机器可读
  python3 bridge-check.py --selftest       # ★ 先验探针本身：每个检测器都要有正/负样本

★ 每次改完本脚本，先跑 --selftest 再信它的绿灯 ——
  没有负样本的检测器就是橡皮图章（实测抓到过：对任意变量名都报 True）。

统一退出码（对齐套件规范）：
  0 全通过  2 环境没准备好  5 探测失败  6 发了但未确认送达
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home()
SUITE = HOME / ".agents/skills/agent-bridge"
MARKER = "BRIDGE-CHECK"


# ───────────────────────────── 分支登记表 ─────────────────────────────
# procs   : pgrep -f 的匹配串（>0 即视为在跑）
# ports   : 需要处于 LISTEN 的调试端口
# deps    : 必须存在的文件/目录
# soft    : 语义探测项
#             {"bundle": (App名, 特征串)}      → 该串还在 App 包资源里吗（UI 改版检测）
#             {"has_check": True}              → 该分支自带 check 子命令，直接调
#             {"cret": "KEY"}                  → 进程环境变量里要能取到 KEY
# store   : 会话库 glob（--live 回读用）
# live    : 投递命令模板；{text} 会被替换。needs_session=True 表示必须给会话号
BRANCHES: list[dict] = [
    {
        "id": "zcode", "name": "ZCode",
        "script": str(Path.home() / ".agents/skills/zcode-bridge/scripts/zcode-bridge.py"),
        "procs": ["/Applications/ZCode.app"], "ports": [9230],
        "deps": ["~/.zcode/v2/logs", "~/.zcode/cli"],
        "soft": [],
        "store": [str(Path.home() / ".zcode/cli/rollout/*.jsonl")],
        "live": {"argv": ["deliver", "-w", "学术三引擎套件_设计规划", "-t", "{text}"], "needs_session": False},
        "note": "CDP 9230 渲染进程直投",
    },
    {
        "id": "antigravity-ide", "name": "Antigravity IDE",
        "script": str(SUITE / "branches/antigravity-ide/antigravity_bridge.py"),
        "procs": ["Antigravity IDE.app"], "ports": [],
        "deps": ["~/.gemini/antigravity-ide/bin/agentapi",
                 "~/.gemini/antigravity-ide/conversations"],
        "soft": [{"cret": "csrf_token", "pattern": "language_server_macos_arm"}],
        "store": [str(Path.home() / ".gemini/antigravity-ide/conversations/*.db")],
        "live": {"argv": ["send", "{session}", "{text}"], "needs_session": True},
        "note": "官方 agent API（端口 + --csrf_token 现取）",
    },
    {
        "id": "workbuddy", "name": "WorkBuddy",
        "script": str(SUITE / "branches/workbuddy/workbuddy_bridge.py"),
        "procs": ["WorkBuddy.app"], "ports": [9226],
        "deps": ["~/.workbuddy/sessions", "~/.workbuddy/projects"],
        "soft": [],
        "store": [str(Path.home() / ".workbuddy/projects/*/*.jsonl")],
        "live": {"argv": ["send", "{text}"], "needs_session": False},
        "note": "CDP 9226 React Fiber Store 注入",
    },
    {
        "id": "codex", "name": "Codex / ChatGPT.app",
        "script": str(SUITE / "branches/codex/codex_bridge.py"),
        "procs": ["ChatGPT.app"], "ports": [9229],
        "deps": ["~/.codex/sessions"],
        "soft": [{"bundle": ("ChatGPT.app", "insertText")}],
        "store": [str(Path.home() / ".codex/sessions/*/*/*/rollout-*.jsonl")],
        "live": {"argv": ["send", "{text}"], "needs_session": False},
        "note": "CDP + DOM（url==app://-/index.html）",
    },
    {
        "id": "qoder-cn", "name": "Qoder CN",
        "script": str(SUITE / "branches/qoder-cn/qoder_cn_bridge.py"),
        "procs": ["Qoder CN.app"], "ports": [9225],
        "deps": ["~/.qoder-cn/projects"],
        "soft": [{"bundle": ("Qoder CN.app", "loop-rich-editor")},
                 {"bundle": ("Qoder CN.app", "发送消息")}],
        "store": [str(Path.home() / ".qoder-cn/projects/*/*.jsonl")],
        "live": {"argv": ["send", "{text}"], "needs_session": False},
        "note": "CDP 注入 + 点发送；须以 --remote-debugging-port=9225 启动",
    },
    {
        "id": "trae-cn", "name": "Trae CN",
        "script": str(SUITE / "branches/trae-cn/trae_cn_bridge.py"),
        "procs": ["Trae CN.app"], "ports": [9222],
        "deps": [str(Path.home() / "Library/Application Support/Trae CN")],
        "soft": [],
        "store": [],
        "live": {"argv": ["send", "{text}"], "needs_session": False},
        "note": "CDP 9222 渲染进程注入（过滤悬浮球 Target）",
    },
    {
        "id": "doubao-work", "name": "豆包工作 (DoubaoWork)",
        "script": str(SUITE / "branches/doubao-work/doubao_work_bridge.py"),
        "procs": ["DoubaoWork.app"], "ports": [9224],
        "deps": [str(Path.home() / "Library/Application Support/DoubaoWork")],
        "soft": [],
        "store": [],
        "live": {"argv": ["send", "{text}"], "needs_session": False},
        "note": "Chromium CDP 9224 注入 + Enter 派发 + 空白归一化校验",
    },
    {
        "id": "muse", "name": "Meta Muse (muse.ai Web)",
        "script": str(SUITE / "branches/muse/muse_bridge.py"),
        # 只认本分支专用 profile 的 Chrome，避免把 Owner 主 Chrome 算成通道
        "procs": ["agent-bridge-muse/chrome-profile"], "ports": [9333],
        "deps": [str(Path.home() / ".hermes/cache/agent-bridge-muse/chrome-profile")],
        "soft": [{"has_check": True}],
        "store": [],   # 会话只在云端，无本地回读
        "live": {"argv": ["deliver", "--thread", "{session}", "--file", "{file}"],
                 "needs_session": True},
        "note": "CDP 9333 + 独立 Chrome profile；收件人 = 显式 thread_id；端到端用本分支 deliver 验",
    },
]


# ───────────────────────────── 探测原语 ─────────────────────────────

def sh(cmd: list[str], timeout: int = 10) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return 1, str(e)


def proc_count(pattern: str) -> int:
    rc, out = sh(["pgrep", "-f", pattern])
    return len([l for l in out.splitlines() if l.strip()]) if rc == 0 else 0


def port_listening(port: int) -> bool:
    rc, out = sh(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"])
    return rc == 0 and bool(out.strip())


def expand(p: str) -> Path:
    return Path(os.path.expanduser(p))


def dep_exists(spec: str) -> bool:
    p = expand(spec)
    if any(ch in spec for ch in "*?["):
        return bool(glob.glob(str(p)))
    return p.exists()


def bundle_has(app: str, needle: str) -> bool | None:
    """App 包资源里还找得到这个特征串吗？（UI 改版的自检探针）

    找不到 ≠ 一定坏，但强烈提示选择器可能已失效。
    """
    res = Path("/Applications") / app / "Contents/Resources"
    if not res.exists():
        return None
    try:
        rc, _ = sh(["grep", "-rl", "-m1", needle, str(res)], timeout=60)
        return rc == 0
    except Exception:
        return None


def cred_visible(key: str, pattern: str = "") -> bool:
    """从运行中的进程环境里能否取到某个变量（只判存在，不打印值）。

    注意：不能只扫主进程 —— 凭据常挂在子进程（如 antigravity 的 language_server）。
    所以要按分支自己的进程特征扫，并留一次全表兜底。
    """
    pat = pattern or "MacOS"
    rc, pids = sh(["pgrep", "-f", pat])
    if rc == 0:
        for pid in [p for p in pids.split() if p.isdigit()][:400]:
            _, out = sh(["ps", "-Eww", "-p", pid], timeout=6)
            if key in out:
                return True
    # 兜底：全表搜一次（只匹配"变量名="形式；并用 [X] 破坏自匹配，
    #       否则 bash 自己的命令行里含这个变量名，grep 会匹配到自己 ⇒ 永远为真）
    pat = f"[{key[0]}]{key[1:]}="
    _, out = sh(["bash", "-c", f"ps -Eww -A 2>/dev/null | grep -c -- {pat}"], timeout=25)
    try:
        return int(out.strip().splitlines()[-1]) > 0
    except Exception:
        return False


def run_branch_script(branch: dict, argv: list[str], timeout: int = 120) -> tuple[int, str]:
    script = expand(branch["script"])
    if not script.exists():
        return 4, f"分支脚本不存在: {script}"
    return sh(["python3", str(script)] + argv, timeout=timeout)


def readback(branch: dict, needle: str) -> bool:
    """送达的唯一判据 = 回读。"""
    for pat in branch.get("store", []):
        for f in glob.glob(pat):
            try:
                with open(f, "r", encoding="utf-8", errors="ignore") as fp:
                    if needle in fp.read():
                        return True
            except Exception:
                continue
    return False


# ───────────────────────────── 单分支体检 ─────────────────────────────

def check_branch(b: dict, live: bool = False) -> dict:
    res = {"id": b["id"], "name": b["name"], "env": [], "deps": [],
           "soft": [], "live": None, "note": b.get("note", "")}
    env_ok = True

    # ① env —— 进程 / 端口
    for pat in b.get("procs", []):
        n = proc_count(pat)
        ok = n > 0
        env_ok &= ok
        res["env"].append({"what": f"进程 {pat}", "ok": ok, "detail": f"{n} 个"})
    for port in b.get("ports", []):
        ok = port_listening(port)
        env_ok &= ok
        res["env"].append({"what": f"端口 {port}", "ok": ok,
                           "detail": "LISTEN" if ok else "未监听"})

    # ② deps —— 依赖路径
    for spec in b.get("deps", []):
        ok = dep_exists(spec)
        res["deps"].append({"what": spec, "ok": ok, "detail": "存在" if ok else "缺失"})

    # ③ soft —— 语义 / UI 选择器 / 凭据
    for item in b.get("soft", []):
        if item.get("has_check"):
            rc, out = run_branch_script(b, ["check"], timeout=90)
            res["soft"].append({
                "what": "分支自带 check", "ok": rc == 0,
                "detail": f"退出码 {rc}" + ("（picker/配置需人看）" if rc == 0 else ""),
            })
            for ln in out.splitlines():
                if any(k in ln for k in ("picker", "模型清单", "ConfigHealth", "✗")):
                    res["soft"].append({"what": "  ↳ " + ln.strip()[:90], "ok": True, "detail": ""})
        if "bundle" in item:
            app, needle = item["bundle"]
            r = bundle_has(app, needle)
            res["soft"].append({
                "what": f"UI 选择器「{needle}」∈ {app}",
                "ok": r is not False,
                "detail": {True: "仍在包内", False: "★ 包内找不到 —— 可能已改版",
                           None: "App 未安装"}[r],
            })
        if "cret" in item:
            ok = cred_visible(item["cret"], item.get("pattern", ""))
            res["soft"].append({"what": f"凭据 {item['cret']} 可见", "ok": ok,
                                "detail": "可现取" if ok else "取不到（进程未跑？）"})
        if item.get("skills_bridge"):
            rc, out = sh(["python3", str(SUITE / "scripts/claude-desktop-skills-bridge.py"),
                          "status"], timeout=120)
            m = re.search(r"skills (\d+) 项 · 断链 (\d+)", out)
            if m:
                n, broken = int(m.group(1)), int(m.group(2))
                res["soft"].append({
                    "what": "技能桥软链", "ok": broken == 0 and n > 0,
                    "detail": f"{n} 项" + (f" · ★断链 {broken}" if broken else " · 断链 0"),
                })
            else:
                res["soft"].append({"what": "技能桥软链", "ok": None, "detail": "未建立"})

    # ④ live —— 真投递 + 回读
    if live:
        lv = b.get("live")
        if not lv:
            res["live"] = {"ok": None, "detail": "未配置投递模板"}
        elif lv.get("needs_session"):
            res["live"] = {"ok": None, "detail": "需指定会话号 —— 用分支自己的命令验"}
        elif not env_ok:
            res["live"] = {"ok": None, "detail": "环境未就绪，跳过（先修 env）"}
        else:
            stamp = int(time.time())
            text = f"[{MARKER}] 只回复 CHECK-OK {stamp}"
            argv = [a.replace("{text}", text).replace("{session}", "").replace("{file}", "")
                    for a in lv["argv"]]
            t0 = time.time()
            rc, out = run_branch_script(b, [a for a in argv if a], timeout=180)
            landed = readback(b, MARKER)
            answered = readback(b, f"CHECK-OK {stamp}")
            ok = landed and answered
            res["live"] = {
                "ok": ok,
                "detail": (f"✓ 已送达且已回复（退出码 {rc}，{time.time()-t0:.0f}s）" if ok else
                           f"未确认（退出码 {rc}｜落盘={landed}｜回复={answered}）"),
            }

    res["env_ok"] = env_ok
    return res


# ───────────────────────────── 输出 ─────────────────────────────

def verdict(r: dict) -> tuple[str, int]:
    if r["live"] and r["live"]["ok"] is False:
        return "✗ 发了未确认送达", 6
    if not r["env_ok"]:
        return "✗ 环境没准备好", 2
    if any(not d["ok"] for d in r["deps"]):
        return "✗ 关键依赖缺失", 2
    if any(s["ok"] is False for s in r["soft"]):
        return "⚠ 语义可疑（见下）", 5
    if r["live"] and r["live"]["ok"] is True:
        return "✓ 全通过（含真投递）", 0
    return "✓ 静态通过", 0


# 汇总时的严重度优先级：送达失败 > 环境没准备好 > 语义可疑 > 通过
SEVERITY = {0: 0, 5: 1, 4: 2, 2: 3, 6: 4}


def worst_code(codes: list[int]) -> int:
    return max(codes, key=lambda c: SEVERITY.get(c, 0)) if codes else 0


def selftest() -> int:
    """探针体检：每个检测器都要能【报真】也能【报假】。

    为什么必须有：这类工具最大的风险是「橡皮图章」—— 对假输入也报 True，
    于是每次都全绿，人却什么都发现不了。
    实测教训：凭据探测的兜底 `ps -Eww -A | grep -c KEY` 会匹配到它自己的命令行，
    对任何变量名都返回 True —— 就是靠这个自测抓出来的。
    """
    cases = [
        ("进程探测",
         lambda: proc_count("Qoder CN.app") > 0,
         lambda: proc_count("no-such-app-xyz") > 0),
        ("端口探测",
         lambda: port_listening(8644),
         lambda: port_listening(19999)),
        ("依赖路径探测",
         lambda: dep_exists("~/.qoder-cn/projects"),
         lambda: dep_exists("~/no-such-dir-xyz")),
        ("UI 选择器包内探测",
         lambda: bundle_has("Qoder CN.app", "loop-rich-editor") is True,
         lambda: bundle_has("Qoder CN.app", "SELFTEST-NO-SUCH-STR-9f3a") is True),
        ("凭据环境探测",
         lambda: cred_visible("CODEBUDDY_GATEWAY_PASSWORD"),
         lambda: cred_visible("SELFTEST_NO_SUCH_VAR_9f3a")),
    ]
    print("=== 探针体检（每个检测器都要有正例 True / 反例 False）===")
    bad = []
    for name, pos, neg in cases:
        try:
            a, b = pos(), neg()
        except Exception as e:
            a, b = f"异常:{e}", "?"
        ok = (a is True and b is False)
        if not ok:
            bad.append(name)
        print(f"  {'✓ 有牙' if ok else '✗ 橡皮图章'}  {name:<22} 真例={a!s:<6} 假例={b}")
    if bad:
        print(f"\n  ✗ {len(bad)} 个橡皮图章：{', '.join(bad)} —— 修好前它的绿灯不可信")
        return 5
    print("\n  ✓ 全部有牙 —— 绿灯可信")
    return 0


def print_branch(r: dict) -> None:
    v, _ = verdict(r)
    print(f"\n── {r['name']} [{r['id']}] : {v}")
    for grp in ("env", "deps", "soft"):
        for it in r[grp]:
            mark = {True: "✓", False: "✗", None: "·"}[it["ok"]]
            det = f"  {it['detail']}" if it.get("detail") else ""
            print(f"   {mark} {it['what']}{det}")
    if r["live"]:
        print(f"   live: {r['live']['detail']}")
    if r["note"]:
        print(f"   注: {r['note']}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Agent Bridge · 统一体检")
    ap.add_argument("--branch", "-b", help="只看某条分支")
    ap.add_argument("--live", action="store_true", help="追加真投递（+回读校验）")
    ap.add_argument("--matrix", action="store_true", help="只输出矩阵")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    ap.add_argument("--selftest", action="store_true", help="先验探针本身（正/负样本），防橡皮图章")
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    targets = BRANCHES
    if a.branch:
        targets = [b for b in BRANCHES if b["id"] == a.branch]
        if not targets:
            ids = ", ".join(b["id"] for b in BRANCHES)
            print(f"未知分支 {a.branch}；可选：{ids}", file=sys.stderr)
            return 1

    results = [check_branch(b, live=a.live) for b in targets]

    if a.json:
        print(json.dumps([{**r, "verdict": verdict(r)[0]} for r in results],
                         ensure_ascii=False, indent=2))
        return worst_code([verdict(r)[1] for r in results])

    if a.matrix:
        print(f"{'分支':<22}{'env':<6}{'deps':<6}{'soft':<6}{'live':<6}结论")
        for r in results:
            e = "✓" if r["env_ok"] else "✗"
            d = "✓" if all(x["ok"] for x in r["deps"]) else "✗"
            s = ("✓" if all(x["ok"] is not False for x in r["soft"]) else "⚠") if r["soft"] else "·"
            lv = {None: "·", True: "✓", False: "✗"}[
                r["live"]["ok"] if r["live"] else None]
            print(f"{r['name']:<22}{e:<6}{d:<6}{s:<6}{lv:<6}{verdict(r)[0]}")
        return worst_code([verdict(r)[1] for r in results])

    print("=" * 62)
    print("  Agent Bridge · 统一体检" + ("（含真投递）" if a.live else "（静态）"))
    print("=" * 62)
    for r in results:
        print_branch(r)

    codes = [verdict(r)[1] for r in results]
    worst = worst_code(codes)
    print("\n" + "=" * 62)
    ok = sum(1 for c in codes if c == 0)
    print(f"  汇总：{ok}/{len(results)} 分支通过")
    print(f"  退出码：{worst}（0 全通过 / 2 环境没准备好 / 5 语义可疑 / 6 发了未确认送达）")
    print("=" * 62)
    return worst


if __name__ == "__main__":
    sys.exit(main())