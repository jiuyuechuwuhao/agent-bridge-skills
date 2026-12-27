---
name: opencode-bridge
description: Agent Bridge 分支·OpenCode——读会话与状态、把消息投进 App 界面（CDP）、走官方 CLI 派单。当提到 OpenCode Bridge、给 OpenCode 派单、读 OpenCode 会话时使用。
---

# Agent Bridge · 分支：OpenCode

`/Applications/OpenCode.app`（Electron，BundleID `ai.opencode.desktop`）+ 官方 CLI
`~/.local/bin/opencode`（v1.2.27）的双通道。接口对齐套件约定：`status | sessions | read | send | cli | selftest`，
脚本 `branches/opencode/opencode_bridge.py`。

> 归类：**通道类型三（官方 subcommand CLI）× 通道类型五（Electron CDP）**——本套件里唯一"两条腿都硬"的分支。

## 通道构成（全部实测 · 2026-10-08）

```
APP 通道（CDP）  必须带 --remote-debugging-port=9223 启动（⚠ 用 9223，避开 Trae 占的 9222）
                 输入框  div[contenteditable="true"][aria-label="提示词"]     （720×60）
                 发送键  button[aria-label="发送"]                            （空输入框时 disabled）
                 容器    .group/prompt-input（Tailwind 工具类不稳定，一律按 aria-label 定位）
                 未开 CDP 时 send 返回 exit 2

CLI 通道（官方）  ~/.local/bin/opencode run [-s <sid>] [-m <model>] [-f <文件>] "<指令>"
                 serve / attach <url> / session list / export <sid> / models / mcp / stats / db
                 已实测：run（不带 -m，走 config 默认 kimi/kimi-for-coding）→ exit 0 · 回复正常
                 ⇒ 适合"无头派单"；但它是【独立会话】，App 界面不一定可见

读通道           ① CLI：opencode session list / export <sid>（JSON）
                 ② 后端共享：~/.local/share/opencode/{opencode.db(71MB), storage/{session,message,part}}
                 ③ CDP：App 界面状态（输入框 / 页面标题）
```

## 启动依赖（硬约束，缺则 APP 投递不可用）

```bash
osascript -e 'quit app "OpenCode"'; sleep 2
open -a "/Applications/OpenCode.app" --args --remote-debugging-port=9223
```

**重启 App 属 用户 动作**，先报备再动。

## 命令

```bash
python3 opencode_bridge.py status                    # App/CDP/CLI/会话数
python3 opencode_bridge.py spaces                    # 列出侧栏项目空间（.group/project）
python3 opencode_bridge.py space "<PROJECT_SPACE>"        # 切换到指定项目空间
python3 opencode_bridge.py sessions                  # 会话清单
python3 opencode_bridge.py read [-s <sid>] [-n 8]    # 读会话（export JSON）
python3 opencode_bridge.py send "<正文>" [--space "<PROJECT_SPACE>"]   # APP 投递（可指定空间）
python3 opencode_bridge.py cli "<指令>" [-s <sid>] [-m <model>] [-f <附文件>]   # 不带 -m 走 config 默认（kimi/kimi-for-coding）
python3 opencode_bridge.py selftest
```

## 项目空间（workspace）—— 精准投递的目标

OpenCode 按**项目空间**分组会话；`session` 表带 `directory` 字段 = 该会话所属空间。

**侧栏结构（2026-10-08 实测·照抄勿猜）：**
```
每行 = 一个 div.group/project 元素，其 innerText 形如 "D\\n<PROJECT_SPACE>"
     ★「新建会话」按钮就在这一行元素【内部】—— 不是 sibling、不在祖先容器里
       （曾按"向上找容器"写，结果抓到 Downloads 的按钮，把会话投进了 Downloads）
```

**投递落点规则：**
```
· 投递落进 App【当前选中】的项目空间
· 若停在项目页（无输入框）→ 必须先点该空间的「新建会话」才有输入框
· send --space "<空间名>"  = 切空间 → 点该行内的「新建会话」→ 注入 → 发送
· 闭环校验：投完读 opencode.db 的 session 表，核最新会话 directory 是否含该空间名；
            不含则返回 exit 6（"投错了"）
```

