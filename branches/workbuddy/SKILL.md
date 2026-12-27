---
name: agent-bridge-workbuddy
description: WorkBuddy 分支：读它的动作流、按空间名在指定项目空间新建对话派单（只走 UI/CDP，不走 acp）。
version: 0.2.0
author: <your-username>
license: MIT
metadata:
  coordinator:
    tags: [workbuddy, codebuddy, agent-coordination, bridge-branch]
    related_skills: [agent-bridge, zcode-bridge]
---

# Agent Bridge · 分支：WorkBuddy（CodeBuddy）

## 🔴 2026-12-20 五项测试暴露三处根修（全部实跑验证·用户 亲令测试后反哺）

**背景**：用户 令对 WB 桥做五项测试（①指定空间新建对话 ②指定ID派单 ③读取对话 ④只插不发 ⑤飞书回报），判据由 Muse 定：每项必须「WB 操作落盘证据 + WB 亲发飞书回报 message_id」。首测①②不绿，暴露三处病灶，已全部根修进 `workbuddy_dispatch.py` 并复测通过：

1. **侧栏收起＝空间全盲**：WB 5.13.2 侧栏可收起（`.layout-window-frame__nav.is-collapsed`·宽 0），旧脚本此时读 0 空间、误报「空间未找到」甚至错投当前对话。修法：`ensure_sidebar()` 前置于 `cmd_spaces`/`cmd_send`——检测收起→自动点「展开侧边栏」按钮→复检，展不开即拒绝盲派 exit 3。
2. **指定对话ID直投**：SPA 拦截 `location.href` 直跳（回跳 index.html），composer 会把消息建成新会话＝错投。修法：`send --conversation <id>`——先 sqlite 反查 `~/.workbuddy/workbuddy.db` sessions.title，再按标题点侧栏条目进入目标对话；落点校验只认 `projects/*/<id>.jsonl` 增长且含关键词（user≥1 条、尾距≤200）。**注意**：目标会话必须在侧栏最近列表里可见，否则先在 App 里打开一次。
3. **编辑框滚出视口＝注入假成功**：composer 滚出视口（y<0）时点不到、insertText 无效，回读 0 字。修法：`js_focus_clear` 里 `scrollIntoView({block:'center'})` 后再 focus。

**教训（方法论）**：五项测试每项都是同一闭环＝「桥操作 → WB 亲发飞书回报 → 本对话收到 message_id」；判据落盘（jsonl 命中 + 空间目录对得上）之前不许报成功——首测曾因只看 UI 回复漏了落盘对账而误报全绿，被落盘对账推翻。WB 升级会改 CSS 类名哈希（`_editable_1198c_`→`_editable_1cxd2_`），选择器一律类无关（`[contenteditable="true"]`），禁止钉死哈希类名。

## When to Use（何时用）

- 要知道 WorkBuddy 正在干什么、干到哪了
- 要给它派单，但不许打断它当前正在跑的那条会话
- 要判断它是活着还是卡住

## 🔴 第一铁律：只走 WorkBuddy CN App，不回退 CLI

`codebuddy -p` 会新建独立 CodeBuddy CLI 会话，不是 WorkBuddy CN App 会话，
不能用来冒充 App 投递成功。`send / send-api / deliver` 只调用 App 本地网关；
API 失败时必须返回失败，禁止回退 CLI。

## 通道事实（全部实测）

```
本体：/Applications/WorkBuddy.app（Electron）· 版本 2.156.0
CLI ：/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/cli/bin/codebuddy
      别名 cbc · 用法 codebuddy|cbc [options] [command] [prompt]

读通道（零风险）
  ① ~/.workbuddy/sessions/<pid>.json       活跃会话索引
      字段：pid / sessionId / cwd / kind(interactive) / mode(local) /
            startedAt / lastHeartbeat / endpoint / version
  ② ~/.workbuddy/audit-log/<date>.jsonl    安全审计流（哈希链）
      字段：sessionId / requestId / toolCallId / category / eventType /
            decision / commandPreview / timestamp / sequence / hash
  ③ ~/.workbuddy/logs/{main,daemon,renderer,mcp-apps-diag}.log（体积大，只读尾部）

投递通道（双段式）
  ① ACP session/inject_history：原文先进入目标会话 JSONL。
  ② POST /api/v1/sessions/{sessionId}/reply：投递处理触发器；
     busy 时由 App 队列在当前回合后处理。
  端口：`lsof -nP -iTCP -sTCP:LISTEN -a -p <interactive_pid>`；
        新版 `sessions/<pid>.json` 的 endpoint 字段可能为空。
  鉴权：`ps -Eww -p <pid>` 中的 `CODEBUDDY_GATEWAY_PASSWORD`。
  唯一成功判据：目标 `<sessionId>.jsonl` 有原文行号；`delivered:true` 不算证据。
```

## 🔴 2026-12-13 终版实测：重启后发送唯一可靠通路＝注入＋**Input.dispatchKeyEvent Enter**（点按钮无效！）
事故全程：用户 重启 WB（19:09）后 dispatch send 4 连败（实得0字·无新对话）；先试了"真点发送按钮坐标"——**看似 composer 清空实为占位符假象，一个字都没发出去**（用户 亲眼看到字压在框里没按 Enter）。最终正解：注入后派真实回车键事件，一击即中，WB 立刻开工。
**正解步骤**：①`workbuddy_open_session.py --title <片段>` 打开会话；②CDP `execCommand('insertText',…)` 注入 `[contenteditable="true"]`；③发送＝`Input.dispatchKeyEvent` keyDown+keyUp（key:'Enter', code:'Enter', windowsVirtualKeyCode:13, text:'\r'）；④验收＝读 `document.body.innerText` 看票文是否进入**聊天历史**（composer 的 textContent 含占位符「今天帮你做些什么？」26字——len==26 即空框，勿误判）。
**此通病全 agent 系（MiniMax/WB…）通用：点按钮坐标不可靠，Enter 键事件才是真发送**（用户 12-13 指认）。

```bash
# ⚠ 脚本实际在 ~/.config/agent-bridge/skills/ 下（~/.agents 同名路径不存在，勿照旧路径报 file not found）
D=~/.agents/skills/agent-bridge/branches/workbuddy/workbuddy_dispatch.py
B=~/.agents/skills/agent-bridge/branches/workbuddy/workbuddy_bridge.py

python3 $D status      # CDP / 界面 / 发送键状态
python3 $D spaces      # 列出侧栏全部空间名（--space 以此为准）
python3 $D send "短指令" --space "<空间名>" --file "<委托单绝对路径>"

# ⚠ 只有 send 会自动带口重启；status/spaces 不会——CDP ✗ 时先按「通道自愈」手动重启，再 spaces
# 读侧（零风险，保留）
python3 $B status              # CLI/版本/进程数/会话列表（含心跳与端点）
python3 $B read --lines 15     # 最近动作流（eventType + decision + 命令预览）
python3 $B progress            # 收工检测（手工触发，比对上次报告的审计条数）
```

