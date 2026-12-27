---
name: agent-bridge-codex
description: Codex APP 分支：读它的会话目录与轨迹（经 CDP，非 CLI）。
version: 0.1.0
author: <your-username>
license: MIT
metadata:
  coordinator:
    tags: [codex, chatgpt-app, cdp, agent-coordination, bridge-branch]
    related_skills: [agent-bridge, zcode-bridge]
---

# Agent Bridge · 分支：Codex APP

## 🔴 派单归属铁律：复用指定对话，禁擅自新建空白对话（2026-12-27 Owner 当场纠正）

- **默认且优先：打进 Owner 指定的既有对话**（指定 threadId／标题），它从属于指定项目空间。任务新、对话空闲、上下文轻，都不是新建对话的理由；上一对话没干什么、没满、没坏，就继续用它。
- **禁裸 `spawn`，禁点侧栏「新聊天」派单。** 桥的 `spawn` 只点全局「新聊天」，不选项目、不验 cwd，建出的对话落在项目空间外（实证 cwd 变成 `~/Documents/Codex/<日期>/...`，而指定对话 cwd 是项目目录），等于派错地方。此前技能只写了 spawn 机制、没写归属门禁，还在多会话段落把「spawn 新会话接手」写成正道，这是技能层面的缺口，已按本条收紧。
- 新建对话只许两种情形：① Owner 明说新开；② 旧对话实证不可用（上下文稀释反复犯同类错／死会话送不进话），且先报 Owner。两种情形都必须**在指定项目空间内新建**：先建空白对话、核新会话 `session_meta.cwd` 与指定项目路径一致（或其子目录），再发派单正文；cwd 对不上立即停手，不发正文、不报送达、不拿项目外对话凑数。项目内新建路线未端到端实测前，不许拿 `spawn` 代替。
- 桥已加硬闸：`spawn` 必须同时带 `--project <项目绝对路径>` 与 `--reason <Owner明令或旧对话不可用实证>`，缺一直接拒绝、不碰 UI；建后 cwd 与 `--project` 对不上返回码 3 并明报项目外。带齐参数也不等于合规，理由不成立照样不许跑。
- 派单前三核：当前显示／`--target` 命中的是不是指定对话、其 cwd 是不是指定项目、rollout 是不是指定 threadId。三核有一不对，停手查清，不许改走新建。
- 探针禁令：`--help` 之类探针不许当正文发进对话（`send --help` 曾被当正文送出）；桥已拦截 help 词作正文。

## 冷启动铁律（用户 2026-10-18 指定）

**启动入口唯一：Codex++**（/Applications/Codex++.app，com.bigpizzav3.codexplusplus）。
Codex 本体 = ChatGPT.app 内的 Codex 框架（CDP 9229）。
本体没开时，**禁止直接 open ChatGPT.app**——一律 `codex_bridge.py launch`：
它只开 Codex++ 插件端、由插件拉起本体，然后轮询 CDP 9229 就绪（60s 上限）。

## When to Use（何时用）

- 要知道 Codex **桌面 App** 在干什么、有哪些会话、干到哪了
- 要判断它是活着还是收工（手工收工通知）
- （写通道打通后）向 Codex App 派单

**⚠️ 本分支对接的是 Codex 的【桌面 App】，不是 Codex CLI**（用户 明确要求）。

## 本体与通道（全部实测）

