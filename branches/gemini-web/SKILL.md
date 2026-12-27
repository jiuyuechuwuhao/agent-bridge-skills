---
name: gemini-web
description: 给 Gemini 网页版派单与回读：专用 Chrome 实例，CDP 9335。
---

# gemini-web · Gemini 派单通道

## 何时用
- 要给 Gemini 派单、要它外审/给方案、要它用 @Gembridge 在本机执行命令并回报。
- 用户 指定某一个 Gemini 对话线程时（**默认回到原线程，不新开**）。

## 通道事实（别重复踩）
1. **Gemini 桌面 App 没有 CDP**：`/Applications/Gemini.app` 是原生 Swift + WebKit（bundle `com.google.GeminiMacOS`），`--remote-debugging-port` 传进去不监听；AX 对 WebView 输入框回假成功，键盘注入不落字。**不要再用 App 做派单。**
2. **Chrome 默认 profile 禁止远程调试**：Chrome 136+ 对默认 user-data-dir 忽略 `--remote-debugging-port`；复制 profile 也带不过登录态。**不要走这条路。**
3. **现行控制面＝专用 Chrome 实例 + CDP 9335**（2026-12-10 改定，取代 AppleScript）：
   - profile：通用版占位 `<GEMINI_PROFILE>`，本地实际值见 `local-config.md`，禁止手写 user-data-dir 路径拉起，防开到无登录态的新 profile；端口：`9335`（环境变量 `GEMINI_CDP_PORT` 可覆盖）。
   - `gemini_web_bridge.py` 已改为 CDP 直连（`/json/list` → `Runtime.evaluate`），**不再用 AppleScript 的“最前窗口”**——那会把消息发进当时在前的另一个 Agent（Muse）线程。
   - 拉起（已在跑就别重复开）：
     ```bash
     /Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
       --user-data-dir=$GEMINI_PROFILE --remote-debugging-port=9335 \
       --no-first-run --no-default-browser-check "https://gemini.google.com/app/9d16d1d5af160fd9"
     ```
   - 端口台账唯一口径＝技能 `multi-agent-browser-isolation`；**端口冲突就换本分支端口，绝不杀 Muse 的 Chrome**。
   - 旧 AppleScript 通路仅作应急；无论走哪条，发送后必须回读 URL 断言属于 Gemini，防止串号。

## 固定用法（照抄，不要自创）

```bash
B=~/.agents/skills/agent-bridge/branches/gemini-web/gemini_web_bridge.py

python3 $B status                      # 看当前标签页/是否登录/编辑器数
python3 $B attach 9d16d1d5af160fd9     # ★先把已有对话切到活动标签（禁止新开）
python3 $B send  /path/to/brief.md     # 插入并发送
python3 $B insert /path/to/brief.md    # 只插入不发送（草稿）
python3 $B text                        # 读正文末尾 2000 字（回读用这个）
python3 $B read 3                      # 读最后 3 个回复块（选择器可能返回空）
```

**硬规矩**
- 派单到已有线程：`attach <会话ID>` → `send 文件`。**不许每次 `open` 新开对话**（用户 2026-12-10 明令）。
- `open` 只在 用户 明确要开新话题时用。
- 发送后必须回读验证：`tail` 里能看到自己的文字 + Gemini 的回复，才算送达。
- 长文本一律写文件再 `send`，不要命令行内联（AppleScript 双引号转义会炸）。
- 桥内部所有 JS 只用单引号；`js()` 会拒绝含双引号的表达式。

## @Gembridge（本机 MCP）
- 网关：`http://127.0.0.1:8788`（`gembridge status` 可查；workspace=$HOME，read_only=false，allow_shell=true）。
- token：`~/.local-agent-gateway/gateway.env` 的 `TASK_GATEWAY_TOKEN`，**不打印、不外传**。
- MCP 端点：`POST /mcp`（JSON-RPC，Header `Accept: application/json, text/event-stream`）。
- 24 个工具，常用的：`shell_exec`（短命令）、`files_read` / `files_write` / `files_patch`、`job_submit`/`job_status`（长任务）、`workspace_spec`。
- **在 Gemini 对话里要让它用工具，消息里必须带 `@Gembridge`**；不带就会回 `NO_LOCAL_TOOL`（已实测）。
- **记忆自持令（用户 2026-12-21 13:11 亲定·每单必带）**：每单正文固定含一段（一字不改）——「@Gembridge 请确认你的 project:<project> 记忆在库（含『每一次回复都要 @Gembridge』）；新对话无此记忆则先保存再干活。」原理：Gemini 自己用 memory 工具记住「每次回复都要 @Gembridge」（已落库 `project:<project>`·`<mem-id>`）→ 每轮回复自动带 @Gembridge → 芯片挂载与 MCP 工具能力自持。**新对话不挂载＝shell_exec 等本机工具全没有**（12-21 多单零回报根因：挂载卡在 Skill 加载）。新对话首单＝交底第一句先令其保存该记忆，回执确认后再派活。
- 交付判据：真实文件落盘＋飞书 message_id（自报挂载完成不算；报SHA=空哈希 e3b0c442… 即 0 字节空文件·必退回）。桥 send 见 `GEMBRIDGE_MOUNT_FAILED_ABORT` / exit 2＝挂载失败自动拦截·报监理·禁自写脚本绕桥。
- 终端自检（不经过 Gemini）：
  ```bash
  T=$(grep -E "^TASK_GATEWAY_TOKEN=" ~/.local-agent-gateway/gateway.env | cut -d= -f2-)
  curl -s -X POST http://127.0.0.1:8788/mcp -H "Authorization: Bearer $T" \
    -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
    -d '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"shell_exec","arguments":{"command":"echo OK"}}}'
  ```

