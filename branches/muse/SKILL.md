---
name: muse
description: Agent Bridge 分支·Meta Muse（muse.ai Web 版）。通过独立 Chrome profile + CDP 9333 读取/派单到指定 thread_id；桌面 Muse.app 不可桥接。
---

# Meta Muse 桥（muse.ai Web · CDP 分支）

对接 **Meta Muse**（muse.ai）的网页版会话。**不是桌面 Muse.app**——
`Muse.app`（bundle `com.meta.endo`）是 Meta Endo/WKWebView 外壳，不是 Electron，
没有 CDP；会话只存云端，本地数据目录里没有对话库。桌面端读、写两条路都断，
唯一可用通道是 **muse.ai 网页版 + 专用 Chrome profile + CDP 9333**。

> **端口与 profile 唯一口径**：见技能 `multi-agent-browser-isolation` 的台账表。
> Muse＝CDP **9333** / `<MUSE_PROFILE>`；Gemini Web＝CDP **9335** / `<GEMINI_PROFILE>`。
> **铁律**：端口被占时改自己的 `MUSE_CDP_PORT`，**绝不杀 Gemini 的 Chrome 进程**；发送前必须断言页面 URL 属于 muse.ai 目标 thread。

**通道等级：第 3 级（CDP DOM 注入 · GUI 层）**。判据永远是投递后回读目标线程，
不是命令退出码。UI 改版可能让选择器失效，`selftest` 会尽量提前暴露。

## 依赖与一次性准备

| 依赖 | 说明 |
|---|---|
| Google Chrome | `/Applications/Google Chrome.app` |
| 专用 profile | `<MUSE_PROFILE>` |
| CDP 端口 | `127.0.0.1:9333`（可用 `MUSE_CDP_PORT` 覆盖） |
| Python | `websockets`（已装；缺失时命令会明确报错） |

首次使用只需登录一次：

```bash
python3 branches/muse/muse_bridge.py launch
# 在弹出的专用 Chrome 窗口里登录 muse.ai；登录态写进专用 profile，之后长期复用
python3 branches/muse/muse_bridge.py selftest
```

**缓存与页面复用铁律**：登录态只保存在专用 profile `<MUSE_PROFILE>`；桥把最后线程写入 `<MUSE_PROFILE>/../last-thread.json`。`launch` 必须复用当前已登录页面，禁止新开空白页；Chrome 重启后直接恢复最后线程。已有 muse.ai 页面时一律复用，只有完全没有页面时才打开持久化线程 URL。

`launch` 是幂等的：已在跑就直接复用；端口被**别的** Chrome 实例占用时会明确报冲突，
不会去碰 用户 的主 Chrome。

## 用法

```bash
B=branches/muse/muse_bridge.py

python3 $B selftest                  # 零扰动：不输入、不发送、不导航
python3 $B status                    # 通道/登录/当前线程/消息数（只读）
python3 $B launch                    # 冷启动 + 等输入框就绪
python3 $B threads [--query Q]       # 动态枚举线程（标题 + thread_id）
python3 $B read --thread <SPEC> --limit 20
python3 $B send    --thread <SPEC> --text "正文"
python3 $B deliver --thread <SPEC> --file /tmp/dispatch.txt   # 派单入口
```

### 目标选择（`--thread`，绝不硬编码对话 ID）

**🔴 线程指定权在固定对话台账（先查台账再投递）**：同一云端助手常有多个线程（主聊天/侧边聊/旧专项线程）。投递前必查协调席记忆台账【固定对话】条目取该用途的指定 thread；桥缓存 last-thread.json、上一会话用过的线程、枚举到的第一个可用线程**都不是权威**——投错线程＝把内容污染进别的对话且对方会照做。缓存/历史线程与台账冲突时以台账为准，并回写缓存指向台账线程。

| 形式 | 行为 |
|---|---|
| `<uuid>` | 按 thread_id 直达（首选，最稳） |
| `<标题>` | 先精确匹配；无精确命中时做**唯一**子串匹配；歧义或无命中 → 退出码 3 |
| `current` | 当前打开的线程（`read` 省略时默认；`send/deliver` 必须显式给） |

发送前做**三重一致性校验**：URL 里的 thread_id、页面根节点
`data-hatch-link-entry-point` 里的 `thread_id`、侧栏高亮行三者必须一致；
任一不一致立即中止（退出码 3）。侧栏高亮行不存在时不作为失败条件，但会记录。

也可以传位置参数：`send <thread> "正文"`；或从 stdin 读：`... --file -`。

