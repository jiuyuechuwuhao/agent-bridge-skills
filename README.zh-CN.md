# Agent Bridge Skills

[English](./README.md) | [简体中文](./README.zh-CN.md)

![Version](https://img.shields.io/badge/version-v1.0.0-blue)
![Branches](https://img.shields.io/badge/branches-22-brightgreen)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Python%203%20%7C%20Node.js-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

**一套多智能体直连协作总线：向 22 个 AI Agent 分支精准派单、回读对话，并通过二次回报闭环完成调度与验收。**

---

## 核心架构与三者协同

Agent Bridge Skills 与两个关键配合工具共同构成完整的中控工作流：

- **Agent Bridge Skills**：负责 Agent 之间的互联、派单、读取、起草与回报，覆盖桌面客户端、命令行与网页版对话。
- **OmniBridge MCP**：给没有本地工具的云端 Agent 补上本地手，支持读写本地文件、执行终端命令与调用本地技能，使云端中控能够真正落盘与核验产物。
- **Agent Desktop**：读取系统无障碍树，结构化呈现桌面应用界面元素并操作前端 UI。在终端或 CDP 直达不可用时充当兜底派单通道，同时承担界面状态核查，判定执行席位处于在干、干完、卡住、弹框或偏离五种状态中的哪一种。

三者关系清晰：桥负责互联派单与回报，OmniBridge 补本地执行能力，Agent Desktop 补前端界面可见与可操作能力，共同支撑可验证的中控闭环。

![Agent Bridge Skills 架构图](./assets/architecture.svg)

---

## 弹性中控机制

中控角色不固定、不唯一，22 个分支中的任一 Agent 都可以承担中控手职责，差异仅在于当期职能分工。派单方、协调席与核验席均按任务灵活指派。

两个典型中控代表各有优势：

- **Hermes 飞书终端模式**：依托飞书实现多端互联，手机有网即可同步查看与分配任务，使用门槛低。飞书云文档、图片与视频支持在线审批，处理大体量文件与审片非常方便。关于流量需要如实说明：云端托管减少了本地来回拷贝与传输负担，但在手机端直接播放视频或浏览图片时仍会产生正常移动流量，优势在于云端托管与多端在线审批。
- **Muse 云端中控模式**：典型云端中控，多端互应并提供手机 App。主对话、旁聊与记忆共享，同时可派分身并行跟进多路回报，降低错漏与断线风险。

---

## 五大核心功能

各分支统一对齐五项标准职能：

1. **指定项目空间新建与删除对话**：在指定工作区或项目空间内新建干净会话，并可删除误建会话，全程以回读核验为准。
2. **指定具体对话派单**：将任务精准投递到目标会话 ID 或线程 ID，送达以目标对话回读命中为准，不只看退出码。
3. **读取具体对话**：从本地会话库、接口或浏览器 DOM 读取用户消息、助手回复、工具调用与实时进度。
4. **起草只插不发**：将待审核正文插入输入框而不发送，支持回读与清空，便于人工确认后再发。
5. **回报到飞书或 Muse 指定对话**：要求执行方按二次回报机制报到派单选定的目的地。开始回报证明送达并已开工，结尾回报交代结论与产物路径。只在自己界面里回话不算回报。

---

## 分支原理分类与技术路线图

各分支通道原理不同，统一按三级优先级选择，优先直达、必要时兜底：

1. **一级，官方 CLI、本地 RPC 与 Gateway API**：结构化协议直连，稳定性最高，适合脚本化调度与回读。
2. **二级，CDP 协议直连**：通过独立调试端口连接桌面应用或网页版专用 Chrome 实例，不抢焦点，支持 DOM 回读。
3. **三级，Agent Desktop 与 Computer Use**：前端 UI 兜底方案，在无 CLI 或调试端口不可用、以及出现权限框或卡顿弹窗时介入操作与状态核查。

![技术路线与通道优先级图](./assets/technical-roadmap.svg)

---

## 22 分支完整盘点

### 云端网页版专用 Chrome，共 4 个分支

| 分支 | 通道原理 | 状态 | 说明 |
|---|---|---|---|
| `muse` | CDP 9333 与独立 profile | 可用 | 云端中控代表，支持手机 App 与记忆共享 |
| `aws-web` | CDP 9334 与 OmniBridge OAuth | 已验收 | 网页端独立账号，与桌面版 `aws-quick` 隔离 |
| `gemini-web` | CDP 9335 与 GemBridge MCP | 已验收 | 五步验收通过，支持本地工具挂载 |
| `chatgpt-web` | CDP 9336 与 OmniBridge MCP | 已验收 | 五步验收通过，原生 MCP 连接器可用 |

### 桌面客户端 CDP，共 10 个分支

| 分支 | 通道原理 | 状态 | 说明 |
|---|---|---|---|
| `codex` | CDP 9229 与 rollout SQLite | 可用 | 支持项目空间归属校验与精确线程定位 |
| `workbuddy` | CDP 9226 与 ACP | 可用 | 支持按空间派单与会话防串台守卫 |
| `workbuddy-ai` | CDP 9227 | 可用 | 国际版桌面客户端 |
| `grok-bot` | CDP 9239 与本地 blob 只读 | 可用 | 支持 DOM 注入与结构化会话读取 |
| `aws-quick` | CDP 与 OmniBridge MCP | 可用 | 桌面版客户端，配合独立版 MCP 使用 |
| `minimax` | CDP 动态端口 | 可用 | 支持忙闲前置检测与真实指针点击发送 |
| `qoder-cn` | CDP 9225 与会话日志 | 可用 | 常用可用，启动时需带 9225 调试端口 |
| `trae-cn` | CDP 与结构化事件日志 | 可用 | 常用可用，本地数据库加密，送达采用事件旁证链 |
| `doubao-work` | CDP 与页面状态 | 可用 | 支持项目空间定位与 DOM 回读 |
| `zcode` | CDP 渲染进程注入 | 可用 | 本地通过软链关联独立本体，未混入公开仓库 |

### 本地 CLI、RPC 与 Gateway API，共 8 个分支

| 分支 | 通道原理 | 状态 | 说明 |
|---|---|---|---|
| `claude-code` | 官方 CLI 与 JSONL | 可用 | 非交互续聊并直读会话日志 |
| `cursor-cli` | 官方 `cursor-agent` | 可用 | 终端优先通道，本地注册表跟踪会话 |
| `kimi-code` | 官方 CLI 与 App 共享会话库 | 可用 | 按工作区目录绑定空间 |
| `opencode` | 后台 CLI 与 CDP | 可用 | 长任务建议显式指定模型参数 |
| `antigravity` | 本地 App RPC | 已验收 | 动态端口探测，支持新建、派单、读取、删除 |
| `antigravity-ide` | IDE 接口 | 历史版 | 已由桌面版 `antigravity` 分支替代 |
| `kiro-crew` | Gateway HTTP API 5476 | 可用 | 环境变量注入令牌，支持引导式插入 |
| `phanthywork` | 本地 sidecar API 与 WS | 已验收 | 默认引导式派单，动态读取端口 |

### QoderCN 与 TraeCN 可用性说明

- **QoderCN**：明确可用。带调试端口 `9225` 启动后即可进行原子化注入发送与会话日志回读。
- **TraeCN**：明确可用。CDP 注入投递正常；由于本地 `database.db` 为加密库，无法直接读取明文聊天记录，验收与状态判定通过结构化日志事件与产物旁证链完成。

欢迎各位用户提出建议与反馈。如果在实际使用中遇到问题，或者希望增加目前缺少的 Agent 分支，欢迎提交 Issue 或 PR 一起补齐。

---

## 自动化工作流与拉群模式对比

![自动化工作流与拉群模式对比图](./assets/workflow.svg)

核心能力说明：

- **24 小时自动巡航**：后台轻量循环持续检查会话日志、文件更新与桌面界面状态，及时发现卡住、超时与弹框。
- **自动审批**：常规节点按规则自动放行，涉及红线与不可逆风险时立即升级交由 Owner 拍板。
- **自动执行**：从精准派单、开始回报到本机落盘核验与结尾回报全链闭环。
- **多端互联**：桌面端、云端控制台与手机端协同，随时随地派单与在线审批。
- **记忆按需调配节省 Token**：各席位只读取当前任务所需的精简交底与记忆片段，显著降低重复上下文消耗。

### 与传统拉群模式的区别

| 对比维度 | Agent Bridge 直连模式 | 传统拉群模式 |
|---|---|---|
| 消息路由 | 一对一点对点投递至指定会话 ID | 一条消息广播给群内所有 Agent |
| Token 消耗 | 按需读取任务片段与记忆，成本可控 | 反复重放全群历史，消耗快速膨胀 |
| 协作秩序 | 权责单一，几乎无串话与互扰 | 易抢话、误触发、上下文互相污染 |
| 可核验性 | 强制回读证据加二次回报检查点 | 难以精准确认哪一席真正收到与完成 |

---

## 本地真源与一键同步机制

- `~/.agents/skills/agent-bridge/` 是本地日常运行的唯一真源。
- `local-config.md`、`data/`、`**/evidence/`、`conversations.json`、`omnibridge-mcp.json`、历史备份、字节码缓存与外部本机软链如 `omnibridge` 与 `zcode` 均已由 `.gitignore` 排除，只留本地运行。
- 发布与同步不会改动本地配置、旧实例端口与已登录浏览器 profile，本地行为通过 `local-config.md` 与环境变量保持不变。
- 可通过 `git remote get-url origin` 查看当前远程公开仓库地址。

### 一键同步命令

```bash
# 日常一键同步：隐私预检、提交、拉取变基对齐、推送
bash ~/.agents/skills/agent-bridge/scripts/sync-github.sh "更新说明"

# 仅跑隐私与凭据零命中预检，不提交不推送
bash ~/.agents/skills/agent-bridge/scripts/sync-github.sh --check
```

若 `git pull --rebase` 遇到冲突，脚本会立即中止推送且不强推覆盖。手动解决冲突后执行 `git add <已解决文件> && git rebase --continue && git push origin main`，或运行 `git rebase --abort` 放弃本次同步变基。

---

## 版本与发布

- 当前正式版本：**`v1.0.0`**
- 文件发布与排除清单见 `RELEASE-MANIFEST.md`。
- 完整总则与验收规范见 `SKILL.md` 与 `总纲_分支职能与五步验收.md`。

## 安全边界

- 桥脚本具备本机命令执行与文件读写能力，请仅在你信任的本机与 Agent 上使用。
- 密钥、令牌、Cookie 与个人隐私标识严禁写入派单正文与公开仓库。
- 删除、对外发送与付费等不可逆动作须经 Owner 明确批准。

## 许可证

MIT 许可证，详见 [LICENSE](./LICENSE)。
