---
name: trae-cn-bridge
description: Agent Bridge 分支·Trae CN（原 TraeWork CN）——读 App 状态与结构化事件，用 CDP 把消息投进 App 界面，并用旁证链判送达/执行/完成。当提到 Trae CN Bridge、给 Trae 派单、读 Trae 状态、Trae CN 投递时使用。
---

# Agent Bridge · 分支：Trae CN（原 TraeWork CN）

`/Applications/Trae CN.app`（VS Code / Electron fork，CDP UA `TraeCN/1.107.1`，BundleID `cn.trae.app`）。
脚本：`branches/trae-cn/trae_cn_bridge.py`。接口：`status | sessions | read | send | progress | selftest`。

> 2026-10-18 实测重写：旧版写死的 `window1/renderer.log` 与旧事件格式
> `[ai-chat][chatStreamService] ... event=plan_item` 在当前版本已失效（旧 parser 返回 0 会话）。
> 现按所有 `window*/renderer.log` 的 mtime 选活跃日志，解析当前版本的结构化事件。

## 诚实边界（先读，别越界）

1. **对话正文读不到**：`ModularData/ai-agent/database.db` 约 340 MB，文件头 `de7a756a…`，是加密库（非 SQLite 明文）。桥不读、也无法读正文；所有“送达/执行/完成”结论都是**旁证**，命令输出里会明确标注，不冒充正文。
2. **没有隔离 VM**：`ModularData/ai-agent/vm/` 为 0 B。Trae 的 agent 命令**直接在宿主 macOS 执行**——实测 `whoami=<your-username>`、`hostname=MacBook-Pro-3.local`、`PWD=宿主工作区`、`python3=3.13.3`，能读写宿主文件、访问 `~/.agents` 与 App Support。派活按“宿主权限”对待，不要下破坏性命令。
3. **不动 App 本体**：重启 App 属 用户 动作，先报 用户，不自行执行。桥只做窗口激活（`open -a` / `osascript activate`），不算重启。
4. **读不了就写读不了**：不编造对话内容，不用 UI 猜测冒充正文。

## 通道构成（全部 2026-10-18 实测）

```
读① 日志结构化事件（主旁证）
    ~/Library/Application Support/Trae CN/logs/<启动时间戳>/window*/renderer.log
    按 mtime 取最新活跃窗口（当前是 window4；旧版写死 window1 已废弃）
    事件（parse_line 逐行解析）：
      [MetadataHandler] received metadata {...}
        → 受理：sessionId / message_id / turn_id / message_index / status=in_progress
      [PlanItemHandler] New plan item created {...}
        → 计划：planItemId / toolCallName
      [... assistant badge] plan_item_enqueued {...}
        → 工具：toolCallName（RunCommand / Write / finish …）
      [DoneHandler] Stream done event received {...}
        → 完成：status=completed / agentMessageId
      [SessionStatusTrace] Session status changed {...}
        → 回合状态：prevStatus→nextStatus（3=进行中，5=空闲/完成）
    注意：旧格式 [ai-chat][chatStreamService] ... event=plan_item 当前版本已不存在。

读② 产物文件（最硬旁证）
    send --file <path> --expect <str> 或 progress --file/--expect
    校验：存在 + 大小 + sha256 + 内容包含期望串。产物落盘可直接证明“它真的执行了”。

读③ 弱旁证（只作参考，不当主判据）
    · database.db-wal 的 size/mtime（加密库，只比元数据）
    · ModularData/ai-agent/snapshot/<sessionId>/v2/.git 的 mtime / HEAD
      实测：旧会话写文件后快照不更新；新会话创建时会新建空仓库 ⇒ 不能单独用。
      当前活跃会话 <session-id> 的快照 mtime 停在 19:28:29。

投递 CDP(9222)
    → div.chat-input-v2-input-box-editable（contenteditable，Lexical）
    → button.chat-input-v2-send-button
    必须带 --remote-debugging-port=9222 启动；未开时 send 返回 exit 2。
    当前进程（PID 17338，自 2026-10-17 16:38:49）已带该参数。
```

