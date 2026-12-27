---
name: agent-bridge/branches/cursor-cli
description: Agent Bridge 分支·Cursor（官方命令行 cursor-agent）。当提到给 Cursor 派任务、读 Cursor 命令行会话、Cursor 终端通道时用。终端通道，不走界面注入。
---

# Cursor 桥（命令行分支·2026-11-30 入役）

对接 Cursor 官方命令行智能体 `cursor-agent`（本机 `~/.local/bin/cursor-agent`，版本 2026.11.22）。**用户 11-30 令：能从终端打进去的优先走终端，不走界面注入。** 档位＝A 档（有 shell 的编码类，能自推）。

## 通道事实（全部本机实测）
- **终端会话与 Cursor App 的对话不互通**（同 Kimi）：终端开的会话不在 App 对话库里（实测：App 库会话头数不变、按会话号查为空）。用户 在 App 侧栏看不到它干活，进度只能靠 `read` 与飞书回报。
- **会话存在哪**：`~/.cursor/chats/<工作区哈希>/<会话号>/{meta.json,store.db}`；`store.db` 的 `blobs` 表里是逐条消息（用户／助手 JSON，可读）。
- **派单＝一条命令一个新会话**：`cursor-agent -p "<正文>" --workspace <目录> --trust --force --output-format stream-json`；增量令＝加 `--resume <会话号>`；`stream-json` 第一行带会话号、末行是结果与用量（输入／输出／缓存读 token 数都有）。
- **默认模型是 auto**，实测自动选到 Grok 4.5 High。可选模型见 `cursor-agent models`（含 Composer 2.5、Kimi K2.7 Code、GLM 5.2、DeepSeek V4.1 Flash 等）；派单用 `CURSOR_MODEL=<模型键>` 指定，**每次投递回执核对模型**。
- `cursor-agent ls` 是交互选择器，非终端下报「Raw mode is not supported」——列会话别用它，用桥的登记文件 `~/.cache/agent-bridge/cursor-cli-sessions.json`。
- **官方安装脚本会删 `~/.local/bin/agent`**（那台机器上是 Grok 的 agent 命令）再指到 Cursor——**禁用官方脚本**；手工装法：下载 `https://downloads.cursor.com/lab/<版本>/darwin/arm64/agent-cli-package.tar.gz`，解到 `~/.local/share/cursor-agent/versions/<版本>/`，只链 `cursor-agent`。
- 登录：`cursor-agent login`（弹浏览器，用户 点授权；`NO_OPEN_BROWSER=1` 可只给链接）；`cursor-agent status` 查状态（输出含邮箱，回显前遮蔽）。

## 用法
```bash
B=~/.agents/skills/agent-bridge/branches/cursor-cli/cursor_cli_bridge.py
python3 $B selftest                                   # 零打扰自检（退出码 0=通）
python3 $B status                                     # 登录、版本、在跑回合数
python3 $B new "<工作目录>" "@<派单全文文件>" <标签>       # 新会话＋派单（后台跑，回会话号）
python3 $B deliver <会话号> "@<正文文件>"                # 增量令进同一会话（上一回合没停＝BUSY 拒发）
python3 $B read <会话号> [条数]                         # 读会话：消息摘要、模型、工具调用数、是否在跑、最近用量
```
环境变量：`CURSOR_MODEL`（模型键）· `CURSOR_MODE=ask|plan`（只读，测试与探查用）· `CURSOR_NO_FORCE=1`（不带自动放行）· `CURSOR_READ_CHARS`（每条消息截断长度，默认 600）。
正文传 `@文件`（派单全文先落盘再投，避免命令行长度与引号问题）；每回合的完整输出流落 `~/Downloads/<当日>/_cursor_cli/<标签>_<时刻>.log`。

## 送达与状态判据
- **送达**＝`read` 在会话库里读到这条用户消息且正文命中；进程起来、拿到会话号都不算。`new`／`deliver` 发后会自动回读一次，没读到就过几分钟再 `read`。
- **忙**＝有该会话的 `-p` 进程在跑（`read` 显示「在跑」）；忙时 `deliver` 退出码 3。**禁向没停手的会话发增量令**（同会话起第二回合＝双写）。
- **收工**＝`read` 显示没在跑，且日志末行是 `result`（`subtype` 为 success 或 error）；`error` 要读日志尾定因。
- **它的自述不是事实**：树号、考卷退出码、产物路径一律本机独立复跑对账（同套件总纲与 Antigravity 分支的监管条款）。

## 派单注意
- 施工席默认带 `--force`（自动放行全部工具），所以派单硬规矩必须写全：只在自己的工作树写、不提交不 push、不读密钥、不发写入作业、不碰正式剧本库、交完即收工不自开守望。
- 工作目录给引擎仓的上一级或仓本身都行；它自己按派单建工作树。
- 首单前跑一次 `selftest`；换模型后第一单在 `read` 里核对实际模型。

## 验收记录（2026-11-30）
1. 直连：`-p` 一条测试消息 ⇒ 回「终端通道已通」、会话号 `<session-id>`、用量可读。
2. 不互通：该会话不在 App 对话库（会话头数 18 不变、按号查为空）。
3. 同会话续发：`--resume` 记得上文（第二问原样答出）。
4. 走桥端到端：`new` ⇒ 会话 `<session-id>`，`read` 见用户消息与助手回复「桥端到端已通」；`deliver` ⇒ 同会话续答成功；用量：首回合输入 7815／缓存读 20608／输出 92，续回合输入 237／缓存读 28416。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
