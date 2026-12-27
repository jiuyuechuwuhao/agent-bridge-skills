---
name: kimi-code
description: Agent Bridge 分支·Kimi Code——CLI×App 共享会话库双通道：读会话、投递消息。当提到给 Kimi Code 派单、读 Kimi Code 会话时使用。
---

# Agent Bridge · 分支：Kimi Code（2026-10-25 建 · 第 10 条活跃分支）

## 通道定型（实测依据）
**官方 CLI（通道等级 2）× App 共享会话库** —— 同 opencode 的"CLI×桌面 UI 双通道"形态：

- **投递**：`cd <会话cwd> && ~/.kimi-code/bin/kimi -S session_<id> -p "<正文>"`
- **会话库**：`~/.kimi-code/sessions/wd_*/session_*/`（CLI 与 Kimi Code.app 共享；
  **App 的"空间"＝workspace（wd_* 目录），cwd 绑定即归位**——CLI 在 <PROJECT_SPACE> 目录发的会话自动出现在 App 的 <PROJECT_SPACE> 空间，实测：下午 CLI 测试会话 <session-id> 出现在 App 空间内）
- **读**：`agents/main/wire.jsonl` 事件流。关键事件：
  - `turn.prompt`（用户输入）｜`context.append_message`（role=user/assistant 消息）
  - `context.append_loop_event` → `part.type=text`（**assistant 回复正文在此**，think 段在 `part.type=think`）
  - `usage.record`（含 `model` 字段——验证实际用模型的硬判据）
- **模型**：会话绑定 `modelAlias`（profile.bind 事件可见）。当前 项目 会话已绑 `kimi-code/k3.1-pro`（App 内选择）。
  CLI 新会话默认 `kimi-for-coding`；CLI 指定其他模型需先在 `~/.kimi-code/config.toml` 注册
  `[models."kimi-code/k3.1-pro"]` 条目（含 max_context_size），否则报 config.invalid。
  **绕开注册的捷径：在 App 里用目标模型建会话，CLI `-S` 续它即继承 modelAlias（实测 ✓）。**

## 交付判据（不认退出码）
`deliver` = 投递后有界轮询 wire.jsonl：`context.append_loop_event(part.type=text)` 条数增长
→ 取最新 text 为回复。实测两轮：「桥接成功」「复测通过」均闭环 ✓（复现 2 次）。
负样本：`-S` 不带 `session_` 前缀 → 报 "Session not found"（正确报错不误判成功）✓。

## 桥件
`kimi_code_bridge.py`：
```
status                  工作区+会话盘点（CLI 版本/server 心跳/各会话标题+cwd）
spaces                  列 workspace（App 空间映射：wd_<project>_<id>=<PROJECT_SPACE>）
read  <sid>             读事件流（USER/ASSISTANT 尾部 20 条）
send  <sid> "<正文>"    投递（不等回复）
deliver <sid> "<正文>"  投递+轮询验证回复落盘（复测 ✓）
new   <工作区目录> "<正文>"  工作区内新建会话（cwd 绑定→App 空间归位）
launch                  冷启动 App（UI 查看用；CLI 投递不依赖 App 在跑）
selftest                零打扰自检（CLI 在位/心跳新鲜/会话库可读 → 0/2）
```

## 启动依赖与失效条件
| 依赖 | 说明 |
|---|---|
| CLI `~/.kimi-code/bin/kimi`（v0.27.0+） | 投递唯一硬依赖；缺失 exit 2 |
| App 在跑 | **仅影响 UI 可见性与 server 心跳**；CLI 投递不依赖它（离线也能发，App 下次打开可见） |
| OAuth 凭据 | `~/.kimi-code/oauth`+`credentials`（已配置，勿动） |

## 固定工作流程（2026-10-25 全链路实测后定稿）
1. `launch`——App 没跑时带调试口 9228 启动（App 在跑则不动）。调试口=投递后能弹开会话页的前提；
2. `deliver <sid> "<任务>"`——CLI 投递（权威通道）→ 有界轮询 wire.jsonl 等 `part.type=text` 回复落盘；
3. 投递后自动 `_ui_refresh`——CDP 把 App 会话页导航到目标会话，**会话当场弹开**（导航带回声校验，3 次重试防"锁未释放被吞"）；
4. `read <sid>`——从 wire.jsonl 取全部对话（USER/ASSISTANT），核验席核验产出的唯一依据。