`send` 内部固定四步：

1. App 未带 `--remote-debugging-port=9226` → 按规程重启（quit → 确认 0 进程 → `open --args`）；
2. 侧栏定位 `<空间名>` 分组 → 点该组「新建任务」（新对话天生落在该空间，
   编辑器底部 `cr-workspace-picker` 可复核空间名）；
3. composer 用 CDP `Input.insertText` 注入短指令（自动追加委托单绝对路径），注入后回读校验；
4. 点发送（未解锁则 CDP 真回车 vk=13 兜底）→ 轮询
   `~/.workbuddy/projects/<空间编码路径>/<sid>.jsonl`，关键词命中才打印 sid 并 exit 0。

**唯一成功判据**（不变）：

```
jsonl 落点 = ~/.workbuddy/projects/<空间编码路径>/<sid>.jsonl
且文件内 grep 得到委托单文件名 / 唯一关键词
delivered:true、exit 0、界面回显 都不算数
```

**只传短指令，别灌长文**：把委托单写在盘上，指令里只给绝对路径，让对端自己读。
脚本 >1200 字直接拒绝（见坑 A）。

## ★ 2026-10-24 故障清单（真机实测 · 全部踩过）

| 现象 | 根因 | 处置 |
|---|---|---|
| 预热池 socket 全部 Connection refused | 预热进程无主约 30s 即被 `unhealthy_idle` 回收，socket 文件残留 | 不缓存 socket；UI 派单不依赖预热池 |
| `workbuddy_acp.py send` 返回「✓ 会话已激活」但无 jsonl | 裸 IPC `activate` 只回 `{ok:true,status:"activating"}`，从不注册 interactive 会话；`session/new` 只回心跳并超时 | **acp 通道已废，勿再尝试**（证据见下节） |
| App 重启后 CDP 9226 不通 | 自助启动默认不带调试参数；残留进程会吞掉 `open --args` | `quit` → 确认 0 主进程 → `open -a WorkBuddy --args --remote-debugging-port=9226` |
| composer 注入长文丢字 | 输入链路约 1200 字截断 | 短指令 + 文件指针；脚本 >1200 字直接拒绝 |
| dispatch 注入回读不一致／实得 0 字 | `Input.insertText` 次级通道不稳定（焦点漂移／Slate 状态未进） | **不重试第三遍**，直接改 `workbuddy_bridge.py send`（fiber-store 确定性通道，返回 ok+deliveredText）；唯一送达判据不变＝目标空间 jsonl grep 关键词。另：bridge `--file` 要求干净 UTF-8——shell heredoc 写的文件可能带脏字节 decode 失败，用 python `open(...,encoding="utf-8")` 明写任务书文件 |
| 注入后发送键仍 disabled | `execCommand('insertText')` 绕过 Slate 状态机（DOM 有字、状态为空） | 改用 CDP `Input.insertText`，让真实输入事件进入状态机 |
| 按钮定位不可靠 | 侧栏滚动/DOM 重排 | `scrollIntoView` + CDP 坐标点击；最后 CDP 真回车（vk=13）兜底 |
| 空间分组没有「新建任务」 | 个别空间（如 `Claw`）无该按钮 | `spaces` 先看；无按钮的空间不要硬派 |
| `osascript quit` 悬出「确认要退出吗」确认框 | 执行方有任务在飞时 quit 会弹确认框（误点「仍然退出」＝杀任务） | 重启清场一律 `pkill -f` 确认 0 进程，不用裸 quit；撞见悬空确认框点「取消」清掉再操作 |

## 🔴 acp 通道已废（2026-10-24 19:15–19:19 实验 · 勿再尝试）

环境：WorkBuddy App **5.9.0** / CLI **2.165.0** / macOS。

```
① selftest（activate args=["--version"]，19:15:37）
   activate → {"ok":true,"status":"activating","pid":14412}
   网关 pid=14412 端口=56917 钥匙=有；ACP connect ✓；initialize HTTP 200 ✓
   但 ~/.workbuddy/sessions/14412.json 始终 kind=prewarm / status=idle
   ⇒ 没有任何 interactive 会话；无 jsonl

② 裸 activate（不带任何 args，19:18:04）
   activate → ok pid=17486
   10s 后进程静默消失；sessions/17486.json 从未出现；无子进程；无 jsonl

③ 真实 send 路径（args=["--print", marker]，19:19:20）
   activate → ok pid=18122；网关端口=57954；ACP connect ✓；initialize 200 ✓
   session/new → TimeoutError（20s，只回心跳，无 sessionId）
   sessions/18122.json 30s+ 仍 kind=prewarm / idle；无 jsonl；socket 被消费且池未补
```

**根因结论**：预热进程只有在 App 自己的 ConversationPool 交接流程里才会变成会话 ——
daemon 日志的完整链路是
`[ConversationPool] pool:adopt-insert` → `[conversation-hooks] prewarm tryAcquire`
→ `[conversation-hooks] prewarm activate request {sessionId, envCount:25~28}`
→ 注册 `sessions/<pid>.json` 为 `kind=interactive`。
桥直接对 `/tmp/codebuddy-prewarm-*.sock` 发 `{"cmd":"activate","cwd":...}`，
跳过了 daemon 的 session 注册与环境注入，IPC 只给了一个乐观 ack
（`status:"activating"`），**既不起会话进程，也不产生 jsonl**。
`--print` 还是 CLI 一次性语义，即使被接住也会打印完即退。

⇒ **不要再用 `workbuddy_acp.py` 派单**；`workbuddy_bridge.py` 的 `_acp_fallback()`
同样不可靠。派单只走 UI（`workbuddy_dispatch.py`）。

## 能力现状（按「能力断言三条件」标注）

| 能力 | 状态 | 证据 |
|---|---|---|
| status | ✅ 已通 | 实测输出：CLI 2.147.0 / 15 个进程 / 1 条 interactive 会话 / 心跳 22:58 活着 / 端点 54865 |
| read | ✅ 已通 | 实测读出审计流（eventType=command-safety.sandbox-executed、decision=allowed、commandPreview 含真实命令） |
| progress | ✅ 已通 | 实测：首次登记基线 193 条；第二次报「○ 无新动作」 |
| dispatch（UI 空间派单） | ✅ 已通（2026-10-24 实测 ×2） | ①`学术三引擎套件_设计规划` sid=`<conversation-id>`，jsonl 落点正确，对端回 `WB-DISPATCH-OK`；②`<PROJECT_SPACE>` sid=`<conversation-id>`，`cwd`/`Workspace Folder` 均为该空间真实路径，对端回 `WB-SPACE-BIND-OK` |
| send / send-api / acp（旧路径） | ❌ 已废（勿用） | 2026-10-24 19:15–19:19 三组实验：activate 均回 ok，但会话始终 kind=prewarm、`session/new` 超时、无 jsonl（见上节） |