**空间清单（本机当前 5 个）**：Downloads · 2026 影视批评+豆包对话 · **<PROJECT_SPACE>** ·
9、AI红色微短剧文旅品牌传播 · 巴迪欧

## 已探明【不通】的路径（勿重试）

| 路径 | 结果 |
|---|---|
| App 本地服务 `127.0.0.1:49220` | **HTTP Basic 鉴权**（`www-authenticate: Basic realm="Secure Area"`）；密码 = App 启动时 `randomUUID()` 生成，**不落任何配置文件** ⇒ 外部拿不到，勿再试 |
| 免费模型 `opencode/*-free` | 报 `OpenCode's free tier can only be used from within OpenCode` ⇒ 外部 CLI 用不了，改用已配置的 provider（千问/智谱/kimi/minimax） |
| App 的 Chromium 内部端口（49162/56797/56798/7000） | 都不是 CDP 端点 |

## 能力证据（能力断言三条件）

```
APP 投递 · 基础（send）        【已验证 · 2026-10-08 08:52】
  正样本 ×1  【BRIDGE-OPENCODE-BRIDGE-TEST】→ exit 0
             · 输入框 FOUND:720 → 注入 FILLED:113 → 发送键 CLICKED → 投递后 LEN=0
             · 会话数 45 → 46；新会话标题「Agent Bridge OpenCode 通道自检」= 取自探针正文 ⇒ 铁证
  负样本      CDP 未开时 send 正确返回 exit 2 ✓
  失败条件    App 未带 --remote-debugging-port=9223 启动 / UI 改版致 aria-label 变

APP 投递 · 回归（用户 裁决复测）  【已验证 · 2026-10-18 20:43】
  正样本 ×1  send --space "学术三引擎套件_设计规划" "【APP 回归】只回复四个字：通道正常" → exit 0
             · FILLED:19 → CLICKED → 投递后 LEN=0
             · 新会话 directory = 学术三引擎套件_设计规划 ✓
             · export 回读：[user] 【APP 回归】… / [assistant] 通道正常 ✓
  约束        本次只复测投递，未改 APP 界面 / APP 配置 / CDP 链路

APP 投递 · 指定项目空间（send --space）   【已验证 · 2026-10-08 09:00】
  正样本 ×1  send --space "<PROJECT_SPACE>" "【BRIDGE-SPACE-OK】…" → exit 0
             · 切空间 CLICKED:D <PROJECT_SPACE> → NEW_SESSION_CLICKED@D <PROJECT_SPACE>
             · 注入 FILLED:42 → CLICKED → LEN=0
             · ★ 闭环校验：opencode.db 最新会话 directory =
               $HOME/<workspace>/<project> ⇒ 空间正确
  负样本      ★ 有：修复前版本（按"向上找容器"）把会话投进了 Downloads
               （directory=$HOME/Downloads）⇒ 证实"投错空间"可判、可检出
  失败条件    空间名不含于任何 .group/project 行 / 该行内无「新建会话」按钮 / 闭环校验退出码 6

CLI 派单（cli）               【已验证 · 2026-10-18 20:42 复测】
  正样本 ×2  cd ~ && opencode run "只回复四个字：通道正常"（不带 -m）
             两次均 exit 0，输出 `> build · kimi-for-coding` + 「通道正常」
             默认模型来自 ~/.config/opencode/opencode.jsonc 的 "model" 字段
  负样本      ① 修复前不带 -m → minimaxio/MiniMax-M3 → invalid api key (2049) ✓
             ② 免费模型层被拒（`can only be used from within OpenCode`）
             ③ zaiwen/claude-sonnet-5 第二次 → Insufficient balance (2.10 CNY)
  失败条件    默认 provider 无有效 key / config 与 recent 都落空 / 网络
```

退出码：0 已送达 / 2 CDP 未开 / 3 空间切换失败 / 4 未找到输入框 / 5 发送键不可用 / 6 未能确认或**投错空间**。

## 与 App 界面的关系（重要判据）

**判据 = App 界面肉眼可见。** 两条通道的差别：

- `send`（CDP）→ 走 App 界面注入 ⇒ **界面可见** ✓（已实证：会话由 App 创建、标题取自正文）
- `cli`（`opencode run`）→ 共享后端写库 ⇒ 会话可读，但**不保证出现在 App 界面**