## 实测状态（2026-12-10 11:00，五条全通·逐条留证）
| 测试项 | 结果 | 证据 |
|---|---|---|
| 新建对话 | ✅ | `open .../app` 开新会话，Gemini 回 `NEW_CHAT_OK`／exit 0，回报收到 `<message-id>` |
| 指定对话派单 | ✅ | `attach <conversation-id>` → `send`，同一线程内作答，回读可见 |
| 读对话 | ✅ | `read` 返回该线程全文（按“与 Gemini 对话”裁剪，见下） |
| 只插不发（草稿） | ✅ | `insert` 后编辑器内容＝`DRAFT_ONLY_TEST`，未发送；清空后为空 |
| 二次回报 | ✅ | Gemini 用 `shell_exec` 调回报命令（如菜单第 2 项 lark-cli），实测 `<message-id>` |

### 命令语义（实测）
- `read`：**已改实现**——Gemini 的 DOM class 是混淆串、没有 `message-content` 元素，旧选择器永远返回 `[]`。现取 `body.innerText`，按 `与 Gemini 对话` 之后、`问问 Gemini` 之前裁剪；`read N` 取末尾 N×1200 字。
- `insert`：只写进输入框不发送，用于起草；清空用 `selectAll` + `delete`。
- `attach <id>`：在多标签里按 URL 片段切到指定会话；**派单一律先 attach**。

## ⚠️ 发送判据：SENT ≠ 送达（2026-12-10 实测）
- 现象：`send` 打印 `SENT`，但正文仍留在输入框里，Gemini 从未收到——按钮点击被页面吞掉。
- 现在 `send` 内置三步：点「发送消息」按钮 → 若编辑器仍非空则 `System Events key code 36` 回车 → 最多重试 3 次，并打印 `editor_left` / `SUBMITTED`。
- **验收只看 `SUBMITTED` 且 `editor_left` 为 0/1**；`SENT` 本身不算。
- 会话真收到的旁证：对方按模板发来开工回执到飞书。

## 派单必须用五段模板（用户 2026-12-10 严令）
任何任务派单**必须**按蓝图模板五段写全：`【派单方】`／`【蓝图重读】`（绝对路径）／`【工作目标】`／`【工作内容】`／`【回报方式】`。
- **【回报方式】段逐字带选定目的地完整命令**（默认中控站 `muse_bridge.py`；派单指定菜单第 2 项飞书时带 lark-cli，前面带 PATH 前缀），并写明「只在自己回复框内作答等于没报」：
  `lark-cli im +messages-send --as user --chat-id <FEISHU_CHAT_ID> --markdown "<回报全文>"`（前面带 PATH 前缀）
- 二次回报两检查点必守：开始回报（接手即报）与结尾回报（报结论与产物）；抬头三件套：【汇报方】<你的席位名>｜【汇报时间】<date 实测>｜【汇报事项】<任务名>。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
- **验收判据不是它回了什么，而是飞书里出现了它的消息**；只认 message_id 回执。
- 不按模板派单＝它只会回在对话框里，我们看不见——等于没派。

## 派单模板（照抄，@Gembridge 不能省）
```
@Gembridge 请用 shell_exec 执行（PATH 前缀必须带，网关的 shell 是最小 PATH）：
export PATH=/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$PATH; <你的命令>

回报：1) stdout 原文 2) 退出码 3) 工具全名。不要编造，调不到就回 NO_TOOL。
```
- 不带 `@Gembridge` ⇒ Gemini 回 `NO_LOCAL_TOOL`（已实测）。
- 不带 PATH 前缀 ⇒ `lark-cli` 报 `node: No such file or directory`（exit 127，已实测两次）。
- 根因：GemBridge 的 shell_exec 继承 launchd 最小 PATH `/usr/bin:/bin:/usr/sbin:/sbin`；其他智能体走登录 shell 才有 `/opt/homebrew/bin`。已把 `PATH` 写进 `~/Library/LaunchAgents/com.lagk.task-gateway.plist` 的 EnvironmentVariables，**下次服务重载/重启生效**；在此之前一律带前缀。