### 主要选项

| 选项 | 作用 |
|---|---|
| `--marker M` | 用 M 做回读校验（**必须已包含在正文里**，不会自动追加） |
| `--timeout S` | 等待新 user 消息出现的秒数（默认 25） |
| `--wait-reply S` | 投递成功后额外等待 muse 新回复的秒数（可选，失败不影响投递判定） |
| `--dry-run` | 只定位线程 + 检查输入框/草稿，不输入不发送 |
| `--replace-draft` | 允许覆盖输入框里已有的草稿（默认拒绝） |
| `--no-launch` | 通道未就绪直接报错，不自动拉起 Chrome |

## 发送闭环（为什么不是"点了发送就算"）

`send` / `deliver` 的 0 码只代表：**目标线程 DOM 里出现了本次注入的 user 消息**。

流程：

1. 定位并校验目标线程（三重一致性）。
2. 记录基线消息集合；输入框有非空草稿则默认拒发。
3. `textarea[aria-label="消息"]` 用原生 setter 注入 + `input/change` 事件。
4. 等发送按钮可用（`[data-hatch-composer-action-slot="true"] button[aria-label="发送"]`），
   优先用 CDP 真实鼠标事件点击，失败再退回 JS `.click()`。
5. 轮询 `[data-message-item]`，只认**基线之外新增的 user 消息**，并按
   `--marker` 或正文首尾归一化片段匹配（`\s+` 全部去掉后比对）。
6. 结果分流：

| 情况 | 退出码 |
|---|---|
| 目标线程出现匹配的新 user 消息 | 0 |
| 页面出现排队/引导状态，消息未进线程 | 4（`[QUEUED]`） |
| 找不到发送按钮 / 草稿仍在，发送动作未生效 | 5 |
| 草稿已清空，但超时仍未见新消息 | 6 |
| 线程不存在 / 标题歧义 / 三重校验失败 | 3 |
| Chrome/CDP/登录不可用 | 2 |

失败且草稿仍等于本次注入内容时，会**只清掉自己注入的草稿**，不碰用户原有内容。
`--wait-reply` 只报告是否在窗口内看到新的 assistant 消息，**不代表任务完成**；
`deliver` 的 0 码同样只代表送达，任务是否完成要另看产物/回复。

## Muse 的会话结构（读的时候要区分）

- **主聊天**（`is_primary_thread: true`）与**侧边聊天/旁聊**（`is_primary_thread: false`）
  是两类线程，URL 都是 `/thread/<uuid>`。
- 侧栏「主要聊天」那一行没有 thread_id，枚举时会被排除；目标线程可能是侧边聊天。
- 消息 DOM：`[data-message-item]`，属性含 `data-message-id` / `data-message-role` /
  `data-message-turn-id`；assistant 正文在 `[data-hatch-assistant-message-body]`。
- user 消息的 `innerText` 会带「你：」前缀，读取时已剥离。
- 流式回复期间可能出现空文本占位消息；`read` 的人类输出会跳过空消息，
  `--wait-reply` 只认非空 assistant 正文。

## 已知边界与死路（勿重复勘察）

- **桌面 Muse.app 不可桥接**：无 CDP、无本地会话库、AX 只能读且抢不到输入焦点。
- **官方消息入口不可用**：WhatsApp 功能开关开了但账号未连接；Muse Mail/Telegram/
  Messenger 开关为关闭。Connectors 是 Muse 向外调用的远程 MCP 工具，不是反向投递 API。
- **云端会话没有本地活动文件**：`patrol.py` 的 `ACTIVITY` 暂无 Muse 来源；
  进度判定要靠 `read` / 交付物，不能指望本地 rollout。
- **CDP 是 GUI 通道**：Muse 网页改版、Chrome 升级、登录失效都可能影响；
  每次升级后先跑 `selftest`，失效时优先修选择器，不要改用系统键鼠兜底。
- **发送消耗配额**：每条 `send/deliver` 都会真实进入对话；测试务必用指定测试线程，
  `--dry-run` 不消耗配额。
- **排队**：Muse 正在生成时可能进入排队/引导状态；此时返回 4，不能当送达。
- **派单正文必须全文注入，勿给本地路径**（实证修正旧规）：Muse 是云端 VM，读不到 Mac 本地文件路径——Muse 亲口确认「Mac 侧的文件我在 VM 这边看不到」。对接文档/方案类任务一律把全文直接粘进对话；旧规「给路径让它自己读」作废。全文注入后本地文件仍留档作单一真源。