⇒ 要"投进 App"，用 `send`；要"无头批量派单"，用 `cli`。

## 相关

- 套件总则与通用手法：`~/.agents/skills/agent-bridge/SKILL.md`
- 同为 Electron CDP 的兄弟分支：`branches/trae-cn/` · `branches/qoder-cn/` · `branches/codex/`
- DOM 探针：同目录 `probe_dom.py`（UI 改版后重新探测用）
## 模型铁律（2026-10-18 实测修复 · 最终口径）

**默认模型 = `kimi/kimi-for-coding`**，写在 `~/.config/opencode/opencode.jsonc` 的 `"model"` 字段。
`cd ~ && opencode run "只回复四个字：通道正常"` 不带 `-m` 连续 2 次 → exit 0，输出
`> build · kimi-for-coding` + 「通道正常」（2026-10-18 20:42 用户 裁决复测）。

**默认解析顺序**（OpenCode 1.2.27 `Provider.defaultModel` 源码）：

```
① config.model
② ~/.local/state/opencode/model.json 的 recent[]（逐条检查 provider/model 是否仍存在）
③ config.provider 里第一个 provider 的排序首模型
```

**这次为什么落在坏 key 上**：`opencode.jsonc` 原本没有 `model`；`model.json.recent` 里全是已下线的
free 模型（`mimo-v2.5-free` / `hy3-free` / `deepseek-v4-flash-free` / …），逐条被跳过；
于是走 ③，`provider` 第一项是 `minimaxio` → `MiniMax-M3` → `invalid api key (2049)`。
修复只加了 `"model": "kimi/kimi-for-coding"` 一行，未动任何 key。

- **可用**：`kimi/kimi-for-coding`（用户 配置的 Kimi，key 有效）。同 Provider 的 `kimi/k3-256k`
  仅列出，未作默认、未单测。
- **禁用/不可靠**：
  - `minimaxio/MiniMax-M3`：invalid api key (2049)。
  - `opencode/*-free`：外部 CLI 被禁（走代理判滥用；直连报「free 只能在 APP 内用」）。
  - `zaiwen/claude-sonnet-5`：第一次秒回，第二次 `Insufficient balance (2.10 CNY)` ⇒ 不作默认。
- **用法**：优先不带 `-m`（走 config 默认）；只在临时覆盖时用
  `opencode run -m kimi/kimi-for-coding "任务"`。桥 `cli` 不带 `--model` 时同样走 config 默认；
  `status` 会打印 `CLI 默认模型`。
- **排障**：`opencode debug config | grep '"model"'` 看生效默认；
  `cat ~/.local/state/opencode/model.json` 看 recent 是否含已下线模型。
  修默认**只改 `model` 字段**——禁止改动/覆盖 `auth.json` 或任何 api key。
- **APP 通道**：APP 界面里选中的模型不受 CLI 默认影响；CDP 投递判据不变（注入 + 发送键 + 输入框清空）。

**📐 直投前置检查（母本④条款）**：目标窗口 bounds.x 为负（副屏）时物理点击/粘贴全部不生效——先 `bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "<App名>"` 挪回主屏再操作。


