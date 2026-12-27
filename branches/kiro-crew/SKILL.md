---
name: kiro-crew
description: Agent Bridge 分支·Kiro Crew——走内置 gateway HTTP API（5476），读会话、新建、定向派单，不碰 CDP。提到 Kiro Crew 桥/派单/读会话时用。
---

# Kiro Crew 桥（HTTP Gateway · 一级通道）

**通道类型**：官方 HTTP API（终端优先一级）。不用 CDP、不用 UI 自动化。
App：`/Applications/KiroCrew.app`（Electron 44，v0.14.3）｜数据家：`~/.kiro/crew`

## 原理（2026-12-11 实测）

- App 内置 gateway 监听 `127.0.0.1:5476`
- `kirocrew token` 打印带签名的仪表盘 URL（token 约 262 字符，十分钟级有效；每次调用现取，别缓存）
- token 以 `?token=` 传递（`Authorization: Bearer` 无效，403）

| 动作 | 接口 |
|---|---|
| 会话列表 | `GET /api/chat/slots`（key 形如 `chat-3-1796512144`，`agent=kirocrew`） |
| 读会话 | `GET /api/sessions/dashboard_<slot>`（返回 `[{role, content}]`） |
| 新建会话 | `POST /api/chat` `{"agent":"kirocrew","message":"…"}` |
| 定向派单 | `POST /api/chat` `{"slot":"chat-3-…","agent":"kirocrew","message":"…"}` |

发送返回 SSE：`data: {"type":"chunk"…}` 逐字输出，`{"type":"assistant","content":…}` 是完整回复，`[DONE]` 结束；
`{"type":"error"}` 要当失败处理（常见：`memory_unavailable: Bot 'default_agent' is unavailable` —— 表示该 slot 绑在坏成员上，
新建时**必须显式传 `agent:"kirocrew"`**，否则新 slot 会被绑到 `default_agent`，之后怎么发都报这个错）。

## 铁律（2026-12-11 用户 亲定·固定入技能）

**派单默认「插入当前轮」，不排队。** 会话在跑时，消息必须 steer 进去，不许排在整轮之后——排队会让派单看起来没送到，白等几十秒到几分钟。

- 判据：`POST /api/chat` 带 `"steer": true`；桥脚本已按 `running` 自动带，无需人工传。
- 实测：busy 会话 steer 投递 4.5 秒返回，消息落在当前轮的工具调用之间。
- 只有明确要「等它干完再处理」时才传 `queue`；其余一律 steer。
- 送达判据仍是回读：`read <slot>` 里能看到正文，才算送到，不看返回码。

## 命令

```bash
B=~/.agents/skills/agent-bridge/branches/kiro-crew/kiro_crew_bridge.py
python3 $B status                    # 网关/版本/会话数
python3 $B slots                     # 会话清单（key / agent / messages / title）
python3 $B new "正文"                 # 新建会话，打印回复与 [slot]
python3 $B send <slot> "正文"          # 投进指定会话（空闲即发；在跑则自动插入当前轮）
python3 $B send <slot> "正文" steer    # 强制插入当前轮（引导，不排队）
python3 $B send <slot> "正文" queue    # 强制排队，等它这一轮跑完
python3 $B read <slot> [N]           # 读最近 N 条（默认 10）
python3 $B selftest                  # 只读自检，不发消息
```

## 旧四步验收（2026-12-11 全绿，证据在案；2026-12-26 口径升五步，待补起草只插不发验五步）

| 步 | 动作 | 证据 |
|---|---|---|
| 1 新建 | `new "bridge self-test…"` | 新建 `chat-5-1796974978`，回复 `OK-0724U` |
| 2 指定派单 | `send chat-3-1796512144 "桥接四步自检…"` | 该会话落盘出现派单原文，随后有 tool 调用与助手回复 |
| 3 读取 | `read chat-3-1796512144 4` | 回读到派单正文、tool 行、助手回复全文 |
| 4 二次回报 | 由 KiroCrew 自己跑选定目的地回报命令（例：菜单第 2 项 lark-cli） | 收到「KiroCrew 桥自检 OK」，message_id `<message-id>` |

## 派单前自检（2026-12-14 血泪·缺一不发）