## 协调席 独立复验（2026-10-06 · 历史记录）

> ⚠️ 本节记录的是旧 API/ACP 通道，2026-10-24 起在 5.9.0 上已不可用，仅作追溯；派单请直接看「用法」一节。

**★ 结论：投递真落盘 + 它真回复 ⇒ 通过。**

实测（唯一判据 = 会话 JSONL 里 grep 得到）：

```
会话 <conversation-id> · 端点 http://127.0.0.1:61504
  行24  role=user        "只回复 WB-OK"    ← 投递真落盘
  行26  role=assistant   "WB-OK"           ← 它真回复（约 3 秒后）
```

### ★ 关键教训（此前所有"假成功"的根因）

```
必须打【当前 live 的那一对】：端点与会话必须同属同一个进程。
  反例：95932 / <sid-example-1> —— /status 的 activeSessionId=None（已被切走）
        ⇒ 对它 POST 只得到 {"delivered":true} 而【不落盘】= 假成功
  正例：96381 / <sid-example-2> —— /status 的 activeSessionId=<sid-example-2>
        ⇒ 投递才真落盘
⇒ 正确姿势：先 GET /api/v1/status 确认 activeSessionId == 目标会话，再投。
```

### 忙 / 闲双态

```
注入走 ACP session/inject_history（先把原文写进 JSONL），再 POST /reply 触发执行；
忙态注入的原文带 skipRun:true（只记历史、不触发运行），需在该回合结束后再触发一次。
```

### 能力断言三条件（现已满足）

```
正样本 ×2：① 忙态注入落盘（行70 原文）② live 对投递落盘 + 回复（行24/26）
负样本 ×1：目标不是 live 会话时，脚本返回
           {"ok": false, "error": "target session is not the App live session"}（不误报成功）
失败条件：端点/会话不同属一进程 ⇒ 只报 delivered:true 但不落盘（假成功）
```

## 相关

- 套件总纲：skill `agent-bridge`
- 同类分支：`branches/antigravity-ide`（官方 API）、`branches/zcode`（逆向信箱）

## 启动依赖（硬约束）

| 依赖 | 缺了会怎样 |
|---|---|
| WorkBuddy CN App 运行中 | 没有界面与 CDP ⇒ 派单无通道 |
| ★ App 必须以 `--remote-debugging-port=9226` 启动 | **UI 派单整条不可用**（`workbuddy_dispatch.py` 会按规程自动重启） |
| ★ 空间分组里要有「新建任务」按钮 | 个别空间（如 `Claw`）没有该按钮 ⇒ `send` 返回 3；先 `spaces` 看 |

诊断：`python3 workbuddy_dispatch.py status`（CDP / composer / 发送键）。

### ★ 通道自愈（2026-10-24 定稿）

**症状**：`status` 报 CDP 不可用，或 `send` 返回 2。

```bash
# ① 端口不通 ⇒ 带调试参数重启（App 自助启动【默认不带】）
osascript -e 'quit app "WorkBuddy"'; sleep 3
# 确认 0 个主进程（残留会吞掉 open 的 --args）
pgrep -f 'WorkBuddy.app/Contents/MacOS/Electron' || true
open -a "WorkBuddy" --args --remote-debugging-port=9226

# ② 复核（脚本实际在 ~/.config/agent-bridge/skills/ 下）
python3 ~/.agents/skills/agent-bridge/branches/workbuddy/workbuddy_dispatch.py status
python3 ~/.agents/skills/agent-bridge/branches/workbuddy/workbuddy_dispatch.py spaces

# ③ 直接派单（脚本内部自己点「新建任务」，不依赖已开会话）
python3 ~/.agents/skills/agent-bridge/branches/workbuddy/workbuddy_dispatch.py \
  send "短指令" --space "<空间名>" --file "<委托单绝对路径>"
```

**为什么重启不会丢进度**：WorkBuddy 的会话内容落在
`~/.workbuddy/projects/<项目路径编码>/<sessionId>.jsonl`，重启只影响"有没有 live 进程"，不影响盘上的记录。

- **空间名不存在但当前工作区已绑定目标项目（2026-12-06 实测）**：`dispatch send --space` 报空间未找到时，先看 composer 下方 `.cr-workspace-picker`；若已显示目标项目（如 <PROJECT_SPACE>），直接点侧栏「新建任务」，确认 picker 仍为该目标后注入短指令并发送。发送前快照全部 jsonl，发送后必须出现**新 jsonl**且唯一关键词命中，并回读 `providerData.model` 与持续增长的工具调用；空新文件＝未送达。WorkBuddy 5.12.3＋deepseek-v4.1-flash-1017 已在 <PROJECT_SPACE>空间实测建新会话并开工。

## 已探明【不通】的路径（勿重试）

| 路径 | 结果 |
|---|---|
| CLI `codebuddy -p` / `cbc` | 会创建**独立 CodeBuddy 会话**，与 App 无关 ⇒ 禁止作为 App 通道回退（技能已明令） |
| ★ `workbuddy_acp.py send` / 裸 IPC `activate` | 2026-10-24 实测：回 ok 但会话始终 `kind=prewarm`、`session/new` 超时、无 jsonl ⇒ **假成功，已废** |
| ★ 预热池（`/tmp/codebuddy-prewarm-*.sock`）当投递通道 | 无主约 30s 被 `unhealthy_idle` 回收；外部 activate 后 socket 被消费且池不补 ⇒ 不可靠 |
| 对非 live 会话投递 | 只得到 `{"delivered":true}` 而**不落盘** ⇒ 假成功（2026-10-06 实测，正是这条让"看不到消息"） |
| 单发 `POST /reply`（忙态） | 只进内存队列；旧路径才需要 ACP 注入，今天整体不可用 |
| ★ 深链 `workbuddy://chat/<sessionId>` | 实测**无效** —— 带 id 不会被打开（App 只注册了 `chat/` 前缀，不解析 id）|
| ★ `open -a WorkBuddy <项目目录>` | 实测**不会建会话** —— App 只把目录加进列表，不进入交互态 |
| ★ 重启后等 App 自动恢复上次会话 | 实测**不恢复** —— 停在主页；必须手动点开会话（UI 派单脚本会自己点「新建任务」） |

## ★ 假阴性修复：忙态"回读未确认" ≠ 投递失败（2026-10-07 实测）

**踩坑**：忙态注入成功后脚本立刻回读 session jsonl → 扑空 → 报
`injected text did not reach session jsonl` → 判"投递失败"。
**真相**：消息**已经进去了**，它登记为"待办"、排在手头任务后面，
**44 分钟后**才执行（并产出了产物）。jsonl 是**处理时才写入**的。

```
根因：read-after-write 竞争 —— 队列式投递，落盘滞后于注入 RPC
修复：注入后改为【有界轮询回读】（7 次 × 4 秒）；
     仍未确认则返回第三态 "busy_inject_unconfirmed"，退出码 6
     （= 已发出但未确认送达），绝不报 exit 1
```

