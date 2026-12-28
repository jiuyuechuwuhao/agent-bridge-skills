# Agent Bridge Skills

[English](./README.md) | [简体中文](./README.zh-CN.md)

![Version](https://img.shields.io/badge/version-v1.0.2-blue)
![Branches](https://img.shields.io/badge/branches-22%20dirs-brightgreen)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Python%203%20%7C%20Node.js-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

**覆盖 22 个分支目录的多智能体直连协作工具集：把任务精准投递到指定对话、回读答复，并通过可配置的回报方式完成闭环。**

---

## 快速开始

1. 将本仓库克隆到本地技能目录：
   ```bash
   git clone <仓库地址> ~/.agents/skills/agent-bridge
   ```
2. 在本地配置文件 `local-config.md` 或 shell 环境变量中填入你自己的参数，例如 `AGENT_BRIDGE_FEISHU_CHAT_ID` 与浏览器 profile 路径。真实 ID 与凭据不要提交进 git。
3. 在 `branches/<分支名>/` 中选择一个已安装并登录的 Agent 分支，先阅读该分支下的 `SKILL.md`。
4. 先运行一次只读状态检查确认通道可达。以 `claude-code` 为例：
   ```bash
   python3 ~/.agents/skills/agent-bridge/branches/claude-code/claude_code_bridge.py status
   ```
5. 参考 `examples/dispatch-template.md` 写好任务说明与回报目的地，发出第一单后回读目标对话确认送达。

---

## 可选配合工具

Agent Bridge Skills **可独立使用**，不强制绑定任何套件。需要扩展能力时，可以按需搭配两类工具：

- **OmniBridge MCP**，可选：独立 MCP 服务，给没有本地工具的云端 Agent 提供文件读写、终端命令与本地技能调用能力，需在客户端单独安装配置。
- **Agent Desktop**，可选：通过系统无障碍树读取并操作桌面应用界面元素，在 CLI 或 CDP 通道不可用时作为兜底，并辅助检查窗口状态。

![Agent Bridge Skills 架构图](./assets/architecture.svg)

---

## 弹性中控示例

中控角色不固定，22 个分支中的任一可用 Agent 都可以负责派单、协调或核验。下面是两个代表性用法，并非唯一方案或绑定关系：

- **Hermes 飞书终端**：通过飞书在电脑和手机间协同，支持云文档、图片与视频在线审阅。云端托管减少了文件在多台设备间反复拷贝，但在手机端播放视频或看图仍会产生流量。
- **Muse 云端控制台**：通过云端与移动端同步会话上下文，支持并行跟进多条执行线。

---

## 五大核心功能

1. **在指定项目空间新建与删除对话**：在目标工作区新建会话；删除会话能力视具体分支的接口或存储支持而定。
2. **向指定对话派单**：直接投递到目标会话 ID 或线程 ID，送达以目标对话回读命中为准。
3. **读取指定对话**：从本地会话日志、接口或浏览器 DOM 读取消息与状态。
4. **起草只插不发**，可选：需要人工先确认时，将文本填入输入框而不直接发送。
5. **向可配置目的地回报**：要求执行方把开始与结尾回报发送到你指定的目的地，例如飞书对话或 Muse 线程。

---

## 分支通道优先级与分类

下方分支按**主通道**归类。部分分支采用混合通道，已在表格中单独注明。

1. **一级，官方 CLI、本地 RPC 与 Gateway API**：结构化协议，适合脚本化调度，优先选用。
2. **二级，CDP 协议直连**：通过可配置调试端口连接桌面应用或独立浏览器 profile，支持 DOM 回读。
3. **三级，UI 兜底**：在直连通道不可用或被弹窗阻塞时，使用无障碍树检查与前端操作兜底。

![通道优先级与五大核心功能](./assets/technical-roadmap.svg)

---

## 22 个分支目录盘点

本仓库共包含 22 个分支目录，其中 21 个为在用或通用分支，1 个为历史弃用条目，保留用于参考。

状态定义：
- **已验收**：已完成核心流程端到端实测。
- **就绪**：桥脚本与文档已备好，正式派单前请先在本地自测。
- **需本地自备**：公开仓库不包含其独立本体，需在本地准备后接入。
- **已弃用**：仅作历史参考，建议使用替代分支。

### 云端网页专用 Chrome，共 4 个目录

| 分支 | 主通道 | 混合通道与说明 | 状态 |
|---|---|---|---|
| `muse` | CDP，独立 profile | 云端中控示例，调试端口可配置 | 就绪 |
| `aws-web` | CDP，独立 profile | 可选搭配 OmniBridge OAuth，独立网页账号 | 已验收 |
| `gemini-web` | CDP，独立 profile | 可选挂载本地工具 MCP | 已验收 |
| `chatgpt-web` | CDP，独立 profile | 可选原生 MCP 连接器 | 已验收 |

### 桌面客户端 CDP，共 10 个目录

| 分支 | 主通道 | 混合通道与说明 | 状态 |
|---|---|---|---|
| `codex` | CDP，可配置端口 | 混合本地 rollout 与 SQLite 项目归属校验 | 就绪 |
| `workbuddy` | CDP，可配置端口 | 混合 ACP 与项目空间定位 | 就绪 |
| `workbuddy-ai` | CDP，可配置端口 | 国际版桌面客户端 | 就绪 |
| `grok-bot` | CDP，可配置端口 | 混合本地 blob 只读回读 | 就绪 |
| `aws-quick` | CDP，可配置端口 | 混合可选独立版 MCP | 就绪 |
| `minimax` | CDP，可配置端口 | 动态端口探测与忙闲检测 | 就绪 |
| `qoder-cn` | CDP，可配置端口 | 混合本地会话日志回读 | 就绪 |
| `trae-cn` | CDP，可配置端口 | 混合结构化事件日志，本地库已加密 | 就绪 |
| `doubao-work` | CDP，可配置端口 | 项目空间定位与 DOM 回读 | 就绪 |
| `zcode` | CDP 渲染进程注入 | 已实体化随仓分发，支持动态端口探测 | 就绪 |

### 官方 CLI、本地 RPC 与 Gateway API，共 8 个目录

| 分支 | 主通道 | 混合通道与说明 | 状态 |
|---|---|---|---|
| `claude-code` | 官方 CLI | 混合本地 JSONL 会话回读 | 就绪 |
| `cursor-cli` | 官方 `cursor-agent` | 本地注册表记录终端会话 | 就绪 |
| `kimi-code` | 官方 CLI | 混合桌面端共享会话库 | 就绪 |
| `opencode` | 后台 CLI | 混合 CDP，长任务建议显式指定模型 | 就绪 |
| `antigravity` | 本地 App RPC | 动态端口探测，支持删除会话 | 已验收 |
| `antigravity-ide` | IDE 接口 | 历史条目，已被 `antigravity` 替代 | 已弃用 |
| `kiro-crew` | 本地 HTTP API | 通过环境变量注入令牌，支持引导插入 | 就绪 |
| `phanthywork` | 本地 sidecar API 与 WS | 动态读取端口，默认引导式派单 | 已验收 |

欢迎使用者反馈问题或提交建议。如果你在使用中遇到兼容问题，或者希望补齐新的 Agent 分支，欢迎提 Issue 或 PR 一起完善。

---

## 示例工作流与模式对比

下图展示基于 Agent Bridge Skills 组装的一种**示例工作流**。定时巡查、审批闸门与移动端通知属于使用者按需搭建的编排方式，并非仓库内置的托管服务。

![示例工作流与模式对比](./assets/workflow.svg)

只向目标对话传入当前任务说明与相关上下文切片，有助于避免无关历史混入并减少冗余上下文消耗。

| 维度 | 直连桥模式 | 共享群聊模式 |
|---|---|---|
| 消息路由 | 定向投递至指定会话 ID | 群内全员可见的广播模式 |
| 上下文范围 | 按任务携带精简交底与必要片段 | 共享历史随每轮发言持续增长 |
| 适用场景 | 权责清晰的独立任务执行 | 开放式讨论与头脑风暴 |
| 核验方式 | 目标对话回读与结构化回报 | 依赖群聊可见性，无单线程回读 |

---

## 参与维护与本地同步

维护本地副本并同步到公开仓库的贡献者，可使用仓库内置同步脚本。脚本会在提交前执行隐私标识检查，再拉取远端变基并推送：

```bash
bash scripts/sync-github.sh "提交说明"
bash scripts/sync-github.sh --check
```

如果 `git pull --rebase` 发现冲突，脚本会立刻中止推送，不会强推覆盖。解决冲突后执行 `git add <文件> && git rebase --continue && git push origin main`，或使用 `git rebase --abort` 回退本次变基。

---

## 版本与安全

- 当前版本：**`v1.0.2`**
- 桥脚本具备本机命令执行与文件读写能力，请仅在你信任的本机与 Agent 上使用。
- 严禁将密钥、令牌、Cookie 或个人隐私标识提交进公开仓库。
- 涉及删除、外发或付费等不可逆操作时，应先由使用者明确确认。

## 许可证

MIT 许可证，详见 [LICENSE](./LICENSE)。
