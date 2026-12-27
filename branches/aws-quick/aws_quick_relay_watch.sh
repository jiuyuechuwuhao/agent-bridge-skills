#!/bin/bash
# AWS Quick 回报代推哨 v2（2026-11-22 修正：块解析双界切割·指纹=汇报事项行·启动登记全部现存块防陈旧误推）
READ_TOOL=~/.agents/skills/agent-bridge/branches/aws-quick/aws_quick_read_chat.mjs
CONV_ID="${AGENT_BRIDGE_AWS_QUICK_CONV_ID:-}"
SEEN=~/.hermes/cache/aws_quick_relay_seen.txt
CHAT="${AGENT_BRIDGE_FEISHU_CHAT_ID:-}"
if [ -z "$CONV_ID" ] || [ -z "$CHAT" ]; then
  echo "未配置 AGENT_BRIDGE_AWS_QUICK_CONV_ID 或 AGENT_BRIDGE_FEISHU_CHAT_ID，无法启动代推哨。配置方法见 local-config.md 的 export 说明。" >&2
  exit 2
fi
touch "$SEEN"

# 提取 assistant 块（在 [user] 处截断·防 user 内容混入），输出「指纹<TAB>块文本」
extract() {
  node "$READ_TOOL" "$CONV_ID" 6 2>/dev/null | awk '
    /^\[assistant\]/ {inA=1; buf=""; next}
    /^\[user\]/      {if(inA){print buf; inA=0} next}
    inA {gsub(/^  /,""); buf = buf $0 "\n"}
    END {if(inA) print buf}
  ' | while IFS= read -r block; do
    [ -z "$block" ] && continue
    key=$(printf '%s\n' "$block" | grep '【汇报事项】' | head -1)
    [ -z "$key" ] && continue
    fp=$(printf '%s' "$key" | md5 -q)
    printf '%s\t%s\n' "$fp" "$block"
  done
}

# 启动登记：现存全部块一律视为已处置（防陈旧误推）
extract | cut -f1 >> "$SEEN"
echo "[$(date +%H:%M)] 代推哨 v2 启动·现存块 $(extract | wc -l | tr -d ' ') 条已登记基线"

end=$((SECONDS+10800))
while [ $SECONDS -lt $end ]; do
  extract | while IFS=$'\t' read -r fp block; do
    [ -z "$fp" ] && continue
    if ! grep -q "$fp" "$SEEN" 2>/dev/null; then
      clean=$(printf '%s' "$block" | sed '/^$/d' | head -40)
      /opt/homebrew/bin/lark-cli im +messages-send --chat-id "$CHAT" --text "【代推·AWS Quick 回报】$clean" >/dev/null 2>&1 \
        && echo "[$(date +%H:%M)] 已代推新回报（指纹 ${fp:0:10}）"
      echo "$fp" >> "$SEEN"
    fi
  done
  sleep 180
done
echo "[$(date +%H:%M)] 代推哨值守窗结束"
