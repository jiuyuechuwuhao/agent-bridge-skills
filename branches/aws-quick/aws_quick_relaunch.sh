#!/bin/bash
# AWS Quick 桥接一键恢复脚本（普通方式重启后跑这个·桥即恢复）
# ⛔ 铁律（Owner 2026-11-23 钉）：仅限【首次打开/桥从未建过】时使用；**Agent 正在执行任务时严禁重启本 App**——
#    重启会打断它正在跑的活。联系不上时正确做法：找到目标对话 ID，直接向该 ID 投递，不动进程。
#    本会话事故实例：AWS 正跑白名单提取器测试时被 relaunch 打断（2026-11-23 08:2x）。
# 用法：bash ~/.agents/skills/agent-bridge/branches/aws-quick/aws_quick_relaunch.sh
set -e
APP="Amazon Quick"
PORT=9288

# 1. 若已带端口在跑 → 直接通过
if curl -s --max-time 3 "http://127.0.0.1:$PORT/json" | grep -q '"AWS Quick"'; then
  echo "✅ 桥已在位（9288 可达）·无需操作"
  exit 0
fi

# 2. 优雅退出普通方式启动的实例
osascript -e "tell application \"$APP\" to quit" 2>/dev/null || true
sleep 3
if pgrep -f "$APP.app/Contents/MacOS" >/dev/null; then
  echo "⚠ 应用未能优雅退出·请在应用内保存状态后重试（不强杀）"
  exit 2
fi

# 3. 带调试端口重启
open -na "$APP" --args --remote-debugging-port=$PORT
sleep 8

# 4. 验证
if curl -s --max-time 5 "http://127.0.0.1:$PORT/json" | grep -q 'AWS Quick'; then
  echo "✅ 桥恢复成功（CDP $PORT 可达）"
  exit 0
else
  echo "❌ 重启后 9288 不可达·检查应用是否被系统策略拦截"
  exit 1
fi