## 审计清单（2026-10-18 逐命令实测 · 修复后）

| 命令 | 现状 | 实测佐证 | 边界 / 未验证 |
|---|---|---|---|
| `status` | ✅ 可用 | exit 0；App ✓ / CDP UA 1.107.1 / 页面 `Agent` / 活跃会话 / 回合状态 / 日志 window4 / 加密库 / 无 VM | 日志 mtime 只能判“有输出”，不判正文 |
| `sessions` | ✅ 可用 | exit 0；扫描 6 个窗口日志，聚合出 3 个有回合活动的会话，★活跃 `<session-id>`；已过滤 session/status 噪音 | 只覆盖仍留在日志里的会话；清日志即丢 |
| `read` | ✅ 可用 | exit 0；末 8 条含 status / message / plan / tool / done；输出明确标注“不是正文” | 只能读事件，读不到模型回复文本 |
| `send` | ✅ 可用 | exit 0；2026-10-18 19:32:49 投递 → 19:32:49 受理 → 19:33:20 完成 → 产物 38 B ✓（另一次 19:33:42→19:34:05，540 B ✓） | 忙时可能排队（exit 6）；UI 改版选择器会失效 |
| `progress` | ✅ 可用 | exit 0；增量读取 49.1 KB、2 计划、1 完成、产物 ✓；首访自动建基线 | 基线按日志字节 offset；日志轮转/截断会重置 |
| `selftest` | ✅ 可用 | 宿主 exit 0 全绿；在 Trae 自身执行环境跑也 exit 0，且“App 在跑 ✓”（ps + CDP UA 兜底） | 不证明“对话正文可读”（本来就不读） |

**修复前的主要坏点（已修）**：
- 日志路径写死 window1/window2，当前活跃窗口是 window4 ⇒ status 误报“空闲 49848 秒”。
- 旧事件正则匹配 `chatStreamService`，当前版本无此事件 ⇒ sessions/read 返回 0。
- `send` 注入后立即读 DOM 判 EMPTY；Lexical 的 `insertText` 是异步的 ⇒ 误报 exit 4（实际有时已发送）。
- 清空用 `Range + execCommand('delete')` 对 Lexical 无效 ⇒ 残留文本会污染下一次投递。
- `app_running()` 只用 `pgrep -f ...Electron`；在 Trae 自身执行环境里对主进程返回空 ⇒ selftest 误报“App 不在跑”。

## 命令

```bash
python3 trae_cn_bridge.py status
python3 trae_cn_bridge.py sessions
python3 trae_cn_bridge.py read [-n N]

python3 trae_cn_bridge.py send "<正文>" [--wait 25] [--done] [--timeout 900] \
        [--file <产物路径>] [--expect <期望串>]

python3 trae_cn_bridge.py progress [--file <产物路径>] [--expect <期望串>]
python3 trae_cn_bridge.py selftest
```

- `--wait`：等“受理”旁证（MetadataHandler）的秒数，默认 25。
- `--done`：继续等 DoneHandler；`--timeout` 默认 900 秒。
- `--file` / `--expect`：产物文件硬旁证（存在、大小、sha256、内容包含期望串）。
- `progress` 首访自动登记基线；后续按日志 offset 读增量，并把状态写回
  `~/.cache/agent-bridge/agent-bridge-progress-trae-cn.json`（删掉即可重置基线）。

退出码：`0` 已确认送达（旁证）/ `2` CDP 未开 / `3` 未定位会话 /
`4` 未找到输入框或注入回读失败（此时**不会点发送**）/ `5` 发送按钮不可用 /
`6` 未能确认送达（旁证缺失，可能排队）。

## 旁证判据（send / progress 已生效）

