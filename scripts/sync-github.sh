#!/usr/bin/env bash
# 一键同步 Agent Bridge 本地真源到 GitHub 公开仓库
# 用法:
#   bash ~/.agents/skills/agent-bridge/scripts/sync-github.sh ["提交说明"]
#   bash ~/.agents/skills/agent-bridge/scripts/sync-github.sh --check   # 仅跑隐私检查，不提交不推送
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

CHECK_ONLY=0
if [[ "${1:-}" == "--check" ]]; then
  CHECK_ONLY=1
  MSG=""
else
  MSG="${1:-sync: $(date '+%Y-%m-%d %H:%M:%S')}"
fi

if [[ ! -d .git ]]; then
  echo "✗ 当前目录尚未初始化 git: $REPO_DIR" >&2
  exit 1
fi

# 1. 隐私与凭据零命中预检（只扫描 git 拟跟踪/已跟踪文件，忽略 local-config 等排除项）
python3 - <<'PYEOF'
import re, subprocess, sys
from pathlib import Path

files = subprocess.check_output(
    ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
    text=True
).splitlines()

patterns = {
    "personal_path": re.compile(r"/Users/[a-zA-Z0-9._-]+|iCloud~md~obsidian"),
    "feishu_real_id": re.compile(r"\b(?:oc|ou|om)_[0-9a-fA-F]{12,}\b"),
    "real_ses_id": re.compile(r"\bses_[0-9a-zA-Z]{16,}\b"),
    "real_mem_id": re.compile(r"\bmem_[0-9a-fA-F]{8,}\b"),
    "secret_token": re.compile(r"(?:ghp_[0-9a-zA-Z]{20,}|gho_[0-9a-zA-Z]{20,}|github_pat_[0-9a-zA-Z_]{20,}|sk-[a-zA-Z0-9]{20,}|xox[baprs]-[a-zA-Z0-9-]+|BEGIN\s+(?:RSA|OPENSSH|EC)?\s*PRIVATE\s+KEY)"),
    "known_private_env": re.compile(r"jiuyuechuwuhao|591136253|科研与教学|影视创作与软件开发|DSH插件设计|包公IP|项目短剧agent全栈技术路线图审查|6b2f181d|91af2e7f|748ddeb0|01a29cde-f9c2-7742-ab34-0401cfafd9a8"),
}

hits = []
for rel in sorted(set(files)):
    p = Path(rel)
    if not p.is_file() or p.is_symlink():
        continue
    if rel == "scripts/sync-github.sh":
        continue
    try:
        txt = p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        continue
    for lineno, line in enumerate(txt.splitlines(), 1):
        for name, rx in patterns.items():
            m = rx.findall(line)
            if m:
                hits.append(f"  [{name}] {rel}:{lineno} -> {m}")

if hits:
    print("✗ 隐私/凭据预检未通过，已拦截推送：", file=sys.stderr)
    for h in hits[:40]:
        print(h, file=sys.stderr)
    sys.exit(2)

print(f"✓ 隐私预检通过：已扫描 {len(files)} 个拟发布文件，零命中。")
PYEOF

if [[ "$CHECK_ONLY" -eq 1 ]]; then
  exit 0
fi

# 2. 暂存与提交
git add -A
if git diff --cached --quiet; then
  echo "• 工作区无新增改动，跳过提交，直接检查远程同步。"
else
  git commit -m "$MSG"
fi

# 3. 推送前先 rebase 远程最新提交（有冲突则中止并提示手工处理）
BRANCH="$(git branch --show-current)"
if git remote get-url origin >/dev/null 2>&1; then
  export GIT_TERMINAL_PROMPT=0
  ASKPASS_TMP=""
  cleanup_askpass() { [[ -n "$ASKPASS_TMP" && -f "$ASKPASS_TMP" ]] && rm -f "$ASKPASS_TMP" || true; }
  trap cleanup_askpass EXIT
  if command -v gh >/dev/null 2>&1; then
    GH_TOK="$(env -u GH_TOKEN -u GITHUB_TOKEN gh auth token 2>/dev/null || true)"
    if [[ -n "$GH_TOK" ]]; then
      ASKPASS_TMP="$(mktemp)"
      chmod 700 "$ASKPASS_TMP"
      cat > "$ASKPASS_TMP" <<'APEOF'
#!/usr/bin/env bash
case "$1" in
  *Username*) printf '%s\n' "x-access-token" ;;
  *Password*) printf '%s\n' "$__SYNC_GH_TOK" ;;
  *) printf '\n' ;;
esac
APEOF
      export __SYNC_GH_TOK="$GH_TOK"
      export GIT_ASKPASS="$ASKPASS_TMP"
    fi
  fi
  echo "• 拉取远程 origin/$BRANCH 并变基对齐..."
  if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null 2>&1; then
    if ! git pull --rebase origin "$BRANCH"; then
      echo "✗ 检测到冲突，已停止推送。请查看冲突文件解决后执行：" >&2
      echo "  git add <已解决文件> && git rebase --continue && git push origin $BRANCH" >&2
      echo "  或放弃本次同步变基：git rebase --abort" >&2
      exit 3
    fi
  fi
  echo "• 推送到 origin/$BRANCH..."
  git push -u origin "$BRANCH"
  echo "✓ 同步完成：$(git rev-parse --short HEAD) -> origin/$BRANCH"
else
  echo "✗ 未配置 origin 远程仓库，请先运行 git remote add origin <仓库URL>" >&2
  exit 4
fi