```
本体：/Applications/ChatGPT.app（内含 Codex Framework · v154.0.8037.98）
      另有第三方增强 /Applications/Codex++.app（com.bigpizzav3.codexplusplus 1.5.0）

读 ① CDP 127.0.0.1:9229 → window.electronBridge.getInitialSidebarBootstrap()
      ⇒ 会话目录：threadId / displayTitle / cwd / modelProvider / 时间戳  ★主力
   ② ~/.codex/sessions/<Y>/<M>/<D>/rollout-*.jsonl
      ⇒ 会话内容（与 ZCode 的 rollout 同族：JSONL，首行 session_meta{ session_id, cwd }）
      ⇒ 尾行常见 event_msg/task_complete + last_agent_message
   ③ CDP → electronBridge.subscribeToWorkerMessages（可订阅 worker 消息，待用）

写 候选（尚未验证 —— 不要当能力用）：
   ① ~/.codex/ipc/ipc.sock      Unix socket，由 ChatGPT.app 持有（多连接），协议未知
   ② CDP → electronBridge.sendMessageFromView   参数形状未定（native code，需翻 bundle）
   ③ CodexPlus :57321 的 HTTP 后端（第三方 App，非官方；已有 {"status":"failed","message":"未知后端路径"}）

CDP 速记：
  GET  http://127.0.0.1:9229/json/list        列可调试目标
  WS   <webSocketDebuggerUrl>                 Runtime.evaluate 可读 App 内部状态
  页面：title=ChatGPT（app://-/index.html）；electronBridge 暴露 20+ 方法
```

## 用法

```bash
B=~/.agents/skills/agent-bridge/branches/codex/codex_bridge.py

python3 $B launch      # 冷启动：只开 Codex++ 由它拉起本体，轮询 CDP 9229 就绪（见顶部铁律）
python3 $B status      # ChatGPT/Codex++ 进程 + ipc.sock + CDP + rollout 计数
python3 $B sessions    # 会话目录（经 CDP，threadId/时间/标题/cwd）
python3 $B read        # 最新会话的事件尾部（含 task_complete 与它的收尾话）
python3 $B progress    # 收工检测（手工通知，比对上次报告的文件大小）
```

## 能力现状（按「能力断言三条件」标注）

| 能力 | 状态 | 证据（2026-10-06 实测） |
|---|---|---|
| status | ✅ 已通 | 19 个 ChatGPT 进程 / 2 个 Codex++ / ipc.sock 在 / CDP flavor=prod / 32 个 rollout |
| sessions | ✅ 已通 | CDP 读出 24 条会话（threadId + 标题 + cwd + 时间），全部指向 项目 项目 |
| read | ✅ 已通 | 最新会话尾部 8 条事件，含 `#912 event_msg/task_complete` + `last_agent_message` |
| progress | ✅ 已通 | 首次登记基线 5,660,487 B；报「■ 已静默」 |
| **send** | **✅ 已通（2 次复现）** | ① 手敲 CDP：向「Agent Bridge.」会话注入复验结果全文 → rollout +52,865 B，`#918` 含该文本，它回 `#921` 长回复；② 经本适配器 `send` 发自检消息 → rollout +9,113 B，尾部出现 2 次，它回「收到，已记录。随时待命」。负样本待补 |

## send 的机制（写通道 · 脚本级，零 GUI 坐标）

```
① 定位输入框（几何，稳健）：[role=textbox] 中「宽度>200 且 y > 窗口高×0.55」的那个（取 y 最大者）
   —— 必须这样筛：切换会话后 document.querySelector('[role=textbox]') 会命中侧栏搜索框
② 聚焦：纯 JS 的 el.focus()（实测 activeElement 立即变 true）
   ✗ 不要用坐标鼠标点击：App 窗口非前台时 CDP 鼠标事件被丢弃（实测无效）
③ 注入：document.execCommand('insertText', false, 文本)（React 认）
   兜底：CDP Input.insertText
④ 发送：对发送按钮做 JS 的 btn.click()（同样不受窗口前台影响）
   找按钮：文案（发送|排队|Send|提交）→ 几何兜底（输入框同行、最右的按钮）
   兜底：CDP 回车键
⑤ 三轮重试 + 自校验：输入框被清空（长度 ≤1）才算发出

判据（唯一）：~/.codex/sessions/.../rollout-*.jsonl 增长，且新行含该文本
失败信号：NO_PAGE / NO_INPUT / NO_BUTTON / INSERT_FAILED / STILL_FILLED
```

