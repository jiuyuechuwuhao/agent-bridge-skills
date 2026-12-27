---
name: grok-bot
description: "Agent Bridge 分支·Grok Bot（com.anysphere.sand，Electron 42 壳）。读会话（本地 sand-client-persistence 只读）＋向指定会话直投消息（物理点击＋剪贴板粘贴＋回车，零重启）。当提到 Grok Bot 派单、给 Grok Bot 发消息、直投对话时使用。"
---

# grok-bot 分支

## 已验证事实（2026-11-02 实测）

- App：`/Applications/Grok Bot.app`，bundle id `com.anysphere.sand`（Anysphere/Cursor 家产品），Electron 42，v0.78.1。
- 会话（agent）ID 命名空间独立于 Cursor Agents API（`/v1/agents` 只认 `bc-<uuid>`，看不到 Grok Bot 会话）。
- **tev1 API 面（api3.cursor.sh/tev1/v1/*）存在但 grok_ 前缀 API 钥匙 RBAC 403 拒绝——API 直投暂不可行，勿再试。**
- Bot 邮箱（官方能力，可收邮件并采取行动）：`<bot-mailbox>@mail.grokbot.com`（用户 已认领）。邮箱派单＝腿 A（待发信底座，暂缓）。
- 目标会话：`<conversation-id>`＝「`<PROJECT_SPACE>`」。
- 会话列表/最近消息可从 `~/Library/Application Support/Grok Bot/sand-client-persistence/*.blob` 只读 JSON 解析（含 id/name/lastEntry.text/unreadCount），做 read/status 用。

## deliver（首选·CDP 直连·2026-12-04 Grok Bot 1.6.0 实测）

App 带调试口启动（`open -a "Grok Bot" --args --remote-debugging-port=9239`；执行中禁重启）后用 `scripts/grokbot_cdp.py`，零抢焦点：

- **调试口断≠弃用**：先用 `grokbot_read.py`／进程状态判活；空闲就 `quit` 后带口重启。若旧实例无口导致 `open --args` 被吞，先结束旧 `/Applications/Grok Bot.app/Contents/MacOS/Grok Bot` 进程，再 `open -a "Grok Bot" --args --remote-debugging-port=9239`；`curl 127.0.0.1:9239/json/version`＋桥 `status` 双验后派单。执行中禁重启。

```bash
python3 scripts/grokbot_cdp.py status                 # 口通不通、当前会话、对方是否在生成、输入框有无草稿
python3 scripts/grokbot_cdp.py read 6                 # 当前会话最近 6 条
python3 scripts/grokbot_cdp.py deliver "@<派单文件>" --bot "<PROJECT_SPACE>"   # 切会话→核对页头→落框→发送→回读
```

- 握手要 `suppress_origin`（带 Origin 的握手被 403 拒）。退出码：3 对方在生成（勿投勿重试）｜4 输入框有草稿（不覆盖）｜5 没送达（先 read 复核，禁重发）。
- **每条消息（包括通道测试）必须带【回报方式】段**：按主 SKILL「回报目的地菜单」选定项填完整命令（默认中控站 `muse_bridge.py`；菜单第 2 项飞书时 `lark-cli im +messages-send --as user --chat-id <FEISHU_CHAT_ID> --markdown`）、抬头三件套、汇报时间当场跑 date、二次回报两检查点（开始回报＋结尾回报）。2026-12-04 教训：首测只让它「在对话里回一句」＝测试无效——没要求回报，它就不会主动回。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。

## 旧打法·直投消息（剪贴板＋物理点击·CDP 口不可用时的备用·已实测闭环）

**为什么不用 CDP**：带调试口重启 app 会打断 Bot 正在跑的本地工作；物理合成输入路线已实测全闭环（发→达→回→执），无需重启。

**为什么不用 AX type/set-value**：Electron web composer 的 AX 语义操作全是假 ok（坑 8），物理键击才真落框。

步骤（每步产物都要 vision 核验，不认命令 ok）：

```bash
# 1. 锁窗口（主窗口 visible+accessible，弃用负坐标的 30px 隐藏窗）
agent-desktop list-windows   # 找 app_name=Grok Bot 且 bounds 正常的 w-XXXX
# 2. 聚焦＋截屏确认当前会话就是目标会话
agent-desktop focus-window --app "Grok Bot"
agent-desktop screenshot /tmp/gb0.png --window-id <w-id>   # vision 确认会话名
# 3. 剪贴板装弹
printf '%s' '消息正文' | pbcopy
# 4. 物理点击输入框（坐标从步骤 2 截图 vision 换算：屏幕=窗口x,y+图内px/2.22）
agent-desktop mouse-click --headed --xy=<X>,<Y>
# 5. 粘贴＋落框核验（必做，防焦点漂移）
agent-desktop press --headed cmd+v
agent-desktop screenshot /tmp/gb1.png --window-id <w-id>   # vision 核验全文落框
# 6. 发送＋送达核验（必做）：优先 AX ref 点底部「发送消息」按钮——
#    snapshot --max-depth 25 抓 name=发送消息 的 button ref，click @ref 一次命中；
#    return 键只是备用（长文本/焦点漂移时 return 易落空）
agent-desktop snapshot /tmp/gb_s.json ...   # 提取 ref 后：
agent-desktop click "@<ref>"
sleep 6
agent-desktop screenshot /tmp/gb2.png --window-id <w-id>   # vision 核验消息入流＋Bot 回执
```

- 坐标换算：截图约 2.22x retina，`屏幕坐标 = 窗口origin + 图内像素/2.22`；每次窗口移动/缩放后必须重新截图换算。
- 派单纪律：首单小实测；发前确认；邮件/消息不带密钥、token、未发表正文；发完留痕（时间/内容摘要/回执）。
- 打扰控制：Bot 跑批次时直投消息标注「无需停当前工作」。

## send 派单提示词·强制条款（用户 2026-11-02 明令：每条提示词必须携带）

凡给 Grok Bot 派任务的提示词，**结尾必须附加工作流条款原文**：

```plaintext
工作流程补充：需要你弹窗（拍板 A/B/C/D 问答卡）或阶段任务结束需要汇报时，全部以飞书里用我的 ID【飞书账号：<你的飞书显示名>】，实时报到派单选定的回报目的地（默认中控站，见主 SKILL 回报目的地菜单；选飞书指定对话时 chat-id <FEISHU_CHAT_ID>）（lark-cli im +messages-send --chat-id <FEISHU_CHAT_ID>），并在 grokbot 对话流注明「已推送飞书」。
```

要点：①拍板弹窗与阶段汇报两类都要推；②以 用户 飞书身份（<你的飞书显示名>）发送；③实时不积攒；④对话流注明已推送。兜底：协调席 侧弹窗监视器（`~/.agents/skills/agent-bridge/scripts/grokbot-popup-watch.sh`，cron 每 5 分钟）＋自动巡航双监视。后续所有给 Grok Bot 的派单提示词设计、方案书、任务书一律自带此条款，不依赖 用户 手动转述。

## read（会话状态·只读）——v2：终端直读，截图读已退役

```bash
python3 <分支目录>/scripts/grokbot_read.py            # 会话清单
python3 <分支目录>/scripts/grokbot_read.py 7191       # 指定会话
python3 <分支目录>/scripts/grokbot_read.py flow 10    # 完整对话流（各会话日志最近 N 条）
```

**关键发现（2026-11-02）**：完整消息正文缓存在 schema v1 blob（含 `entries` 列表：kind/timestampMs/message.content），不是 leveldb——grep leveldb 全库无命中。注意：①部分 blob 的 value 是字符串需 isinstance 防御；②kind 方向标注不可靠（Bot 回复可能标 send-message），以内容为准；③每会话一个日志 blob，文件名混淆，按内容辨认。

## status 账本

- 2026-11-02 腿 B（对话直投）打通：测试件「直投通道 OK」闭环回执实证。
- 腿 A（邮箱派单）：Bot 侧地址就绪；发信底座待定（QQ/163 授权码＋smtplib 或未来官方 API），暂缓。
- 腿 C（API 直投）：tev1 RBAC 拒绝，搁置等官方开放。

## 实战弯路账（2026-11-02 直投裁决书战役沉淀，六条铁律）

1. **窗口会漂移，坐标必失效**：窗口原点两小时内从 (141,120) 漂到 (23,120)，按旧坐标连点三次全空。铁律：每次直投前 `list-windows` 重取 bounds＋重截图重换算，禁止沿用上轮坐标。
2. **结构化问答卡（A-D 选项＋自定义回答框）是更好的落点**：粘贴进 D 选项的自定义回答框后以「提交」结构化回话，Bot 处理更精准；主 composer 用于自由对话。
3. **「提交」类底部按钮＝AX ref 语义点击（真有效）**：坐标连点两次不中后，`snapshot --max-depth 25` 能抓到底部原生栏按钮（如 `提交`）的 ref，`click @ref` 一次命中。优先序：AX ref 点击 > 坐标物理点击。
4. **粘贴后必须截图核验落框**（本次战役：两次假成功——命令 ok 但文字落在空焦点）；发现落进选项卡时将错就错反而是优解。
5. **读会话两条腿（v2 已固化）**：快状态＝`grokbot_read.py`（schema v4 rows：会话名/最新一条/unread，秒出）；全对话流＝`grokbot_read.py flow N`（schema v1 entries blob 直读全文＋时间戳，秒出——leveldb 无正文，勿再 grep）。entries 的 kind 方向标注不可靠（Bot 回复可能标 send-message），以内容为准；部分 blob 的 value 是字符串，解析须 isinstance 防御。
6. **API 直投死路勿再探**：tev1 面 RBAC 403（grok_ 钥匙域不对），`/v1/agents` 只认 bc-<uuid>。
7. **证据对账铁律（表演绿一票否决）**：验收结论只认执行方落盘的原始门禁 JSON/日志直读，不认它的总结表——实测抓到过证据文件写「全绿 blocker 0」而同目录原始 JSON 仍有 6 blocker；另警惕短名/前缀缓存旧文件覆盖权威文件（读门禁数据先看 mtime 是否晚于最新槽位重跑）。
8. **blob 快照有延迟**：直投后立即 flow 读可能看不到刚发的消息（持久层异步落盘），送达核验以窗口截图 vision 为准，blob 回读作二次确认。

## 弹窗直通飞书＋自动监视（2026-11-02 立·用户 明令）

- **规则二（已告知 Bot，永久生效）**：Bot 每弹一张拍板卡（A/B/C/D 问答卡），必须同时用本机 lark-cli 以 用户 身份把「问题＋选项原文」实时推到 Home DM（`<FEISHU_CHAT_ID>`），命令模板：`/opt/homebrew/bin/lark-cli im +messages-send --chat-id <oc_...> --text "【Grok Bot 请拍板】<问题>（A …／B …）"`；只发问题与选项，不带凭据/产物正文。
- **兜底监视器（零 token cron，every 5m）**：`~/.agents/skills/agent-bridge/scripts/grokbot-popup-watch.sh`——轮询 grokbot_read.py 快照，新文本命中弹窗特征（如何处理/怎么处理/等你/待你/请选择，或问号结尾＋A 选项标记）即经 auto-cruise notify.sh 推 Home DM；状态存 `~/.cache/agent-bridge/grokbot-popup.state` 防重报。
- **自动巡航联动**：绕过 dispatch.sh 的手动派单后必须手工 `cruise.sh start --until HH:MM --watch ...`（实测连发多单没点巡航被 用户 纠正）。汇报/弹窗一律以 用户 名义（lark-cli 用户身份）进 Home DM，不用文件交付。

## 弯路账补遗（2026-11-03 主线派单）
9. **副屏负坐标窗口物理点击不生效**：窗口在第二块屏（bounds.x 为负）时，坐标换算再准、mouse-click 也三次全落空（还会误弹 composer 上方的 combobox 菜单）。解法＝先把窗口挪回主屏（用户 手动或 AppleScript set position），bounds.x>=0 后一次成功。**直投前必查 bounds.x**；deliver 脚本自动探测只认 x>=0 窗口就是这个原因，负坐标窗口必须先挪。
10. AX 树里 composer 对应的是 combobox「输入框操作」——**click 它弹的是附件/技能菜单，不是聚焦输入框**；composer 聚焦只有物理点击一条路。
**副屏根治（11-03）**：`bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "Grok Bot"` 一键挪回主屏（真实往返实测✓）——不再依赖 用户 手动挪窗；deliver 流程第 0 步＝查 bounds，负值先跑此脚本。

## 弯路账补遗二（2026-11-04 返修战役）
11. **窗口几何以 System Events 为准，勿信 agent-desktop bounds**：同窗口 agent-desktop 报宽 1188、System Events 实测 580——按过期 bounds 换算的坐标三次点击全落空。铁律：点击前 `osascript` 取真实 `{position, size}`，composer 位置按窗口相对比例算（约 x+0.45w, y+0.96h），粘贴后截图 vision 复核。
12. **切会话后 composer 归属必须 vision 确认**：重启/切换后输入框显示「给 <目标会话名> 发消息」才可粘贴；DOM 抓到的「标题候选」是最近打开列表，不等于当前对话——归因以侧栏高亮项为准（此条与 workbuddy 分支归因铁律同源）。
13. **派单回执 ok:false＝校验未过，降级读盘委托**：长派单直接 send 校验失败时，把全文落盘（~/Downloads/<名>.md）再发一条短消息指路文件路径——已实证两分支通用（grok-bot/workbuddy）。
14. **拍板卡主 composer 文字通道 > 弹窗坐标点选**：弹窗选项文字坐标连点多次不中时立即停手，把裁定（"A：…"）粘贴进主 composer 回车发送，Bot 当作裁定执行并出接单回执（实测多轮闭环）；不在弹窗上反复试坐标。
15. **粘贴前锁焦点**：osascript set frontmost 目标进程并校验 `first process whose frontmost is true`＝目标名后才可粘贴——相邻聊天窗（飞书 DM）驻留前台时 cmd+v 会落进它的 composer，一次 return 就把派单文误发进聊天（实测发生过）。**用户 2026-11-06 17:05 令：粘完即回车，不做发送前截图核验、不反复看——直投就是派发，速度优先**；发送后只做一次 `grokbot_read.py <id>` 回读判定，未见到新条目才回头排查。
16. **macOS 系统级权限弹窗 agent-desktop 点不动，走 System Events**：osascript 反复调用会触发「osascript 希望添加此App的操作」弹窗（UserNotificationCenter 进程），它悬浮在最上层且 mouse-click 全部落空——解法：`tell application "System Events" to click button "允许" of window 1 of process "UserNotificationCenter"`，一次命中。不处理它＝后续所有 osascript frontmost/点击被弹窗遮挡，直投全瘫。
17. **发送键不进 AX 树，Return 是发送路径但要按两次**：composer 右侧蓝色发送键在 `snapshot --interactive-only` 里查不到（只暴露「开始语音输入」「发起语音聊天」两键）；按 AX bounds 推算发送键坐标多次落空。**固定工作流（用户 2026-11-16 修正版）：① 取 bounds → ② 点 composer（约 x+0.55w, y+0.95h）→ ③ cmd+v → ④ return 连按两次（单击 Enter 不击发，双击才发送——单按一次文本滞留框内假滞留实症）→ ⑤ 最后只做一次 `grokbot_read.py <id>` 回读。** 回读到新条目＝送达；没读到才回头排查。
18. **截图宽高随窗口缩放变，坐标换算须每次重取**：同一窗口从 928pt 缩到 659pt 时，截图 px 从 2080 变 1542；用旧缩放比换算必错。铁律：每轮 `osascript get {position,size}` ＋新截图重算，禁用上一轮坐标。
19. **长消息落框后截图只能看到尾部**（输入框自动滚到底），这不是失败；判据改看「末段 MARKER 是否在框内」＋发送后 blob 回读。

## 弯路账补遗三（2026-11-07 全链重产战役）

20. **误发污染与清理**：坐标落空的粘贴＋回车会打进当时前台的聊天窗（通常是飞书 用户 DM）并**真实发出**＝用户 收到命令垃圾（实测连发三条）。处置：①可疑投递后先截目标窗对话流核验气泡（blob 回读有延迟，截图更快）②检查飞书 composer 有无堆叠草稿，cmd+A＋Delete 清掉 ③已发出的垃圾逐条告诉 用户 可删（只含路径/命令，无密钥）。预防＝粘贴前用 System Events 确认目标进程 frontmost。

21. **跑批中回读长期不更新＝正常**：Grok 只在里程碑回话，STATUS 问询可能十几分钟无回应——判据＝目标窗对话流里你的消息气泡已出现（送达）＋盘上产物目录持续有新写入（在干活）。禁止因回读没动静就重发（重发＝重复派单）。

## 派单文格式（历史实证·两轮闭环）

- **要意见＝会签三问**，不要问「有没有意见」：①做不到的条款（缺输入／缺工具／依赖未接线）②写不清会导致它自选的歧义（点名章节）③缺件（模板／排期／分支）。要求结论二选一：逐条列项，或「无意见，X 可执行」。实测它会认真回「不是无意见」并列出真问题，这是好信号。
- **开工令四段**：①任务（只产哪几件，其余一律不动）②路径钉死（规划／模板／地图／排期／上游产物／示例材料，逐条绝对路径）③硬规则（禁什么＋必须什么，如禁 cascade、禁改列、断崖归零、承接规则）④交付（文件清单＋各自行数＋自查结果＋推飞书＋MARKER）。
- **它按绝对路径直读本机文件**（Obsidian／Downloads 均可），不必全文注入；但给路径时带上版本与行数，便于它核对是不是最新稿。
- **回执判据**：`grokbot_read` 回读到它对开工令的确认＋最终落盘文件；「收到」只代表接单，不代表完成。
- **编号引用**：它会在回执里引用 O3／T1 等编号；审批项关闭后编号保留不复用，避免它引错。


**派单排队治理·全分支标准条款（2026-11-05 用户 明令，从 workbuddy 分支推广至全部分支）**——①发单前先 read 状态：对方 busy 则攒单不发；②多单必合并：手头有未消费派单时新指令合并为一条增量令（含最新完整优先级排序），禁碎片化连发；③顺序变更必须重申全序；④投递必验证＋挂卡必点发：每次 send 后核验消息真进入会话流；发现派单卡挂在输入区队列（WorkBuddy 为 .conversation-message-queue-item，各 App 类似结构）时用 CDP 定位队列项的第一个按钮（发送）逐张点发并核验队列清零，最后一个按钮通常是删除、禁碰；⑤点发送不中断对方当前轮，消息在本轮结束瞬间注入；⑥挂队 3 张以上＝派单节奏失控，追责派单方。永不留卡给 用户 手点。
## 🔴 监管巡航固定工作流 v4（全分支通用·2026-11-09 用户 钉死·正典详见母本）
**核心铁律·前后夹击**（用户 终版钉死）：desktop 视觉截图看「卡死/模型问题/节点问题」＝前端，终端探针看「心跳/diff/违规」＝后端——终端看不见窗口里的卡片，截图看不见趋势与违规，**两路缺一不可才算看完一个执行方**。
长任务在飞期间**每 15 分钟巡航复查一轮三查，缺一不可**：①**桌面视觉**＝agent-desktop 截图→vision 看（超时/确认卡片悬窗——终端探针看不见窗口里的卡片，结构性盲区必须用眼兜）；②**会话直读**＝读本分支执行方会话文件尾部实质事件→翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；③**终端探针**＝心跳行数＋工作区 diff＋新提交＋产物 mtime 违规。
**配套铁律**：死寂即异常（心跳 25 分钟无增长＋任务在飞＝报「心跳停滞」，静默≠平安）；卡死多因超时卡片悬窗——点「重试」即复活（重试＝重发最后 user 消息·上下文与工作区保留）；异常两级处置（能自动修的当场修＋补报·需 用户 的即时转呈）；GUI 直投坑＝点击前必 vision 裁剪图精读「输入框文字区」中心，禁按窗口几何比例盲点。

## 弯路账补遗四（2026-11-16 终审外审战役）

22. **挪屏后定桩坐标必失效，误发先查落点**：窗口挪到右侧小屏（System Events 实测 origin 2144,217）后，send 脚本老桩（377,918）打在别的应用区域——exit 0 是假绿。规程：①挪窗后立即 `osascript get {position,size}` 重取＋窗口截图 vision 精读 composer 中心重算定桩（脚本 GB_X/GB_Y 默认值同步改）；②误发后先核目标窗对话流＋被误点应用 composer 是否为空，确认无文本外泄再继续；③本次实测误点 Antigravity 侧栏＝粘贴未入框、无外泄，但必须走完这道核验。
23. **用户 正用机时禁 headed 鼠标点击/抢焦点注入**：直投的 mouse-click --headed 会反复抢走 用户 正在用的窗口焦点——用户 当场纠正两次。规程：用户 活跃用机期间 GUI 注入一律改约或延后；文本已在对方 composer 内时，最后的发送动作（双回车）交 用户 亲按（墨迹熔断＋人在机前，一秒完成）优于 agent 反复尝试。
24. **grokbot_send.sh 定桩已更新**（GB_X/GB_Y=2550,816 右侧小屏·composer 中心经 vision 精读换算）；挪窗后再失效属预期，按 22 条规程重定桩，勿视作脚本 bug。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