## 自检与套件集成

```bash
python3 scripts/preflight.py --branch muse
python3 scripts/bridge-check.py --branch muse
python3 scripts/bridge-check.py --branch muse --live   # 需 thread_id；云会话无本地回读，跳过
```

- `selftest` / `check`：Chrome 安装、CDP 端口归属、muse.ai 页面、React 运行时、
  登录输入框、消息选择器、线程动态枚举、当前线程三重校验。**零扰动**。
- `bridge-check.py` 把 Muse 登记为 `has_check` 分支；`--live` 因无本地 store 且
  需要指定 thread_id 而跳过，端到端证据以本分支 `deliver` 的输出为准。
- `patrol.py` 派单模板使用 `deliver --thread {session} --file {tmpfile}`；
  **必须给 `--session <thread_id>`**，否则巡查会拒绝派单（不会默认投当前线程）。

## 维护提示（UI 改版时看这里）

选择器与语义都集中在 `muse_bridge.py` 顶部 JS 片段：

| 能力 | 关键选择器/属性 |
|---|---|
| 输入框 | `textarea[aria-label="消息"]` |
| 发送按钮 | `[data-hatch-composer-action-slot="true"] button[aria-label="发送"]` |
| 消息 | `[data-message-item]` + `data-message-role/id/turn-id` |
| assistant 正文 | `[data-hatch-assistant-message-body]` |
| 线程行 | `[data-testid="hatch-thread-row"]`（`aria-current="page"` 为当前） |
| thread_id | React fiber 的 `actionAnalyticsMetadata.thread_id`；兜底 React key UUID |
| 页面 entry | `[data-hatch-link-entry-point]` 的 JSON（`thread_id` / `is_primary_thread`） |

改完脚本先跑 `python3 -m py_compile`，再跑 `selftest`；随后用**指定测试线程**
做一次 `--dry-run` 和一次带 marker 的真实 `deliver`，确认回读闭环。

**📐 直投前置检查（母本④条款）**：目标窗口 bounds.x 为负（副屏）时物理点击/粘贴全部不生效——先 `bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "<App名>"` 挪回主屏再操作。

## 派单交付指引必带（2026-11-10 用户 明令·同日更正终点）

- **每次派单（尤其隔很久重新派单时）必须自带交付指引**：①产物临时放 `~/Downloads/<指定路径>`（如 `~/Downloads/<日期>_<任务名>_临时产物/`）②完成后按派单选定的回报目的地回报（默认中控站 muse_bridge；选飞书时经 OmniBridge feishu_report(chat_id, text) 直发指定对话（chat_id 由派单给定；Computer Use 仅作工具不可用时兜底）（协调席 是总协调枢纽·一切执行方 WB/Grok/Muse 统一在飞书指定对话汇报·禁回 Muse 自己的对话——首派曾误写「Muse 对话」被 用户 纠正）。不说他就做完即止·协调席 无从得知完成时点·一来一往衔接断裂。

## 回程约定与登录态（实战沉淀）

- **Muse 已接 OmniBridge（2026-12-14）**：云端经 Tailscale Funnel /omnibridge 调用 Mac 30 工具（文件读写、shell、长任务、feishu_report/feishu_read、项目 只读五件），令牌存 Muse 安全保险库、复用网关令牌，独立版上线不需重连不需重输。飞书回报一律 feishu_report 直发派单指定 chat_id 并回 message_id；Computer Use 仅兜底。旧「无终端不能推飞书」作废。
- **回程默认不搬运（用户 明令）**：Muse 的回复 用户 直接在专用 Chrome 窗口里看；派单方只负责投递方案/问题，不代读会话代回报（用户 明确要求时才代跑）。批复由 用户 口头告知后带回。
- **登录态会过期**：SSO 重定向到 credentials 页＝登录失效，症状是 launch 后「找不到输入框」。处理＝请 用户 在专用 Chrome 窗口里人工登录一次（凭据纪律：Agent 不碰登录），登录态写回 profile 长期复用。
- **用户 直接丢 `https://muse.ai/thread/<uuid>` 链接＝目标线程已指定**，取 URL 里的 uuid 作 `--thread` 即可，不必再枚举。



