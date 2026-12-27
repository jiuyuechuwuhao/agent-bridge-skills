---
name: claude-code
description: Agent Bridge 分支·Claude Code——官方 CLI 非交互通道：status／read／send／deliver／new／selftest；会话从 ~/.claude/projects/<工作目录编码>/<uuid>.jsonl 读写。当提到给 Claude Code 派单、读 Claude Code 会话、核验 Claude Code 送达时使用。
---

# Agent Bridge · 分支：Claude Code（2026-11-25 建 · 官方 CLI 非交互通道）

## 通道定型（实测依据）

**官方 CLI（通道等级 2）× 本地会话库**：

- **续会话投递**：`cd <会话工作目录> && claude -p --resume <会话id> --dangerously-skip-permissions --output-format text -- "<正文>"`
- **新会话**：`cd <工作目录> && claude -p --session-id <预生成uuid> --dangerously-skip-permissions --output-format text -- "<正文>"`
- **会话库**：`~/.claude/projects/<工作目录编码>/<会话id>.jsonl`（一行一条记录，只追加）
- **工作目录编码**：把绝对路径里所有非字母数字字符逐个换成 `-`。例：
  `$HOME/Downloads/2026-11-25/t567/bridge_accept_ws`
  → `-Users-<your-username>-Downloads-2026-11-25-t567-bridge-accept-ws`
- **读**：`type=user`（真实输入；`promptSource=typed|sdk`）／`type=assistant`（`text` 块＝回复正文，`tool_use` 块＝动作）。`queue-operation`、`attachment`、`api-request`、`last-prompt`、`ai-title` 等都不是对话消息，不能当命中。

⚠ **`--dangerously-skip-permissions`＝免确认执行（jsonl 里记 `permissionMode=bypassPermissions`），只对可信派单使用。** 不得把不可信网页、陌生仓库说明或第三方文本直接当正文投进去。

## 桥件

`claude_code_bridge.py`（本目录，本体唯一）：

```
status  [--limit N]                   CLI 版本／路径／会话库／最近 N 个会话（标题＋cwd＋是否在跑）
read    <会话id> [--tail N] [--json]  读尾部实质事件（USER/ASSISTANT/TOOL），带 jsonl 行号
send    <会话id> "<正文>" [--wait 秒]  投递；正文落盘即返（默认等 120s），不等回复
deliver <会话id> "<正文>" [--wait 秒]  投递＋有界轮询等回复落盘（默认等 300s）
new     "<工作目录>" "<正文>" [--wait 秒]  新建会话并投首单（回显 SESSION_ID=<uuid>）
selftest                              零打扰自检：不起会话、不发消息（退出码 0=通 2=断链）
```

- `<会话id>`：完整 36 位 UUID，或库内唯一的 ≥8 位十六进制前缀。带横杠的非 UUID 字符串不是前缀，会报格式错（5）。
- 正文可多行、可含引号／反斜杠／`$`／通配符；一律放在 `--` 之后，由桥按单个 argv 传给 CLI（不经过 shell）。
- `send` 的 0 只证明「正文已落盘」，不证明对方回复；要回复用 `deliver` 或事后再 `read`。

## 送达判据（不认退出码）

1. 目标会话 jsonl 里出现**本回合的真实 user 输入**，且正文命中；
2. 命中行之后、沿 `parentUuid` 链（attachment 等非消息行也在链上）出现**本回合的 assistant 文本**，且 `stop_reason` 不是 `tool_use`；
3. 链外助手行（别的进程／别的回合写的）不得算成本回合回复；链缺失时才退化为「命中行之后、下一条真实 user 输入之前」的位置窗口。

两条都有＝送达（退出 0）。只落盘没回复＝6；连正文都没落盘＝6（CLI 已失败退出＝1）。

## 退出码与失败条件

| 码 | 含义 | 触发条件 | 考卷项 |
|---|---|---|---|
| 0 | 成功 | 送达／send 落盘／status／read／selftest 通过 | A/F/G/J/L |
| 1 | 失败 | CLI 非 0 退出且正文未落盘 | D |
| 2 | 通道不可用 | CLI 缺失／版本取不到／`--help` 参数面漂移／会话库不可读／解析器走样 | J、selftest |
| 3 | 未定位会话 | 格式合法但会话库里没有这个 id | H |
| 4 | 目标会话忙 | `ps` 里已有 `--resume/--session-id <同一id>` 的 CLI 进程；本次不起 CLI | E |
| 5 | 参数错 | 子命令／参数形态不对、空正文、`--wait 0`、前缀歧义、工作目录不存在 | G/H/I |
| 6 | 已发出但未确认 | 正文未落盘；或已落盘但到点仍无本回合 assistant 文本 | B/C/D |

