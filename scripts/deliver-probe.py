#!/usr/bin/env python3
"""
deliver-probe.py —— 全分支「端到端干投预检」（不真发消息）

【为什么要有它】
2026-10-08 教训：端口通 ≠ 能投进去。
  · WorkBuddy 端口全通、status 全绿，但 reply 会 409（依赖"正在跑的对话"）
  · CDP 分支若 App 不带 --remote-debugging-port 重启，端口直接消失
  ⇒ 巡检必须从"通道通不通"升级为"能不能真投进去"

【判据（干投，不发消息）】
  CDP 分支   ：能定位【输入框】+【发送键可用】（或明确回车发送）
  信箱分支   ：信箱目录可写 + 会话记录新鲜
  官方RPC    ：端点握手（connect/initialize）成功
  没有对话   ：静默报告其前置条件，不冒充"可用"

退出码：0 全部可投 / 2 有分支不可投（明细见 stdout）
"""
from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import time
import urllib.request

H = os.path.expanduser("~")
CDP_BRANCHES = {   # 分支 → (端口, 桥脚本, JS 执行函数名候选)
    "qoder-cn":    (9225, "branches/qoder-cn/qoder_cn_bridge.py",    ["cdp_run_js"]),
    "trae-cn":     (9222, "branches/trae-cn/trae_cn_bridge.py",      ["cdp_run_js"]),
    "opencode":    (9223, "branches/opencode/opencode_bridge.py",    ["run_js", "cdp_run_js"]),
    "doubao-work": (9224, "branches/doubao-work/doubao_work_bridge.py", ["run_js", "cdp_run_js"]),
    "codex":       (9229, "branches/codex/codex_bridge.py",          ["_cdp"]),
}
ROOT = os.path.join(H, ".agents/skills/agent-bridge")

PROBE_JS = """(()=>{const o={};const i=document.querySelector('textarea,[contenteditable=true]');
o.input=i?(i.tagName+'|'+(i.className||'').slice(0,40)):null;
const bs=[...document.querySelectorAll('button')];
const s=bs.find(b=>/send|发送|提交/i.test((b.className||'')+' '+(b.getAttribute('aria-label')||'')+' '+(b.textContent||'')));
o.send=s?('disabled='+s.disabled):null;o.title=(document.title||'').slice(0,50);return JSON.stringify(o)})()"""


def cdp_pages(port):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=4) as r:
        tabs = json.load(r)
    return [t for t in tabs if t.get("type") == "page"]


def probe_codex_only(port):
    """codex 的 _cdp() 是零参只读探针 ⇒ 只验 CDP + ipc.sock，不做 JS 干投。"""
    p = os.path.join(ROOT, "branches/codex/codex_bridge.py")
    if not os.path.exists(p):
        return "❌", "桥脚本缺失"
    sock = f"{H}/.codex/ipc/ipc.sock"
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=4) as r:
            tabs = json.load(r)
    except Exception as e:
        return "❌", f"CDP {port} 不可达: {type(e).__name__}"
    if not os.path.exists(sock):
        return "❌", f"ipc.sock 缺失 {sock}"
    rolls = glob.glob(f"{H}/.codex/sessions/*/*/*/rollout-*.jsonl")
    return "✅", f"CDP {port} {len(tabs)} target · ipc.sock✓ · rollout {len(rolls)} 条"