### 两个真坑（血证 · 2026-10-06）

```
坑 1：空输入框的长度是 1，不是 0
  ⇒ 用 `if (len === 0)` 判断"需要注入"会永远不成立，症状是恒报 INSERT_FAILED。
  ⇒ 正确：`if (len <= 1)`。

坑 2：坐标鼠标事件在窗口非前台时被丢
  ⇒ 症状：click 明明落在正确坐标，activeElement 仍是 MAIN，注入失败。
  ⇒ 正确：聚焦用 el.focus()、按钮用 btn.click()，全程不依赖鼠标坐标。
```

### 指定会话投递

```
send <文本> --target "<会话标题片段>"     # 先按标题选中会话，再投递
会话在跑时发送按钮会变形为「排队」（排队投递），空闲时为「发送」——文案策略里两者都要匹配。
```

### 忙碌态 UI 状态机（实测核实的按钮变形规律）

```
空闲 + 空输入  → 无发送钮
空闲 + 有文字  → 发送钮
回合运行 + 空输入 → 「停止」钮
回合运行 + 有文字 → 「排队」钮（点后文本进排队栏，输入框清空）
```

排队栏 DOM：`[class*="_rail_"]` 容器内每条消息一个 `[class*="_item_"]`，
条目上三个按钮：**「引导」**（＝投进当前回合的直投控件，已实测证实）/「删除排队的消息」/「排队消息操作」。

### 忙时直投（已实现：排队 → 「引导」＝注入当前回合）

```
「引导」就是直投控件：点它后消息不打断回合、直接进当前上下文
（判据＝目标 rollout 出现消息正文，实测两次落盘命中）。
codex_bridge.py deliver 忙时路径：注入文字 → 点「排队」→ 在排队栏按正文前缀找到
  [class*="_item_"] 条目 → 对条目上的「引导」按钮 JS click → 轮询 rollout 命中正文；
  「引导」找不到才兜底报 exit 4（QUEUED）。
注意：JS click 后消费有秒级延迟（React 状态→下一模型步才落盘），验收必须轮询、不能点完即判。
```

### ✅ INSERT_FAILED 根治：原子绑定发送法（2026-11-18 实战验证）
```
根因：桥的注入与发送是两个阶段——注入成功后发送阶段失败（按钮择页/焦点/React 状态），
留下「文本在框里但没发出去」的半截态（用户 视觉确认文本已进框·桥却报 INSERT_FAILED）。
正解＝一个 CDP 脚本内原子绑定四步，禁分步回看：
  ① 验框：读最后一个可见 [role=textbox] 的内容·确认含我单文本特征词（如「并行池」）
     ——含则不重复注入（防重复派单）·不含才注入
  ② 发送绑死：b.focus() → 找「发送/Send/排队」按钮 btn.click()；无按钮兜底
     KeyboardEvent keydown+keyup Enter 双发（都对同一 b 元素·800ms 内完成）
  ③ 自校验：800ms 后读框剩余长度（发送成功框会清空）
  ④ 落盘轮询：锁定目标 rollout 文件 size 增长（30s 窗）＝唯一判据
实测（2026-11-18 08:53）：此法一次通·rollout 17→26 行·正文命中×2·Codex 正常消费开工。
### ✅ 「打进了框、没按发送」根治（用户 2026-11-25 当场抓包）
```
症状：派单后文本进了输入框却没发出（用户 在界面看得见），桥报 FAIL:NO_SEND_OR_QUEUE_BUTTON。
根因：找发送／排队钮用的是「与输入框中心的竖向距离 < 130px」——长消息把输入框撑高
      （实测 260px），发送钮掉到窗口之外，桥以为没有按钮；注入与发送又分两步，留下半截态。
正解（已改进桥）：按输入框纵向范围定位（钮在输入框顶边附近～底边下方 90px 内）。
      派单铁律＝注入与发送一步到位，回执必须见「正文命中 rollout」才算送达；
      报 NO_SEND／INSERT_FAILED 一律视为「文本滞留框内」——先读框、点发送（忙时点排队→引导）、回读，
      禁直接重发（会重复派单）。
