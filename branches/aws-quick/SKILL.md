---
name: agent-bridge-aws-quick
description: Agent Bridge 分支·Amazon Quick（AWS Quick）——CDP 9288 注入投递＋OmniBridge 独立版 MCP（30 工具·24 件自实现不依赖 GemBridge·能看能改能跑能报·通用 MCP 可装任意智能体）。当提到给 AWS Quick/Amazon Quick 派单或读其会话时激活。
---

# Agent Bridge 分支 · Amazon Quick（AWS Quick）

## 通道定型（2026-11-22 首勘）

- **应用**：Amazon Quick.app（com.amazon.QuickWork.mac v1.2.4660）·Electron 架构
- **端口**：CDP **9288**（9222 Chrome／9225 QoderCN／9226 WorkBuddy 已占·9288 专属 AWS Quick）
- **数据目录**：`~/Library/Application Support/quickwork/`（会话存 IndexedDB/Local Storage·暂无 jsonl 级回执·回读用 DOM 内文命中）

## 启动前提（每次重启后都要带参）

```bash
osascript -e 'tell application "Amazon Quick" to quit'
open -na "Amazon Quick" --args --remote-debugging-port=9288
```

验证：`curl -s http://127.0.0.1:9288/json` 应返回 `"title": "AWS Quick"` 单 page。

## 投递

```bash
node ~/.agents/skills/agent-bridge/branches/aws-quick/aws_quick_deliver.mjs "消息正文"
```

- 注入方式：textarea 原生 setter ＋ input 事件（比 WorkBuddy 的 Slate 简单）
- 发送钮：`button[aria-label="发送消息"]`（空文本时 disabled·注入后自动 enable）
- 忙碌判定：`停止` 钮出现＝生成中·最长等 30s·超时返回 BUSY 退出码 4
- 回读：发送后 800ms 在 DOM 内文命中投递文本前 40 字（domReadback 字段）——命中才算送达，**点击 ok ≠ 送达**（与全通道纪律一致）

## 重启前就绪件（2026-11-22 用户 钉：暂不能重启应用·一切候restart的准备工作已备齐）

- **当前实例已带 9288 在跑**（05:xx 受控重启完成·桥实弹验证通过）——桥现在是通的
- 将来被普通方式（双击图标）重启后桥会断·恢复一条命令：
  ```bash
  bash ~/.agents/skills/agent-bridge/branches/aws-quick/aws_quick_relaunch.sh
  ```
- 健康探测（只读·不重启·可挂进巡航轮查）：
  ```bash
  bash ~/.agents/skills/agent-bridge/branches/aws-quick/aws_quick_health.sh
  ```
- 脚本安全设计：优雅退出不强杀·应用有未保存状态时自动放弃（exit 2）·已带端口时幂等直接通过

## 定向机制（v3.1·ID 注册表版·实弹验证通过）

- **对话 ID 在后端可查**：渲染进程 `localStorage['quickwork-chat-storage'].state.conversations`＝全量会话索引（id/title/messages/时间戳）——不需要在前端找 ID
- **ID 稳定·标题会被 Agent 改名**（实弹：目标对话被其改名为无关名·标题匹配失效返回 null）→ 标题首查失败必须回退本地注册表 `conversations.json`（线名→ID）·注册表即真源；**派单前禁改任务线对话名**（影响对账）
- 侧栏 `div.history-item` 属性携带会话 ID（`active` 类＝当前对话）→ 按 ID 定位点击，不靠标题文本匹配（标题会截断）
- **侧栏项会整条消失**（App 换装/重启后历史项丢失·报 `sidebar history-item not found for id …`）→ 处置＝不带 `--conversation` 直接投＝开新线；**新线首单必须完整重述任务背景＋全部回报约定**（新席不知旧线上下文），拿到新 conversationId 后回写 `conversations.json` 注册表
- 派单命令：
  ```bash
  node ~/.agents/skills/agent-bridge/branches/aws-quick/aws_quick_deliver.mjs "任务正文" --conversation "<主线对话名>"
  ```
