# Agent Bridge Skills 发布清单

审计日期：2026-12-28。发布版本：`v1.0.2`。`branches/zcode` 已从软链转为实体目录随仓分发。

全文件与外部软链共 172 项，拟发布 103 个，排除 69 项。

## 分类口径

- 拟发布：双语 README、可视化图表、技能文档、22 分支实体桥脚本（含 `branches/zcode`）、一键同步脚本、示例与模板、许可证与本清单。真实标识已参数化或占位符化。
- 排除：本地状态、验收证据、字节码缓存、历史备份、本地配置、真实会话注册表、OmniBridge 外部本机软链、零字节杂文件。
- 排除规则已写入 `.gitignore`，拟发布集按同一口径生成。
- 飞书对话 id、会话 id、本地项目空间经环境变量或 `local-config.md` 注入，实际值只存本地。

## 拟发布清单

- `.gitignore`
- `LICENSE`
- `README.md`
- `README.zh-CN.md`
- `RELEASE-MANIFEST.md`
- `SKILL.md`
- `agent-bridge-branch-building/SKILL.md`
- `agent-bridge-grok-bot-lessons/SKILL.md`
- `assets/architecture.svg`
- `assets/technical-roadmap.svg`
- `assets/workflow.svg`
- `branches/antigravity/SKILL.md`
- `branches/antigravity/antigravity_bridge.py`
- `branches/antigravity-ide/SKILL.md`
- `branches/antigravity-ide/antigravity_bridge.py`
- `branches/aws-quick/SKILL.md`
- `branches/aws-quick/aws_quick_deliver.mjs`
- `branches/aws-quick/aws_quick_health.sh`
- `branches/aws-quick/aws_quick_read_chat.mjs`
- `branches/aws-quick/aws_quick_relaunch.sh`
- `branches/aws-quick/aws_quick_relay_watch.sh`
- `branches/aws-quick/conversations.example.json`
- `branches/aws-quick/omnibridge-mcp.example.json`
- `branches/aws-web/SKILL.md`
- `branches/aws-web/deliver.py`
- `branches/aws-web/health.sh`
- `branches/aws-web/launch.sh`
- `branches/aws-web/ops.py`
- `branches/aws-web/read.py`
- `branches/chatgpt-web/SKILL.md`
- `branches/chatgpt-web/chatgpt_web_bridge.py`
- `branches/claude-code/SKILL.md`
- `branches/claude-code/claude_code_bridge.py`
- `branches/codex/SKILL.md`
- `branches/codex/codex-notify-hook.py`
- `branches/codex/codex_appserver_client.py`
- `branches/codex/codex_bridge.py`
- `branches/codex/codex_composer_rescue.mjs`
- `branches/cursor-cli/SKILL.md`
- `branches/cursor-cli/cursor_cli_bridge.py`
- `branches/doubao-work/SKILL.md`
- `branches/doubao-work/doubao_work_bridge.py`
- `branches/doubao-work/probe_dom.py`
- `branches/gemini-web/SKILL.md`
- `branches/gemini-web/gemini_web_bridge.py`
- `branches/grok-bot/SKILL.md`
- `branches/grok-bot/scripts/grokbot_cdp.py`
- `branches/grok-bot/scripts/grokbot_deliver.sh`
- `branches/grok-bot/scripts/grokbot_read.py`
- `branches/grok-bot/scripts/grokbot_send.sh`
- `branches/kimi-code/SKILL.md`
- `branches/kimi-code/kimi_code_bridge.py`
- `branches/kiro-crew/SKILL.md`
- `branches/kiro-crew/kiro_crew_bridge.py`
- `branches/minimax/SKILL.md`
- `branches/minimax/minimax_bridge.py`
- `branches/minimax/minimax_guard.py`
- `branches/minimax/test_minimax_bridge_send.py`
- `branches/muse/SKILL.md`
- `branches/muse/muse_bridge.py`
- `branches/opencode/SKILL.md`
- `branches/opencode/opencode_bridge.py`
- `branches/opencode/probe_dom.py`
- `branches/phanthywork/SKILL.md`
- `branches/phanthywork/phanthywork_bridge.py`
- `branches/qoder-cn/SKILL.md`
- `branches/qoder-cn/qoder_cn_bridge.py`
- `branches/trae-cn/SKILL.md`
- `branches/trae-cn/probe_dom.py`
- `branches/trae-cn/trae_cn_bridge.py`
- `branches/workbuddy/SKILL.md`
- `branches/workbuddy/workbuddy_acp.py`
- `branches/workbuddy/workbuddy_bridge.py`
- `branches/workbuddy/workbuddy_cdp.py`
- `branches/workbuddy/workbuddy_deliver.mjs`
- `branches/workbuddy/workbuddy_dispatch.py`
- `branches/workbuddy/workbuddy_open_session.py`
- `branches/workbuddy-ai/SKILL.md`
- `branches/workbuddy-ai/workbuddy_ai_bridge.py`
- `branches/workbuddy-ai/workbuddy_deliver.mjs`
- `branches/zcode/SKILL.md`
- `branches/zcode/scripts/zcode-bridge.py`
- `branches/zcode/scripts/zcode-sentinel.py`
- `branches/zcode/scripts/zcode_cdp.py`
- `branches/zcode/scripts/zcode_cdp_dispatch.py`
- `examples/dispatch-template.md`
- `gemini-web-pitfalls/SKILL.md`
- `references/onboarding-pack.md`
- `references/playbook-full.md`
- `references/workbuddy-session-jsonl.md`
- `scripts/agent-bridge-notify.py`
- `scripts/bridge-check.py`
- `scripts/bridge-watch.py`
- `scripts/bring-up-cdp.sh`
- `scripts/channel-probe.py`
- `scripts/claude-desktop-skills-bridge.py`
- `scripts/cruise-patrol.sh`
- `scripts/deliver-probe.py`
- `scripts/patrol.py`
- `scripts/preflight.py`
- `scripts/sync-github.sh`
- `tiers.json`
- `总纲_分支职能与五步验收.md`

