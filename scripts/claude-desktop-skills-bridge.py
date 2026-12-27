#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""claude-desktop-skills-bridge.py —— 把用户技能库挂进 Claude Desktop（3p / Cowork）

背景：
  Claude Desktop 与终端 Claude Code 是【两套独立系统】——
  内核、配置、会话、技能、插件全不共用（桌面端自带 Anthropic 官方 11 个技能，
  终端那边是你自己的 186 个）。但桌面端有一个【本地插件读取器】，
  可以从 cowork_plugins/ 加载用户自带插件 —— 这就是打通的口子。

机制（源码级确证，见 SKILL.md）：
  userData = ~/Library/Application Support/Claude-3p
  sw(acct,org)  = userData/local-agent-mode-sessions/<短acct>/<短org>
  jD(acct,org)  = sw()/cowork_plugins                 ← 插件目录
  ID(acct,org)  = jD()/installed_plugins.json         ← 插件注册表
  lw(acct,org)  = sw()/cowork_settings.json           ← enabledPlugins 开关
  插件结构: <plugin>/.claude-plugin/plugin.json + skills/<名>/SKILL.md

关键实测结论：
  ✓ 软链技能可用（app 会跟进 symlink 读取 SKILL.md）⇒ 改一边两边同步
  ✓ 无需重启 App —— 新会话启动时读插件（热会话 resume 不会重读）
  ✗ 不是软链就不行？—— 目录都能用；软链是为了同步

用法：
  python3 claude-desktop-skills-bridge.py status    # 看现状（不写盘）
  python3 claude-desktop-skills-bridge.py sync      # 建/更新软链（幂等）
  python3 claude-desktop-skills-bridge.py sync --dry-run
  python3 claude-desktop-skills-bridge.py clean     # 只删本工具建的插件
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

HOME = Path.home()
USER_DATA = HOME / "Library/Application Support/Claude-3p"
SESSIONS_DIR = USER_DATA / "local-agent-mode-sessions"
PLUGIN_NAME = "hermes-skills"
PLUGIN_ID = f"{PLUGIN_NAME}@local"

# 技能来源（按顺序找一个存在的；可多个）
SOURCES = [
    HOME / ".claude/skills",
    HOME / ".hermes/skills",
]

# 排除：明显是第三方包数据 / 仓库内部目录，不是用户技能
EXCLUDE_SUBSTR = ("site-packages", "/_data/", "/.git/", "/node_modules/",
                  "/__pycache__/", "/.venv/")


# ───────────────────────── 定位 ─────────────────────────

def find_account_dirs() -> list[Path]:
    """找出 local-agent-mode-sessions 下的 <短acct>/<短org> 目录。"""
    out = []
    if not SESSIONS_DIR.exists():
        return out
    for acct in SESSIONS_DIR.iterdir():
        if not acct.is_dir() or not re.fullmatch(r"[0-9a-f]{8}", acct.name):
            continue
        for org in acct.iterdir():
            if not org.is_dir() or not re.fullmatch(r"[0-9a-f]{8}", org.name):
                continue
            # 认出来：这类目录里有 spaces / cowork_account_settings.json / local_*.json
            if any(org.glob("local_*.json")) or (org / "spaces").exists() \
               or (org / "cowork_account_settings.json").exists():
                out.append(org)
    return out


def plugin_dir(org: Path) -> Path:
    return org / "cowork_plugins" / PLUGIN_NAME


# ───────────────────────── 技能收集 ─────────────────────────