**★ 铁律（两条）**：
1. **判"投放失败"必须留观察窗口**；"还没落盘" ≠ "没发出去"。
2. **判"没成"也要复核** —— 曾据"没看到文件"就下结论，实际是当时还没轮到执行。
   给 WorkBuddy 派活后，产物可能要等它**排队数十分钟**才出现。


---

## ★ 2026-10-24 实测两条新教训（环节二外审派单）

1. **fiber 投递在 home 视图 = `delivered:true` 假成功**：App 刚重启停在主页（无会话）时，`workbuddy_deliver.mjs` 返回 ok:true 且 activeSessionId=`__home__:…:anonymous`，但 `~/.workbuddy/projects/` **没有任何新 jsonl** —— 字进了主页输入框就没了。唯一判据仍然是：`projects/<编码路径>/<sessionId>.jsonl` 里 grep 得到原文。
2. ~~**`workbuddy_acp.py send` 超 180s 超时 ≠ 失败**~~：**该结论已于 2026-10-24 19:19 推翻并作废**。当天三组实验里 activate 全部回 ok，但没有一组产生 interactive 会话或 jsonl；"会话已真实建出"是误判。acp 通道整体已废（见上文）。仍需注意：重启 App 后旧进程残留会让 `open --args` 的调试参数被吞 —— 必须先 `pkill -f WorkBuddy.app/Contents/MacOS/Electron` 确认 0 进程，再带 `--remote-debugging-port=9226` 启动。

---

## 🔴 根因档案：WorkBuddy 的通道性质（2026-10-08 彻查 · 勿再重复踩）

**它不是"投信箱"，是"插入正在进行的对话"。**

### 铁证链
```
POST /api/v1/sessions/<sid>/reply  →  409 {"code":"SESSION_FOLLOW_NOT_LIVE",
                                           "message":"This session is not the live conversation"}
· 不管 sid 是 prewarm-* 还是 interactive-* 都是 409
· GET /api/v1/sessions → {"sessions":[]}（没有可排队的会话概念）
· 结论：reply 只能插进【App 界面上正在跑的那一轮对话】
```

### "为什么昨天能投今天不能" 的答案
```
昨天有 kind=interactive 的会话正在跑 ⇒ reply 是活的 ⇒ 能投
今天没有在跑的对话（只剩预热进程 idle）⇒ 409 / no live session
⇒ 桥旧逻辑依赖 sessions/<pid>.json 里恰好有 interactive 记录
  —— 那是"App 恰好取用了预热池进程"的结果，桥自己不会造 ⇒ 假死
```

### 正确的两条路
```
路 A（App 里有对话在跑）：直接 reply —— 唯一判据是拿到非 409
路 B（没有对话在跑）：自己造一轮 —— 走 ACP：
   ① 扫 /tmp/codebuddy-prewarm-*.sock → {"cmd":"status"} 找 idle 预热进程
   ② {"cmd":"activate", cwd, args} → 会话进程起来（自动获得
      CODEBUDDY_GATEWAY_PASSWORD + 监听一个 TCP 端口）
   ③ POST /api/v1/acp/connect → connectionId
   ④ POST /api/v1/acp + 头 acp-connection-id
        + Accept: application/json, text/event-stream   ← ★ 两个都要，只给一个会 406
      · initialize → 200 ✓（已验证）
      · session/new {cwd, mcpServers} → 待调（只回心跳）
      · session/prompt → 随后可投
```

### 预热池（IPC）协议速查
```
socket: /tmp/codebuddy-prewarm-*.sock（App 每开一轮会新建；用完即关，旧的会
        ConnectionRefused ⇒ 别缓存 socket 列表，每次现扫现验）
行协议（JSON + 
）：
  {"cmd":"ping"}    → {"ok":true,"cmd":"ping","status":"idle","pid":N}
  {"cmd":"status"}  → {"ok":true,"cmd":"status","status":"idle",...,"cwd":boundCwd}
  {"cmd":"activate","cwd":"<dir>","args":[...]} → {"ok":true,"status":"activating",...}
  ⚠ activate 是【一次性】的：同一进程再发会回 "already activated"
  ⚠ 预热进程数量有限，被 consume 后 App 需时间补池 ⇒ 别在自测里反复 activate
```

### 实现落点
```
branches/workbuddy/workbuddy_acp.py     —— 路 B 的独立实现（status/selftest/send）
branches/workbuddy/workbuddy_bridge.py  —— _acp_fallback()：无活会话时自动走路 B
```

## 🔴 双向出站契约（2026-11-03 实测通过·A档·通用六步工作流实证）
①冷启动：quit→pkill 残留→二进制 `/Applications/WorkBuddy.app/Contents/MacOS/Electron` 直启 --remote-debugging-port=9226；②CDP 连接必须 suppress_origin=True（同 Trae）；③**项目对话辨识（血泪）**：侧栏 `collapsible-section`（如 <PROJECT_SPACE>）**内部**的 `_titleMeasure_` 节点才是项目对话；根列表的同名/相似对话不在项目里（同 Trae 翠宝教训——必须先确认节点在分区容器内再点）；④打开对话＝对 title 节点发 PointerEvent 全套（pointerdown→mousedown→pointerup→mouseup→click），主区出现标题即成功；⑤**注入唯一有效法＝CDP `Input.insertText`**（先 Input 真点击 composer 聚焦；execCommand insertText 是假注入——DOM 有字但框架状态空、发送键 disabled；键盘域 keyEvent 全无效）；⑥发送＝聚焦后 **CDP Input 真回车**（rawKeyDown+keyUp vk13）；验收三闸＝主区标题✓+composer 清空（占位符出现）✓+推送带标记到账✓。
坑位：AX 快照偶发 TIMEOUT（等2秒重试）；发送按钮 disabled＝状态未进，别硬点；双屏环境截图遍历所有显示器。

**⭐ 首选发送机制补遗（2026-11-03 桥回执实证）**：workbuddy_bridge.py send 的真实通道＝`cdp-fiber-store`——**React Fiber 直改 ChatInputStore 状态后调 api.setText/send**（绕过 DOM/键盘全部假动作，返回 ok:true+activeSessionId）。这是 WorkBuddy 的正解首选：composer 是 React 受控组件，Input.insertText+回车只是能碰巧过闸的次级路径，Fiber 注入才是确定性通道。新会话定位：打开目标对话后桥自动取 activeSessionId。派单文本 >1200 字会截断（旧账仍有效）——长派单走「读盘上委托单文件」模式。

**⭐ 向非 live 会话回执三步（2026-11-12 实测闭环）**：bridge send 报 `no active interactive session`＝目标会话不在 live 态（App 重启/交付后闲置的常态，非通道故障，勿走 dispatch 另开新对话碎片化线程）——处置：①`workbuddy_open_session.py --list` 取侧栏**精确标题**（注意：消息汇报抬头≠侧栏标题，按 --list 显示名匹配，差一个字匹配失败）；②`--title "<精确标题>"` 点开目标对话；③再 bridge send（fiber-store 自动取 activeSessionId，返回值须＝目标 sid 才算打对）。最后仍以目标 jsonl grep 原文为唯一送达判据。

