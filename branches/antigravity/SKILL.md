---
name: antigravity
description: Agent Bridge 分支·Antigravity.app 桌面版（IDE 版已弃用）。RPC 直连：指定项目空间新建对话、指定对话派单、读对话、删会话；回报按菜单选定项执行二次回报。
---

# Antigravity 桥（蒸馏版 2026-12-19）

本体：`~/.agents/skills/agent-bridge/branches/antigravity/antigravity_bridge.py`
通道：Antigravity.app 本地 RPC，端口按进程 lsof 动态探测、不写死，天然防撞。只认 Antigravity.app，不认 Antigravity IDE.app。

## 现役对话（用户 2026-12-19 定版，后续直接打进此对话）

- 项目空间：`<PROJECT_SPACE>`（projectId `<conversation-id>`）
- 对话 id：`<conversation-id>`

## 五项职能·具体方法

一、在指定项目空间内新建对话（spawn）：
`python3 antigravity_bridge.py spawn "<派单正文>" "<项目文件夹绝对路径>"`
参数顺序正文在前、target 在后（项目 id/项目名/文件夹路径均可，文件夹未注册自动建项目）。
送达判据：输出含项目空间校验 projectId/workspaces 命中＋steps 增长＋正文命中，三者齐才算。
禁无 target 裸 spawn——会回退 saved-default 落进别的空间（2026-12-19 事故：误落入非目标项目空间）。

二、指定对话派单（续聊）：
`python3 antigravity_bridge.py deliver <对话id> "<正文>"`
打进既有会话；送达判据同上（steps 增长＋正文命中），RPC 受理不算送达。
派单末尾写死「读完先回回执·回完不要停，直接继续执行」，防它只回执不开工。

三、读取对话：
`python3 antigravity_bridge.py progress <对话id>`（步数/状态/最后一段话）
`python3 antigravity_bridge.py traj`（全部会话列表）／`read <对话id>`（全文）
progress 尾段是 protobuf 解码，可能有乱码夹杂，关键信息以步数增长与产物文件为准。

四、起草只插不发：本通道无草稿模式（RPC 只有发送）。需要 用户 亲手发时，把正文落文件交 用户 在 App 内粘贴，不假装有草稿功能。

五、二次回报（按主 SKILL「回报目的地菜单」选定项，默认第 1 项中控站 `muse_bridge.py`；派单指定菜单第 2 项飞书时跑下例）：
`~/.npm-global/bin/lark-cli im +messages-send --as user --chat-id <FEISHU_CHAT_ID> --text "<抬头三件套＋正文>"`
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
抬头：【汇报方】Antigravity｜【汇报时间】date 实测｜【汇报事项】任务名（推进站点·关卡）。

## 监管铁律（施工任务）

- 自述零采信：每件交付独立复跑对账（diff＋退出码＋产物 SHA），不采信转述。
- 判据类改动重放真实产物树验后果，不只看机制绿。
- 汇报过度顺滑无异议＝危险信号，挑薄弱处对抗抽验。
- 单对话纪律：施工期一个正式任务会话，禁双会话并行。
- 删错会话：`delete <对话id>`，回读确认 trajectory/DB/brain 均消失才算真删。

## 已修缺陷（2026-12-19）

spawn CLI 参数错位：旧版取 _argv[1] 作正文、_argv[2] 作 target，target 被吞回退
saved-default，正文也错位。已改为 _argv[0]=正文、_argv[1]=target。

## 四步核验记录（2026-12-19 01:25–01:27，Muse 亲测）

| 步 | 结果 | 证据 |
|---|---|---|
| 一 指定空间新建 | ✅ | spawn 进 `<PROJECT_SPACE>`，projectId 校验命中，会话 `<conversation-id>` |
| 二 指定对话派单 | ✅ | steps 0→2 正文命中；错空间会话 `<wrong-conversation-id>` 已删除回读确认 |
| 三 读取对话 | ✅ | progress 18 步 RUNNING |
| 四 草稿只插不发 | — | 通道无此模式（可选步，如实标注） |
| 五 二次回报 | ✅ | 交付并回报，协调席验 SHA `<sha-prefix>` 对账通过 |

## 2.42 通道修复（2026-12-19 实测）
App 2.42 daemon hub 文件 httpsPort=0，RPC 改走 httpPort 明文 HTTP。桥已改：hub 接受 httpsPort=0 用 httpPort，_rpc/_rpc_path https 失败自动 http 兜底。实测 traj 122 条、deliver 指定对话 steps 增长正文命中。

## 模型解耦（2026-12-21 实测）
- 桥投递默认不带模型，跟随 APP UI 当前选择；偏好钉死文件已删。实测不带 cascadeConfig 投递成功 steps 增长正文命中。
- 需指定模型时显式 --model <名>；环境变量 ANTIGRAVITY_MODEL 亦可。禁止恢复默认带模型/偏好钉死。
- UI切模型后必须手动发一条消息，会话才记住新模型；只选不发，桥不带模型投递仍用会话旧模型（2026-12-21 用户实测）。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。

## spawn 稳定性修复（2026-12-28 实测）
- 新建会话必须带有效模型：spawn 自动解析，顺序为显式 --model、环境变量、持久化偏好、目录首个有额度模型；解析为空建会话前中止，不建空对话。旧内置默认键已失效，禁止回退。
- spawn 必须显式给项目空间，禁裸 spawn；正文疑似参数或过短拒绝建对话，防误触建空对话。
- 建后项目空间校验加投递回读，steps 增长正文命中才算接单。