| 证据 | 强度 | 能说明什么 | 不能说明什么 |
|---|---|---|---|
| 输入框清空 | UI 旁证 | 点击提交后编辑器被清空 | 不能证明 App 已受理 |
| MetadataHandler（message_id / turn_id / index） | 强旁证 | 回合已被受理，拿到会话与消息 ID | 不能证明执行成功 |
| PlanItemHandler + 工具名（Write / RunCommand / finish） | 强旁证 | agent 已开始执行、用了哪些工具 | 不能证明产物内容正确 |
| DoneHandler `status=completed` | 强旁证 | 该回合正常收尾 | 不能证明正文/回复内容 |
| 产物文件（`--file/--expect`） | **最硬旁证** | 它真的落盘了，内容含期望串 | 不能证明 UI 里说了什么 |
| DB WAL / 快照 mtime | 弱旁证 | 有元数据变化 | 不能单独作为完工判据 |

`send` 的输出固定包含一句：
`⚠ 以上均为日志/文件【旁证】。记录库加密，桥未读取、也无法读取对话正文。`

## 沙箱 / 执行环境边界（2026-10-18 实测）

在 Trae 的 agent 执行环境里逐项实测：

```
✅ python3        → $HOME/.browser-use-env/bin/python3（3.13.3）
✅ 桥脚本路径     → ~/.agents/skills/agent-bridge/branches/trae-cn/trae_cn_bridge.py 可读可执行
✅ ~/.agents      → 可访问
✅ App Support    → 日志 / 加密库 / 快照均可读
✅ selftest       → exit 0；“App 在跑 ✓”（ps -axo + CDP UA 兜底生效）
✅ 命令执行位置   → 宿主 macOS，无隔离 VM（vm/ 0 B）
⚠ pgrep          → 该环境里 pgrep -f "...Electron" 对 App 主进程返回空；
                    同环境 ps -axo | grep -c 'Trae CN.app' = 21
                    ⇒ 桥已改用 ps + CDP UA 兜底；外部脚本不要只用 pgrep 判 App 存活
⚠ timeout        → macOS 默认没有 GNU timeout；用桥/工具自身的超时参数，别写 `timeout 30 ...`
```

**不可用 / 未验证（不硬凑）**：

- 从 Trae 自己的执行环境再给 Trae 自己 `send`（自投递归）——**未实测，不建议**。
- `osascript` / GUI 自动化在该执行环境里的表现——**未单独实测**（桥的激活逻辑在宿主侧运行）。
- 任何“隔离/沙箱”假设——它没有 VM，命令就是宿主权限；别派 `rm -rf`、改系统配置之类的活。

## 启动依赖 / CDP

```bash
# CDP 未开时（重启属 用户 动作，先报 用户）：
osascript -e 'quit app "Trae CN"'; sleep 6
open -a "/Applications/Trae CN.app" --args --remote-debugging-port=9222

# 就绪判据（有界轮询）：
for i in $(seq 1 10); do sleep 4; curl -s --max-time 3 http://127.0.0.1:9222/json/version >/dev/null && break; done
```

- App 名是 **`Trae CN`**，不是旧文档里的 `Trae CN CN`。
- **窗口关闭 ≠ App 挂了**：`/json` 可能残留无法响应的空白 page target，导致 45s 超时。桥会逐个 target 短超时探测、跳过死 target；`send` 首次探测失败会自动 `open -a` 激活窗口并重试。
- 单独激活窗口（不是重启）：
  `osascript -e 'tell application "Trae CN" to activate'; open -a "/Applications/Trae CN.app"`

## 已探明【不通】的路径（勿重试）

