---
name: agent-bridge-antigravity-ide
description: Antigravity IDE 分支：读它的会话、向它投递消息（官方 API）。
version: 0.1.0
author: <your-username>
license: MIT
metadata:
  coordinator:
    tags: [antigravity, agent-coordination, agentapi, bridge-branch]
    related_skills: [agent-bridge, zcode-bridge]
---

# ⛔ 已弃用（2026-10-18 · 用户 裁决）

> 本分支对接 Antigravity IDE.app。因 spawn 会话 UI 不可见等结构性问题，用户 裁决
> **整体转 APP 通道**：改用 `branches/antigravity/`（对接 Antigravity.app，三关验收已过）。
> 本目录代码留存一个版本期防回滚，**勿再经此派单**。

---

# antigravity-ide（旧 · Antigravity IDE 分支）

## When to Use（何时用）

- 要知道 Antigravity IDE 里的 agent 在干什么、干到哪了
- 要把指令/返修单投递给它，不经用户转述
- 要核验它「已完成」的说法（读它的轨迹与产物）

## 通道性质：官方 API（本套件里最正规的一条）

```
入口：~/.gemini/antigravity-ide/bin/agentapi
      （shell 包装 → Antigravity IDE.app/.../extensions/antigravity/bin/
        language_server_macos_arm agentapi "$@"）

官方三命令：
  get-conversation-metadata <conversation_id>                     读
  new-conversation [--model=flash_lite|flash|pro] <prompt>        建会话+派单（当前受限 ✗）
  send-message <recipient_id> <content>                           投递消息
```

**注意与 ZCode 分支的本质区别**：ZCode 是逆向出的信箱+钩子；这一条是 Google 自己给 agent 用的 API —— 不随版本改而失效的风险更低。

## 两把钥匙（必须现取，禁止写死/缓存落盘）

```
① 地址 ANTIGRAVITY_LS_ADDRESS
   = language_server 进程的监听端口。实测同一 App 会有多个实例、每实例多个端口，
     且重启后端口会变 ⇒ 必须「遍历候选端口、挑能应答的那个」。
   实测：pid 4664 → 58187(✗ prefaced EOF) / 58188(✓)
② CSRF token ANTIGRAVITY_CSRF_TOKEN
   = language_server 进程 argv 里的 --csrf_token（实测 36 字符）。
   取法：ps -o command= -p <pid> | grep -oE -- '--csrf_token \S+'
```

**缺 token 的症状**：`rpc error: code = Unauthenticated desc = missing CSRF token`
**端口错了的症状**：`error reading server preface: EOF`

## 用法

```bash
B=~/.agents/skills/agent-bridge/branches/antigravity-ide/antigravity_bridge.py

python3 $B status                     # 通道健康 + 会话列表 + steps 计数
python3 $B progress                   # ★ 手工通知：自动选最近活跃会话，打印它最后一段话
python3 $B progress <conversation_id> # 指定会话（如主线 <conversation-id>）
python3 $B read <conversation_id>     # 读会话元数据
python3 $B read <conversation_id> --json
python3 $B send <conversation_id> "正文"
python3 $B spawn "<prompt>"           # 已知受限，见下
```

## ★ 底层 Connect RPC（2026-10-06 打通 · 比 agentapi 强的一条路）

除了 agentapi，LS 自身暴露 **290 个 Connect RPC 方法**，可直接 JSON POST 调用：

```
端点：https://127.0.0.1:<LS端口>/exa.language_server_pb.LanguageServerService/<方法>
认证：header  x-codeium-csrf-token: <LS argv 里的 --csrf_token>
协议：Connect（JSON POST）·  必须 https + 自签证书（curl -sk）
```

**已实测可用的方法：**

| 方法 | 作用 | 关键字段（实测命名） |
|---|---|---|
| `GetAllCascadeTrajectories` | 读全部会话（summary/步数/状态） | `{}` |
| `StartCascade` | **新建会话** | `{"source":"CORTEX_TRAJECTORY_SOURCE_CLI", …}` |
| `SendUserCascadeMessage` | **投递消息** | `{"cascadeId":"…","userInput":{"text":"…"}}` |
| `DeleteCascadeTrajectory` | 删会话 | `{"cascadeId":"…"}` |
| `GetCascadeModelConfigData` | 读可用模型清单（14 个） | `{}` |