## 回报闭环
Gemini 的回复只能通过本桥回读；**要它把结果直接推进飞书**时，让它用 `@Gembridge` 的 `shell_exec` 调本机飞书通道（如 `lark-cli` 发到目标 chat_id），并回读确认消息 ID——只认回读，不认它自称已发。

## 坑

### ⚠️ 写文件前必须先换名（2026-12-13 入册·t-wb-wave4）

**症状**：Gemini 用 `@Gembridge` 的 `files_write` / `files_patch` 改既有文件时，**直接原地覆盖原文件名**，于是原稿就此消失——后续没有人（也来不及）保留旧版本，"这版改了哪里"无从对比，退回旧版也无从退回。

**规矩（派单时必须写进委托单正文，不靠它自觉）**：

1. **任何对既有文件的写入，必须先改名再写**：`mv X.md X__old<版本或时分>.md`（或 `cp` 出一份带后缀的备份），**然后**才写新内容。
2. 备份名带**版本指纹或时分**，撞名追加 `-2`/`-3`，**绝不覆盖既有备份**。
3. **新建文件不受此限**（本来就没有原件可丢），但文件名里不得含"最终/终版/FINAL"这类无法再区分的词。
4. 交付时**同时报出**：新文件路径 + 备份文件路径 + 两者字节数，供上游核对"是不是新写了一份、原稿是否还在"。
5. 违反后果：原件被覆盖 ⇒ 无法证明本轮改了哪些行，整轮评审只能记「无法复核」。

**为什么写进 SKILL 而不只写进单次委托单**：这条坑跨任务复发（每次改既有文件都命中），单次委托单随票关闭即失效；写进技能才在每次派单时都被读到。

- `read` 的块选择器不稳定，验收统一用 `text` 看尾部。
- 关掉/切走标签页会让 `execute javascript` 指向别的页；每次操作前先 `status` 确认 URL。
- 同一会话里 Gemini 可能还在生成（尾部显示“在思考…/stop”），等它出现回复文本再读。
## 核验发现定性纪律（2026-12-14 钉）

核验席报 ✗ 前必须先做**全队实盘对照**：涉"文件位置/产物形态/标注惯例"类发现，先抽查其他赛道同位产物——与全队一致＝惯例非缺陷（判"待总协调仲裁"），确有偏离才判 ✗。实弹：Gemini 判"分集大纲_环节五校准版应在 final-artifacts"被推翻（九赛道全在 stage-5 根·规划 T3 原文即要求根目录）；核验尺以规划文本孤证定性会变成完美主义屠杀量产。

## 判-写配对·基线独立锁定（2026-12-14 钉）

施工席交付"修复前后对比"时，**验收基线必须由判官席独立复算锁定，不采信施工方自报数字**——生成端自报的对比数字有灌水空间，判官用同口径复算＋锁数字（含逐集明细与样本快照 sha）后，修复验收才有尺。

- **测量对象必须写明**：同名检查跑在不同层（如场序检查既可跑在机制表逐行、也可跑在剧本场头）会得出两个都对的数字——施工方与判官数字冲突时先仲裁测量对象，不是谁错；修复验收只认同源口径。
- **基线三件套**：判官交付基线时必须含 ①可复算口径（脚本级定义·零外部依赖）②逐集/逐条数字 ③快照路径＋sha。施工方交付对比时缺任一对应项即打回。
- **修复前有真 bug 时另派独立复跑验证**：施工方自报 ALL PASS 不覆盖执行路径缺口（如只断言不真跑落盘），判官或第三席用真数据 dryRun 实证。

## 挂载失败禁止裸发（2026-12-21 12:3x 巡航根修）
- 症状：@Gembridge 芯片没挂上时桥仍把正文裸发，Gemini 无 shell_exec/files_* 工具，只回「可直接执行的脚本」文本，产物零落盘、飞书零投递（票184/187/189 三单实案）。
- 根因：`mount_gembridge_chip()` 有返回值（CHIP_OK/NO_CHIP）但 send 路径丢弃返回值。
- 修复：send/insert 路径挂载重试 3 次，仍失败打印 `GEMBRIDGE_MOUNT_FAILED_ABORT` 并 exit 2，绝不裸发。派单方见 exit 2 先查页面选择器/登录态，不得绕桥手打或自写发送脚本。
- 验收口径：Gemini 恢复只认真实文件落盘 + 飞书 message_id，自报「挂载完成」不算。
- 新对话交底必须明确要求Gemini保存记忆：每条派单主动@Gembridge挂载MCP工具（2026-12-21 用户亲定）。

## 回报缪斯命令铁律（2026-12-26实测）
派单写回报命令禁用裸python3与波浪号路径：Gembridge shell不展开波浪号且裸python3缺websockets。必须写全 /usr/local/bin/python3 $HOME/.agents/skills/agent-bridge/branches/muse/muse_bridge.py send --thread <id> --text "..."。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