**🔴 假发送事故账（2026-11-07 用户 抓包·永续铁律）**：`workbuddy_cdp.py` 直插＝JS 设值，**不触发 App 输入事件监听器**——发送键 handler 认为框是空的，点发送按钮／按 Enter 全部无效，字停在框里假成功（回执「已点击发送，但输入框仍有内容」＝必然未送达）。**用户 亲手按 Enter 和点箭头也发不出去**。修复四拍（已实证）：①点 composer 聚焦 ②cmd+A＋Delete 清残留 ③`printf 文本 | pbcopy` 后 **cmd+V 真键盘粘贴**（触发真实输入事件）④Enter。**唯一送达判据＝目标对话 jsonl 里 grep 到关键词（计数≥1）**，气泡可见/回执 ok 都不算数。CDP 直插后必须回读 jsonl 复验，假发送零容忍。

**🔴 fiber send 的 ok:true 也可能不落盘（实测·目标会话正在跑回合时）**：send 返回 ok:true＋deliveredText＋**正确的 activeSessionId**，但目标 jsonl 里 grep 不到原文——回合进行中的注入被静默丢弃，回执三要素全对也照样没送达。处置：**标记轮询重发循环**——每条重要派单/裁定正文自带一个当次新造的唯一短语（含轮次/事项的标题句，禁用可撞历史的通用词），投递后以该短语轮询 jsonl（如 15×6 秒），超时未命中才同文重发一次，重发后再轮询确认；命中即闭环。回执 ok 一律不算数这条对 fiber 通道同样成立。

**🔴 回读关键词必须唯一＋命中行必须在尾部（假命中防不了就白验证）**：回读用通用词（如「勿再」「收到」）会撞 jsonl 里的历史旧句——命中行号在文件中部（远离末尾）即证明撞的是旧条目，本次投递验证无效。规则：①关键词用本条消息新造短语（标题句含轮次号最稳）；②命中后核行号 ≥ 总行数−200（尾部区）；③两个条件缺一即换词重查，禁拿撞旧句的命中当送达证据。

**🔴 裁定锚点＝jsonl 行号（治消息交叉）**：总协调裁定与执行方成稿常交叉（它按旧状态成稿时你的裁定刚好落盘）——执行方报告里反复请示已裁事项时，**用行号指路**（「裁定已落盘 jsonl 行 N·按它执行勿再等裁」）而非重发全文；下发裁定后若执行方随后的报告仍问已裁项，先核它成稿时刻是否早于裁定落盘时刻（交叉≠没收到），再决定回执内容。
**多批流水线的值守目标切换**：同一空间每批新建会话＝新 jsonl，值守探针/回读目标必须随批切换到 mtime 最新的会话文件；旧批会话收工下岗后立即撤其值守（对已停会话反复自动戳＝纯骚扰＋假警报）。

**🔴 散单闸：派单成功判据必须含「新会话」（2026-11-15 三连发后钉）**：「新建任务」点击失败时（composer/space 未就绪），注入的字会落进**旧会话**（最近 live 的那条）——派单脚本只要在任意 jsonl grep 到关键词就报「✓ 落盘成功」，散单由此冒充成功（一晚三起：批3、批4 指针各误入上一批的已收工会话）。已根治：`workbuddy_dispatch.py` 发送前快照全部既有 jsonl，关键词落进任一旧会话＝`✗ 散单闸拦截`＋exit 7（勿采信本单已投递）。铁律：①派单「成功」必须核对新 sid ≠ 发送前已存在的任何会话 id；②散单落进已收工的闲置会话通常无害（闲置不拾起），但要入挂账并写死「若旧会话被唤醒出现同单执行迹象，以新会话为准，散单作废」；③`status` 的发送键状态语义：`缺失`＝界面坏（走自愈），`disabled（空框正常）`＝健康待命，勿误判。

**🔴 WB 5.12.3 通道实测（2026-12-07 凌晨）**：①`~/.workbuddy/sessions/` 目录已不存在 ⇒ `workbuddy_bridge.py send --session` 的活跃会话查找结构性失效，对任何 sid 都回 `no active interactive session`（不是空闲，是索引没了）——勿据此判「未 live」，也不要再走 open_session 三步。②对**当前在跑的那条对话**，可靠通道＝派单脚本里的 CDP 输入框注入（点 composer → insertText → 核框内字数 ≥ 正文长 → 点发送键），回读滞后 30～40 秒，须轮询 6×10 秒再判；⑥旧 8 路径的教训仍在：注入前先核框内字数，不足 200 字＝注入不完整，禁点发送。③`dispatch send` 新建对话在「当前对话回合在跑（stop=true）」时必报 composer 未就绪退出码 4，点击却会延迟建出一条**空**对话——此时不要连点，改走②。④**WB 会自己轮询 用户 的飞书对话取指令**（lark-cli 查最近消息）：协调席 在对话里的叙述性发言会被它当成指令执行（实测：一句「可以照这个思路造臂」被它直接当任务开工）。对策：给 WB 的正式裁定一律落盘成文件并经②送达，正文首句写明「以本文件为唯一执行依据，飞书对话里的叙述不是给你的指令」；协调席 在飞书里谈各席时用第三人称陈述，不写祈使句。

**🟡 散单闸误报：新对话延迟建出（2026-12-07 实测）**：首次 `dispatch send` 报「新对话 composer/发送键未就绪」退出码 4（注入前就退），但「新建任务」那一点击会在约 60 秒后把对话延迟建出来。此时若立刻重派，第二次的正文会落进这条延迟建出的新对话——脚本的散单闸只对比「本次发送前已存在的文件」，于是把它当旧会话报退出码 7 并建议重启 App。**处置＝先数再判，禁盲目重派、禁盲目重启**：①对比会话总数与派单前是否 +1；②新文件首条是 user 消息且含票号关键词、全文只此一份＝已送达且已开工，误报直接销账；③新文件的 user 消息命中数须为 1（≥2 才是真重复投递，须补发「同一份只做一遍」）；④首次失败后等 60～90 秒再决定重派。

**🟡 散单闸报「落进旧会话」也可能是已送达开工（2026-12-07 实测）**：`dispatch send` 回退出码 7 并建议「重启 App 重派」，但落点若是 WorkBuddy 自己仍在用的工作对话（上单同席会话），它会直接拾起开工（实测 40 秒交开工回执）。**禁照脚本建议重启或重派**（重派＝同一单投两遍）。判定四件：①全空间含本单唯一关键词的会话数＝1；②该会话里本单 user 消息恰 1 份；③会话总数未增、无延迟建出的新对话；④该会话 mtime 持续刷新、工具调用在增。四件齐备＝已送达开工，销账并把 `wb-active-sid.txt` 指向它；任一不满足才按双落点规程处置。