**派单排队治理·全分支标准条款（2026-11-05 用户 明令，从 workbuddy 分支推广至全部分支）**——①发单前先 read 状态：对方 busy 则攒单不发；②多单必合并：手头有未消费派单时新指令合并为一条增量令（含最新完整优先级排序），禁碎片化连发；③顺序变更必须重申全序；④投递必验证＋挂卡必点发：每次 send 后核验消息真进入会话流；发现派单卡挂在输入区队列（WorkBuddy 为 .conversation-message-queue-item，各 App 类似结构）时用 CDP 定位队列项的第一个按钮（发送）逐张点发并核验队列清零，最后一个按钮通常是删除、禁碰；⑤点发送不中断对方当前轮，消息在本轮结束瞬间注入；⑥挂队 3 张以上＝派单节奏失控，追责派单方。永不留卡给 用户 手点。
## 🔴 监管巡航固定工作流 v4（全分支通用·2026-11-09 用户 钉死·正典详见母本）
**核心铁律·前后夹击**（用户 终版钉死）：desktop 视觉截图看「卡死/模型问题/节点问题」＝前端，终端探针看「心跳/diff/违规」＝后端——终端看不见窗口里的卡片，截图看不见趋势与违规，**两路缺一不可才算看完一个执行方**。
长任务在飞期间**每 15 分钟巡航复查一轮三查，缺一不可**：①**桌面视觉**＝agent-desktop 截图→vision 看（超时/确认卡片悬窗——终端探针看不见窗口里的卡片，结构性盲区必须用眼兜）；②**会话直读**＝读本分支执行方会话文件尾部实质事件→翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；③**终端探针**＝心跳行数＋工作区 diff＋新提交＋产物 mtime 违规。
**配套铁律**：死寂即异常（心跳 25 分钟无增长＋任务在飞＝报「心跳停滞」，静默≠平安）；卡死多因超时卡片悬窗——点「重试」即复活（重试＝重发最后 user 消息·上下文与工作区保留）；异常两级处置（能自动修的当场修＋补报·需 用户 的即时转呈）；GUI 直投坑＝点击前必 vision 裁剪图精读「输入框文字区」中心，禁按窗口几何比例盲点。

## 2026-12-21 桥修复（APP 2.6.6 Tauri版）
App已从Electron升至Tauri 2.6.6，--remote-debugging-port=9223不再生效，CDP通道作废。桥已改走APP后台服务新CLI：~/Library/Application Support/rune-opencode.stable/cli/*/opencode-cli（自动发现最新版），send --space 按SPACE_DIRS目录cwd投递，模型钉magpie/auto/glm-5.3-flash（config默认magpie/auto/auto是昨夜误切的错误底座，禁用）。四项核验2026-12-21 05:30全绿：空间落点 `<PROJECT_SPACE>`、投递回复通道正常、session export回读、模型glm-5.3-flash，探针会话 `<session-id>`。旧脚本备份opencode_bridge.py.bak-20261221。
模型中转（2026-12-21 用户令）：OpenCode走magpie中转，模型池很大（models命令全量）。默认钉magpie/auto/glm-5.3-flash；遇模型问题（限额/报错/变弱/供应商误切如magpie/auto/auto）直接在桥DEFAULT_MODEL切换同池其他模型（如magpie/auto/glm-5.3、magpie/auto/kimi-k3、alibaba-cn/glm-5.3-flash类），切换后先探针核验四项再派单，不等用户审批。禁回退到auto/auto裸自动路由。
默认模型（2026-12-21 06:03 用户令）：供应商云雀magpie（81模型池），默认模型改AWS系 magpie/aws-quick/smart，config model字段+桥DEFAULT_MODEL同步，CC Switch opencode当前供应商magpie。重启OpenCode后探针回复切换正常、build·aws-quick/smart，生效。备选aws-quick/advanced|balanced|fast，模型出问题同池切换探针核验。
aws-quick/smart实测：探针通、正式任务300s idleTimeout中止。2026-12-21 06:18默认改aws-quick/advanced重派，待落盘验证；再失败换balanced或回glm-5.3-flash。
aws-quick/advanced正式任务06:40落盘11584字节成功，但桥900秒超时抛栈（产物已成、回报丢失）。桥send超时改1800秒。判成功以落盘文件为准，不以桥退出码为准。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。

## 2026-12-27 指定会话派单与模型口径实测
- 实测 status：App在跑，APP后台服务new CLI，CLI v2.6.7，config默认模型 magpie/copilot/gpt-4.1，会话数25。
- 三处模型不一致须分清：config默认决定 cli 不带 -m 时的模型；桥 DEFAULT_MODEL magpie/aws-quick/advanced 只用于 send 新建会话；指定既有会话当前模型以会话回报为准，本次 `<session-id>` 为 magpie/ai-studio/gemini-helium-search。
- 指定会话派单固定用 cli 正文 -s 会话ID -m 会话当前模型 --timeout 1800，禁不带 -m 静默换模型，禁 send 新建会话冒充指定会话。桥已加警告与 status 双模型显示，备份 opencode_bridge.py.bak-20261227-modelwarn。
- 送达判据：会话 export 回读命中派单关键词且进程在跑或已有回复；只看桥退出码不够，长任务后台跑并查落盘与回报。
