#!/usr/bin/env bash
# grokbot_send —— Grok Bot 纯终端三拍直投（Owner 2026-11-09 13:40 定桩规矩）
# 用法：grokbot_send.sh -f <文件路径> [-s <session前缀>]   或   grokbot_send.sh "文本"
# 流程：focus → click 定桩坐标 → cmd+V → enter（三拍合并一气·零截图零vision）→ 回读一次
# 坐标定桩（基本不动）：Grok composer 逻辑坐标 377,918（左窗口）。挪位时 GB_X/GB_Y 环境变量覆盖。
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
GB_X="${GB_X:-2550}"
GB_Y="${GB_Y:-816}"
# 2026-11-16 Owner 定桩：Grok Bot 挪至右侧小屏（window 2144,217 739x645），composer 落点经 vision 精读重算；老桩 377,918 已作废（打偏事故在案）
SESSION="${SESSION:-7191}"

MSG=""
if [ "${1:-}" = "-f" ]; then
  FILE="${2:?用法: grokbot_send.sh -f 文件路径}"
  [ -f "$FILE" ] || { echo "文件不存在: $FILE"; exit 1; }
  # 文件投递：正文=文件全文
  MSG="$(cat "$FILE")"
else
  MSG="${1:?用法: grokbot_send.sh -f 文件 | grokbot_send.sh 文本}"
fi

printf '%s' "$MSG" | pbcopy
osascript -e 'tell application "System Events" to tell (first application process whose name is "Grok Bot") to set frontmost to true' >/dev/null
sleep 0.6
agent-desktop mouse-click --headed --xy="$GB_X,$GB_Y" >/dev/null
sleep 0.4
osascript -e 'tell application "System Events" to keystroke "v" using command down'
sleep 0.6
osascript -e 'tell application "System Events" to key code 36'
sleep 4
echo "== 回读 =="
python3 "$SCRIPT_DIR/grokbot_read.py" "$SESSION" 2>/dev/null | head -3