### UI 可见性边界（多次实测，如实记档）
- **界面只能显示 App 启动时点的会话状态**（server 启动时对会话库拍快照，CLI 之后补写的回合不进快照）；
- 推论：CLI 新回合的内容在界面出现，**必须重启 App**；桥的"弹开"保证的是会话入口可见+能点开，不保证回合实时刷新；
- 因此**交付判据永远以 wire.jsonl 为准**（核验席 read 核验），UI 仅供 用户 肉眼抽查；
- 侧栏列表同样只认启动时快照，新会话重启后挂出（曾实测：用户 重启后立即看到 CLI 所建会话）；
- **严禁 location.reload() 会话页**：实测会把页面卡死在"正在打开会话…"（需重启 App 恢复）。原地刷新用 `_ui_refresh`/pop 导航（CDP 改地址；会话页 URL 形态 `app://renderer/sessions/session_<id>`，id 直接在地址里）。
- **脱节范围不止新会话（11-12 实证）**：已有会话被 CLI 持续写入时，App 会话管理页的「最后更新」时间戳照旧冻结——前端 registry 完全不感知 CLI 侧写入，用户 拿时间戳当活性判据必误判。**用户 说「看不到」时的处置三层**：①pop 弹开目标会话到前台＋截图核验；②启动原地刷新监听器 `~/.agents/skills/agent-bridge/scripts/kimi_app_livesync.sh <sid>`（轮询 wire mtime→App 正停在该会话页才 pop 重载，不抢屏）；③明说「飞书是正本」——节点报都在飞书，App 端只作抽查。禁与 用户 争辩「应该看得到」。
- **根治方案已勘察封存（任务暂停时留档）**：`~/Downloads/kimi_app_sync_20261112/FINDINGS_PARKED.md`——结论＝App 侧栏可经 Daemon 原生 `:reload` 广播或 CDP 轻量 Pinia 调用实现无感秒级同步，无需侵入官方二进制；恢复该项工作直接从这份档案起步，勿重新勘察。

## 已探明的死路（勿再试）
1. `kimi -S <session-id>`（**不带 `session_` 前缀**）→ "Session not found"——必须用 state.json 里的完整 id（含前缀）。
2. `kimi -m kimi-k3.1-pro`（config.toml 未注册该模型）→ `config.invalid: Model not configured`——先注册条目或用 App 绑定会话再续。
3. `kimi models` / `kimi model list` → `unknown command`——CLI 无模型列表子命令；可用模型看 config.toml 或 wire.jsonl 的 usage.record。
4. 桌面端口 53786 是 App 内部 web 服务（非 CDP）；53782 无 /json——**无 CDP 通道**，GUI 注入路线不存在也不需要（CLI 是更高级别通道）。
5. `~/.kimi-code/server/instances/` 记录 server pid/端口/心跳——只读参考，勿手改。
6. **桥 `send` 对已有会话报 `Session … was created under a different directory`（2026-11-26 实测）**——路径其实一模一样，是桥用的 `-S` 续会话形式被 CLI 拒。改用 CLI 自己提示的形式直跑即可续上：`cd <会话工作目录> && ~/.kimi-code/bin/kimi -r session_<id> -p "<正文>"`（实测一次通：卡在未响应模型请求上的会话一戳即活并交付）。
7. **尾部挂着 `llm.request` 且静默 ≥15 分钟＝模型侧中断**：按第 6 条用 `-r` 戳一句「继续」；复活判据是事件流重新增长并出交付，不认回执话术。

## 🔴 `400 … not a valid moonshot flavored json schema`＝某插件工具的参数格式被服务端拒收，不是模型的问题
- 症状：`kimi -p` 几秒内失败、会话停在 `llm.request`、零计费记录；换模型照样失败；用户 重启 App 也没用。
- 定位：对比「成功过的一次」与「失败的这次」会话里 `llm.tools_snapshot` 的工具数（失败那次会多出几百个）；在失败会话的快照里按报错路径里的字段名（如 `probabilityBetween`）搜到工具名，前缀 `mcp__plugin-<插件>…` 就是插件名。插件工具是异步加载的，所以「同一句话刚才通、现在不通」也属此病。
- 修法：先备份 `~/.kimi-code/plugins/installed.json`，把该插件条目的 `enabled` 改成 false，重试。这是改 用户 的 App 配置——事后明说关了哪个插件、备份在哪、怎么恢复。