```

### 半截态救援（文本滞留输入框时用这个，禁直接重发）
```
node ~/.agents/skills/agent-bridge/branches/codex/codex_composer_rescue.mjs "<滞留正文里的一段特征文字>"
```
它先读框：框里不是含该特征文字的文本就什么都不做（防重复派单）；是，则空闲点「发送」、忙时等排队行出现后点「引导」直投，
最后打印投前／投后框内长度。送达仍以目标会话 rollout 出现正文为准（`grep -c "<特征文字>" <rollout>` ≥1）。
11-25 20:00 实测：桥在忙时报 NO_SEND_OR_QUEUE_BUTTON，本脚本一次救回。

### 连续报 NO_SEND_OR_QUEUE_BUTTON：先读框里是谁的文字
```
框里只要留着半截文本，后续每条 send 都会失败——滞留的往往是自己更早一条只注入了一半的消息。
流程（只读优先）：
  ① 先只读看框：一段小 CDP 脚本读最后一个宽输入框的内容头尾＋现有按钮名（发送／排队／引导／停止），不改任何东西
  ② 框里是自己的旧消息 → 用「那条旧消息里的特征文字」跑救援（忙时点「引导」），把框清空；
     清空后再发新消息（新消息才发得进去）
  ③ 框里不是自己的文字 → 不动（可能是别人没发的草稿），改等或换通道
回读时序：点「引导」后消息要等下一模型步才落进 rollout，数十秒到两分钟内 grep 为 0 不等于没送达——
  轮询至少两分钟再判；判据是解析 rollout 里该条用户消息的头尾与发出的全文一致。
```

### 🔴 11-27 根治：打进框与按发送绑死，没按到就自动补，不许把半截态留给下一条（用户 当场抓包·11-25 同类复发）
```
复发实况：重启后 Codex 在跑、出按钮慢，桥等 12 秒没等到发送/排队钮 ⇒ 直接报
  FAIL:NO_SEND_OR_QUEUE_BUTTON 退出——文字留在输入框，「像在空中一样」。
另一处假送达：send_msg.sh 用 `cut -c1-14` 取特征短语，碰到多字节边界报
  Illegal byte sequence ⇒ 特征为空 ⇒ `grep -c ""` 恒命中 ⇒ 一直显示「回读 N 行」。
现在的机制（都在桥和发送脚本里，不靠人记）：
  ① 没等到按钮：再等最多 30 秒（每半秒推一次 React）；等到就照常点发送／排队→引导；
  ② 还等不到：回车兜底（先聚焦输入框再 JS 回车＋CDP 回车）；
  ③ 仍失败：桥自动跑救援脚本（框里确实是本条才点，别人的草稿不动），再按 rollout 认正文；
  ④ 特征短语改用 python 取前 14 个字；发送脚本三分钟内没在会话文件里读到正文 ⇒ 退出码 1。
实测 11-27 09:19–09:22：滞留那条经救援一次送达；修后实测消息「通道实测」一次送达、无重复，Codex 回「正常抵达」。
规矩（给所有席位通道通用）：注入与发送是同一步；任何「ok」回执都不算送达，
送达只认会话文件里出现这条正文；失败必须自动补按并明说，禁留半截态、禁直接重发。
```

### ⚠️ 遗留调试点：FAIL:NO_SEND_OR_QUEUE_BUTTON 间歇出现

```
症状：忙碌会话实投时桥报找不到发送/排队按钮，同屏独立探针却能看到。
已修：CDP 多 target 择页（总纲 §B-2）——多窗口会开多个同 URL target，
      选错页=按钮全不可见；已改为「首个 type=page 优先 + 有底部输入框才采用」逐页探测。