| 路径 | 结果 |
|---|---|
| `ModularData/ai-agent/database.db`（约 340 MB） | **加密**（文件头 `de7a756a…`，非 SQLite 明文）⇒ 读不到对话正文 |
| `ModularData/ai-agent/database.db-wal` | 同属加密库；只比 size/mtime，勿当正文源 |
| `127.0.0.1:17788`（17788–17792） | OAuth 登录回调服务（`/login-confirm` `/login-success` `/authorize`），**非 agent 控制口** |
| `app/bin/trae-solo-cn` | VS Code 的 `code` 启动器（bash 包装），**非 agent CLI**，无无头派单能力 |
| `--remote-debugging-port` 经 `~/.trae-cn/argv.json` | 该文件只支持 VS Code 白名单子集键，**不支持调试口**；只能经启动参数传 |
| `127.0.0.1:51000` | Trae 辅助进程，无 HTTP 应答（000） |
| 旧事件 `[ai-chat][chatStreamService] ... event=plan_item` | 当前版本已不输出，旧 parser 因此返回 0 会话 |

## 能力证据（只认实测）

```
正样本（2026-10-18，同一能力、不同时间 ×3）
 ① 19:32:22 投递 → 19:32:36 DoneHandler；产物 44 B，内容含 TRAE-CN-REVIVE-ACCEPT2 ✓
 ② 19:32:49 投递 → 19:33:20 DoneHandler；产物 38 B，内容含 TRAE-CN-REVIVE-ACCEPT3，
    sha256=f78c8135884b92f0…；send exit 0，报告含“受理/执行/完成/产物”四段 ✓
 ③ 19:33:42 投递（边界复测）→ 19:34:05 DoneHandler；/tmp 产物 540 B，
    selftest 在 Trae 自身执行环境 exit 0，App 在跑 ✓
 以上测试产物均已删除（工作区复查无 trae-cn-revive 残留）。

负样本
 · 注入回读为空/内容不一致时：send 返回 exit 4，且【不点击发送】（修复后行为）。
 · CDP 未开：send 返回 exit 2（历史实测）。
 · 死 page target：短超时跳过；激活窗口后恢复（2026-10-18 实测）。

失败条件
 · App 未带 --remote-debugging-port=9222 启动
 · UI 改版导致输入框/发送键选择器失效
 · 窗口关闭且激活失败（/json 只剩死 target）
 · 忙时排队超过 --wait/--timeout（返回 exit 6，先用 progress 看是否有滞后旁证）
```

## 队列 / 忙时

Trae 有内部任务队列（用户 2026-10-09 实测确认）：忙时新消息会“等待派送”，不会立刻执行。

判据与处置：

```
✅ 先看输入框是否清空 + 是否出现 MetadataHandler；有受理才算进队列/开跑
✅ 没受理 ≠ 一定失败：可能还在排队 ⇒ 用 progress 观察日志增量，别急着重投
⏳ 长时间不动（>10 分钟无新日志/无 plan）：请 用户 在界面暂停当前任务再重发（用户 实测有效）
🔁 重投前务必确认输入框为空；桥会先清空并回读校验，内容不一致绝不点发送
```

## 变更记录（2026-10-18）

- 重写读通道：扫描全部 `window*/renderer.log` 按 mtime 选活跃窗口；新增当前版本事件解析
  （MetadataHandler / PlanItemHandler / AssistantMainBadge / DoneHandler / SessionStatusTrace）。
- 重写 `send`：清空 → 轮询确认空 → 注入 → 轮询回读校验（长度+首尾 40 字）→ 点发送；
  不一致则清空重试一轮，仍不一致返回 exit 4 且不发送。
- 清空增加 CDP 原生键兜底（Meta+A / Backspace），解决 Lexical 对 `execCommand` 不生效。
- `progress` 增加基线/增量、受理/计划/完成/错误统计、WAL/快照弱旁证、产物硬旁证与判定。
- `app_running()` 增加 `ps -axo` 与 CDP UA 兜底，修复 Trae 自身执行环境里的误报。
- 沙箱边界实测并写入本文；修正 App 名（`Trae CN`）、日志窗口（window4）与退出码说明。
- 端到端测试产物（工作区 5 个文件 + /tmp 1 个）已全部清理。

## 相关

## 派单验收铁律（2026-10-25 用户 纠偏）