1. **先跑 `selftest`**：新会话/新环境第一次派单前必跑 `kiro_crew_bridge.py selftest`——本日实弹：桥挂死 1.5 小时后才发现（KC App 活着≠桥活着）。
2. **slot 是位置参数**：`send chat-3-xxx "正文"`，不是 `--slot`（实弹：`--slot` 被当 slot 名新建了垃圾会话）。
3. **token 走环境变量**：`export KIROCREW_GATE_TOKEN="$(kirocrew token 2>/dev/null | tail -1 | sed 's/.*token=//' | cut -d' ' -f1)"` 后再跑桥。原因：`kirocrew token` 在无 tty 的 Python subprocess 里会挂死（实测 >120s 不返回·shell 直跑秒回）·桥内已改为优先读此环境变量（2026-12-14 钉）。token 本身可能耗时 2 分钟（登录流程）——耐心等，别反复杀。
4. **KC 无响应先分清三层**：KC 自己的额度/token（用户 侧·通常没问题）／KC App 活性（pgrep KiroCrew）／桥取 token 通道（本节环境变量法）。逐层排查·禁一上来就重启 App。

## 坑

- **token 不缓存**：`kirocrew token` 每次现取；缓存会 403。
- **新建必带 agent**：不传 `agent` 会落 `default_agent`，该成员在本机不可用，整条会话废掉（只能重建）。
- **别用 `Authorization` 头**：只认 `?token=`。
- **长文会被截**：单条消息建议 ≤1200 字；长材料落盘后发绝对路径。
- **闲聊排队问题（2026-12-11 解决）**：默认 POST 在会话在跑时会**排队等整轮结束**（表现为卡几十秒到几分钟）。根源是没传 `steer`；传 `"steer": true` 即插进当前轮，实测 4.5 秒返回、消息落在该轮工具调用之间。桥脚本已自动判断 running 并带 steer，需排队时显式传 `queue`。
- **裸 HTTP POST 必须显式带 `"steer": true`**（桥自动加，自写 urllib 不加）：急停/纠偏令走裸 POST 漏了 steer 字段就静默排队——返回体 `"queued": true`＝排在整轮之后，批跑回合一轮 30–50 分钟，停令排队等于整批白烧；`"steered": true`＝已进当前轮。发完先看返回体这个字段，再回读。
- **席位在单个长工具调用（批循环）里时，steer 也要等工具返回才被消费**：steer 只落在工具调用边界。急停且循环不停时升级路径＝数据级断供（让生成输入路径失效，如改名生成根目录，秒级可回滚、不碰服务本体），恢复即改回名。落位判据＝`read <slot>` 里能看到本条 `[user]` 消息。
- **同会话单写手**：并发 POST 同一 slot 会串行排队，表现为卡住；一次只发一条。
- **App 退出即断**：桥依赖 App 的 gateway 进程，`kirocrew status` 先判活再发。
- 会话 key 与读接口前缀不同：slot 是 `chat-N-…`，读要 `dashboard_chat-N-…`（脚本已处理）。

### ⚠️ 报错形态陷阱（2026-12-13 修·t-wb-wave4）

- **`IndexError: list index out of range` 不是 gateway 故障**：旧版 `send`/`new`/`read` 缺参时按 `sys.argv[2]/[3]` 硬下标取值，直接崩成 traceback；调用方（`| tail -2`）只看到残尾，容易误判成 gateway 挂了——而 `curl /api/health` 明明是 200。现已收口为「用法 + exit 2」。
- **判 gateway 是否健康只看 `/api/health`**：`{"ok": true, "version": …}`。脚本报错先分「脚本参数/解析问题」与「gateway 问题」，别一看到 traceback 就重启 App。
- **`kirocrew token` 在沙箱/agent shell 里会 403**（`code member_owner_token_refused`，不是 token 过期）：gateway 用进程 provenance 校验调用方是否为本地 owner，被沙箱包住的进程一律拒。遇此不要反复重试或改缓存，改在宿主进程里取，或直接用已带 token 的会话通道。
- **SSE 流加固要点**：`data:` 后无空格、末尾截断行、注释心跳行（`:` 开头）、坏 JSON、纯文本噪声——旧实现只认 `data: `（带空格）且假设每行合法 JSON。现 `_parse_sse()` 全部降级为跳过并留证到 `noise`，收到 `assistant` 立即收尾。
- **判送到仍只认回读**：`read <slot>` 能看到正文才算送到；返回码、assistant 文本都只是旁证。

### 🔒 真发归属：kiro 桥真发一律走 协调席 通道（2026-12-13 用户 批复·定死）