## 排除清单

### Python 字节码缓存，共 33 项

- `branches/antigravity/__pycache__/antigravity_bridge.cpython-313.pyc`
- `branches/antigravity/__pycache__/antigravity_bridge.cpython-314.pyc`
- `branches/chatgpt-web/__pycache__/chatgpt_web_bridge.cpython-314.pyc`
- `branches/codex/__pycache__/codex_bridge.cpython-313.pyc`
- `branches/codex/__pycache__/codex_bridge.cpython-314.pyc`
- `branches/doubao-work/__pycache__/doubao_work_bridge.cpython-313.pyc`
- `branches/doubao-work/__pycache__/doubao_work_bridge.cpython-314.pyc`
- `branches/gemini-web/__pycache__/gemini_web_bridge.cpython-314.pyc`
- `branches/grok-bot/scripts/__pycache__/grokbot_cdp.cpython-313.pyc`
- `branches/kimi-code/__pycache__/kimi_code_bridge.cpython-313.pyc`
- `branches/kiro-crew/__pycache__/kiro_crew_bridge.cpython-313.pyc`
- `branches/kiro-crew/__pycache__/kiro_crew_bridge.cpython-314.pyc`
- `branches/minimax/__pycache__/minimax_bridge.cpython-313.pyc`
- `branches/minimax/__pycache__/minimax_bridge.cpython-314.pyc`
- `branches/muse/__pycache__/muse_bridge.cpython-313.pyc`
- `branches/muse/__pycache__/muse_bridge.cpython-314.pyc`
- `branches/opencode/__pycache__/opencode_bridge.cpython-314.pyc`
- `branches/qoder-cn/__pycache__/qoder_cn_bridge.cpython-313.pyc`
- `branches/qoder-cn/__pycache__/qoder_cn_bridge.cpython-314.pyc`
- `branches/trae-cn/__pycache__/trae_cn_bridge.cpython-313.pyc`
- `branches/trae-cn/__pycache__/trae_cn_bridge.cpython-314.pyc`
- `branches/workbuddy/__pycache__/workbuddy_acp.cpython-313.pyc`
- `branches/workbuddy/__pycache__/workbuddy_bridge.cpython-313.pyc`
- `branches/workbuddy/__pycache__/workbuddy_cdp.cpython-313.pyc`
- `branches/workbuddy/__pycache__/workbuddy_dispatch.cpython-313.pyc`
- `branches/workbuddy/__pycache__/workbuddy_dispatch.cpython-314.pyc`
- `branches/workbuddy/__pycache__/workbuddy_dispatch.cpython-315.pyc`
- `branches/workbuddy/__pycache__/workbuddy_open_session.cpython-313.pyc`
- `branches/workbuddy/__pycache__/workbuddy_open_session.cpython-314.pyc`
- `branches/zcode/scripts/__pycache__/zcode-bridge.cpython-313.pyc`
- `branches/zcode/scripts/__pycache__/zcode-sentinel.cpython-313.pyc`
- `branches/zcode/scripts/__pycache__/zcode_cdp.cpython-313.pyc`
- `branches/zcode/scripts/__pycache__/zcode_cdp_dispatch.cpython-313.pyc`