若复发：先跑独立探针比对「探针看到的按钮行 vs 桥查到的」，定位是择页问题还是
      输入焦点/React 状态未同步（execCommand 注入后必须补 input/change 事件）。
```

### 🔴 多会话并行（2026-11-29 实战·三条假送达一次发错对象后钉）
- **桥只投「当前显示的对话」**。同一时间常有多个 Codex 会话在跑（旧会话没停透、spawn 的新会话、还在等回执的），发话前先答得出「现在显示的是哪一个」：`node ~/.cache/agent-bridge/scratch/codex_last_msg.js` 看面板头（首条用户消息的开头＋开工时刻）；拿不准就别发。
- **送达只认每条唯一的记号**：消息首行带当场取的「时:分:秒」，发完跑 `grep -c "<时刻>" <目标会话文件>`——只有该收的那个会话文件命中才算数。`send_msg.sh` 已按此改（首行无时刻才退回首行前 14 字，同前缀会假命中）。
- **按标题定向（`--target`）只对左栏里短标题有效**（匹配要求单行且 ≤90 字；自动标题＝首条用户消息全文，基本都超长）。同一份文本先后 spawn 两个会话，左栏两条同名，分不清——**派单文本不要复用旧文件名**（写文件报「拒」就停下读完，换新文件名）。
- **给别的会话送不进话时的正道**：等它这一轮自己结束（会话文件末尾出现 `task_complete`）或停掉（`codex_stop.js` 只停当前显示的那个，点完回读「哪个会话文件末行是 turn_aborted」再报「已停」），确认它不再动那棵树，再按顶部「派单归属铁律」处置：先报 Owner，获准后在指定项目空间内新建并核 cwd 后接手同一棵树（派单里写明「树已有改动，接着做，别重做」）；禁裸 spawn、禁项目外新对话。
- **几个会话同时跑全量会出假红**（`spawnSync ETIMEDOUT` 类，如环 154／93／94）：老红名单以单跑复核为准，别把并发超时记成老红。
- **送不进话的老会话会自己去飞书找裁定**：桥只投当前显示的对话，但在干活的老会话收不到时会用 lark-cli 翻你们的飞书对话找最新指令——裁定直接发飞书即可，不必硬送进会话；判据是它随后的动作对得上裁定内容。
- **巨型会话（rollout 上百 MB）约每 9 分钟压缩一次，先读动作再定性**：在逐段核对自己的改动、或翻飞书＝在收尾或在找指令，不是空转；工作树长时间一行不变、动作只是反复重读自己的 diff，才是打转，那时才停会话换最小指令重派。
- **它交「卡点报」比交「已完成报」更可信**：逐条带文件行号的「哪条没接进生产、谁在调、谁没调」可直接当返修清单用；回它时按它列的顺序给绿灯并写清口径。

## 复用来源（不重造轮子）

```
· rollout 读法        ← 与分支 zcode 同族（JSONL + 尾读），逻辑直接搬
· 收工检测/状态文件    ← 与分支 antigravity-ide 同一套（~/.cache/agent-bridge/agent-bridge-progress.json）
· 「发现内部通道」的路  ← 与分支 antigravity-ide 同法：先找 App 的调试口（CDP/RPC），再翻 bundle
```

## 相关

- 套件总纲：skill `agent-bridge`
- 同类分支：`branches/zcode`（信箱）、`branches/antigravity-ide`（Connect RPC）

## 启动依赖（硬约束）

| 依赖 | 缺了会怎样 |
|---|---|
| **ChatGPT.app 必须在运行** | 投递不可用（CDP 9229 不可达）；**读仍可用**（rollout 文件在盘上，`read`/`sessions` 照常） |
| 会话必须存在 | 无 rollout ⇒ 无从投递 |

诊断：`python3 codex_bridge.py status` → `ChatGPT.app 进程` > 0 且 `CDP(9229): ✓`。

## 已探明【不通】的路径 / 已知坑（勿重试）

| 项 | 说明 |
|---|---|
| CDP 选页按 title | **会误命中 `app://-/index.html?initialRoute=%2Favatar-overlay`（浮层页）**；必须按 `url === 'app://-/index.html'` 精确选主窗口 |
| 送达校验拿"最新文件"比大小 | **假阴性**：新回合会新建 rollout 文件 ⇒ Δ 为负（实测 Δ-18,206,530 B 误判失败）。必须锁定**目标会话自己的文件** |
| 空输入框长度 = 1（不是 0） | 判"已清空"要用 `<= 1`，否则永远判不通过 |