### 🔴 2026-12-13 三次踩坑终版：jsonl 直读**验证不了桥发送**——唯一正确闭环＝send(steer)→read 验证→行动证据
`dashboard_chat-<slot>.jsonl` 是 **dashboard/UI 层日志，不记录桥注入的消息**（连已执行的复产总令在里面都是 0 条）！用它 grep 验证送达＝假阴性陷阱，本席连踩三次被 用户 痛批「再一再二没有再三再四」。
**唯一正确闭环（每次派单必走）**：
1. 发送：Terminal 宿主窗口 `send <slot> "正文" steer`（busy 时网关返回 queued:true＝排队，steer 语义只对正在流式输出的轮次生效——排了就排了，别重复发）。
2. **验证（必须）**：宿主窗口 `read <slot> 5` → /tmp → 回读。KC 下一条 assistant 帧出现「[N queued messages merged]」＝已合并消费；没有就等它跑完当前轮再 read，禁用 jsonl 判死活。
3. 行动证据兜底：令里的可查产物（建文件/落库集号/批记行）去盘上验——`read` 是第一验证，行动证据是第二验证，两个都过才算闭环。
附：`GET /api/sessions/dashboard_<slot>` 读的是真会话消息（read 命令走的它）；jsonl 只是 dashboard 转录。

### 🔴 2026-12-13 实测铁律：桥必须在 Terminal 宿主窗口跑（token 只认宿主进程）
协调席 自己的 shell/后台里 `kirocrew token` **必挂起**（30s+ 无响应，status/slots/read 全崩）；PTY（script -q）也救不了。**唯一实测通路**：osascript 把桥命令打进 Terminal.app 宿主窗口、输出重定向 /tmp、回读文件：
```bash
osascript -e 'tell application "Terminal" to do script "python3 ~/.agents/skills/agent-bridge/branches/kiro-crew/kiro_crew_bridge.py slots > /tmp/kiro_slots.txt 2>&1"'
sleep 25; cat /tmp/kiro_slots.txt   # 2026-12-13 实测通：列出 chat-3-1796512144（KC 主会话）✓
```
**用完即清窗（用户 12-13 令）**：osascript 开的 Terminal 宿主窗口用完要关，禁留一排僵尸窗。
**KC＝Kiro Crew＝生产主力席**（主会话 chat-3-1796512144·「Chain 卷三栏断言修复」）；**Kimi Code＝预备役代码席**——两者勿混（12-13 曾误派，用户 纠正）。

**规矩**：**kiro 桥的「真发」（`new` / `send`）只由 协调席 宿主态通道执行；WorkBuddy / 其它 agent 席只维护脚本，不真发。**

**依据（实测分工，不是臆断）**：
- 本桥取 token 走 `POST /api/token/local`，gateway 端用 `platform_compat.process_is_sandboxed(pid) is False` 判调用方是否本地 owner（实现见 `kiro_crew/dashboard/handlers/core_local_token.py` 与 `kiro_crew/member_memory_auth.py` 的 `local_owner_bootstrap_provenance`）。**被沙箱包住的进程一律 403 `member_owner_token_refused`** —— 本席实测 `sandboxed=True`，故 WB 侧取不到 token。
- 协调席 宿主态进程不受此限：用户 侧实测今夜多次 HTTP 200，`status` 复验通过。
- ⇒ 这不是脚本缺陷，是**通道权限边界**。修脚本不如划清归属。

**执行细则**：
1. **WB / agent 席**：可以改脚本、跑 `py_compile`、跑 `bash -n`、用假 gateway 做端到端回归；**真发留给 协调席**。遇真发需求，转派单而不是自行重试 token。
2. **协调席 宿主态**：真发前后按原规——发前 `status` 判活，发后 `read <slot>` 回读正文才算送到。
3. **判定谁有资格真发**：看该进程 `process_is_sandboxed()` 是否为 False；无法判定时按「无资格」处理。
4. **禁止的绕法**：改缓存 token、读取 `session-tokens/*.sig` 冒充、改 `X-Local-Secret`、试图从 unix socket 提权 —— 全部已实测无效（403 一致），且属于绕过安全边界。
- **对话办公模式（用户 2026-12-13 钉·12-15 加钉永久）**：KC 对话审批模式**始终选 YOLO·全自动不打断审批·不再设限**——12-15 实弹：KC 曾因审批提示卡住很久·用户 只好手动点击；此后派单遇模式选择一律 YOLO·派单正文附「审批模式一律 YOLO·无需等待人工」；日常派单=YOLO；插入对话=STEER 显式引导（`send <slot> "文" steer`）。桥默认自动档已符合：busy 即 steer、空闲即新轮。
## steer 固定规则（用户 2026-12-14 钉·所有 KC 派单一律 steer）

- `send <slot> "正文"` **缺省即 steer=True**（桥已改缺省值）——空闲时网关按普通发处理，忙时插当前轮，插不进由网关转排队（必达不丢）。
- 已知副作用（可接受）：忙时 steer 的回执可能延迟到 KC 当前集轮次结束；个别情况拿不到独立回执帧（SSE 无 assistant 帧）——**以 read 回读消息在位为送达判据**，不以 SSE 帧为准。
- 紧急纠偏（要打断方向）也用 steer；例行单用 steer 也不干扰量产（网关会转排队）。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
