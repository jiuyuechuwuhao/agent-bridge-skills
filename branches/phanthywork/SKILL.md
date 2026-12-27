---
name: phanthywork-bridge
description: Agent Bridge 分支·PhanthyWork——终端直打 APP 会话派单、读会话、二次回报。当提到 PhanthyWork 派单时使用。
---
# Agent Bridge · PhanthyWork（2026-12-19 四项全绿定版）
模式：Tauri APP + 本地 sidecar API/WS。优先终端直打 APP 对话，不走前端 Computer Use（最差兜底），不用 CLI run（独立会话 APP 不可见、会挂）。
本体：~/.agents/skills/agent-bridge/branches/phanthywork/（SKILL.md + phanthywork_bridge.py）
端口：动态读 claude-si 进程 LISTEN 首个（实测 64873，勿写死）。空间 `<PROJECT_SPACE>` id `<conversation-id>`，目录 `Obsidian/.../<PROJECT_SPACE>`。指定会话 `<session-id>`。
命令：python3 phanthywork_bridge.py status|sessions|read -s <sid>|send -s <sid> "正文"|new <workDir> <spaceId>|selftest
派单：WS /ws/<sid> 发 user_message{content,clientMessageId}，ack accepted=true 才算送达。新建会话先 PUT /api/models/current {modelId:phanthy/Phai-A1} 再 send，否则 MODEL_UNAVAILABLE。会话 ID 界面不显示，sessions 命令取。
回报：派单写明让其用 ~/.npm-global/bin/lark-cli im +messages-send --chat-id <FEISHU_CHAT_ID> 按回报目的地菜单选定项回报（默认中控站 muse_bridge，命令与 thread 由派单写明）；验收认目标对话实际收到，不认自报。
教训：①没实测不许说建好/跑通，四项（空间新建/指定派单/读取/对方二次回报）全绿才入册；②CLI≠APP 通道，先判模式再选同类分支转化（OpenCode 系）；③新会话无模型是入口问题，补模型选择不拆闸。
引导式派单（2026-12-19 用户 亲定，常态固定）：PhanthyWork 支持引导式，桥 send 默认带 deliveryMode=steer，消息直接插入当前任务，不进待发队列；会话空闲无当前任务时 steer 会被拒，桥自动改普通轮次重发。以后派单默认就是引导式，不再手动切换。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
