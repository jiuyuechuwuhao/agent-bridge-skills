# Agent Bridge

多智能体直连总线：一套把任务派给不同 AI Agent（桌面 App、CLI、网页版聊天）、读回对话、并要求其回报到指定目的地的技能与桥脚本集合。

> English summary: Agent Bridge is a skill + bridge-script toolkit for dispatching tasks to multiple AI agents (desktop apps, CLIs, web chats), reading their conversations back, and requiring structured reports to a chosen destination. Roles (dispatcher / coordinator / verifier) are variables, not fixed to any one agent. Each branch must pass a five-step acceptance: create conversation, dispatch to a specified conversation, read it back, draft without sending, and report back.

## 架构

- **派单**：经各分支已验证通道（官方 CLI / 本地会话库优先，其次 CDP，最后 UI 自动化）把任务投进指定对话，送达以回读正文为准。
- **回报**：执行方按派单选定的「回报目的地菜单」回报，默认回报到派单所在的对话（中控站），也可指定飞书对话或另一指定对话；只在自己界面回话不算回报。
- **角色变量**：派单方 / 协调席 / 核验席由当期分工指定，任何一席都可承担，不固定为某个 Agent。
- **分支模型**：每个 Agent 一个分支目录（`branches/<name>/SKILL.md` + 桥脚本），写明投递方式、验收记录与已知坑。
- **五步验收**：指定项目空间内新建对话与删除对话（含指定对话删除） → 指定具体对话 ID 派单 → 读取具体对话 → 起草只插不发（可选） → 回报到飞书或 Muse 指定对话。必验项全绿才算分支打通。

## 快速开始

1. 把本目录放到你的技能目录，例如 `~/.agents/skills/agent-bridge/`。
2. 选一个你已安装并登录的 Agent 分支，读它的 `branches/<name>/SKILL.md`。
3. 按分支说明配置本机参数（见下），先跑 status/health 类只读命令确认通道活着。
4. 用 `examples/dispatch-template.md` 组装第一张派单，写明回报目的地与命令。
5. 派单后回读目标对话确认送达；收到回报后按五步判据验收。

## 配置

文中出现的路径、端口、ID 都是**可配置默认值**，部署时填你自己的：

| 配置项 | 说明 | 示例 |
|---|---|---|
| 技能本体路径 | 本目录位置 | `~/.agents/skills/agent-bridge/` |
| 缓存/profile 目录 | 各网页分支的专用浏览器 profile | `~/.cache/agent-bridge/<branch>-chrome` |
| CDP 端口 | 每分支一个独立端口，避免冲突 | 见各分支 SKILL，冲突就换端口 |
| `AGENT_BRIDGE_FEISHU_CHAT_ID` | 选飞书回报时填你的飞书对话 id，经环境变量注入 | 在 shell 配置里 export，真实值勿提交到公开仓库 |
| `<conversation-id>` | 指定对话派单/回报的会话 id | 派单时填 |
| 回报目的地 | 从主 SKILL 菜单选一处 | 默认中控站（派单对话） |

本地实际路径与文档默认值不一致时，以配置为准，不要改脚本逻辑去迁就文档。

## 安全边界

- 桥脚本能在本机执行命令、读写文件：只在你自己的机器、你信任的 Agent 上使用。
- 密钥、令牌、验证码不进派单正文、不进仓库；登录由用户手动完成，桥不代登。
- 派单写明允许改动的范围；删除、对外发送、付费等不可逆动作须用户明确批准。
- 公开仓库前复查：真实 chat_id、用户名、绝对路径、会话 ID 一律占位符化（见 .gitignore 与发布检查）。

## 目录

- `SKILL.md` 主技能：总则、派单流程、回报目的地菜单、五步验收
- `总纲_分支职能与五步验收.md` 分支职能与验收规范
- `branches/` 各 Agent 分支
- `examples/dispatch-template.md` 通用派单模板
- `references/` 历史 playbook（通用化教训汇编）
- `RELEASE-MANIFEST.md` 发布与排除清单，`LICENSE` 为 MIT 许可证
- `scripts/sync-github.sh` 本地真源一键同步 GitHub 脚本（含隐私预检与变基冲突保护）

## 本地真源与公开仓库同步机制

- **公开仓库**：通过本地 `git remote get-url origin` 查看（默认模板 `https://github.com/<owner>/agent-bridge-skills`）
- **关系**：`~/.agents/skills/agent-bridge/` 是本地真源，GitHub 公开仓库只追踪拟发布集；`local-config.md`、`data/`、`**/evidence/`、真实注册表、`*.bak*`、`__pycache__/` 以及指向本机外部目录的软链（如 `omnibridge`、`zcode`）均在 `.gitignore` 中排除，只留在本机运行。
- **本地运行不受发布影响**：本机实例端口、已登录 Chrome profile 路径、飞书对话 ID、会话 ID 等继续通过 `local-config.md` 与环境变量回填，发布与同步不改动本地配置与外部软链。
- **一键同步命令**：
  ```bash
  bash ~/.agents/skills/agent-bridge/scripts/sync-github.sh "更新说明"
  ```
- **仅隐私检查（不提交不推送）**：
  ```bash
  bash ~/.agents/skills/agent-bridge/scripts/sync-github.sh --check
  ```
- **日常更新流程**：在本地修改技能文档或桥脚本 → 运行一键同步脚本 → 脚本自动执行隐私与凭据零命中预检 → 暂存并提交 → `git pull --rebase origin main` 对齐远端 → 推送至 `origin main`。
- **冲突处理口径**：若远端有分叉且 `pull --rebase` 检测到冲突，脚本立即中止推送并保持工作区可见；按提示手工解决冲突后执行 `git add <已解决文件> && git rebase --continue && git push origin main`，或运行 `git rebase --abort` 回退本次同步。

## License

MIT，见 LICENSE 文件。