## 🔴 CLI 直接派单与判活（不经桥）
- **新单**：`cd <默认工作区> && nohup ~/.kimi-code/bin/kimi -p "<正文>" > 日志 &`——正文只给路径与三件先做的事（派单文件路径＋蓝图路径＋核基线/建树/只读取证），硬规矩列在末尾。**返修**续它自己的会话：`kimi -r session_<id> -p "<正文>"`（id 在上一轮命令行日志尾部的「To resume this session」后；这一行要等它整轮结束才打印——它刚交完、子代理还没收尾时日志里没有，这时从会话库路径取：`ls -d ~/.kimi-code/sessions/wd_*/session_*/` 里事件流含派单文件名的那一个目录名就是）。
- **送达**＝会话 wire 里出现派单文件名；**在干活**仍只认 `usage.record` 在涨。命令行进程会自己退出（活交给后台服务），别拿进程在不在判活。
- **活性要看 `agents/*/wire.jsonl`（含子代理目录）**：它常把实现转给子代理，主会话静默≠停工；取 mtime 最新的任一 wire 读。
- **默认模型的代际**看 `config.toml` 里 `[models."kimi-code/kimi-for-coding"]` 的 `display_name`——用户 说「切到某代模型」指的就是它；投递后核对 `usage.record` 的 `model` 字段。
- **额度字样别用裸 `429` 搜**（工具描述里就有这个数字，恒误报），搜 `usage limit|rate_limit: 429`。
- **它自报的时刻和校验值都要自己重取**：文件名里的时刻、抬头时刻都出过错，自报 SHA 也可能与磁盘不符——时刻自己跑 `date`，校验值自己 `shasum`。

## 身份闸门存档（2026-10-25 核）
- App：`/Applications/Kimi Code.app`（com.kimi.code.desktop v1.1.3）——注意与 Kimi.app（com.moonshot.kimichat 聊天端）、KimiCU.app（ai.kimi.cu）是三个不同 App。
- 本地数据：`~/.kimi-code/`（sessions/config.toml/workspaces.json/oauth）——三环齐备立项。
- 用户 口中的"Kimi-work/Kimi Code"即本分支；「Kimi APP」（聊天端）未建、暂无桥接价值（无 agent 会话库）。

## 待办（下轮可选）
- [ ] config.toml 注册 k3.1-pro 条目，使 CLI 新建会话也能直接 `-m kimi-code/k3.1-pro`（当前新会话默认 kimi-for-coding）。
- [ ] patrol.py ACTIVITY 表登记：`~/.kimi-code/sessions/wd_*/session_*/agents/main/wire.jsonl`。
- [ ] 总纲分支矩阵「kimi ❌」行更新为 ✅（实体文件 patch：`~/.agents/skills/agent-bridge/SKILL.md`）。

**📐 直投前置检查（母本④条款）**：目标窗口 bounds.x 为负（副屏）时物理点击/粘贴全部不生效——先 `bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "<App名>"` 挪回主屏再操作。


**派单排队治理·全分支标准条款（2026-11-05 用户 明令，从 workbuddy 分支推广至全部分支）**——①发单前先 read 状态：对方 busy 则攒单不发；②多单必合并：手头有未消费派单时新指令合并为一条增量令（含最新完整优先级排序），禁碎片化连发；③顺序变更必须重申全序；④投递必验证＋挂卡必点发：每次 send 后核验消息真进入会话流；发现派单卡挂在输入区队列（WorkBuddy 为 .conversation-message-queue-item，各 App 类似结构）时用 CDP 定位队列项的第一个按钮（发送）逐张点发并核验队列清零，最后一个按钮通常是删除、禁碰；⑤点发送不中断对方当前轮，消息在本轮结束瞬间注入；⑥挂队 3 张以上＝派单节奏失控，追责派单方。永不留卡给 用户 手点。

