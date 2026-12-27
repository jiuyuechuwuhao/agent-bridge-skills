#!/bin/bash
# AWS Quick 桥健康探测（只读·不动应用）·退出码 0=通 1=断
if curl -s --max-time 3 "http://127.0.0.1:9288/json" 2>/dev/null | grep -q 'AWS Quick'; then
  echo "AWS-QUICK-BRIDGE: UP (9288)"
  exit 0
else
  echo "AWS-QUICK-BRIDGE: DOWN（应用被普通方式重启或未运行·恢复命令：bash ~/.agents/skills/agent-bridge/branches/aws-quick/aws_quick_relaunch.sh）"
  exit 1
fi
