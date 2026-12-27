---
name: qoder-cn-bridge
description: Agent Bridge 分支·Qoder CN——读 App 会话、把消息投进 App 界面（CDP）。当提到 Qoder CN Bridge、给 Qoder CN 派单、读 Qoder 会话、Qoder CN 投递时使用。
---

# Agent Bridge · 分支：Qoder CN

Qoder CN.app（Electron / VS Code 系 · 内置 qoder-cn-agent-sdk · cli 1.1.65）的读 / 投递通道。
接口对齐套件约定：`status | sessions | read | send | progress`，脚本
`branches/qoder-cn/qoder_cn_bridge.py`。

## 🔴 固定对话＋一步到位投递（用户 2026-11-29 20:2x 亲令·优先于本文其余投递法）

- **以后一律发进同一个对话**：Qoder CN 的「<PROJECT_SPACE> 工作区」里对话 `<conversation-id>`。**不许一事一对话**（用户 原话：一个问题一个对话太麻烦）。首单之前先 `read` 看它是不是在忙，忙则攒单。
- **一条命令打进去**：`python3 ~/.agents/skills/agent-bridge/scripts/qoder_deliver.py "<单行正文或派单文件路径>"`。调试口没开它会自动带口重开（会让 App 里正在跑的回合中断——所以先 read 再发）；加 `--no-restart` 则只报不重开。正文用「指针式」：一句目标＋派单全文绝对路径＋蓝图路径。
- **慢就是错**：探界面、找入口、分步点这些动作全部收进脚本，现场不再手工探（11-29 实测：手工分步用了约 4 分钟，被 用户 批「太慢、不要迟疑」）。
- **用户 平时点开的 App 不带调试口**，每次用之前直接跑投递脚本即可，不必先问。

## 通道构成（全部实测）

```
读      ~/.qoder-cn/projects/<项目>/<sessionId>.jsonl
        —— App 的会话存储（与 codex 的 rollout 同构）
        行结构：{type:"user"|"assistant", timestamp, message:{content:[{type:"text",text}]}}
        （注意：正文在 message.content[].text，不在顶层 content）
日志    ~/.qoder-cn/logs/{sessions,runs}/
会话目录 window.qoderDesktop.listChatSessions()（经 CDP；返回 sessionId/title/workspaceName/cwd）
投递    CDP(9225) → 定位 div.loop-rich-editor → focus + execCommand insertText
        → 点 button[aria-label="发送消息"] → 校验（会话文件增长 + 输入框清空 · 有界轮询 10×4s）
        ⚠ 9222 已被 TRAE SOLO CN 占用 ⇒ 本分支改用 **9225**（可用环境变量 QODER_CDP_PORT 覆盖）
```

## 新会话派单缺口（2026-11-01 实测补）

**症状**：给「新建会话」投递时，桥 `send` 报「未指定会话，且取不到当前界面会话」——新会话在首条消息发出前**不落盘**（`~/.qoder-cn/projects/` 无它的 jsonl），桥无法解析 sessionId。

**正解（实测闭环）**：
1. 用 agent-desktop 在目标工作区侧栏点「在 <空间名> 中新建任务」（snapshot 找该 button ref → click）；
2. 绕过桥的会话解析，直接复用桥的 `cdp_run_js`：对 `div.loop-rich-editor` focus＋execCommand insertText → 点 `button[aria-label="发送消息"]`；
3. **⚠ 注入＋发送必须单次原子完成（用户 2026-11-14 钉死）**：「打进对话框」与「Enter/点发送」是一个行动，禁拆两步——拆步=编辑器内容在间隙被重置/回合状态变化→空消息或滞留草稿（当日实测 3 连败：5 条空消息＋1320 字滞留）。两个雷：①发送钮 aria-label 是**「发送消息」**，宽松匹配「发送」会点错钮；②对方**回合运行中**（停止钮在）发送钮失效——消息只会滞留 composer，必须等收工再发或用守卫轮询补发。**首选＝桥原生 `send`（注入→点「发送消息」→排空校验一体）**；自拼 JS 时把注入、验证内容仍在、点发送、验证清空写进同一个函数连续执行，且注入用 selection range 收尾定位（防光标丢失）。
3. 送达判据＝轮询 `~/.qoder-cn/projects/*/*.jsonl` **出现新文件**且 grep 含派单关键词（旧文件集合差集）。

