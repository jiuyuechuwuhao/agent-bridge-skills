#!/usr/bin/env bash
# grok-bot deliver —— 直投消息流水线（半自动：机械步骤自动化，vision 核验点由 Agent 执行）
# 用法：grokbot_deliver.sh "消息正文"
#   可选环境变量：GB_WIN（窗口id，缺省自动探测）
# 流程：锁窗→聚焦→bounds→截图→ [Agent: vision 定位输入框/换算坐标] →点击→粘贴→
#       截图→ [Agent: vision 核验落框] →回车→ [若出现A-D选项卡: 粘贴进自定义框→AX ref 点提交] →截图→ [Agent: vision 核验送达]
# 铁律（来自 2026-11-02 战役，见 SKILL.md 弯路账）：
#   ①每轮重取 bounds，禁用上轮坐标 ②粘贴/提交后必须截图 vision 核验 ③优先 AX ref 点击
set -euo pipefail
MSG="${1:?用法: grokbot_deliver.sh 消息正文}"
APP="Grok Bot"

echo "== 1. 锁窗 =="
agent-desktop focus-window --app "$APP" >/dev/null
sleep 1
WIN="${GB_WIN:-$(agent-desktop list-windows 2>/dev/null | python3 -c "
import json,sys
d=json.load(sys.stdin); ws=d.get('data',d)
if isinstance(ws,dict): ws=ws.get('windows',ws.get('list',[]))
for w in ws:
    if isinstance(w,dict) and w.get('app_name')=='$APP' and w.get('visible') and w.get('bounds',{}).get('x',0)>=0:
        print(w['id']); break
")}"
echo "窗口: $WIN"

echo "== 2. bounds + 截图（Agent 接管：vision 定位输入框坐标） =="
agent-desktop list-windows 2>/dev/null | python3 -c "
import json,sys
d=json.load(sys.stdin); ws=d.get('data',d)
if isinstance(ws,dict): ws=ws.get('windows',ws.get('list',[]))
for w in ws:
    if isinstance(w,dict) and w.get('id')=='$WIN': print('bounds:',json.dumps(w.get('bounds')))"
agent-desktop screenshot /tmp/gb_step2.png --window-id "$WIN" >/dev/null
echo "截图: /tmp/gb_step2.png  ← vision 求输入框中心图内px，屏幕=origin+px/2.22"

echo "== 3. 装弹（剪贴板已就绪，等待 Agent 点击+粘贴） =="
printf '%s' "$MSG" | pbcopy
cat << 'EOF'
后续由 Agent 按序执行（每步 vision 核验）：
  agent-desktop mouse-click --headed --xy=<X>,<Y>
  agent-desktop press --headed cmd+v
  agent-desktop screenshot /tmp/gb_step3.png --window-id <WIN>   # vision 验落框
  agent-desktop press --headed return                            # 或选项卡→粘贴→AX ref 点提交
  sleep 6
  agent-desktop screenshot /tmp/gb_step4.png --window-id <WIN>   # vision 验送达+回执
EOF
