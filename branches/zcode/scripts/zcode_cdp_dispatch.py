#!/usr/bin/env python3
"""zcode_cdp_dispatch.py —— CDP 端到端派单（点 composer + Enter 发送的已验证配方）

为什么不是 zcode-bridge.py deliver：deliver 对旧格式会话会静默 fallback 到新建任务，
且其「点发送按钮」路径会被命令面板浮层挡住（字留 composer 假绿）。
本脚本固化已验证的发送方式：注入文本 → 无条件 Escape×2 → 真·点 composer 中心聚焦 →
Enter（keyDown+keyUp, windowsVirtualKeyCode=13）。浮层检测不可靠（面板文本是常驻隐藏
DOM），所以驱散浮层是无条件固定动作，不做判断。

用法：
  python3 zcode_cdp_dispatch.py -f 任务.md -p "项目空间名"   # 长文从文件读（推荐，自包含）
  python3 zcode_cdp_dispatch.py --text "指令" -p "项目空间名"
  python3 zcode_cdp_dispatch.py -f 任务.md                    # 不切项目，留在当前空间

退出码：0 = composer 已排空（字已发出）；3 = 字仍滞留或找不到 composer。
⚠ 退出码 0 只证「已发出」，不证「落点正确」——必须另行回读：
  find ~/.zcode/cli/rollout -name '*.jsonl' -newermt "<投递时刻>" 找新 rollout，
  再 grep 它的工具调用确认在做派单要紧的事（脚本结束时打印投递时刻）。
"""
import argparse
import json
import sys
import time

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import zcode_cdp as z  # 同目录 CDP 库：ensure_app_cdp / new_task / pick_project / ev / _run


def composer_len():
    return z.ev('(document.querySelector("[role=textbox][contenteditable]")?.innerText || "").length') or 0


def key_event(key, code, vk):
    z.asyncio.run(z._run([
        ("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "code": code,
                                    "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}),
        ("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code,
                                    "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}),
    ]))


def click_composer():
    r = z.ev("""(()=>{const t=document.querySelector('[role=textbox][contenteditable]');
if(!t) return null; const b=t.getBoundingClientRect();
return JSON.stringify([b.x+b.width/2, b.y+b.height/2]);})()""")
    if not r:
        return False
    x, y = json.loads(r)
    z.asyncio.run(z._run([
        ("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}),
        ("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1}),
        ("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1}),
    ]))
    return True


def main():
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("-f", "--file", help="派单文本文件（自包含，推荐）")
    src.add_argument("--text", help="短指令原文")
    ap.add_argument("-p", "--project", default=None, help="目标项目空间名（须为已有项目，绝不新建）")
    ap.add_argument("--draft", action="store_true", help="只插草稿不发送（核验第4步/Owner 亲手发）")
    args = ap.parse_args()

    text = open(args.file, encoding="utf-8").read() if args.file else args.text

    if not z.ensure_app_cdp(30):
        print("✗ ZCode App + CDP 无法就绪")
        return 3
    print("① new_task:", z.new_task())
    time.sleep(1.0)
    if args.project:
        print(f"② pick_project({args.project}):", z.pick_project(args.project))
        time.sleep(1.0)

    print(f"投递时刻: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"③ 注入文本 {len(text)} 字符 ...")
    z.ev("""(()=>{const t=document.querySelector('[role=textbox][contenteditable]');
if(!t) return false; t.focus(); t.textContent=''; return true;})()""")
    time.sleep(0.3)
    z.asyncio.run(z._run([("Input.insertText", {"text": text})]))
    time.sleep(0.5)
    print(f"   composer 字数={composer_len()}")

    for _ in range(2):  # 无条件 Escape×2 驱散浮层：面板文本是常驻隐藏 DOM，检测不可靠，固定动作替代判断
        key_event("Escape", "Escape", 27)
        time.sleep(0.3)
    print(f"   Escape×2 后 composer 字数={composer_len()}")

    if args.draft:
        print(f"④ 草稿已插入未发送，composer 字数={composer_len()}（Owner 选模型后亲手 Enter）")
        return 0
    # 发送键 disabled 多为模型未选（2026-12-19 实测：字插入但 Enter/发送键均不发，Owner 选模型后才通）
    send_state = z.ev("""(()=>{let s='none';document.querySelectorAll('button').forEach(b=>{
const al=(b.getAttribute('aria-label')||'')+' '+(b.getAttribute('title')||'');
if(/发送|Send/.test(al))s=b.disabled?'disabled':'enabled';});return s;})()""")
    print(f"   发送键状态={send_state}")
    if send_state == "disabled":
        print("✗ 发送键 disabled（多为模型未选）：草稿已留在 composer，选模型后亲手 Enter，或选好后重跑本脚本")
        return 3
    if not click_composer():
        print("✗ 找不到 composer")
        return 3
    time.sleep(0.5)
    print(f"   点击 composer 后字数={composer_len()}")
    key_event("Enter", "Enter", 13)
    time.sleep(1.5)
    after = composer_len()
    if after > 1:
        # 11-27 23:12 实测：ZCode 4.0.0 里 Enter 不发送（字滞留、发送键可用）——补一枪「真鼠标点发送键」
        #   （Input.dispatchMouseEvent 点 aria-label 含「发送」的按钮中心；226→1 一发入魂）。
        pos = z.ev("""(()=>{let best=null;document.querySelectorAll('button').forEach(b=>{
const al=(b.getAttribute('aria-label')||'')+' '+(b.getAttribute('title')||'');
if(/发送|Send/.test(al)&&!b.disabled){const r=b.getBoundingClientRect();
if(r.width>0&&(!best||r.width>best.w))best={x:r.x+r.width/2,y:r.y+r.height/2,w:r.width};}});
return best?JSON.stringify(best):'';})()""")
        if pos:
            import json as _json
            p = _json.loads(pos)
            z.asyncio.run(z._run([
                ("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": p["x"], "y": p["y"]}),
                ("Input.dispatchMouseEvent", {"type": "mousePressed", "x": p["x"], "y": p["y"], "button": "left", "clickCount": 1}),
                ("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": p["x"], "y": p["y"], "button": "left", "clickCount": 1}),
            ]))
            time.sleep(2.0)
            after = composer_len()
            print(f"   Enter 不发送 → 补点发送键后 composer 字数={after}")
    print(f"④ 发送后 composer 字数={after}  →  {'✓ 已发出' if after <= 1 else '✗ 字仍滞留'}")
    print("⑤ 回读落点：python3 ~/.hermes/scripts/dsh-coord/zcode_verify_landing.py \"<投递时刻>\"（新会话记录·模型·事件流）")
    return 0 if after <= 1 else 3


if __name__ == "__main__":
    sys.exit(main())