## 🔴 双向出站契约（2026-11-03 实测通过·A档）
Codex 可执行 shell → 出站汇报条款实测通过：下行 send 送达（rollout 命中）＋按派单选定目的地执行二次回报（如菜单第 2 项 lark-cli 自推飞书 `<FEISHU_CHAT_ID>`）实证送达＋对话流注明已回报与退出码。
**今后派 Codex 的每条提示词结尾必带**：
`工作流程补充：需要你弹窗（拍板问答卡）、阶段性任务完成需要汇报、或异常中断/恢复时，全部以飞书里用我的 ID【飞书账号：<你的飞书显示名>】实时报到派单选定的回报目的地（默认中控站，见主 SKILL 回报目的地菜单；选飞书指定对话时 chat-id <FEISHU_CHAT_ID>）（/opt/homebrew/bin/lark-cli im +messages-send --chat-id <FEISHU_CHAT_ID> --text "【Codex 请拍板/阶段汇报】<内容>"），并在你的对话流注明「已推送飞书」。`
自动巡航旧盯梢方式对该分支退役，仅作兜底。

**📐 直投前置检查（母本④条款）**：目标窗口 bounds.x 为负（副屏）时物理点击/粘贴全部不生效——先 `bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "<App名>"` 挪回主屏再操作。

## 🔴 冷启动顺序铁律（2026-11-03 用户 亲授·外审卡死教训）
**冷启动 Codex 必须先打开 Codex++（/Applications/Codex++.app），由 Codex++ 拉起 Codex 本体**——禁止直接启动 /Applications/ChatGPT.app 二进制。
- 症状：直启 ChatGPT.app 后派单送达但回合卡死「正在思考」（rollout 零增长、收单后无任何模型动作）；
- 正解：`open -a "Codex++"` → Codex++ 面板可见 Codex 版本/本地服务器 127.0.0.1:57321 已连接 → 会话正常运转；
- 解卡：若派单回合已卡死，发一条轻消息触发 turn_aborted(interrupted) 清掉死回合，再重发完整派单即恢复；
- CDP 调试口 9229 的带口启动仍按原 SOP，但主体顺序改为「先 Codex++，后带口（如需）」。


**派单排队治理·全分支标准条款（2026-11-05 用户 明令，从 workbuddy 分支推广至全部分支）**——①发单前先 read 状态：对方 busy 则攒单不发；②多单必合并：手头有未消费派单时新指令合并为一条增量令（含最新完整优先级排序），禁碎片化连发；③顺序变更必须重申全序；④投递必验证＋挂卡必点发：每次 send 后核验消息真进入会话流；发现派单卡挂在输入区队列（WorkBuddy 为 .conversation-message-queue-item，各 App 类似结构）时用 CDP 定位队列项的第一个按钮（发送）逐张点发并核验队列清零，最后一个按钮通常是删除、禁碰；⑤点发送不中断对方当前轮，消息在本轮结束瞬间注入；⑥挂队 3 张以上＝派单节奏失控，追责派单方。永不留卡给 用户 手点。
## 🔴 监管巡航固定工作流 v4（全分支通用·2026-11-09 用户 钉死·正典详见母本）
**核心铁律·前后夹击**（用户 终版钉死）：desktop 视觉截图看「卡死/模型问题/节点问题」＝前端，终端探针看「心跳/diff/违规」＝后端——终端看不见窗口里的卡片，截图看不见趋势与违规，**两路缺一不可才算看完一个执行方**。
长任务在飞期间**每 15 分钟巡航复查一轮三查，缺一不可**：①**桌面视觉**＝agent-desktop 截图→vision 看（超时/确认卡片悬窗——终端探针看不见窗口里的卡片，结构性盲区必须用眼兜）；②**会话直读**＝读本分支执行方会话文件尾部实质事件→翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；③**终端探针**＝心跳行数＋工作区 diff＋新提交＋产物 mtime 违规。
**配套铁律**：死寂即异常（心跳 25 分钟无增长＋任务在飞＝报「心跳停滞」，静默≠平安）；卡死多因超时卡片悬窗——点「重试」即复活（重试＝重发最后 user 消息·上下文与工作区保留）；异常两级处置（能自动修的当场修＋补报·需 用户 的即时转呈）；GUI 直投坑＝点击前必 vision 裁剪图精读「输入框文字区」中心，禁按窗口几何比例盲点。