**⚠️ 字段名有坑**：`SendUserCascadeMessage` / `DeleteCascadeTrajectory` 认 **`cascadeId`**，
不认 `trajectoryId`（写错会报 `trajectory not found: ` 空 id）。JSON 一律走文件
（`curl -d @file`），别在 shell 里拼引号——实测会被剥掉引号导致 `unexpected token`。

### ✅ 已打通（2026-10-06 · 协调席 独立复验通过）

```
【一行生效规范】
  StartCascade          ：requestedModel: "MODEL_PLACEHOLDER_M320"
  SendUserCascadeMessage：cascadeId + items:[{"text":"…"}] +
                          cascadeConfig:{"plannerConfig":{"requestedModel":{"model":"MODEL_PLACEHOLDER_M320"}}}

关键：两层解耦（参照 ZCode Bridge 的管线设计）
  ① StartCascade = 建链（绑模型）
  ② SendUserCascadeMessage = 投递（items 传正文）+ cascadeConfig 传【执行器模型】
  ⇒ 缺 ② 的 cascadeConfig，执行期必报 "neither PlanModel nor RequestedModel specified"

字段坑（实测）：
  · 正文在 items:[{"text":…}] —— 不是 userInput（旧写法会被静默忽略）
  · Send/Delete 认 cascadeId，不认 trajectoryId
  · JSON 走文件（curl -d @file），shell 拼引号会被剥掉报 unexpected token
```

**协调席 独立复验证据（不采信交付方自述）：**

```
适配器实跑：spawn "只回复 BRIDGE-OK 这个词"
  → 建链 <conversation-id> ✓  投递 {} ✓
  → GetCascadeTrajectorySteps 读到 4 步：
      [0] USER_INPUT        文本 = "只回复 BRIDGE-OK 这个词"
      [2] PLANNER_RESPONSE  回复 = "BRIDGE-OK"      ★ 模型真的执行了
  → delete 清理 ✓   轨迹列表回到 2 条（只有用户自己的）✓
```

**⇒ spawn 已通。分支能力：读 ✅ 投递 ✅ 派单 ✅ 删 ✅ —— 四项全通。**

## 手工通知模式（用户 2026-10-05 定案）

**不做自动推送通道**（自动通道当晚炸过一次：门铃重投 → 15+ 核验 agent）。
需要知道某智能体的进展时，**由 用户 问一句、协调席用 `progress` 现读现报**。
⇒ 这是套件的默认姿态：**手工通知，不挂自动侦测**。

## 能力现状（严格按「能力断言三条件」标注）

| 能力 | 状态 | 证据 |
|---|---|---|
| read | ✅ 已通 | 连续 2 个不同会话实测返回真实元数据（2026-10-05） |
| traj | ✅ 已通 | 经 Connect RPC 读全部轨迹（summary/步数/状态），实测 2 条 |
| progress | ✅ 已通 | 手工收工检测：首次登记基线，二次报「○ 无新进展」 |
| send | ✅ 已验证 · 且会唤醒 | 2026-10-05 对闲置会话 `<conversation-id>` 实测：基线 steps=18、标记 0 处 → 发后 steps=21、标记 1 处；新增 step 内可见 `[Message] priority=HIGH content=…`，且该会话被唤醒并回话 |
| **spawn** | **✅ 已打通（含空/任意工作区）** | 2026-10-06 协调席 独立复验打通；2026-10-17 修复多 LS 实例 token 跨进程错配，并支持传入 `empty`/`none` 或任意路径，实测可在空工作区建链并投递成功 |
| delete | ✅ 已通 | `DeleteCascadeTrajectory` 实测（清掉 10 条测试会话，轨迹列表回到用户自己的 2 条） |

**⇒ 投递铁律（实测得出）**：`send-message` 对**闲置会话**同样会唤醒它并起一轮回复。因此它等价于 ZCode 分支的 `deliver`（投递+唤醒），**不是**「只入队」。发给谁要当心 —— 发出去就会有人接话。

## 另一条只读路径（不依赖 API）

