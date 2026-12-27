#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
preflight.py —— 派单前通道体检（零 token · 纯本地探针，不起 agent）

用法：
    python3 preflight.py <分支名>          # 单分支
    python3 preflight.py --all             # 全部分支
    python3 preflight.py <分支名> --json   # 机器可读

退出码：
    0  全绿（可投递）
    2  断链（不可投递；stderr 给一行原因 + 修复动作）
    3  未知分支

铁律（agent-bridge/SKILL.md · 通道体检）：
    投递脚本执行前先跑本脚本；全绿才投；断链则不投、先报 Owner。
"""
import argparse
import json
import os
import subprocess
import sys

HOME = os.path.expanduser("~")
BR = os.path.join(HOME, ".agents/skills/agent-bridge/branches")

# 分支 → (脚本相对路径, 通道等级, 说明)
BRANCHES = {
    "zcode":          ("zcode/zcode_bridge.py",                   1, "信箱+钩子（应用自带协议）"),
    "antigravity-ide": ("antigravity-ide/antigravity_bridge.py",   1, "官方 Connect RPC"),
    "workbuddy":      ("workbuddy/workbuddy_bridge.py",            1, "App 本地 HTTP API"),
    "codex":          ("codex/codex_bridge.py",                    3, "CDP + ipc.sock"),
    "qoder-cn":       ("qoder-cn/qoder_cn_bridge.py",              3, "CDP"),
    "trae-cn":        ("trae-cn/trae_cn_bridge.py",                3, "CDP"),
    "opencode":       ("opencode/opencode_bridge.py",              3, "CDP（另有官方 CLI=1 级）"),
    "doubao-work":    ("doubao-work/doubao_work_bridge.py",        3, "CDP（Chromium 外壳）"),
    "muse":           ("muse/muse_bridge.py",                      3, "CDP 9333（muse.ai Web · 专用 Chrome profile）"),
}

# zcode 真身是软链过去的套件脚本
ZCODE_REAL = os.path.join(HOME, ".agents/skills/zcode-bridge/scripts/zcode-bridge.py")


def check(name):
    if name not in BRANCHES:
        return {"branch": name, "ok": False, "reason": "未知分支", "fix": "", "level": None}
    rel, level, note = BRANCHES[name]
    path = os.path.join(BR, rel)
    if name == "zcode" and not os.path.exists(path):
        path = ZCODE_REAL
    if not os.path.exists(path):
        return {"branch": name, "ok": False, "reason": f"脚本缺失: {path}",
                "fix": "检查 branches/ 目录", "level": level, "note": note}
    try:
        p = subprocess.run([sys.executable, path, "selftest"],
                           capture_output=True, text=True, timeout=120)
        out = (p.stdout or "") + (p.stderr or "")
        # ⚠ 假绿防线（2026-10-08 实测教训）：只看"有没有 ✗"会把
        #   "该分支压根没有 selftest 子命令 → argparse 报错（rc=2）→ 输出里没 ✗"
        #   判成 ✓。必须同时看退出码与错误字样。
        low = out.lower()
        if p.returncode != 0 or "invalid choice" in low or "error:" in low or "usage:" in out:
            why = "该分支没有 selftest 子命令（脚本不支持体检）" if ("invalid choice" in low or "usage:" in out) \
                  else f"selftest 退出码 {p.returncode}"
            return {"branch": name, "ok": False, "reason": why,
                    "fix": "给该分支补 selftest（对齐套件约定：status|…|selftest）",
                    "level": level, "note": note}
        bad = [ln.strip() for ln in out.splitlines() if "✗" in ln]
        if bad:
            return {"branch": name, "ok": False, "reason": bad[0][:140],
                    "fix": _fix_hint(name, bad[0]), "level": level, "note": note}
        return {"branch": name, "ok": True, "reason": "", "fix": "", "level": level, "note": note}
    except subprocess.TimeoutExpired:
        return {"branch": name, "ok": False, "reason": "selftest 超时(120s)",
                "fix": "检查该 App 是否卡死", "level": level, "note": note}
    except Exception as e:
        return {"branch": name, "ok": False, "reason": f"探针异常: {e}",
                "fix": "", "level": level, "note": note}


def _fix_hint(name, line):
    # muse 是网页通道（Chrome + CDP），必须先于通用 "CDP" 提示判断，
    # 否则会被误导去跑 bring-up-cdp.sh（那是给桌面 App 用的）。
    if name == "muse":
        if "未监听" in line:
            return "运行 branches/muse/muse_bridge.py launch（拉起专用 Chrome + CDP 9333）"
        if "端口属于本分支" in line:
            return "退出占用 9333 的其他 Chrome，或设置 MUSE_CDP_PORT 换端口"
        if "登录态" in line:
            return "在专用 Chrome 窗口登录 muse.ai 一次（profile 见分支 SKILL.md）"
        if "线程枚举" in line or "输入框" in line or "页面存在" in line:
            return "muse.ai 可能改版 ⇒ 更新 muse_bridge.py 顶部 JS 选择器"
        return "跑 branches/muse/muse_bridge.py selftest 看细节"
    m = {
        "CDP": 'App 未带调试口启动 ⇒ 运行 scripts/bring-up-cdp.sh --apply ' + name + ' 一键重启带参复通（重启属 Owner 动作，先报备）',
        "App 未运行": '启动该 App',
        "App 存在": '检查该 App 是否已安装',
        "App 在跑": '启动该 App',
        "输入框": 'UI 可能改版 ⇒ 跑同目录 probe_dom.py 重探选择器',
        "发送键": 'UI 可能改版 ⇒ 跑同目录 probe_dom.py 重探选择器',
        "编辑器": 'UI 可能改版 ⇒ 跑同目录 probe_dom.py 重探选择器',
        "chat 页": 'App 未停在聊天页 ⇒ 切到对话页再试',
        "CLI 可执行": '检查官方 CLI 路径（~/.local/bin/opencode）',
        "日志可读": '检查 App 日志目录权限',
    }
    for k, v in m.items():
        if k in line:
            return v
    return "跑该分支 selftest 看细节"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("branch", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    names = list(BRANCHES) if a.all else ([a.branch] if a.branch else [])
    if not names:
        ap.print_help()
        return 0

    res = [check(n) for n in names]

    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        for r in res:
            tag = "✓ 可投递" if r["ok"] else "✗ 断链"
            lv = f"[{r['level']}级]" if r["level"] else ""
            print(f"  {tag} {lv} {r['branch']:<16} {r.get('note','')}")
            if not r["ok"]:
                print(f"         原因: {r['reason']}")
                if r["fix"]:
                    print(f"         修法: {r['fix']}")

    if len(res) == 1 and not res[0]["ok"]:
        print(f"\n  通道 {res[0]['branch']} 断了 —— 不投递，先报 Owner。", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())