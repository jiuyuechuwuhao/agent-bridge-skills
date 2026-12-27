#!/usr/bin/env bash
# Agent Bridge · CDP 分支一键复通
#
# 治的是那个反复出现的病：App 重启后 --remote-debugging-port 丢失，
# 通道【静默失效】（进程在跑、界面正常，就是投不进）。
#
# 用法：
#   bash bring-up-cdp.sh            # 只体检，不改动（安全）
#   bash bring-up-cdp.sh --apply    # 体检 + 重启缺失的 App（带调试口）
#   bash bring-up-cdp.sh --apply workbuddy qoder-cn   # 只处理指定分支
#
# ★ 重启 App 属 Owner 动作 —— 默认不 --apply 只体检；
#   --apply 需 Owner 显式授权后再跑。

set -uo pipefail

# 分支 → (App名, 端口, 可执行路径, 归属特征关键字)
BRANCHES=(
  "qoder-cn|Qoder CN|9225|/Applications/Qoder CN.app|qoder"
  "opencode|OpenCode|9223|/Applications/OpenCode.app|opencode"
  "workbuddy|WorkBuddy|9226|/Applications/WorkBuddy.app|workbuddy"
  "trae-cn|Trae CN|9222|/Applications/Trae CN.app|trae"
  "doubao-work|DoubaoWork|9224|/Applications/DoubaoWork.app|doubao"
)

APPLY=0
ONLY=()
for a in "$@"; do
  case "$a" in
    --apply) APPLY=1 ;;
    *) ONLY+=("$a") ;;
  esac
done

want() {
  [ ${#ONLY[@]} -eq 0 ] && return 0
  for o in "${ONLY[@]}"; do [ "$o" = "$1" ] && return 0; done
  return 1
}

probe() {  # $1=端口 → 0 通 / 1 不通
  curl -s --max-time 3 "http://127.0.0.1:$1/json/version" >/dev/null 2>&1
}

owner_of_port() {  # $1=端口 → 打印归属（防假阳性）
  curl -s --max-time 3 "http://127.0.0.1:$1/json/version" 2>/dev/null \
    | python3 -c "import json,sys
try:
    d=json.load(sys.stdin); print(d.get('Browser','(未知)'))
except Exception: print('(非标准CDP)')" 2>/dev/null
}

app_proc_count() { # $1=path, $2=app
  local p="$1"
  local a="$2"
  local n=0
  if [ -d "$p/Contents/MacOS" ]; then
    n=$(pgrep -f "$p/Contents/MacOS" 2>/dev/null | wc -l | tr -d ' ')
  fi
  if [ "$n" -eq 0 ]; then
    n=$(pgrep -f -i "$a" 2>/dev/null | wc -l | tr -d ' ')
  fi
  echo "$n"
}

echo "════ Agent Bridge · CDP 分支体检 ════"
echo
printf "  %-14s %-6s %-8s %s\n" "分支" "端口" "状态" "归属"
echo "  ────────────────────────────────────────────────"

BROKEN=()
for row in "${BRANCHES[@]}"; do
  IFS='|' read -r br app port path kw <<< "$row"
  want "$br" || continue
  if probe "$port"; then
    printf "  %-14s %-6s %-8s %s\n" "$br" "$port" "✓ 通" "$(owner_of_port "$port")"
  else
    printf "  %-14s %-6s %-8s %s\n" "$br" "$port" "✗ 断" "—"
    n=$(app_proc_count "$path" "$app")
    if [ "$n" -gt 0 ]; then
      echo "                  ↳ App 在跑（$n 进程）但没带调试口 —— 需重启"
    else
      echo "                  ↳ App 未运行"
    fi
    BROKEN+=("$br|$app|$port|$path|$kw")
  fi
done

echo
if [ ${#BROKEN[@]} -eq 0 ]; then
  echo "  ✓ 全部就绪"
  exit 0
fi

echo "════ 待复通 ${#BROKEN[@]} 个 ════"
for row in "${BROKEN[@]}"; do
  IFS='|' read -r br app port path kw <<< "$row"
  echo
  echo "  ── $br"
  if [ "$APPLY" -eq 1 ]; then
    echo "     ① 退出 $app"
    osascript -e "quit app \"$app\"" 2>/dev/null
    sleep 3
    # 查找主进程与残留，确保完全退出
    left=$(app_proc_count "$path" "$app")
    if [ "$left" -gt 0 ]; then
      echo "     ⚠ 仍有 $left 个进程；等待 2s"
      sleep 2
      # 若仍有主二进制在跑，用 kill 彻底退出
      pkill -f "$path/Contents/MacOS" 2>/dev/null || true
      sleep 1
    fi
    echo "     ② 带调试口启动（端口 ${port}）"
    bin=""
    [ -d "$path" ] && bin=$(/usr/bin/find "$path/Contents/MacOS" -maxdepth 1 -type f -perm -111 2>/dev/null | head -1)
    if [ -n "$bin" ]; then
      nohup "$bin" --remote-debugging-port="$port" >/dev/null 2>&1 &
      sleep 4
    else
      open -a "$path" --args --remote-debugging-port="$port" 2>/dev/null
      sleep 4
    fi
    if probe "$port"; then
      echo "     ✓ 复通成功  $port → $(owner_of_port "$port")"
    else
      echo "     ✗ 仍未通 —— 可能需要手工启动或该 App 不支持该端口"
    fi
  else
    echo "     修法（Owner 授权后跑，或加 --apply）："
    echo "       osascript -e 'quit app \"$app\"'; sleep 4"
    real_bin=$(/usr/bin/find "$path/Contents/MacOS" -maxdepth 1 -type f -perm -111 2>/dev/null | head -1)
    if [ -n "$real_bin" ]; then
      echo "       \"$real_bin\" --remote-debugging-port=$port &"
    else
      echo "       open -a \"$path\" --args --remote-debugging-port=$port"
      echo "       （注意：App 已在跑时 --args 会被忽略，必须先退干净）"
    fi
  fi
done

echo
if [ "$APPLY" -eq 0 ]; then
  echo "  （本次仅体检，未改动任何 App。加 --apply 执行复通）"
fi