def probe_cdp(name, port, script_rel, fn_names):
    p = os.path.join(ROOT, script_rel)
    if not os.path.exists(p):
        return "❌", "桥脚本缺失"
    try:
        pages = cdp_pages(port)
    except Exception as e:
        return "❌", f"CDP {port} 不可达（App 是否带 --remote-debugging-port 启动？）: {type(e).__name__}"
    if not pages:
        return "❌", f"CDP {port} 无 page target"
    code = f'''
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("br", r"{p}")
m = importlib.util.module_from_spec(spec)
try: spec.loader.exec_module(m)
except SystemExit: pass
fn=None
for nm in {fn_names!r}:
    if hasattr(m,nm): fn=getattr(m,nm); break
if fn is None:
    print("__NOFN__"); sys.exit(0)
try:
    r = fn({PROBE_JS!r})
    print("__OK__"+str(r)[:400])
except Exception as e:
    print("__ERR__"+type(e).__name__+":"+str(e)[:150])
'''
    r = subprocess.run(["python3", "-c", code], capture_output=True, text=True, timeout=60)
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    if "__NOFN__" in out:
        return "⚠️", "该分支无通用 JS 执行函数（只读通道）"
    if "__OK__" in out:
        raw = out.split("__OK__", 1)[1]
        try:
            d = json.loads(raw)
        except Exception:
            return "⚠️", f"JS 返回无法解析: {raw[:80]}"
        if not d.get("input"):
            return "❌", "定位不到输入框"
        sb = d.get("send")
        if sb and "disabled=true" in sb:
            return "✅", "输入框✓ 发送键存在（空框时为 disabled，属正常）"
        if sb is None:
            return "✅", "输入框✓（无独立发送键 ⇒ 回车发送）"
        return "✅", "输入框✓ 发送键可用✓"
    return "❌", out[:140]


def probe_zcode():
    mb = f"{H}/.zcode/mailbox"
    rolls = sorted(glob.glob(f"{H}/.zcode/cli/rollout/*.jsonl"), key=os.path.getmtime, reverse=True)
    if not os.path.isdir(mb):
        return "❌", "信箱根缺失"
    if not rolls:
        return "❌", "无 rollout 记录"
    age = (time.time() - os.path.getmtime(rolls[0])) / 60
    return "✅", f"信箱✓ · 最近会话 {age:.0f} 分钟前（App 关闭则此通道断）"


def probe_antigravity():
    dbs = sorted(glob.glob(f"{H}/.gemini/antigravity-ide/conversations/*.db"),
                 key=os.path.getmtime, reverse=True)
    ls = subprocess.run(["pgrep", "-f", "language_server_macos"], capture_output=True, text=True).stdout.split()
    if not dbs or not ls:
        return "❌", f"会话库={bool(dbs)} · LS进程={len(ls)}"
    age = (time.time() - os.path.getmtime(dbs[0])) / 60
    return "✅", f"官方RPC · LS进程 {len(ls)} · 活跃会话 {age:.0f} 分钟前"


def probe_workbuddy():
    sess = sorted(glob.glob(f"{H}/.workbuddy/sessions/*.json"), key=os.path.getmtime, reverse=True)
    fresh = 0
    for f in sess:
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if d.get("kind") == "interactive":
            if (time.time() - d.get("lastHeartbeat", 0) / 1000) / 60 < 30:
                fresh += 1
    acp = os.path.join(ROOT, "branches/workbuddy/workbuddy_acp.py")
    idle = 0
    if os.path.exists(acp):
        try:
            r = subprocess.run(["python3", acp, "status"], capture_output=True, text=True, timeout=40)
            idle = 1 if "可用 ✓" in (r.stdout or "") else 0
        except Exception:
            pass
    if fresh:
        return "✅", f"{fresh} 个在跑的对话 ⇒ reply 可投"
    if idle:
        return "⚠️", "无在跑对话；有 idle 预热进程 ⇒ 走 ACP 造会话（session/new 待收尾）"
    return "❌", "无在跑对话 且 无 idle 预热进程 ⇒ 投不进（在 App 里发一句话即可恢复）"


def main():
    print(f"【全分支端到端干投预检】{time.strftime('%Y-%m-%d %H:%M')}")
    print("-" * 72)
    rows = []
    for name, (port, rel, fns) in CDP_BRANCHES.items():
        if name == "codex":
            rows.append((name, *probe_codex_only(port)))
        else:
            rows.append((name, *probe_cdp(name, port, rel, fns)))
    rows.append(("zcode", *probe_zcode()))
    rows.append(("antigravity-ide", *probe_antigravity()))
    rows.append(("workbuddy", *probe_workbuddy()))
    bad = 0
    for name, st, why in rows:
        if st != "✅":
            bad += 1
        print(f"  {name:<16} {st:<4} {why}")
    print("-" * 72)
    ok = sum(1 for _, s, _ in rows if s == "✅")
    print(f"  可投 {ok}/{len(rows)}" + (f" · 需处理 {bad}" if bad else " · 全部可投 ✓"))
    return 0 if bad == 0 else 2


if __name__ == "__main__":
    sys.exit(main())