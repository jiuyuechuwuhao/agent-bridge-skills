#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
channel-probe.py —— Agent Bridge 每日通道静默巡检（零 token）

行为：
    · 跑全部分支 selftest（纯本地探针，不起 agent、不投递、零 token）
    · 全绿 → 什么都不输出，退出 0（静默）
    · 有断 → 输出一行简报（供 cron 投递给 Owner），退出 0（永远 0，避免被当脚本报错）

挂 cron（每日一次）：
    hermes cronjob add ... 见 agent-bridge/SKILL.md · 通道体检铁律
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PRE = os.path.join(HERE, "preflight.py")


def main():
    try:
        p = subprocess.run([sys.executable, PRE, "--all", "--json"],
                           capture_output=True, text=True, timeout=900)
        import json
        res = json.loads(p.stdout or "[]")
    except Exception as e:
        print(f"⚠️ 通道巡检自身异常（非通道问题）: {e}")
        return 0

    bad = [r for r in res if not r.get("ok")]
    if not bad:
        return 0  # 全绿 → 静默

    lines = [f"🔌 通道巡检：{len(bad)}/{len(res)} 条不通", ""]
    for r in bad:
        lv = f"[{r['level']}级]" if r.get("level") else ""
        lines.append(f"· {r['branch']} {lv} —— {r['reason']}")
        if r.get("fix"):
            lines.append(f"  修法：{r['fix']}")
    lines += ["", "其余通道正常；断了的不影响已建好的产物，只是暂时不能派给它。"]
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())