def collect_skills() -> tuple[list[tuple[str, Path]], list[tuple[str, str]]]:
    """返回 (可挂技能[(name, 真实路径)], 被排除[(name, 原因)])。"""
    ok, skipped = [], []
    seen: set[str] = set()
    for src in SOURCES:
        if not src.exists():
            continue
        for entry in sorted(src.iterdir()):
            name = entry.name
            if name.startswith(".") or name in seen:
                continue
            # 解析软链，拿到真实路径
            real = Path(os.path.realpath(entry))
            if not real.exists():
                skipped.append((name, "断链"))
                continue
            # 找 SKILL.md（自身或下一层）
            sm = real / "SKILL.md"
            if not sm.exists():
                subs = sorted(real.glob("*/SKILL.md"))
                if not subs:
                    skipped.append((name, "无 SKILL.md"))
                    continue
                # 分类目录：把子技能逐个挂
                for s in subs:
                    sub_name = s.parent.name
                    if sub_name in seen:
                        continue
                    rp = Path(os.path.realpath(s.parent))
                    if any(x in str(rp) for x in EXCLUDE_SUBSTR):
                        skipped.append((sub_name, "第三方包数据"))
                        continue
                    seen.add(sub_name)
                    ok.append((sub_name, rp))
                continue
            if any(x in str(real) for x in EXCLUDE_SUBSTR):
                skipped.append((name, "第三方包数据"))
                continue
            seen.add(name)
            ok.append((name, real))
    return ok, skipped


def read_desc(skill_md: Path) -> str:
    try:
        t = (skill_md).read_text(encoding="utf-8", errors="ignore")[:4000]
    except Exception:
        return ""
    m = re.match(r"^---\s*\n(.*?)\n---", t, re.S)
    return m.group(1) if m else ""


# ───────────────────────── 动作 ─────────────────────────

def do_status() -> int:
    orgs = find_account_dirs()
    print("=== Claude Desktop 技能桥 · 现状 ===")
    print(f"  账户/组织目录 : {len(orgs)} 个")
    for o in orgs:
        print(f"    - {str(o).replace(str(HOME), '~')}")
    ok, skipped = collect_skills()
    print(f"  技能来源      : {len(SOURCES)} 处（{', '.join(str(s).replace(str(HOME),'~') for s in SOURCES)}）")
    print(f"  可挂技能      : {len(ok)} 个")
    print(f"  已排除        : {len(skipped)} 个")
    for o in orgs:
        p = plugin_dir(o)
        if not p.exists():
            print(f"  插件（{o.name}）: ✗ 尚未建立")
            continue
        linked = list((p / "skills").iterdir()) if (p / "skills").exists() else []
        broken = [x for x in linked if not x.exists()]
        print(f"  插件（{o.name}）: ✓ {p.name} · skills {len(linked)} 项 · 断链 {len(broken)}")
        if broken:
            for b in broken[:5]:
                print(f"     断链: {b.name}")
    # 系统提示代价
    total = sum(len(read_desc(sm)) for _, r in ok for sm in [r / "SKILL.md"] if sm.exists())
    print(f"\n  系统提示代价  : frontmatter 合计约 {total:,} 字符 ≈ {total//4:,} tokens")
    return 0