- **新对话全高布局回车失效（12-16 实弹·已根治）**：Codex 新建对话页的输入框可能不在窗口底部 45%（y≈2 的全高主编辑区），桥按「y>55% 找输入框」会找错元素→Enter 打空、文本滞留框内（表象＝已打入但没发出去）。根治＝选择器加宽度回退（y>55% 或 width>400，主输入框恒为页面最宽编辑器），已 patch codex_bridge.py 全部 10 处。诊断口诀：派完单别只看退出码——用 CDP 读 composer 长度（>1＝没发出去），再对消息流 innerText 复核正文命中。

## 通道口径（2026-12-19 用户 纠正）
Codex 是 APP，派单走本分支打进 Codex APP 对话；终端只有 Claude Code 与 Kimi Code。禁用 codex exec CLI 代替 APP 派单（APP 里看不到＝没派）。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。

## 项目空间归属铁律（2026-12-27 Owner 纠正）
- Codex 派单必须在指定项目空间内新建对话，或使用已归属该项目的对话；落在项目外的对话不算合规派单。
- 归属判据不看 cwd：cwd 在项目根下不等于归属项目。实测对话 cwd 为 `<PROJECT_SPACE>` 项目根，但 state_5.sqlite threads.project_id 为空，侧栏仍落在项目外。
- 派单前查 ~/.codex/state_5.sqlite：threads.project_id 必须等于 projects 中指定项目 id，project_roots.path 为项目根；为空先纠正归属再派单。
- 纠正：先备份 state_5.sqlite，再 update threads set project_id 为指定项目 id，where id 为目标对话；回读 join projects 确认项目名。2026-12-27 已将对话 `<thread-id>` 归入 `<PROJECT_SPACE>` 项目，备份 `~/Downloads/state_5.sqlite.bak-20261227-codex-project-fix`。

## 指定项目空间派单定版（2026-12-27 实测）
- 优先复用指定项目空间内的原对话。原对话没满没坏不新建，同项目空间继承同一模型，异项目新建会换模型。
- 精确派单命令：`python3 codex_bridge.py send @派单文件 --thread-id <threadId> --project <项目根绝对路径>`。桥先查 state_5.sqlite，thread project_id 为空或与指定项目根不一致直接拒绝。投递时按 data-sidebar-archive-thread-id 精确选中，并核 data-above-composer-conversation-id 与目标一致，不一致停手。标题重名时禁只靠 --target。
- 实测：对话 `<thread-id>` 归入 `<PROJECT_SPACE>` 项目后，模型 deepseek-v4.1-flash-1214 不变，派单文件 `~/Downloads/<派单文件名>.md` 经上述命令送达原 rollout，Codex 回复守候确认。
- 项目内新建尚未端到端实测。全局新聊天不选项目，spawn 只作受闸兜底，建后必须核 cwd 与 state_5.sqlite project_id 双对齐才算合规。未实测前不宣称能指定项目新建，默认用原对话。