- **空间归属是窗口级属性**：Trae 的对话绑定到「当前窗口打开的文件夹」。点 New task 前必须先用 CDP 确认当前窗口的工作区 = 目标空间（读窗口标题/Explorer 根目录），不符就先切窗口，否则任务落到错的空间。
- **验收三项缺一不可**：①消息落盘/受理 ②关键词命中 ③**空间归属正确**（读会话 cwd 或窗口绑定文件夹比对目标）。只核前两项 = 假验收（2026-10-25 类4派单落错「长片多模态时间线定位工具」空间的教训）。
- 补救惯例：任务若全用绝对路径读写，可不停错空间对话让它跑完；但必须向 用户 报备落错事实与新对话空间核验结果。

- 套件总则与通用手法：`~/.agents/skills/agent-bridge/SKILL.md`
- 同为 Electron CDP 的分支（更成熟，抄骨架用）：`branches/qoder-cn/`

## 🔴 双向出站契约（2026-11-03 实测通过·A档）
坑位账：①二进制名是 MacOS/Electron 非"Trae CN"（二进制直启带 --remote-debugging-port=9222）；②send 多行文本注入必 MISMATCH:TEXT（换行折叠）——**派单一律单行文本**（多行改用"；"连接）；③护栏拦 MISMATCH 不点发送＝设计正确保留。上行已实证：lark-cli 自推飞书 DM 送达。派单提示词结尾必带出站契约条款（分支名 TraeCN，四要素自报）。巡航旧盯梢退役仅兜底。
项目空间通道（11-03 第二次实测通过）：侧栏「项目」条目＝落地页；点「与 <PROJECT_SPACE> 对话」按钮（AX ref）进入既有项目对话 → bridge send（单行文本）注入。项目专属·TRAE宝（开场白机器人对话）与项目既有对话是两条不同通道，均已实测可达。注意：ax snapshot 里同名按钮有多条（e47=有内容的既有对话，e49=欢迎对话），按 name 内容区分选目标。窗口常被飞书/Chrome 遮挡——AX ref 点击不受堆叠影响，坐标点击不可用。

## 🔴 项目对话派单标准 SOP（2026-11-03 三败一胜血泪版·用户 明令固化）
**目标辨识（最重要）**：侧栏「项目名 <PROJECT_SPACE>」＝落地页，点它开的是项目专属·TRAE宝（翠宝）——**不是目标**。项目下的对话条目（如「我来开始执行这次审稿任务…」）才是目标。AX 对对话列表彻底失明（只暴露翠宝按钮，名字还带对话预览当描述，极易误判）——**禁止用 AX 找对话条目**。
**正确五步（全程 CDP，不用 OS 坐标）**：
① CDP 连接：端口 9222；**必须 `websocket.create_connection(..., suppress_origin=True)`**（否则 403 Forbidden——Electron 新版 Origin 校验，这是历史怪现象总根因）；目标选 /json/list 里 title=='Agent' 的 page。
② 页面身份判定：读 .turn[0]——含「专属「TRAE 宝」」＝在翠宝页，错；项目对话的 composer 唯一可见（.chat-input-v2-input-box-editable 宽>300）。
③ 派单注入：getBoundingClientRect 拿 composer 中心 → `Input.dispatchMouseEvent` mousePressed/Released（渲染器内真实点击）→ `Input.insertText`（真实可信输入，免疫窗口堆叠）→ `Input.dispatchKeyEvent` Enter（rawKeyDown+keyUp, vk 13）。**注意 Input.* 事件无响应包，不要等 id 回包（白等超时坑）**。
④ 注入后读最后一个 .turn 验证含派单全文＝已发送。
⑤ 终判据＝飞书推送到达，派单文本自带目标标记（如「（审稿任务）」）用于归因。
**坑位账**：DOM .click()/合成 MouseEvent 是 isTrusted=false，框架不响应；本地 state.vscdb/IndexedDB 均无会话数据（在云端）；侧栏点击会话后主面板可能被其他窗口盖住——CDP 内部输入完全无视窗口层级；停止时若退出了带调试口的实例，重启必须 quit 后二进制直启补 --remote-debugging-port=9222。