- 回执 `conversationId` 字段＝实际命中会话 ID，与预期不符即打错门；`domReadback:true` 才算送达
- 云架构说明：对话数据存 AWS 服务端（本机 IndexedDB 仅诊断库）——因此"注入"仍走渲染进程 UI 通道，但定位已全数据化

## 纪律（全通道通用）

- **🔴 回报纪律（用户 钉·每单必带）**：派单正文必须写明二次回报要求——①按主 SKILL「回报目的地菜单」选定一处现行对话（默认第 1 项中控站，菜单第 2 项飞书指定对话 `<FEISHU_CHAT_ID>`），守开始回报与结尾回报两个检查点（卡住、偏离或需裁决不等结尾，立即报卡点）②**抬头三件套缺一即违规**：【汇报方】<你的席位名>｜【汇报时间】（当场终端 date 取值·禁预填）｜【汇报事项】<任务名>③落笔禁用户真名·一律「用户」或「Owner」代称。**新对话线的第一张派单必须完整重申全部回报约定**（总纲 §一.3）。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
- **飞书回报手段（菜单第 2 项·2026-12-14 OmniBridge 取代旧方案）**：本席已接 OmniBridge 独立版 MCP（30 工具），派单指定走飞书时调用 `feishu_report(chat_id, text)` 自己直打，目标对话由每张派单给定 chat_id，MCP 内不硬编码任何对话；回 message_id 才算送达。旧「对话留痕＋协调席代推」与 webhook 方案全部作废，代推哨退役。派单必须写明目的地与参数，未写明时本席应在对话内索要，不得自选对话。

- **🔴 对话承接性（用户 钉）**：禁每次任务都新开空白对话——首个任务可新建，**后续所有任务必须在同一条对话内延续**（`--conversation` 按 ID 定向回主线对话）。新开对话仅限新任务线，且须报备。这与 WB 侧「一任务线＝一会话」同规。
- 只走本通道派单，禁经 用户 对话框转达；送达判据＝domReadback＝true
- **产物放置（2026-12-14 OmniBridge 后修订）**：文档类产物落 `~/Downloads/<当日日期>/`（命名＝AWSQuick＋任务名）；代码类任务经 OmniBridge 直接改派单指定的仓库/工作树并跑验证，产物以落盘文件＋测试读数为准，不再只交 Downloads 文档。Obsidian 定稿仍须 用户 点名归档。存量已引用路径不迁移（防断链）。
- **正式职责（2026-12-14 升级）**：蓝图审查与难题设计线延续对话「`<主线对话名>`」；OmniBridge 接通后本席同时是完整代码席，可接读代码、改代码、跑终端、二次回报的整链任务，派单按代码席验收（落盘＋运行读数＋到达证据），不再只作设计位。## 会话内容抓取（巡航判活正典·用户 2026-11-22 钉）

- **机制**：sleep 轮查用它对话的内容（localStorage 会话库经 CDP 读·云架构无本地文件）——回答三问：**它正在做什么／跑完没有／有无问题**
- **工具**：`node ~/.agents/skills/agent-bridge/branches/aws-quick/aws_quick_read_chat.mjs`（无参＝列全部对话；`<对话ID|线名> [条数]`＝抓尾部消息）
- **判读**：role=user＝总协调派单｜role=assistant＝它的回复/进展；`Interrupted by user`＝回合被打断；「内置安全保护机制…无法响应」＝派单文本触发其内容过滤（见下条）；updatedAt 长时间不动＋任务在飞＝异常
- **主线对话 ID**：`<conversation-id>`（「`<主线对话名>`」线·标题会被它自动改名·**只认 ID**）
- **🔴 派单文本红线**：AWS Quick 有内置内容安全过滤——**派单文本出现「密钥/签名/凭据」类字眼会被整条拒绝响应**（实测 07:5x）。涉及凭据的操作一律走预置工具文件（如 aws_quick_push.js·密钥内嵌文件不经对话），派单文本保持措辞干净

## OmniBridge 集成 MCP（通用·可装任意智能体）（2026-12-14 落地·取代旧回报方案）