**Kimi 同会话单写者铁律（2026-12-05 事故后机械加固）**——`send`/`deliver` 每次都会新起一个 CLI；多个 CLI 与 App 同时续同一会话＝多方共写同一工作树，曾造成“外部并发改写”假象与重复 finally 语法错。桥件已在 `_dispatch` 加同会话 `flock` 排他锁：第二发送自动排队，不与第一施工重叠。施工期间**退出 Kimi Code App**，App 只作回报查看，不参与同会话施工；发现文件在自己回合之间被改写，立即停手报 协调席，禁止抢文件。旧锁文件在 `~/.kimi-code/bridge-locks/`，进程退出自动释放，不手删。
## 🔴 监管巡航固定工作流 v4（全分支通用·2026-11-09 用户 钉死·正典详见母本）
**核心铁律·前后夹击**（用户 终版钉死）：desktop 视觉截图看「卡死/模型问题/节点问题」＝前端，终端探针看「心跳/diff/违规」＝后端——终端看不见窗口里的卡片，截图看不见趋势与违规，**两路缺一不可才算看完一个执行方**。
长任务在飞期间**每 15 分钟巡航复查一轮三查，缺一不可**：①**桌面视觉**＝agent-desktop 截图→vision 看（超时/确认卡片悬窗——终端探针看不见窗口里的卡片，结构性盲区必须用眼兜）；②**会话直读**＝读本分支执行方会话文件尾部实质事件→翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；③**终端探针**＝心跳行数＋工作区 diff＋新提交＋产物 mtime 违规。
**配套铁律**：死寂即异常（心跳 25 分钟无增长＋任务在飞＝报「心跳停滞」，静默≠平安）；卡死多因超时卡片悬窗——点「重试」即复活（重试＝重发最后 user 消息·上下文与工作区保留）；异常两级处置（能自动修的当场修＋补报·需 用户 的即时转呈）；GUI 直投坑＝点击前必 vision 裁剪图精读「输入框文字区」中心，禁按窗口几何比例盲点。

## 🔴 CLI→App 立即弹开铁律（2026-11-12 用户 明令·实测有效）
**问题**：CLI `kimi -p` 新建的会话不进 App 内存 registry，侧栏刷新刷不出来，用户 在 App 端看不到。
**解法（已实测）**：①App 未带调试口时先带口重启：`osascript -e 'quit app "Kimi Code"'`→`pkill -f "Kimi Code"`→`open -a "Kimi Code" --args --remote-debugging-port=9228`→sleep 12；②调 `_ui_refresh('session_<id>')`（bridge 内置·CDP 把 App 会话页直接导航到目标会话·当场弹开）。返回「✓ App 已弹开目标会话（CDP 9228 → session_…）」＝实锤。
**判据**：用户 能在 App 端当场看到会话＝送达完成；只落库＝未完成。每次 CLI 投递后必做。全分支通用（各 App 带口端口号不同·机制相同）。

## 🔴 新会话工作区铁律（2026-11-13 用户 明令·Kimicode 实证）
**`new` 一律绑 用户 指定默认工作区**：`$HOME/Obsidian/<VAULT>/<PROJECT_SPACE>`——**禁绑子工作树/临时目录/任何其他路径**。
- **原理**：App 按工作区（wd_*）分组·cwd 绑定即空间归位。绑了陌生路径（如 `.worktrees/typeplan-a`）＝App 里冒出陌生工作区或不显示·用户 按项目分组永远找不到——11-13 实证（typeplan-a 会话 用户「时而好时而不好·之前都不行」·改绑 <PROJECT_SPACE> 后立即稳定可见）。
- **施工树与工作区解耦**：会话开在主工作区·**会话内 cd 到 worktree 干活**（CLI 投递 `cd <会话cwd>` 即主目录）。subagent 的 cwd 从来不需要等于施工树。
- **违规成本**：用户 找不到对话＝派单通道形同失效·且换会话重派浪费一轮施工。此前各分支会话全带 `@ <PROJECT_SPACE>` 标·就是这条纪律的既有实证。

## 🔴 重启后现场恢复与会话直读（2026-11-12 实战补全）