**🔴 双落点（2026-11-27 实发漏报·已在派单脚本堵住）**：`新建任务` 点下去但新对话没真建出来时，正文会先落进当时打开的旧对话（当天 10:13:36 落进一条旧会话并开跑，用户 手动叫停），半分钟后同一份又落进新对话——原散单闸只看第一个命中就判成功。现在派单成功后再扫一遍「发送前已存在、发送后被写过」的会话，同文也落在旧对话 ⇒ 报旧对话号并退出码 8：**必须马上用 `--session` 给旧对话发作废声明，并核它有没有开跑**。配套：给 WorkBuddy 的督促/补充件一律 `send_msg.sh wb`（目标对话号登记在 `wb-active-sid.txt`，每次派单成功后更新），不裸调派单脚本；委托单里直接给正式剧本库与引擎仓的绝对路径（`find ~/Obsidian` 要 maxdepth 8 才够得到）。

**WB 空闲时发补充件（2026-11-27 实发漏投）**：WB 上一轮已收尾、会话不再活跃时，`workbuddy_bridge.py send --session` 会回 `no active interactive session`（13:03 那次虽回错但实际落了盘，14:14 这次是真没落）；**空闲态一律改走 `workbuddy_dispatch.py send`（新建对话）**，以 jsonl 落盘＋关键词命中为送达判据，落点若是新会话就把 `wb-active-sid.txt` 换成新会话号；忙态才用 bridge 定向发到登记的会话。任何回执都不算送达，发后必查会话文件有没有出现正文、对端有没有开跑。

**🔴 批间界面卡死的固定自愈序**：长流水线中「新建任务」点击失败（send:null）会每批发作一次——处置序：kill 挂着的派单进程 → `pkill -9 -f "WorkBuddy.app/Contents/MacOS/Electron"` 确认 0 进程 → `open -a "WorkBuddy" --args --remote-debugging-port=9226` → `status` 见「disabled（空框正常）」→ 重派（输出落日志文件留档，失败可诊断）。重启不丢进度（会话在盘上 jsonl）。

**🔴 重发后必查重复投递（含 WB 通道）**：首次 send 输出可疑（grep 无 activeSessionId／exit 非 0）而重发后命中 ≥2 处时，必须**看命中行的 role 构成**再定性：user＋assistant 各一＝一次送达＋对方回应（正常）；user＋user＝重复投递同一文本。重复为纯批准/知会类（幂等）可不处置；含指令类必须以一条为准并在回执里声明，防执行方按两份口径干活。配套：send 后的落盘 grep 自查至少等 60 秒——10 秒内查常得 0（写盘滞后），据此误判失败再重发正是重复投递的成因。

**🔴 送达已确认却「看不到」的处置（2026-11-07 二次实测）**：fiber/App API send 回执「jsonl 行号 N」＝已入档，jsonl 随即出现该用户消息＋连续 function_call＝对方已开跑——**UI 气泡不出现／用户 说「没看到」≠没送达**（UI 刷新滞后于会话库落盘）。处置＝把目标对话调到前台＋请 用户 下滚刷新，**禁止补投**：jsonl 已确认后再重试，粘贴必然误投（点击坐标落到邻窗、粘贴进别的 App 输入框）。

**🔴 GUI 四拍的前置闸（2026-11-07 实测）**：①激活目标 App 用 System Events 按 window name raise——进程名是 `Electron` 不是 `WorkBuddy`，`activate app "WorkBuddy"` 找不到；②点击/粘贴前先 `osascript ... frontmost` 确认目标在前；③composer 坐标从**当轮截图裁剪放大**定位，禁沿用上次成功坐标（窗口布局一变就点到邻窗——实测点进 Muse 窗）；④`agent-desktop press cmd+v` 无效（框里有光标也进不去字）→ 回退 `osascript -e 'tell app "System Events" to keystroke "v" using command down'`。侧栏找会话先 `open_session --list` 取准确标题再 `--title` 打开（差一个字匹配失败）。

**✅ 定版标记（2026-11-03 冷启动复测）**：重开 App 全流程（冷启动→项目分区项目对话 PointerEvent 打开→fiber-store 注入发送→推送闭环）一次成功无反复——本节方法即稳定版，后续 WorkBuddy 派单照此执行，巡航可直接采用。

**📐 直投前置检查（母本④条款）**：目标窗口 bounds.x 为负（副屏）时物理点击/粘贴全部不生效——先 `bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "<App名>"` 挪回主屏再操作。

## 🔴 交付后空闲态：入档 ≠ 开工（2026-11-08 实测·用户 亲点）

**症状**：任务交付后执行方进入空闲态（主会话 jsonl 无新写入），此时新派单即使 jsonl 入档成功，也会一直挂在那里不被拾起——用户 看不到它在工作，任务从没开始（实测：终核单入档后 40+ 分钟零动作）。

**判活唯一判据**：`projects/<编码路径>/*.jsonl` 的 **mtime 是否在近几分钟内**（入档成功 ≠ 拾起开工；入档只证明消息到了，mtime 持续刷新才证明它在跑）。

**唤醒处置（实测一次成功）**：
1. 置前 App（`frontmost`）；
2. **重新 dispatch 同一任务**（`send --space <空间名> --file <委托单> "<短指令>"`——注意 `text` 是必需位置参数，只给 `--file` 会报缺参；`--file` 自动追加委托单路径）；
3. 60–90 秒内回读 jsonl：出现开工回执（连续 function_call）＝唤醒成功。

**派单铁律补充**：给审计/复核类执行方的单，正文必须写死二次回报两检查点（开始回报＋结尾回报，按主 SKILL 回报目的地菜单选定项执行，默认中控站，带抬头三件套）——它不会自发汇报，不写就不报。

**🔴 新单落进「收尾轮」＝入档不拾起（派单后必核开工）**：对方正在写上一单的总结时注入的新单，会话文件里有原文行、回执是 `busy_inject_unconfirmed`，可它交完上一单就停，**不会回头拾起这条**——能空坐几小时。所以「入档」只是第一道，**派单后十分钟内核第二道：这条之后有没有新的 function_call 在增多**（`python3 wb_where.py "<唯一短语>"` 看命中行之后文件还在不在长）。没开工就重发；重发前先回读，因为：
- `bridge send` 回 `no active interactive session` 时正文**可能已经入档并触发了开跑**——回执报错不等于没送达，直接重发就成了同一份委托单投两遍；
- 派单脚本回「散单闸拦截·落进旧会话」时，正文同样已经进了那条旧会话，对方照样开跑。
真投了两遍，立刻补一条「同一份只做一遍、不用回复这条」，防它按两份口径各做一遍。给同一席位派同类只读查因，落进它上一条会话可以接受；写明「以哪条为准」即可。