**6 不是失败，也不是送达**：禁因 6 直接重发——正文可能已排队或在跑。先 `read` 看 L 行号，再决定加长 `--wait` 还是在原会话里催。

## 会话定位

- 完整 id 从哪取：`status` 输出的第一列（36 位）；`new` 输出的 `SESSION_ID=`；或会话库文件名去掉 `.jsonl`。
- 同一会话在多个项目夹下都有文件时，取 mtime 最新的那份。
- 会话工作目录：桥从 jsonl 尾部读最近一次 `cwd`；最近目录不存在→退回最早目录；都不存在→退回调用方当前目录并在 stderr 告警。**不要在调用方目录直接 `--resume`**——新回合的 cwd 会记错，对方会在错误目录里干活。

## 固定工作流程

### 派单

```bash
python3 ~/.agents/skills/agent-bridge/branches/claude-code/claude_code_bridge.py \
  deliver <会话id> "$(cat 派单.md)" --wait 300
```

1. `status` 确认目标会话、cwd、是否在跑；
2. `deliver` 投递并等回复；拿到「✓ 已送达」＋命中行号＋回复；
3. 回复不完整或要核产物→`read <id> --json` 取全文；
4. 6→先 `read`，不要重发；4→攒单稍后再发。

### 新建测试会话（实测唯一允许的验收方式）

```bash
python3 .../claude_code_bridge.py new "<测试工作目录>" "只回复四个字：新会话通" --wait 180
# 取 SESSION_ID=<uuid>
python3 .../claude_code_bridge.py deliver <uuid> "只回复四个字：桥接成功" --wait 180
python3 .../claude_code_bridge.py read <uuid> --json --tail 12
```

- 验收只用**新建的测试会话**或自发自收；**禁向已有业务会话投递**（本分支 2026-11-25 派单明令）。

### 自检

```bash
cd ~/.config/agent-bridge
python3 ~/.agents/skills/agent-bridge/branches/claude-code/claude_code_bridge.py selftest
```

零打扰：只读 `--version`、`--help`、会话库尾部，不起会话、不发消息。退出 0/2。

## 已知坑（全部有实测）

1. **`/var` 是 `/private/var` 的软链（macOS）**：夹具根目录若用 `mkdtemp()` 的返回值直接与 `os.getcwd()` 比，会一边 `/var/...`、一边 `/private/var/...`，假红。夹具一律先 `os.path.realpath()`；比较路径时两边都 realpath。本分支考卷已按此修（53/53 过）。
2. **`queue-operation` 不是用户输入**：它先于真实 user 行落盘，且带正文。只认 `type=user` 且 `message.content` 是真实输入的行；否则会在正文还没落盘时误报命中。考卷 A 专测：`queue-operation` 在 L3、真 user 在 L4，命中必须报 L4。
3. **链外助手行很会骗人**：别的进程可能在同一 jsonl 追加一条「看起来像回复」的 assistant 行，`parentUuid` 不在本回合链上。判据必须沿 `parentUuid` 走；考卷 B 专测「链外回复在场、真回复未到→6」，并回读夹具 jsonl 断言链外回复确实存在（负样本成立）。
4. **到点不杀进程**：`deliver --wait N` 到点只报 6，CLI 继续在跑（它是干活本体）。考卷 C/D 专测进程仍活；别把「桥超时」当「任务失败」。
5. **忙检测靠 `ps` 正则**：只认 `--resume/--session-id/-r <同一uuid>`。同一会话若在别的终端以交互模式跑、且命令行不带这些参数，桥可能看不到（**未实测**，按待核记）。
6. **`new` 的会话文件不是立刻出现**：CLI 首次落盘后才有 `<uuid>.jsonl`；桥会轮询会话库等它出现。别在 `new` 返回前自己去 `read`。
7. **长正文逐字保真**：2720 字含 `$HOME`、单双引号、反斜杠、`!`、`|`、`&&`、`>`、`<`、`*`、emoji、全角标点、制表符、JSON 片段，jsonl 落盘与样本逐字相等（实测 1429）。正文走 argv，不走 shell；仍建议用文件＋`"$(cat file)"`。
8. **长活要等**：`deliver` 默认 300s；对方跑长测试可能超时→6。到点后用 `read` 看工具行与终答，不要重发。实测甲会话 30s 后台任务在 `--wait` 内完成并回「长活完成」；乙会话 20s 任务回「投递完成」。
9. **前台 `sleep` 会被环境拦截**：Claude Code 侧会把 `sleep 30` 改成后台任务（`task-notification`），这是对方运行环境的限制，不是桥的问题；派单里要它「跑完再回复」时，给它后台执行许可。
10. **hook 噪声**：本机 Claude Code 装了 SessionStart／Stop hook（ARS plugin），jsonl 会多出 `attachment` 行。`read` 的「实质事件」只算 USER/ASSISTANT/TOOL；raw 行数会明显大于事件数，别用行数判死活。
11. **模型由 CLI 配置决定**：桥不传 `--model`。2026-12-05 复验：本机 `~/.claude/settings.json` 的 `ANTHROPIC_MODEL=glm-5.4[1M]`，最近业务会话与隔离探针均实际回报 `glm-5.4[1m]`，端到端探针 17 秒通过；可作为主笔，但每单仍核运行时模型，勿假设一定是 Claude 模型。
12. **嵌套调用要剥父会话标记**：桥会从子进程环境里剥掉 `CLAUDECODE`、`CLAUDE_CODE_SESSION_ID`、`CLAUDE_CODE_CHILD_SESSION` 等，否则新会话会被记成调用方会话的子进程。
13. **CLI 原始输出在临时目录**：`$TMPDIR/agent-bridge-claude-code/claude-*.log`（stdout＋stderr）。失败时先看这个日志尾部，再看 jsonl。
14. **`read` 的 `--tail` 是实质事件条数，不是行数**——`--json` 里的 `lines` 才是 jsonl 总行数。
15. **共享 stash 栈禁用于临时收放**：worktree 共用仓库 stash；`stash push` 失败后禁止继续 `stash pop`，否则会误弹别人的在制品。要取“改前”状态，用 `git write-tree`＋`git archive` 导出到库外临时目录跑，禁动共享 stash。
16. **`status` 的会话 id 是完整 36 位**（本分支实测），不是截断值；前缀匹配仍支持 ≥8 位十六进制。