- **重启后会话不死**：Kimi Code App 重启后自动续跑在飞会话（wire.jsonl 继续增长）。活性唯一判据＝`agents/main/wire.jsonl` 的 mtime 是否持续增长；「重启了所以停了」是误判，恢复现场先看 mtime 再下结论。
- **带口恢复序**：重启后 9228 必离线。恢复＝`osascript quit`→`pkill -f "Kimi Code"` 清掉无口实例→`open -a "Kimi Code" --args --remote-debugging-port=9228`→`curl 127.0.0.1:9228/json/version` 确认。App 已在跑但无口时，直接 `open --args` 参数被吞（被现存实例忽略），必须先杀再开。
- **`status` 输出的会话 id 是截断的（约 20 字符）**——`read`/`send`/`deliver` 只认完整 id。完整 id 从会话库目录解析：`ls -t ~/.kimi-code/sessions/<wd_*>/ | grep ^session_`（mtime 排序＝最近优先），拿不准归属再看各 `state.json` 的标题。桥 `read` 报「未定位会话」多半就是喂了截断 id。
- **桥 read 失败时的兜底直读**：不反复猜 id，直接解析 `agents/main/wire.jsonl` 尾部 `context.append_message`（role=user/assistant）拿最近实质事件——比桥的解析更抗断，也是「会话直读」三查里最快的一条腿。
- **🔴 send 必现「CLI 超时（300s）」≠投递失败（2026-11-12 CLEAR-4R-FIX 全单实证）**：对方回合在跑时，桥 send 的 CLI 会等确认等到 300s 超时报错——但消息**已排队注入、必然落盘**（当日施工单＋增量令一~八全部如此，jsonl grep 全命中，执行方全部照单消费）。铁律：send 后不等 CLI 回执，直接 `grep -c "<令名>" wire.jsonl` 判落盘；命中即送达，CLI 超时输出丢弃。禁因超时重发（重发＝重复派单）。多行长令也可安全投递（CLI 通道无 composer 1200 字限制）。
- **🔴 额度用尽看得见（2026-11-26 用户 当场点破·实证）**：Kimi 的额度按五小时窗口计，用尽后命令行输出里写的是 `provider.rate_limit: 429 You've reached your 5-hour usage limit`——此时正文照样进会话（`grep` 回读命中），但模型不处理，会话只出不落的 `llm.request`（attempt n/10）重试，看上去像「发到了却不动」。总协调当时只核会话回读、没读命令行输出，把它误判成「我的消息打断了它」，四十分钟没查出真因。铁律三条：①投递后必读命令行输出，见到 `rate_limit / 429 / usage limit` 即报「额度用尽，等窗口重置」（`~/.agents/skills/agent-bridge/scripts/kimi_send.sh`：退出码 3＝额度用尽、0＝已进会话、5＝超时未定；该脚本尚未实跑验证）；②回读到正文≠在处理，在处理的判据是事件流出现 `llm.request` 以外的新事件或产出落盘；③额度恢复后要再发一次继续令——窗口内重试十次会用完，那一轮自己会结束。上一条「超时输出丢弃」只适用于没有额度字样的输出。
- **🔴 死寂探针先查「回合是否已结束」再催（2026-11-12 TYPEPLAN-A 实证）**：wire 静默超 25 分钟先读尾部事件结构——若最后是 todo 更新/工具结果且无 turn 尾注＝可能在跑长测试（npm 套件单轮 10 分钟级），催报一次「回一句正在跑什么」即可，禁盲目判死重启；TYPEPLAN-A 实例静默 30 分钟后一次探针即恢复回报（A2 双向回归跑批中）。

**🔴 「事件流在动」≠「在干活」——只认计费记录在涨（2026-11-26 用户 抓包·同日第二回）**：会话事件流里一串 `llm.request` 且 `attempt` 从 1/10 爬到 10/10、而 `usage.record` 不再新增＝模型请求全部失败，不是在忙。当天实测：Kimi 切到 K2.8 后在一条累计 786 条消息、约 87 万 token 的长会话里，14:28 起每一步请求都失败，我看着事件流还在写就报了「它在干活」，错了 18 分钟。**判活一句话**：`grep '"type":"usage.record"' wire.jsonl | tail -1` 的时间在最近几分钟内且 model 是本次指定的模型，才算在干活。**长会话到头就换新会话**：上下文写满后换模型也救不回来，新单一律新会话＋精简交底（指路径，不灌全文）；半截活由总协调把工作树现场提交、变基后转席收尾。
- **🔴 尾部挂着 llm.request 的静默＝模型侧中断，处置与长活相反（长任务值守铁律）**：wire 尾部最后事件是 `llm.request` 且 mtime 已静默 ≥15 分钟＝请求挂起无响应（provider 侧模型断供），不是在跑长活——长活的尾部是工具结果/todo 更新，模型中断的尾部是悬着的请求。定性即戳：桥 `send <sid> "继续"` 一句短戳，通常一戳即活；复活判据＝wire mtime 前移＋尾部出现新 `llm.request`/事件流滚动，**不认回执话术**。值守阈值取 15 分钟（比 25 分钟死寂线紧——中断拖久了烧的是施工窗口）。探针脚本现成：`~/.agents/skills/agent-bridge/scripts/kimi_night_watch_probe.sh`（60 秒粒度），值守一律 nohup while+sleep 循环跑它到截止时刻自退出，禁 cron。

## App 空间滞后根源解法（2026-12-25 实测）
根因：App 侧栏来自 server 内存 registry 快照，外部 CLI 新建会话不进
registry，界面不实时显示。根源解法不是重启：App 带调试口 9228 启动
（bridge launch），派单后 bridge pop 经 CDP 直接导航弹开目标会话，
当场可见。2026-12-25 实测 pop 成功。App 未带调试口时 pop 跳过，
此时 launch 带口启动一次即可，之后免重启。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
