#!/bin/bash
# 监管巡航 v4 后端探针＋截图轮询（前后夹击的机器半边）
# 前端视觉（vision 判卡死/模型问题/节点问题）由值守 Agent 每轮对 shot 文件做，本脚本只产出数据。
# 用法：设好环境变量后后台运行，notify 监听 "ROUND"（每轮唤醒）与 "⚠"/"★"（异常）。
#
# 必填环境变量：
#   ENG   引擎/代码仓（git 探针）
#   QF    执行方会话 jsonl（心跳探针）
# 选填：
#   PROD/PLAN         产物目录/规划目录（mtime 违规探针；不设则跳过）
#   PROD_SINCE/PLAN_SINCE   违规判定基线时间（默认本次巡航启动前 1 小时）
#   PROD_EXCLUDE      产物 grep -v 排除模式（如豁免目录名）
#   PLAN_PRUNE        规划目录内跳过的子目录名（如 过程产物）
#   ROUND_SECONDS     轮询间隔（默认 360）
#   SHOT_PREFIX       截图路径前缀（默认 /tmp/cruise）
#   HEARTBEAT_MIN     心跳停滞阈值分钟（默认 25）
#
# 每轮输出一行：ROUND <N> [<时间>] shot=<截图路径> 会话行=<N> 改动文件=<N> head=<短hash>
# 异常行：⚠心跳停滞（心跳超阈） ⚠新增产物改动 ⚠新增规划改动 ★新提交

set -u
: "${ENG:?需设 ENG}"; : "${QF:?需设 QF}"
ROUND_SECONDS="${ROUND_SECONDS:-360}"
SHOT_PREFIX="${SHOT_PREFIX:-/tmp/cruise}"
HB_MIN="${HEARTBEAT_MIN:-25}"
NOW_TS=$(date +%s)
PROD_SINCE="${PROD_SINCE:-$(date -v-1H '+%Y-%m-%d %H:%M' 2>/dev/null || date -d '1 hour ago' '+%Y-%m-%d %H:%M')}"
PLAN_SINCE="${PLAN_SINCE:-$PROD_SINCE}"
BASE_PROD=/tmp/cruise_base_prod; BASE_PLAN=/tmp/cruise_base_plan; BASE_GIT=/tmp/cruise_base_git; BASE_LN=/tmp/cruise_base_ln
STALE_FLAG=/tmp/cruise_stale_flag

if [ -n "${PROD:-}" ]; then
  find "$PROD" -newermt "$PROD_SINCE" -type f ! -name ".DS_Store" 2>/dev/null | grep -v "${PROD_EXCLUDE:-___none___}" | sort > "$BASE_PROD"
fi
if [ -n "${PLAN:-}" ]; then
  if [ -n "${PLAN_PRUNE:-}" ]; then
    find "$PLAN" \( -path "$PLAN/$PLAN_PRUNE" -prune \) -o -name "*.md" -newermt "$PLAN_SINCE" -print 2>/dev/null | sort > "$BASE_PLAN"
  else
    find "$PLAN" -name "*.md" -newermt "$PLAN_SINCE" 2>/dev/null | sort > "$BASE_PLAN"
  fi
fi
cd "$ENG" && git log --oneline -1 | head -c 20 > "$BASE_GIT"
wc -l < "$QF" | tr -d ' ' > "$BASE_LN"

echo "[巡航启动] 基线已建·每 ${ROUND_SECONDS}s 一轮·心跳阈值 ${HB_MIN} 分钟"
N=0
while true; do
  N=$((N+1)); TS=$(date '+%H:%M')
  SHOT="$SHOT_PREFIX_r${N}.png"
  L=$(wc -l < "$QF" | tr -d ' ')
  D=$(cd "$ENG" && git status --porcelain 2>/dev/null | grep -cv '^??')
  C=$(cd "$ENG" && git log --oneline -1 2>/dev/null | head -c 8)
  agent-desktop screenshot "$SHOT" >/dev/null 2>&1

  # 心跳：行数零增长且超阈 → 报警一次（状态文件防重复唠叨；恢复即清旗）
  BASE=$(cat "$BASE_LN"); QM=$(stat -f '%m' "$QF" 2>/dev/null || stat -c '%Y' "$QF" 2>/dev/null || echo "$NOW_TS")
  AGE=$(( ( $(date +%s) - QM ) / 60 ))
  if [ "$L" = "$BASE" ] && [ "$AGE" -ge "$HB_MIN" ] && [ ! -f "$STALE_FLAG" ]; then
    echo "[$TS] ⚠心跳停滞：会话 $AGE 分钟无增长（停于 $L 行）·疑似卡死（超时卡片/确认框悬窗）→ 前端视觉核查 + 点重试复活"
    touch "$STALE_FLAG"
  fi
  [ "$L" != "$BASE" ] && echo "$L" > "$BASE_LN" && rm -f "$STALE_FLAG"

  if [ -n "${PROD:-}" ]; then
    find "$PROD" -newermt "$PROD_SINCE" -type f ! -name ".DS_Store" 2>/dev/null | grep -v "${PROD_EXCLUDE:-___none___}" | sort > /tmp/cruise_now_prod
    NP=$(comm -13 "$BASE_PROD" /tmp/cruise_now_prod | wc -l | tr -d ' ')
    [ "$NP" != "0" ] && echo "[$TS] ⚠新增产物改动: $(comm -13 "$BASE_PROD" /tmp/cruise_now_prod | head -3)"
  fi
  if [ -n "${PLAN:-}" ]; then
    if [ -n "${PLAN_PRUNE:-}" ]; then
      find "$PLAN" \( -path "$PLAN/$PLAN_PRUNE" -prune \) -o -name "*.md" -newermt "$PLAN_SINCE" -print 2>/dev/null | sort > /tmp/cruise_now_plan
    else
      find "$PLAN" -name "*.md" -newermt "$PLAN_SINCE" 2>/dev/null | sort > /tmp/cruise_now_plan
    fi
    NL=$(comm -13 "$BASE_PLAN" /tmp/cruise_now_plan | wc -l | tr -d ' ')
    [ "$NL" != "0" ] && echo "[$TS] ⚠新增规划改动: $(comm -13 "$BASE_PLAN" /tmp/cruise_now_plan | head -3)"
  fi
  CG=$(cat "$BASE_GIT")
  if [ "$C" != "$CG" ]; then echo "[$TS] ★新提交：$C"; echo "$C" > "$BASE_GIT"; fi

  echo "ROUND $N [$TS] shot=$SHOT 会话行=$L 改动文件=$D head=$C"
  sleep "$ROUND_SECONDS"
done