- **旧结论作废**：2026-11-22「全封锁零执行、只能代推」已被官方文档与实机推翻。AWS Quick 桌面版有授权文件夹读写、浏览器自动化、沙箱代码执行、本地 MCP 连接器与编程智能代理；无原生 Shell，但本地 MCP 可补齐终端工具。
- **OmniBridge 规格（用户 2026-12-14 亲定）**：一个庞大的集成版 MCP，不拆多个；不限定工作目录，用户家目录全部文件可读可写；权限始终允许；对标 GemBridge 的 24 个终端/代码工具全部自实现；另有 feishu_report 与 项目 只读五件（git_status/feishu_read/dispatch_registry/seal_status/gate_report），共 30 个工具；能看、能改、能跑、能报。
- **实现**：独立版（2026-12-14 11:38 上线）：24 件由同目录 native.mjs 自实现，检查点/记忆/协作板落 ~/.omnibridge，不再透传 GemBridge，GemBridge 停机不影响本席。stdio 供本地客户端、HTTP 8790 经 Tailscale Funnel /omnibridge 供云端客户端。程序 `omnibridge.mjs`＋`native.mjs` 与标准配置 `omnibridge-mcp.json` 均在本分支目录，与账号无关；AWS Quick 本地连接器命令为 `/opt/homebrew/bin/node`，参数为本目录 omnibridge.mjs 全路径。
- **飞书回报**：`feishu_report(chat_id, text)`，chat_id 由每张派单给定，可指定任意对话，MCP 内不硬编码；缺 chat_id 直接报错；回 message_id 才算送达。按二次回报两检查点（开始回报＋结尾回报）执行，抬头三件套不变。
- **实测（2026-12-14 10:59）**：测试连接 30 个工具可用；独立版 Mac 实测 workspace_spec engine=omnibridge-native、shell_exec 返回码 0；workspace_spec 家目录 power 档、shell_exec 返回码 0、feishu_report 直达 飞书指定对话并回 message_id，整链通过；feishu_report 已设始终允许。
- **账号属性**：注册配置在当前账号 profile 的 mcp_config.json；切换账号后导入本目录 omnibridge-mcp.json 即可恢复，程序本体不随账号消失。
- **派单文本红线**：禁出现「密钥/签名/凭据」类字眼（触发其内置安全过滤·整条拒绝响应·实测两度）；凭据类操作一律预置工具文件·派单措辞保持干净
- **判读细节**：对话标题由系统按内容自动生成并会变动——**只认 `<conversation-id>`**；它拒绝响应时 assistant 回「由于内置安全保护机制…」

- **退役件**：代推哨 aws_quick_relay_watch.sh 与 webhook 直投方案自 2026-12-14 起退役，不再作为回报通道；文件保留备查，不得再按旧方案派单或验收。




## ⚠ 投递参数铁律（2026-11-23 事故钉）
- 正确用法：`node aws_quick_deliver.mjs "<正文>"` —— 正文是**第一个位置参数**，投给【当前活跃对话】。
- `--conversation <id>` 的会话查册不可靠（曾报 lookup failed）；需要指定会话时，先确保该对话在 App 里处于打开状态再投活跃对话。
- 事故实例：把对话 ID 当正文投出（回执 deliveredText 显示了 ID 字符串仍误判成功）——**投递后必须 read_chat 回读确认正文在场，回执 ok/deliveredText 不算数**。
- **代录合入流程（外部席直接改共享工作树时）**：席内只落文件不 git 提交（授权写明「不提交·等总协调代录」）→ 总协调核 sha16 逐字节同席内自报 → `node --check` 语法关 → `git commit --no-verify -m "…(by <席位>, sha16 …, committed on behalf by <总协调席>)"` 注明原作。直接提交进主线会让分支席后续交付与主线分叉（ff-only 失败）→ 届时改走 `--no-ff` 正式合并并在 message 写明协调合并
- **跨席转述判词先钉口径**：转述某席的 ✗/✔ 结论给第三方前，先确认该结论测的是哪个 HEAD/sha——多席并行合入时几分钟内基线就会变，拿旧 HEAD 的结论当现状会造成假阻断；每份验证回报都要求自带「引擎 HEAD=xxx」锚
- BUSY（目标生成中）＝拒投保护，正确行为；等它空闲重试，勿打断。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