### 历史备份文件，共 13 项

- `branches/antigravity/antigravity_bridge.py.bak-20261219_012424`
- `branches/antigravity/antigravity_bridge.py.bak-20261221-nomodel`
- `branches/antigravity/antigravity_bridge.py.bak-20261228-spawnfix`
- `branches/codex/SKILL.md.bak-20261227-122633-project-gate`
- `branches/codex/codex_bridge.py.bak-20261227-122633-project-gate`
- `branches/codex/codex_bridge.py.bak-20261227-threadid-gate`
- `branches/gemini-web/SKILL.md.bak-20261226_1913`
- `branches/gemini-web/gemini_web_bridge.py.bak-20261221`
- `branches/muse/SKILL.md.bak-20261226_1913`
- `branches/opencode/opencode_bridge.py.bak-20261221`
- `branches/opencode/opencode_bridge.py.bak-20261227-modelwarn`
- `references/onboarding-pack.md.bak-20261226_175747`
- `总纲_分支职能与五步验收.md.bak-20261226_175747`

### 本地会话注册表，共 1 项

- `branches/aws-quick/conversations.json`

### 本地 MCP 配置，共 1 项

- `branches/aws-quick/omnibridge-mcp.json`

### 外部本机软链（OmniBridge 本体），共 3 项

- `branches/aws-quick/native.mjs`
- `branches/aws-quick/omnibridge.mjs`
- `branches/muse/omnibridge`

### 本地验收证据，共 11 项

- `branches/claude-code/evidence/README.md`
- `branches/claude-code/evidence/_superseded/fixture_exam_52of52.txt`
- `branches/claude-code/evidence/_superseded/fixture_exam_from_branch.txt`
- `branches/claude-code/evidence/acceptance_deliver.txt`
- `branches/claude-code/evidence/acceptance_new.txt`
- `branches/claude-code/evidence/acceptance_read_jsonl.txt`
- `branches/claude-code/evidence/acceptance_selftest.txt`
- `branches/claude-code/evidence/acceptance_send.txt`
- `branches/claude-code/evidence/acceptance_send_readback.txt`
- `branches/claude-code/evidence/fixture_exam.py`
- `branches/claude-code/evidence/fixture_exam_53of53.txt`

### 零字节杂文件，共 2 项

- `branches/codex/400`
- `branches/codex/55%`

### 本地运行状态、台账与日志，共 4 项

- `data/archive/task-ledger-2026-10.json`
- `data/patrol-state.json`
- `data/patrol.log`
- `data/task-ledger.json`

### 本地配置，共 1 项

- `local-config.md`

## 发布前残留复查口径

- 拟发布集内查本机用户名、邮箱、飞书对话/消息 ID 真实值、真实会话 UUID/前缀、本地项目代号、个人绝对路径、密钥令牌，目标为零命中。
- 本地配置、真实注册表与 OmniBridge 外部软链只留在本机，公开仓库只放通用占位与 example 文件。
- 一键同步脚本 `scripts/sync-github.sh` 在每次推送前自动复跑隐私预检。