**派单排队治理·全分支标准条款（2026-11-05 用户 明令，从 workbuddy 分支推广至全部分支）**——①发单前先 read 状态：对方 busy 则攒单不发；②多单必合并：手头有未消费派单时新指令合并为一条增量令（含最新完整优先级排序），禁碎片化连发；③顺序变更必须重申全序；④投递必验证＋挂卡必点发：每次 send 后核验消息真进入会话流；发现派单卡挂在输入区队列（WorkBuddy 为 .conversation-message-queue-item，各 App 类似结构）时用 CDP 定位队列项的第一个按钮（发送）逐张点发并核验队列清零，最后一个按钮通常是删除、禁碰；⑤点发送不中断对方当前轮，消息在本轮结束瞬间注入；⑥挂队 3 张以上＝派单节奏失控，追责派单方。永不留卡给 用户 手点。

## 实操沉淀（2026-11-06 规划会签实战）

**合作模式固化（用户 明令的 Muse 协作三段式）**：
1. **Muse 设计** → 2. **核验席把关**（对照中心思想逐条核：定位没偏/输入没漏/结构没走样/约束落成机制不是口号）→ 3. **呈 用户 亲批** → 批后才派执行方（Grok）。**未经 用户"执行/开跑"令，禁向执行方派单——先沟通后执行。**
- 给 Muse 喂设计任务时：中心思想 inline 全文＋参照文件路径双给；明确"在你版本基础上完善升版、标注修订处"避免另起炉灶。

**Muse 会签行为模式**：表态常附成立条件（本轮七条）——条件必须转成可执法约束熔入规划，不接受原则性同意；执行方的赞同要落到"接线承诺＋证据"（如输入快照），不是口头赞同。

**回复等待与甄别**：Muse 回复慢（分钟级长想）。轮询 `read --thread <uuid> --limit 1` 直到首行 `[Muse]` 出现。期间可能收到**迟到的旧自动通报**（如外审完成通知）——先对照"当前待决问题＋时间线"甄别，别把旧账当新回复处理（11-06 事故：Muse 迟发环节三外审通报，实为已结案旧账）。

**Muse 推飞书能力已变化（旧规部分失效）**：11-06 实证 Muse 能自主发飞书消息（外审完成通报直达），但**通道不稳、偶发发错对象**（自认"发错了"）。旧规「Muse 无终端跑不了 lark-cli 不能推飞书」修正为：Muse 可推但不稳，关键批复仍以协调席/用户 通道为准，Muse 自发消息须甄别真伪。

**通道恢复路径（今日实录）**：CDP 9333 未监听 → `launch` 幂等拉起；launch 后页面 `chrome-error://chromewebdata/` ＋侧栏 0 线程＝网络/登录态问题，稍后重试即恢复（本次未重登自愈）。`threads` 列 0 时不阻塞：**用户 直接丢 `https://muse.ai/thread/<uuid>` 即可指定线程**（`--thread <uuid>` 直达）。

**本地路径可读性裁决（2026-12-16 实证定案）**：`deliver --thread X --file F` 只把**路径字符串**投进线程（回读见 `[你] /tmp/xxx.md`），Muse 读不到正文——历史「按路径读稿」依赖它 OmniBridge 文件工具，不可依赖。**派单必须 `send <thread> "<全文>"` 内联正文**，投后 `read` 回读验证正文命中（路径字符串≠送达）。

## 审阅协作实操（2026-11-06 多轮审阅实证·已固化）