**🔴 裁定注入连续回合执行方＝无限排队（勿傻等）**：bridge send 对 busy 会话的注入带 skipRun 只记历史、POST /reply 只回 queued=True——执行方若跑连续长回合（周期性汇报型，每十几分钟一份阶段报），注入永远轮不到消费，它会带着你未读的裁定继续反复向你请裁同一问题。处置：①同文重发最多一次（防重复投递）；②等待消费 >10 分钟即判「不会拾起」，直接同空间 dispatch 新会话发接续令（材料全写盘·上下文零损失·旧会话作废声明写进工单），勿对死 runtime 反复硬戳。**send ok＋jsonl 行号＋queued 三样齐备仍不算送达——唯一开工判据＝jsonl mtime 持续刷新／停止键出现／新 function_call**（实测三度：注入回执全对、裁定三次入队零消费）。

**📐 执行方报告时间戳预填未来＝重犯病灶（工单必钉）**：执行方会预填未来时刻当汇报抬头（同一执行方一日两犯·自纠后再犯）——污染时间线对账且会误判回合状态。工单纪律条款必须写死「报告时间一律实时 `date` 取值·禁预填」；核时间线一律以本地实时 `date`＋jsonl/产物 mtime 为准，发现抬头时刻晚于当下即点破并记档。

**🔴 回执配对约定（2026-11-18 实证·WB 催办误触发·根因两查定案）**：WB 催办误判「协调席 未回」的真实根因＝**WB 手动查回执用了小页（--page-size 4/6/12），当日密集回执被截在窗口外**——其 watchdog 脚本本体（--page-size 40）无问题（WB 第二次对账 40 条自纠：16 条消息 8 条带 reply_to·4 条精确指向催办目标）。双保险约定：①WB 侧查回执一律 `--order desc --page-size 40`（与 watchdog 同口径），禁小页就断言未回；②**协调席 给 WB 的回执首行必带** `【回复 <轮次>·mid <对端消息mid>】`——reply_to 非全有（8/16），带者精确配对、不带者靠文本 mid 匹配，两种都试（WB 报告 mid 在飞书推送网关 JSON 的 message_id 字段）。教训：归因前先拉全量对账，别按自家发送机制猜对端配对方式。

**🔴 归因铁律（2026-11-04 用户 纠正）**
DOM 抓到的「标题候选」是**最近打开过**的列表，不等于当前对话——派单后归因必须以**侧栏实际高亮项**（用户 视角）为准。本次开工令落点＝空间「`<PROJECT_SPACE>`」下新对话，而非标题候选里的旧对话。新空对话首条消息 activeSessionId=__home__:…:anonymous 属正常态（session 待建），勿据此误判投错。

**🔴 写者归因三步（2026-11-19 实测定案·「施工非我席」式误报的根治）**
执行方报「文件变了但不是我写的」时，按序取证，禁采信任何一方第一句自述：
1. **列全部会话 jsonl 按 mtime**——WB 一个席位下可能有主会话＋多个派生 worker 会话（worker 只收 task-notification、零真实用户消息，专门跑后台执行），写者常在 worker 的 jsonl 里而非主会话；
2. **判写证据只认 Write/Edit 的 file_path 载荷**——Bash/Read 命令行里含目标文件路径字符串（node --check、ls、cat）≠写操作，按路径字符串 grep 会把检查误判成写入；
3. **worker 的写＝本席的写**——责任单元是席位不是会话；执行方声称「已上报/已停手」同样要核它自己的消息落盘（「报了」≠「发了」，与 GUI 派单粘贴≠发送同族）。
配套：向执行方下达归因自查令时，明确「查主会话＋全部派生 worker 会话的 function_call 时间线」，否则它只查主会话必然得出错误「非我席」结论。

**🔴 长回合值守循环＝bridge 注入永久 skipRun（2026-11-19 实战·WB 施工席四连发未消费定案）**：执行方为等令会在**同一回合内跑 sleep+轮询循环**（WB 实测 sleep 100→lark-cli 查飞书→再 sleep），回合永不结束 ⇒ bridge send 永远命中 busy ⇒ skipRun 只入档不触发。**致命迷惑点：落盘 grep 命中＝一级判据（入档）≠ 二级判据（真实消费）**——二级判据唯一形态＝令之后出现新 function_call/新回合。四连发全绿一级判据、零消费，执行方实际靠读飞书 用户 对话在干活（危险：用户 对话成了它的实际指令源）。**机械正解（实测一次通）**：①CDP 定位「停止」按钮（`button aria-label 匹配 /停止|stop/`·取 rect 中心）→ `c.click(x,y)` 终结当前回合（值守循环里无在飞工作·停它零损失·jsonl 出现 "Interrupted by user" 为证）②回合终止后重发令（附「队列清算·以本单为唯一执行依据」句防多令双跑）③新回合起来会一次性消费队列＋新令。**禁**对循环中的会话反复重发（只会越积越多 skipRun 垃圾）。

**🔴 派单前核席·认会话文件不认激活态（2026-11-19 同日事故·与上条同源）**：bridge send 不带 `--session` 会打进 App 当前激活会话——同工具多席（施工席/监理席各占一条会话）时，激活席≠目标席，令会错发给只读席并诱发其越权接管（与唯一写手互覆风险）。**派单/催办前必须先读目标会话 jsonl 尾部核席位归属**（这是哪个席·干到哪·在等谁），多席场景每单必带 `--session <sid>`；报 `no active interactive session`＝目标非 live，走「open_session 三步」或「续作令新会话」，勿乱投激活席。

## 🔴 协作效率三条款（2026-11-04 用户"工作流捋顺"令）
1. **回执令**：施工方任何通报/报告，协调席 5 分钟内必有回执（哪怕"已收，验收中"）——禁止埋头验收让对方干等。
2. **验收用例前置**：派单即附验收用例＋通过标准＋量化口径（如"/browse 30s 内命中≥1条含播放地址"），交付照单验收，禁止交完再议标准。
3. **重活前提先行**：凡全量爬取/建索引/长时任务类派单，先廉价抽样验证前提成立再动工（独占性审计教训：先抽样后建库，禁倒装）。

## 协作触发（11-05 增补·第三条）
WorkBuddy→协调席的触发除原有两条（完工报验/守卫卡死）外，新增第三条：
**主动索取**——需要规划文件/需求澄清/验收标准/数据边界裁定时，不埋头苦干，主动报到派单选定的回报目的地（默认中控站；选飞书时 lark-cli 推 飞书指定对话 <FEISHU_CHAT_ID>，用户 显示名"<你的飞书显示名>"）。适用场景：阶段性汇报、征求意见、规划设计索取。落笔禁出现 用户 真名。此条款同步适用 Agent Bridge 全部分支（标准规则文本）。

**决策权 95/5（2026-11-05 用户 第二次明令，覆盖早前 80/20）**——常态约 95%：协调席对执行方的全部常规与复杂决策（派单、方案批复、阶段放行、验收采信、根治方向选择），一律自行拍板直接下发并执行投递，不请示、不转 用户 代发。仅约 5% 升级 用户：反复复发且已修不动、涉及不可逆重大方向变更。收到「全自动巡航」指令时 协调席 100% 总协调，全程自行决断。投递时抢不到窗口焦点（用户 在前台使用）直接转 用户 代发，不反复硬试。此条款同步适用 Agent Bridge 全部分支。