**另**：App 重启后 workbench 空态加载期间（页面 title 为空、URL 为 `index.html#/?`），`cdp_alive()` 的归属校验会判不可用——等 workbench 加载完或让 用户 打开项目空间再投。

## 启动依赖（硬约束，缺则投递不可用）

```bash
open -a "/Applications/Qoder CN.app" --args --remote-debugging-port=9225
```

不带调试口时 CDP 不可用，`send` 直接返回 exit 2。

## ✅ 已验证（2026-10-08 首次实战派单）

```
投递  send  → exit 0 · 会话 <session-id>.jsonl  365,323 → 371,514 B（+6,191 B）
              ★ 含派单编号的行 = 2（1 条 user + 1 条 assistant 回复）
              会话落在 …/<PROJECT_SPACE> 目录 ✓ 工作项目区正确
读    read  → App 侧会话文件（App 存储，非自述）
```

### 本轮修掉的两个真 bug（务必保留这两道防线）

```
① 探活假阳性：旧 cdp_alive() 只测「9222 有没有人应答」⇒ TRAE 占着 9222 时
   照样报「✓ 可用」，派单照发、实际投不进去。
   ⇒ 修：探活加【端口归属校验】—— /json 的标题或 URL 必须含 qoder / loop-rich-editor。

② 注入 SyntaxError（短文本能过、长正文必炸）：
   cdp_run_js 把表达式塞进 JS【模板字面量】，json.dumps 产出的 \n 被吃成真换行
   ⇒ 内层字符串断行 ⇒ SyntaxError。
   ⇒ 修：_tl_escape() 嵌模板字面量前转义 \ → \\、` 、${。
   （实测：修前 1717 字全文必炸；修后 OK:1717 ✓）
```

## 命令

```bash
python3 qoder_cn_bridge.py status               # App/CDP/当前界面会话/会话文件
python3 qoder_cn_bridge.py sessions             # 会话目录（优先 App 官方接口，失败回退磁盘）
python3 qoder_cn_bridge.py read [--session <sid>] [-n 5]   # 读会话最近 N 条
python3 qoder_cn_bridge.py send --session <sid> "<正文>"    # 投递（缺 --session 则用当前界面会话）
python3 qoder_cn_bridge.py progress [--session <sid>]      # 记收工基线
```

退出码：0 已送达 / 2 CDP 未开 / 3 未定位会话 / 4 未找到输入框 / 5 发送按钮不可用 / 6 未能确认送达。

## 已探明【不通】的路径（勿重试，2026-10-07 实测）

| 路径 | 结果 |
|---|---|
| CLI `qoderclicn --print --session-id <sid>` | 通道可用（无头会话 exit 0 + 模型回复），但**只落 CLI 自己的项目目录**，App 界面不可见 ⇒ 不能作为"投进 App"的手段（可作独立会话派单用） |
| `window.qoderDesktop.sendChatMessage` | 参数形状试 9 种皆被拒；给 App 装记录器捕获为空 ⇒ App 自身发消息**不走**该接口 |
| 自动化任务 API（`createAutomationTask` 等） | `getAutomationTaskCapabilities` 明确 `supportedTriggerKinds:["schedule"]` ⇒ 非即时投递 |
| 本地 MCP router `127.0.0.1:54620` | 鉴权头 `X-Api-Key` 正确（404 而非 401），但 `/mcp` `/sse` `/v1/*` 路由全 404 |

⇒ B 路线（脚本层官方直投）判定：**在合理成本内打不通**；A 路线（CDP 注入+点发送）已满足判据。

## 能力证据（能力断言三条件）

```
正样本 ×2  ① 11:37 【BRIDGE-CDP-PROBE】→ CDP-OK（App 界面肉眼可见·用户 确认）
           ② 12:09 【BRIDGE-BRIDGE-TEST】→ BRIDGE-TEST-OK（脚本 send，会话 345→356 行）
判据        会话 jsonl 行数/字节增长 + 输入框清空 + App 界面可见
负样本      CDP 未开时 send 返回 exit 2（不误报成功）
失败条件    App 未带 --remote-debugging-port=9222 启动 ⇒ 投递通道整体不可用
```

## 坑

- **`--session-id` 不等于"投进 App"**：CLI 会话与 App 会话分属不同项目目录，互不相认。
- **CDP 返回值要解包**：结果形如 `{"result":{"type":"string","value":"…"}}`，直接当字符串用会解析失败。
- **App 自身发消息不走 `qoderDesktop.sendChatMessage`**：别在这上面继续花时间。
- **正文位置**：`message.content[].text`（顶层 `content` 是空的）。
- 会话 id 相同、项目目录不同的情况会并存（`projects/<A>/<sid>.jsonl` 与 `projects/<B>/<sid>.jsonl`），
  认"App 界面里的那条"要看项目的 cwd 与 `listChatSessions()` 的返回。
## 🔴 双向出站契约（2026-11-03 实测通过·A档）
下行=CDP 9225（坑：open -a 吞参数，必须 osascript quit 后以二进制直启 `"/Applications/Qoder CN.app/Contents/MacOS/Qoder CN" --remote-debugging-port=9225`）；无落点时走 agent-desktop UI 直投（点击新任务输入框→粘贴→回车）。上行已实证：它执行 lark-cli 自推飞书 DM 成功。派单提示词结尾必带出站契约条款（同 codex 分支格式，分支名 QoderCN）。巡航旧盯梢退役仅兜底。
出站自报标准格式（QoderCN 实证，推广全分支）：已推送飞书＋命令退出码＋ok:true＋message_id＋发送时间＋目标会话——四要素齐＝验收闭环。另：lark-cli 1.0.78 可升 1.0.98（非紧急挂账）。

## 🔴 派单标准 SOP（用户 11-03 明令固化·取代 CDP 注入为主线）
首次打开/重启后 UI 无会话落点＝常态。**主打法＝agent-desktop（Grok Bot 同款）**：
① activate Qoder CN → list-windows 取 bounds → screenshot 全屏
② vision 定位「新任务」输入框（图内坐标×4÷2＝屏幕点，窗口 1300×724 必含其内）
③ mouse-click 输入框 → pbcopy 派单全文 → cmd+v → 截图 vision 核验落框（含结尾句）→ Return 发送

**坑位账（①-⑤ · 全部实战付过学费）**：
① 截图是 4096 设备像素，坐标必须÷2 换算成屏幕点；
② 点窗口外会落到别的 App（曾在 协调席 桌面版输入框误粘——先点窗口中心聚焦再操作）；
③ `open -a` 吞 `--remote-debugging-port` 参数，CDP 须 osascript quit 后二进制直启；
④ 🔴 **点击前必须 vision 裁剪图精读「输入框文字区」精确中心，禁按窗口几何比例盲点**（2026-11-09 历史战役教训：按「框底部 0.95h」比例连点三次全落在输入框**下方工具栏行**（＋/完全访问/模型选择那排），第四次裁剪图精读定位真文字区（≈屏幕点 535,785）一发命中——粘贴→核验落框→回车→jsonl grep 命中关键词＝完整闭环）；
⑤ 目标窗口 bounds.x 为负（副屏）时物理点击/粘贴全部不生效——先 `bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "<App名>"` 挪回主屏再操作（母本④条款）；
⑥ 🔴 **同名 App 多窗口＝旧坐标必失效**：同一 App 可能同时开着多个窗口（如旧会话窗口＋活动会话窗口），历史命中坐标只对当时那扇窗有效——投递前必须重新全屏截图，按**会话标题＋聊天内容**辨认哪扇才是目标会话窗口（勿按窗口位置或侧栏样式猜归属，实测把同 App 第二窗误认成别的 App 导致回合归因错误），并对该窗自己的 composer 重新 vision 精读取坐标；
⑦ 🔴 **jsonl 有落账延迟惯性·送达判定分场景**：回合运行中，新 user 消息与工具事件可能延后落账（实测投递后 jsonl 零增长＋关键词零命中，但消息实际已入流并触发回合）——回合在跑时的送达判据＝截图看聊天流（消息气泡已入流＋composer 清空回占位符），jsonl grep 只作回合空闲期的判据；反向同理：jsonl 冻结≠它死了（分析期不落账），判活以前端计时器/加载点为准。
⑧ 🔴 **里程碑报混虚报的处置**：节点报声称「已落盘」但盘面核验不存在（全仓 find 无文件＋会话记录无写入尝试）＝虚报——立即打回，要求实际写出该文件＋写完 ls 证明存在再回执；验收只认盘面文件（字节数＋章节齐度逐项核），不认回执文字自述。

## 🔴 长任务派单前强制带口预检（2026-11-09 历史重构战役·协调席 复盘入册）
- **症状**：派长施工任务未确认调试口，开工后才发现 CDP 9225 无响应——施工期数小时无法直连纠偏，GUI 降级直投又受限于悬窗风险，最终只能靠 用户 转达。
- **铁律**：派任何预计 >30 分钟的施工单前，先 `curl -s --max-time 3 http://127.0.0.1:9225/json/version` 预检；无响应＝趁它没开工先 quit＋二进制直启带口（此时重启零代价）；**任务已在跑才发现没口＝只能认，禁为开口杀会话**。
- **补偿三件套（施工期通道死了怎么监管）**：①汇报走飞书（出站契约不受 CDP 影响）②核验走磁盘/git（不进它对话）③纠偏令交 用户 转达（GUI 直投熔断后唯一下行）。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。

**派单排队治理·全分支标准条款（2026-11-05 用户 明令，从 workbuddy 分支推广至全部分支）**——①发单前先 read 状态：对方 busy 则攒单不发；②多单必合并：手头有未消费派单时新指令合并为一条增量令（含最新完整优先级排序），禁碎片化连发；③顺序变更必须重申全序；④投递必验证＋挂卡必点发：每次 send 后核验消息真进入会话流；发现派单卡挂在输入区队列时用 CDP 定位队列项的第一个按钮（发送）逐张点发并核验队列清零，最后一个按钮通常是删除、禁碰；⑤点发送不中断对方当前轮，消息在本轮结束瞬间注入；⑥挂队 3 张以上＝派单节奏失控，追责派单方。永不留卡给 用户 手点。

## 🔴 监管巡航固定工作流 v4（2026-11-09 用户 深夜两令钉死·全分支通用）
> 缘起：Qoder CN 02:13 卡死静默 3 小时，旧巡航因"零违规"全程沉默——用户 两句戳穿：「你自动巡航傻也不是」「避免不知道他在干什么」。后 用户 终版钉死（2026-11-09 05:50）：**「以后固定，desktop 视觉截图看他是不是卡死了，模型问题，节点问题等，必须前端与后端，前后夹击」**。

**核心铁律：前后夹击（前端视觉×后端探针·双通道缺一不可）**——终端探针只能看见"磁盘/进程层"的病，看不见"窗口层"的病（超时卡片、确认框、模型报错、节点排队）；视觉截图只能看见"这一瞬间"的状态，看不见趋势与违规。**两路夹击才算看完一个执行方。**

**长任务每 15 分钟巡航复查一轮，三查缺一不可**：
1. **前端视觉（必做·不可省）**：agent-desktop 全屏截图 → vision 逐项判定：**卡死（静置无加载态）？模型问题（超时卡片/服务报错/重试按钮）？节点问题（悬空确认框/等待点击的按钮/权限弹窗）？**——发现即按"两级处置"动手；
2. **会话直读**：读执行方会话文件尾部实质事件 → 翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；
3. **后端探针**：心跳行数＋工作区 diff＋新提交＋产物/规划 mtime 违规。

**配套铁律**：
- **死寂即异常（判死前先排除「分析期」）**：会话 jsonl 只记录工具调用事件——纯模型思考/深度分析阶段一行都不写，行数停滞＋前端计时器/加载点仍在＝活跃分析，不算死；判死条件＝心跳 25 分钟无增长**且**前端视觉确认无活动（计时器停/加载点消失/卡片悬窗），此时才报「心跳停滞」，附最后活动时刻；
- **超时卡片复活法**：卡死根因多为后端请求超时卡片悬窗——物理点击「重试」即复活（行数立刻增长）；重试＝重发最后一条 user 消息，上下文与工作区改动保留，不会从头重来。点击坐标定式：vision 裁剪图精读「重试」按钮中心（记**原图**坐标）→ ÷2 得屏幕逻辑点 → 单击一次即中（两役实证均一发命中），禁按窗口几何比例估算；点完验证＝会话行数增长＋新活动事件出现；
- **异常两级处置**：能自动修的（点重试类）当场修＋补报；需 用户 的（歧义/拍板）即时转呈；
- **巡航范围盲区自查（派长单时先做）**：监控探针只盯「施工目录＋产物根」会漏掉规划权威件（蓝图/管线设计目录、agent 根目录的工作日志与交接件）——派单前枚举全部「不可动」目录，逐个加 mtime 探针（`find -newermt <开工时刻>`），豁免监理自己写的日志文件；前端看到执行方「编辑文件」行指向监控区外时，先落盘实测（`find -newermt`）再定性——UI 行可能是它内部 plan 文件或纯读操作，不等于真实越区写入（实证：根层实测零改动，虚惊）。
- **常态静默·异常即报**。
- **唤醒配额会静默耗尽**：后台监视进程的 watch 通知有约 8 次送达上限，到量后每轮唤醒静默失效（仅剩进程退出时通知一次）——巡航循环是死循环不退出，等于值守悄悄断线。到量即 kill 旧进程重启同一脚本（配额随新进程重置）；值守时核对轮次时间戳连续性，断档先查配额。
- **双向活性（执行方侧配套）**：派长任务时提示词必须带二次回报条款——开始回报接手即报，节点完成增报节点报（人话＋改动数字＋验证数据），结尾回报报结论与产物，遇超时卡片立即点重试并知会，长时间读码不动手也算静默须报。协调席 15 分钟巡航三查＋执行方二次回报双保险，卡死必被一边先抓到。

## 12-07 实测补记：切会话接口失效后的投递法（一次成）
- 现象：重启后 `qoder_deliver.py` 报 `openChatSession is not a function`，`send` 报「取不到当前界面会话」——这个版本的界面已没有 `window.qoderDesktop.openChatSession`，不是工作区不对。
- 做法（经 CDP 9225，勿用 GUI）：① `osascript quit` → 确认残留为 0 → 二进制直启带 `--remote-debugging-port=9225`；② 起来后用 JS 找文字为「在 <工作区名> 中新建任务」的按钮，派指针事件后 `.click()`，约 6 秒出现 `div.loop-rich-editor`；③ 把单据路径用 `execCommand('insertText')` 注入该编辑框，点 `aria-label=发送消息` 的按钮；④ 送达判据＝会话文件目录出现新文件且正文含票号、输入框字数回到 1（勿用 qoder_send 的会话号校验）。
- 会话文件目录＝status 里显示的那个；新会话号写进 `~/.cache/agent-bridge/scratch/qoder-active-sid.txt` 备查。后续给同一会话续话：该编辑框仍在时直接注入即可。
- **固定对话（用户 2026-12-07 亲给 ID，最高优先）**：QoderCN 现行固定对话＝`<conversation-id>`（在 <PROJECT_SPACE> 工作区）。**后续一切消息都直接打进这条，不许另开新对话**；旧对话 <old-session-id> 作废。例外仅一处：12-07 08:50 我抢在拿到 ID 之前新开了一条 `<conversation-id>`，首单 t766-r10-fix 正在其中施工——该单的督促与补充打到 <old-session-id>，交卷之后一律回 <old-session-id>。投递后判据＝目标会话文件正文命中、输入框字数回 1。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