## 安全边界

- `--dangerously-skip-permissions` 只用于可信派单；不投不可信文本。
- 桥不读、不写任何密钥或凭据；只读 `~/.claude/projects` 与会话 jsonl，写临时日志与 `~/.claude/projects`（由 CLI 自己写）。
- 桥不杀 CLI 进程；需要停只能人工处理。
- 本分支只覆盖 CLI 通道，没有 App UI；`status`／`read` 是唯一视图。

## 实测记录（2026-11-25）

| 项 | 命令 | 结果 | 证据 |
|---|---|---|---|
| 夹具考卷 | `python3 t567_桥脚本夹具考卷_Codex_1455.py <桥>` | **53/53 过**，退出 0 | `t567/evidence/t567_考卷_负样本补强后_Codex_*.txt` |
| 零打扰自检 | `cd ~/.config/agent-bridge && python3 <桥> selftest` | 0；CLI 2.1.332；14 项目夹／29 会话；解析器一致 | `t567/evidence/t567_验收_selftest_Codex_*.txt` |
| 新建会话 | `new <ws> "只回复四个字：新会话通"` | 0；`SESSION_ID=<session-id>`；L6→L26 | `t567/evidence/t567_验收_new_Codex_*.txt` |
| 续会话送达 | `deliver <session-id> "只回复四个字：桥接成功"` | 0；正文 L38、回复 L41「桥接成功」 | `t567/evidence/t567_验收_deliver_Codex_*.txt` |
| 回读 jsonl | `read --json` ＋ `grep -n` | L38 user／L41 assistant，链 parentUuid 对得上 | `t567/evidence/t567_验收_回读jsonl_Codex_*.txt` |
| send 落盘即返 | `send 85594… "只回复四个字：发送确认"` | 0（3s）；正文 L49；CLI 仍在跑；12s 后 `read` 见 L53「发送确认」 | `t567/evidence/t567_验收_send_Codex_*.txt`、`t567_验收_send后回读_Codex_*.txt` |
| 长正文保真 | `deliver` 2720 字特殊字符 | 逐字相等；回复「长文通过」 | `t567/evidence/t567_实测_deliver长正文特殊字符_ClaudeCode_1429.txt` |
| 长活语义 | `sleep 30` 后台任务 | 终答「长活完成」；忙标记跑完自动解除 | `t567/evidence/t567_实测_长任务语义_终态复核_ClaudeCode_1436.txt` |

## 未实测 / 待核

- 交互模式（非 `-p`）下同一会话的忙检测：`ps` 正则可能看不到（待核）。
- CLI 升级后 `--session-id` 行为是否变化：selftest 只核 `--help` 参数面，不核语义；升级后先跑一遍 `new`＋`deliver` 真测。
- Claude Code 若新增 App/UI 视图：本分支不覆盖，以 jsonl 为准。

## 软链派发

`~/.agents/skills/agent-bridge` 本身是指向 `~/.agents/skills/agent-bridge` 的软链，因此
`~/.agents/skills/agent-bridge/branches/claude-code/` 与本体是**同一目录、同一 inode**，无需再建一条分支内软链（再建会成环）。
验收命令直接用 `.coordinator` 路径跑即可（见上）。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