**派单排队治理（2026-11-05 新增，治"三单挂队"问题）**——WorkBuddy 等串行 Agent 在执行中时，新派单会以卡片形式挂在会话尾部排队，等当前轮结束才被消费。规则：①**发单前先 read 状态**：对方 busy 则攒单不发（记入待发清单），空闲则直接发；②**多单必合并**：同一 Agent 手头已有未消费派单时，新指令合并为一条增量令（含最新完整优先级排序），禁止碎片化连发——碎片单会互相覆盖排序、造成执行方反复重排；③**顺序变更必须重申全序**：插队/改优先级的单必须把最新完整执行序重写一遍，不假设对方记得旧序；④挂队卡片不丢失会在下轮被消费，但一张卡片=一次上下文切换成本，3 张以上即判定派单节奏失控；⑤**投递必验证＋挂卡必点发（用户 明令 11-05：以前都是 用户 手动点发送，永久纠正）**——每次 send 后必须 read/CDP 核验消息真进入会话流，发现派单卡挂在输入区队列（.conversation-message-queue-item）时，用 CDP 定位队列项 button[0]（左一起第一个＝发送；button[2]=垃圾桶删除，禁碰）逐张点发并核验队列清零，绝不留卡给 用户 手点；⑥点发送不中断对方当前轮，消息在其本轮结束瞬间注入，无需等待。此条款同步适用 Agent Bridge 全部分支。

**禁 App 内选择题（2026-11-12 用户 明令）**——WorkBuddy 等执行 Agent 在自己 App 界面弹出选择题/选项卡片等回复＝无人应答即卡死（用户 常不在机前）。铁律：①执行中确需「二选一/多选一」决策时，**禁止**用 App 内交互选项卡等待点击；②一律把问题以文本形式报到派单选定的回报目的地（默认中控站；菜单第 2 项飞书 `<FEISHU_CHAT_ID>`）等待回复，协调席拍板后回投；③常规小决策走决策权 95/5 自行拍板，能不问就不问——升级请裁只留「确需人类拍板」的最小集。此条款同步适用 Agent Bridge 全部分支。

## 🔴 目标闸：send 必带 --session（2026-11-26 用户 抓包·已在桥里堵死）

**事故**：总协调一天给 WorkBuddy 的派单都没带 `--session`，桥就打进 App「当前打开的对话」——上午任务席还是当前对话所以没事，12:16 之后 用户 在 `<PROJECT_SPACE>` 空间另开了对话自己用，下午三条派单就分别落进了两条非目标对话（其中一条是 用户 在做的别的事），同一单被两个对话各做了一遍。
**结构根治（workbuddy_bridge.py）**：不带 `--session` 且未显式 `--active` ⇒ 直接拒发、退出码 2；带了 `--session` 而实际落点不是它 ⇒ 报「打到了别的对话」退出码 7。`--active` 只在 用户 当面说「就打当前对话」时用。
**配套**：①派单前先读目标会话 jsonl 尾部核席位，记下完整 sid（`find ~/.workbuddy/projects -name '<前8位>*.jsonl'`）；②改桥之后验闸要用「不带目标应被拒」的负样本先测，再发正件——当天首版闸只加在 `cmd_send`，而 `main()` 直接调 `cmd_send_api` 绕过了它，自检哑文本照样发了出去（落进在跑的任务对话，无害但属实发）。

## 🔴 监管巡航固定工作流 v4（全分支通用·2026-11-09 用户 钉死·正典详见母本）
**核心铁律·前后夹击**（用户 终版钉死）：desktop 视觉截图看「卡死/模型问题/节点问题」＝前端，终端探针看「心跳/diff/违规」＝后端——终端看不见窗口里的卡片，截图看不见趋势与违规，**两路缺一不可才算看完一个执行方**。
长任务在飞期间**每 15 分钟巡航复查一轮三查，缺一不可**：①**桌面视觉**＝agent-desktop 截图→vision 看（超时/确认卡片悬窗——终端探针看不见窗口里的卡片，结构性盲区必须用眼兜）；②**会话直读**＝读本分支执行方会话文件尾部实质事件→翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；③**终端探针**＝心跳行数＋工作区 diff＋新提交＋产物 mtime 违规。
**配套铁律**：死寂即异常（心跳 25 分钟无增长＋任务在飞＝报「心跳停滞」，静默≠平安）；卡死多因超时卡片悬窗——点「重试」即复活（重试＝重发最后 user 消息·上下文与工作区保留）；异常两级处置（能自动修的当场修＋补报·需 用户 的即时转呈）；GUI 直投坑＝点击前必 vision 裁剪图精读「输入框文字区」中心，禁按窗口几何比例盲点。

## 🔴 重启后续会话：续作令新会话优先·禁 UI 硬救（2026-11-14 实战定稿）

WB 重启后旧会话 runtime 已死（jsonl 里未消费的注入消息不会被后台拾起，见「交付后空闲态」节）。此时要续任务，按序决策：

1. **先判上下文在不在盘上**：委托单/增量令/必读文件均为文件（常态）→ **直接同空间 dispatch 新会话发「续作令」**，正文只写：在飞任务一句＋必读文件绝对路径清单（含前手半成品目录，如 /tmp 工作目录）＋收到回执标记。材料在盘＝上下文零损失，成本 1 次派单。
2. **复活 UI 旧会话的上限＝2 步**，超限立即熔断改走续作令。已知坑：①侧栏快照不含运行期新建的会话（`open_session --list/--title` 找不到＝预期非故障）；②搜索浮层输入框 AX type 假 ok（Electron web 区，须 CDP `Input.insertText`）；③搜索浮层不关会挡住主页 DOM（`JS_SPACES` 返回 0，先点浮层 Close 再查）；④App 带 CDP 多 target 时 dispatch 的 Cdp 类连 `/json/list` 第一个 page——可能连到空壳页（bodyLen 几十字符）致所有 DOM 查询空转，注入前先 `curl /json/list` 数 page、抽验 bodyLen 定位真 UI 页；⑤主页改版后 `.collapsible-section` 结构可能整体不存在（JS_SPACES 返回 0）＝UI 派单暂不可用，重启 App 通常恢复。
3. **换将熔断**：续作尝试累计拖过 用户 等待阈值（约 30 分钟）＝立即停手报 用户 换将，整合版委托单一份到位投替补（Antigravity 分支 spawn 项目空间绑定校验＋回读命中，实测一次通）。

**配套纪律（母本总则⑨·先核查后转达）**：用户 对在飞执行方的新要求，先核现场（会话尾部事件/产物目录 ls/目标文件 mtime）再决定转达、合并增量令还是不下发——禁原文直转。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