```
① ~/.gemini/antigravity-ide/conversations/<uuid>.db   （sqlite）
     steps 表：完整执行轨迹（实测最大 3316 行）
     字段：idx / step_type / status / has_subtrajectory / metadata / error_details /
           permissions / task_details / render_info / step_payload（均为 BLOB，protobuf）
② ~/.gemini/antigravity-ide/brain/<uuid>/.system_generated/tasks/task-*.log
     JSON 行（server-response / rpcId），能看到它调的 provider 与 model
③ ~/.gemini/antigravity-ide/brain/<uuid>/             agent 写的产物文件（md 等）
```

API 挂了的时候用这条兜底。

## 本机环境事实（2026-10-05）

```
App：/Applications/Antigravity IDE.app   v2.5.5   bundle: com.google.antigravity-ide
底座：Electron + VSCode 系（Antigravity IDE 1.107.0）
CLI：/Applications/Antigravity IDE.app/Contents/Resources/app/bin/antigravity-ide
     ⇒ 这是 VSCode 原生 CLI，只能开文件/加文件夹/--goto，【没有】派单能力
会话目录：~/.gemini/antigravity-ide/conversations/（51 个 .db，实测）
```

## 相关

- 套件总纲：skill `agent-bridge`
- ZCode 分支：skill `zcode-bridge`

## 启动依赖（硬约束）

| 依赖 | 缺了会怎样 |
|---|---|
| Antigravity IDE 运行中 | `agentapi` 找不到 language_server ⇒ send/spawn 无通道 |
| language_server 进程在监听 | 取不到端口/CSRF ⇒ 通道不可用（脚本会现取，不缓存） |

诊断：`python3 antigravity_bridge.py status` → 看 `可用 API 通道` 是否有值。

## 已探明【不通】的路径（勿重试）

| 路径 | 结果 |
|---|---|
| `spawn` 建新会话（早期） | 曾被 project_id 机制卡住（agentapi 无条件带 projectEnvConfig，而 LS 的 projectsStore 为 nil）—— **2026-10-06 已复验打通**，见上表 spawn 行 |
| 对**在建会话**发消息 | 未验证语义；发前先确认目标会话状态（send 会唤醒闲置会话，等价 deliver） |

**📐 直投前置检查（母本④条款）**：目标窗口 bounds.x 为负（副屏）时物理点击/粘贴全部不生效——先 `bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "<App名>"` 挪回主屏再操作。


**派单排队治理·全分支标准条款（2026-11-05 用户 明令，从 workbuddy 分支推广至全部分支）**——①发单前先 read 状态：对方 busy 则攒单不发；②多单必合并：手头有未消费派单时新指令合并为一条增量令（含最新完整优先级排序），禁碎片化连发；③顺序变更必须重申全序；④投递必验证＋挂卡必点发：每次 send 后核验消息真进入会话流；发现派单卡挂在输入区队列（WorkBuddy 为 .conversation-message-queue-item，各 App 类似结构）时用 CDP 定位队列项的第一个按钮（发送）逐张点发并核验队列清零，最后一个按钮通常是删除、禁碰；⑤点发送不中断对方当前轮，消息在本轮结束瞬间注入；⑥挂队 3 张以上＝派单节奏失控，追责派单方。永不留卡给 用户 手点。
## 🔴 监管巡航固定工作流 v4（全分支通用·2026-11-09 用户 钉死·正典详见母本）
**核心铁律·前后夹击**（用户 终版钉死）：desktop 视觉截图看「卡死/模型问题/节点问题」＝前端，终端探针看「心跳/diff/违规」＝后端——终端看不见窗口里的卡片，截图看不见趋势与违规，**两路缺一不可才算看完一个执行方**。
长任务在飞期间**每 15 分钟巡航复查一轮三查，缺一不可**：①**桌面视觉**＝agent-desktop 截图→vision 看（超时/确认卡片悬窗——终端探针看不见窗口里的卡片，结构性盲区必须用眼兜）；②**会话直读**＝读本分支执行方会话文件尾部实质事件→翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；③**终端探针**＝心跳行数＋工作区 diff＋新提交＋产物 mtime 违规。
**配套铁律**：死寂即异常（心跳 25 分钟无增长＋任务在飞＝报「心跳停滞」，静默≠平安）；卡死多因超时卡片悬窗——点「重试」即复活（重试＝重发最后 user 消息·上下文与工作区保留）；异常两级处置（能自动修的当场修＋补报·需 用户 的即时转呈）；GUI 直投坑＝点击前必 vision 裁剪图精读「输入框文字区」中心，禁按窗口几何比例盲点。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