def do_sync(dry: bool = False, prune: bool = True, quiet: bool = False) -> int:
    """quiet=True：只在【有变化】或【有异常】时输出（配合 cron 的 watchdog 模式）。"""
    lines: list[str] = []

    def say(s: str = "") -> None:
        if not quiet:
            print(s)
        lines.append(s)

    orgs = find_account_dirs()
    if not orgs:
        print("错误: 没找到 Claude Desktop 3p 的账户目录 —— App 装过吗？跑过会话吗？", file=sys.stderr)
        return 2
    ok, skipped = collect_skills()
    if not ok:
        print("错误: 没收集到任何技能", file=sys.stderr)
        return 2

    changed = 0
    broken_total = 0
    for org in orgs:
        p = plugin_dir(org)
        skills = p / "skills"
        say(f"\n── 目标: {str(p).replace(str(HOME), '~')}")
        if dry:
            say(f"   [dry-run] 会建 {len(ok)} 个软链")
            continue

        (p / ".claude-plugin").mkdir(parents=True, exist_ok=True)
        skills.mkdir(parents=True, exist_ok=True)

        # 插件身份证
        (p / ".claude-plugin" / "plugin.json").write_text(json.dumps({
            "name": PLUGIN_NAME, "version": "1.0.0",
            "description": "Hermes-bridged user skills for Claude Desktop",
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        (p / "manifest.json").write_text(json.dumps({
            "name": PLUGIN_NAME, "version": "1.0.0",
            "skills": [n for n, _ in ok],
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        # 软链
        want = {n: r for n, r in ok}
        made = upd = 0
        for n, real in want.items():
            link = skills / n
            if link.is_symlink():
                if Path(os.path.realpath(link)) == real:
                    continue
                link.unlink()
                link.symlink_to(real)
                upd += 1
            elif link.exists():
                continue                      # 真实目录，不动
            else:
                link.symlink_to(real)
                made += 1
        say(f"   软链: 新建 {made} · 更新 {upd} · 合计 {len(want)}")
        changed += made + upd

        # 清理已不存在的技能（prune）
        removed = 0
        if prune:
            for link in list(skills.iterdir()):
                if link.is_symlink() and link.name not in want:
                    link.unlink()
                    removed += 1
        if removed:
            say(f"   清理: 移除 {removed} 个失效软链")
            changed += removed

        # 断链自检（新增技能来源被删时会出现）
        broken = [x for x in skills.iterdir() if x.is_symlink() and not x.exists()]
        broken_total += len(broken)
        if broken:
            say(f"   ⚠ 断链: {len(broken)} 个 —— 示例 {[b.name for b in broken[:3]]}")

        # 注册表 + 开关
        (p / "installed_plugins.json").write_text(json.dumps({
            "version": 2,
            "plugins": {PLUGIN_ID: [{
                "scope": "user", "installPath": str(p), "version": "1.0.0",
                "installedAt": "2026-10-07T00:00:00.000Z",
                "lastUpdated": "2026-10-07T00:00:00.000Z",
            }]},
        }, ensure_ascii=False, indent=2), encoding="utf-8")

        settings_path = org / "cowork_settings.json"
        settings = {}
        if settings_path.exists():
            try:
                settings = json.loads(settings_path.read_text(encoding="utf-8"))
            except Exception:
                settings = {}
        settings.setdefault("enabledPlugins", {})[PLUGIN_ID] = True
        settings_path.write_text(json.dumps(settings, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
        say(f"   注册表 + 开关: 已写")

    total = sum(len(read_desc(r / "SKILL.md")) for _, r in ok if (r / "SKILL.md").exists())

    if quiet:
        # watchdog 模式：无变化且无异常 ⇒ 一字不发
        if changed == 0 and broken_total == 0:
            return 0
        print(f"[Claude Desktop 技能桥] 变更 {changed} 项"
              + (f" · ⚠断链 {broken_total} 个" if broken_total else "")
              + f" · 现共 {len(ok)} 个技能"
              + " ｜ 生效时机：桌面端新建会话（空闲 5 分钟或重启 App）")
        return 0

    print(f"\n✓ 同步完成：{len(ok)} 个技能 · frontmatter 约 {total:,} 字符 ≈ {total//4:,} tokens")
    print(f"  排除 {len(skipped)} 个（示例：{[s[0] for s in skipped[:4]]}）")
    print("  ★ 生效时机：Claude Desktop 新建会话时读取（热会话 resume 不重读）")
    print("    ⇒ 让 App 空闲 5 分钟触发会话回收，或重启 App，再发一条消息")
    return 0


def do_clean() -> int:
    n = 0
    for org in find_account_dirs():
        p = plugin_dir(org)
        if p.exists():
            shutil.rmtree(p)
            n += 1
        s = org / "cowork_settings.json"
        if s.exists():
            try:
                d = json.loads(s.read_text(encoding="utf-8"))
                d.get("enabledPlugins", {}).pop(PLUGIN_ID, None)
                s.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
    print(f"✓ 已移除插件（{n} 处）。App 下次新建会话即不再加载。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="把用户技能库挂进 Claude Desktop")
    ap.add_argument("action", choices=["status", "sync", "clean"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--quiet", action="store_true",
                    help="只在有变化/有异常时输出（配合 cron watchdog）")
    a = ap.parse_args()
    if a.action == "status":
        return do_status()
    if a.action == "sync":
        return do_sync(dry=a.dry_run, quiet=a.quiet)
    return do_clean()


if __name__ == "__main__":
    sys.exit(main())