- **路径直读已多次成立**：Muse 能按绝对路径读规划主稿、两份模板、三份示例材料、排期表并落盘审阅报告（11-06 v2.6／v3.0／v3.1 三轮，行数自报与实测一致）。投审阅请求时给「绝对路径＋行数＋逐条改动清单」即可，不必全文注入；**但要求它在报告里写实测行数**，用来验它真读过。
- **审阅包标准格式（要求它必须给）**：结论（通过／不通过）→ 逐条：规划落点／示例材料出处（文件＋小节＋原句）／偏差类型（缺载·扭曲·口头无物证·高于未挂牌）／可执行改法 → 验收标准 → MARKER。**禁止只表扬、禁止空过**；它会主动写「不是无意见」并列出真实缺陷，这是好行为，不要压。
- **复审只核改动项＋两项回归**：改完发「逐条对应哪一处改了＋行数」，它只核这些；全部落地才写「**通过**」——**「通过」二字是唯一放行判据**，别的措辞一律视为未通过。
- **编号纪律**：审批项关闭后保留编号（如 O2 已关闭），在文档里加注记不复用，避免既有引用错位；Muse 会核这个。
- **它会对「归属」较真**：把 用户 口头令写成「原话」会被要求改「原意」或补全文；引用不存在的章节号（如 §273）会被抓。落笔前核一遍章节号。
- **临时审阅件落 `~/Downloads/Muse_…_YYYYMMDD.md`，不进 Obsidian**（用户 令）；正式结论再回写主稿。
## 🔴 监管巡航固定工作流 v4（全分支通用·2026-11-09 用户 钉死·正典详见母本）
**核心铁律·前后夹击**（用户 终版钉死）：desktop 视觉截图看「卡死/模型问题/节点问题」＝前端，终端探针看「心跳/diff/违规」＝后端——终端看不见窗口里的卡片，截图看不见趋势与违规，**两路缺一不可才算看完一个执行方**。
长任务在飞期间**每 15 分钟巡航复查一轮三查，缺一不可**：①**桌面视觉**＝agent-desktop 截图→vision 看（超时/确认卡片悬窗——终端探针看不见窗口里的卡片，结构性盲区必须用眼兜）；②**会话直读**＝读本分支执行方会话文件尾部实质事件→翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；③**终端探针**＝心跳行数＋工作区 diff＋新提交＋产物 mtime 违规。
**配套铁律**：死寂即异常（心跳 25 分钟无增长＋任务在飞＝报「心跳停滞」，静默≠平安）；卡死多因超时卡片悬窗——点「重试」即复活（重试＝重发最后 user 消息·上下文与工作区保留）；异常两级处置（能自动修的当场修＋补报·需 用户 的即时转呈）；GUI 直投坑＝点击前必 vision 裁剪图精读「输入框文字区」中心，禁按窗口几何比例盲点。


## OmniBridge 独立版（Muse 侧）（2026-12-14 落地）

- **接入方式**：Muse 自定义连接器 custom.omnibridge，endpoint 为 Tailscale Funnel 的 /omnibridge/mcp，Bearer 令牌存安全保险库（复用网关令牌）。独立版上线只换 Mac 服务端实现，endpoint 与令牌不变，**不需重新连接、不需重输密钥**；仅当网关令牌轮换时才需在安全链接里更新一次。
- **能力**：30 工具——24 件自实现（文件读/搜/改/写/删、shell、长任务、进程、检查点、记忆、协作板，落 ~/.omnibridge）＋feishu_report＋项目 只读五件。不依赖 GemBridge。
- **飞书回报**：feishu_report(chat_id, text)，chat_id 派单给定不硬编码，回 message_id 才算送达；首行抬头三件套不变。派单指定读飞书指定对话时用 feishu_read；其他对话/云文档/文件不碰。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
- **监理取证**：seal_status/dispatch_registry/git_status/gate_report 直读落库与登记，替代逐席巡查与截图转述。
- **兜底**：OmniBridge 不可用时先查 Funnel 健康（/omnibridge/health 应 200、未鉴权 401），再退 Computer Use；不得把工具故障写成已交付。

- **本体位置**：~/.agents/mcp/omnibridge/（README 总纲在此）；本分支 omnibridge 软链指向本体。Muse 走云端连接器，不走本地 stdio。

- **后台挂起卡 SSR 预水合（2026-12-18 实证修复）**：当专用 Chrome 窗口被隐藏/最小化（`document.visibilityState === "hidden"`）时，`muse.ai` 会长期停在 SSR 预水合骨架屏态（`data-hatch-shell-hydration-state="server"`、`data-hatch-loading-state="chat_history"`、`textarea` 尚未挂载 `__react*` fiber 属性、`body.innerText` 为空）。旧版 `muse_bridge.py` 只检查 `!!textarea` 导致 `status` 误报可用、`send` 因 `entry_thread === null` 超时 25s 失败。已在 `muse_bridge.py` 修复：`PAGE_STATE_JS` 通过 `hydration_state` 与 `textarea` 的 `__react*` fiber 挂载状态区分预水合与已水合，`status`/`selftest` 如实暴露未水合态，`wait_for_thread`/`wait_for_composer` 新增 `wake_page()`（还原窗口 + `Page.bringToFront` + `Emulation.setFocusEmulationEnabled`，超时 6s 仍卡 `server` 则软重载一次 `Page.reload`）自动唤醒水合。

## 回报解释器铁律（2026-12-26 Gemini实测）
Gemini等云席经Gembridge shell_exec回报时，裸python3会落到/usr/bin/python3缺websockets退出码2，波浪号路径亦不展开。回报命令必须写全：/usr/local/bin/python3 $HOME/.agents/skills/agent-bridge/branches/muse/muse_bridge.py send --thread <id> --text "..."。/usr/local/bin/python3已装websockets 13.1实测。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