## 🔴 最终版 SOP（2026-11-03 跨项目冷启动全链路实证·用户 亲验）
**顺序铁律（用户 明令）**：①冷启动 App（quit→pkill 残留→二进制直启 --remote-debugging-port=9222）→②CDP 连接（suppress_origin=True，否则403）→③**先打开目标对话**：找 `.taskItem.taskItemGrouped` 中含对话名的行，对其发 **PointerEvent 全套**（pointerdown→mousedown→pointerup→mouseup→click，同 rect 中心、bubbles/composed）——单纯 MouseEvent/click、AX ref 点击、CDP Input.dispatchMouseEvent 均打不开（三次实证）；④**眼见验证**：面板标题节点＝对话名全字（DOM 铁证）+主区出现对话内容→才准注入；⑤桥注入（trae_cn_bridge.py，DOM 级管线比 Input.insertText 可靠）→提交清空✓→⑥推送带目标标记到账＝闭环。
**验收三闸**：面板标题✓＋composer 清空✓＋推送标记✓——推送文本只证"送出了"不证"送对了"，前两闸缺一即是假闭环（血泪：假"跨项目成功"被 用户 屏前识破）。
**坑位账**：双屏环境截图核验必须遍历所有显示器（screencapture 指定屏），"找不到窗口"先查屏数；窗口提前台基本无意义（焦点战白耗）；侧栏对话条目仅 AX 暴露为「与 <项目名> 对话＋预览」按钮但点击不切换；本地库（state.vscdb/IndexedDB）无会话数据（云端）。

**📐 直投前置检查（母本④条款）**：目标窗口 bounds.x 为负（副屏）时物理点击/粘贴全部不生效——先 `bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "<App名>"` 挪回主屏再操作。


**派单排队治理·全分支标准条款（2026-11-05 用户 明令，从 workbuddy 分支推广至全部分支）**——①发单前先 read 状态：对方 busy 则攒单不发；②多单必合并：手头有未消费派单时新指令合并为一条增量令（含最新完整优先级排序），禁碎片化连发；③顺序变更必须重申全序；④投递必验证＋挂卡必点发：每次 send 后核验消息真进入会话流；发现派单卡挂在输入区队列（WorkBuddy 为 .conversation-message-queue-item，各 App 类似结构）时用 CDP 定位队列项的第一个按钮（发送）逐张点发并核验队列清零，最后一个按钮通常是删除、禁碰；⑤点发送不中断对方当前轮，消息在本轮结束瞬间注入；⑥挂队 3 张以上＝派单节奏失控，追责派单方。永不留卡给 用户 手点。
## 🔴 监管巡航固定工作流 v4（全分支通用·2026-11-09 用户 钉死·正典详见母本）
**核心铁律·前后夹击**（用户 终版钉死）：desktop 视觉截图看「卡死/模型问题/节点问题」＝前端，终端探针看「心跳/diff/违规」＝后端——终端看不见窗口里的卡片，截图看不见趋势与违规，**两路缺一不可才算看完一个执行方**。
长任务在飞期间**每 15 分钟巡航复查一轮三查，缺一不可**：①**桌面视觉**＝agent-desktop 截图→vision 看（超时/确认卡片悬窗——终端探针看不见窗口里的卡片，结构性盲区必须用眼兜）；②**会话直读**＝读本分支执行方会话文件尾部实质事件→翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；③**终端探针**＝心跳行数＋工作区 diff＋新提交＋产物 mtime 违规。
**配套铁律**：死寂即异常（心跳 25 分钟无增长＋任务在飞＝报「心跳停滞」，静默≠平安）；卡死多因超时卡片悬窗——点「重试」即复活（重试＝重发最后 user 消息·上下文与工作区保留）；异常两级处置（能自动修的当场修＋补报·需 用户 的即时转呈）；GUI 直投坑＝点击前必 vision 裁剪图精读「输入框文字区」中心，禁按窗口几何比例盲点。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
