---
name: doubao-work-bridge
description: Agent Bridge 分支·豆包工作——读对话页面与项目、把消息投进 App 界面（CDP）。当提到豆包工作 Bridge、给豆包派单、读豆包工作对话时使用。
---

# Agent Bridge · 分支：豆包工作（DoubaoWork）

`/Applications/DoubaoWork.app`（Chromium 定制外壳 · Chrome 147）的读 / 投递通道。
接口对齐套件约定：`status | projects | read | send | selftest`，
脚本 `branches/doubao-work/doubao_work_bridge.py`。

> 归类：**通道类型五（Chromium CDP）× 真·本地 Agent**。
> ⚠ 早期调查曾误判成"纯浏览器壳"—— **错的**。它有完整本地能力栈（见下）。

## 🔴 固定对话＋一步到位投递（用户 2026-11-29 20:2x 亲令·优先于本文其余投递法）

- **以后一律发进同一个对话**：豆包工作 的「<PROJECT_SPACE> 项目」里对话 `<conversation-id>`。**不许一事一对话**（用户 原话：一个问题一个对话太麻烦）。首单之前先 `read` 看它是不是在忙，忙则攒单。
- **一条命令打进去**：`python3 ~/.agents/skills/agent-bridge/scripts/doubao_deliver.py "<单行正文或派单文件路径>"`。调试口没开它会自动带口重开（会让 App 里正在跑的回合中断——所以先 read 再发）；加 `--no-restart` 则只报不重开。正文用「指针式」：一句目标＋派单全文绝对路径＋蓝图路径。
- **慢就是错**：探界面、找入口、分步点这些动作全部收进脚本，现场不再手工探（11-29 实测：手工分步用了约 4 分钟，被 用户 批「太慢、不要迟疑」）。
- **用户 平时点开的 App 不带调试口**，每次用之前直接跑投递脚本即可，不必先问。

## 它为什么够格当外审方（本地能力实测证据）

```
sandbox_runtime/bases/<hash>/bin/   node · npm · npx · python · pip · corelib  ← 完整运行时
sandbox_runtime/.cache/python       pip 装过包
sandbox_runtime/.cache/node/npx/    playwright-mcp（在跑）· chatcut-desktop-mcp
McpService.xpc + McpHelperWorker    com.work.pc.doubao.browser.mcp
AgentInfraService.xpc               com.work.pc.doubao.browser.agentinfra
FinderSyncExtension                 com.work.pc.doubao.FinderSyncExtension（文件系统集成）
页面状态栏                          「本地电脑 · <项目名> · 全部允许 · 技能 插件」
⇒ 能读本地文件、跑脚本、写产物 —— 外审所需的"读本机产物 + 写报告"它做得到
```

## 通道构成（全部实测 · 2026-10-08）

```
投递  CDP(9224) → .tiptap.ProseMirror（contenteditable · 960×24）focus + execCommand insertText
                  → ⚠ 该编辑器【没有发送按钮】，必须派发 Enter（keydown/keypress/keyup 三连）
                  → 判据：编辑器清空(LEN=0) + 页面文本出现投递片段(IN_PAGE)
读    CDP 读 document.body.innerText —— 对话内容就在 DOM 里（含豆包的回复）
           ＋ 侧栏项目列表
页面  target = doubaowork://doubaowork-chat/chat/<会话id>  ← 带会话 id，可确认在哪个对话
      （另有 doubaowork-background / cross-site-support）
```

## 启动依赖（硬约束，缺则投递不可用）

```bash
osascript -e 'quit app "DoubaoWork"'; sleep 2
open -a "/Applications/DoubaoWork.app" --args --remote-debugging-port=9224
```

**重启 App 属 用户 动作**，先报备再动。

## 命令

```bash
python3 doubao_work_bridge.py status          # App/CDP/编辑器/当前项目/本地能力
python3 doubao_work_bridge.py projects        # 侧栏项目列表（含目标工作区）
python3 doubao_work_bridge.py read [-c 600]   # 读当前对话页面文本
python3 doubao_work_bridge.py send "<正文>"    # APP 投递（CDP + Enter）
python3 doubao_work_bridge.py selftest
```

退出码：0 已送达 / 2 CDP 未开 / 4 未找到编辑器 / 6 未能确认。

## 项目空间（工作区）

- **派单规程（2026-10-25 用户 定）**：需要绑定项目空间时，**不要自己盲找侧栏/入口**——App 侧栏结构多变、易找错窗口打错对话。正解：直接请 用户 在 App 里打开目标工作区并新建对话，用户 确认后用 CDP 对当前 composer 直投（.tiptap.ProseMirror 聚焦 + insertText + Enter 三连），编辑器清空 + 页面关键词命中即成功。
- 侧栏「项目」下列出各工作区（本机含 **<PROJECT_SPACE>** 等）
- **投递落进 App 当前打开的那个会话**（= 当前所在项目）
- 页面状态栏会显示「本地电脑 · <项目名> · 全部允许」——可作为"落在哪个项目"的即时判据
- ⇒ 派单前请 用户 先在 App 里切到目标项目并打开/新建会话（同各家惯例）

## 能力证据（能力断言三条件）

```
投递（send）        【已验证 · 2026-10-08 09:11】
  正样本 ×2  ① 09:09 【BRIDGE-DOUBAOWORK-BRIDGE-TEST】→ exit 0
                编辑器 LEN=0 + 页面出现标记；**豆包回了一条**：
                「✅ 通道自检成功，已收到【BRIDGE-DOUBAOWORK-BRIDGE-TEST】消息，豆包工作分支投递正常。」
             ② 09:11 【BRIDGE-DOUBAOWORK-BRIDGE-TEST-2】→ exit 0 · 闭环 IN_PAGE
  负样本      CDP 未开时 send 返回 exit 2（未带参启动窗口内实测）✓
             ＋ 结构化负样本：Enter 不派发时编辑器不清空、消息不出现（即判据可报"未送达"）
  失败条件    App 未带 --remote-debugging-port=9224 启动 / UI 改版致 .tiptap.ProseMirror 变 /
             编辑器非聚焦态注入失败

读（read）          【已验证 · 同轮】
  正样本 ×2  两轮 read 均取到对话原文（含我方投递 + 豆包回复 + 时间戳）
  失败条件    CDP 未开 / 页面未停在 chat target
```

## 已探明【不通】的路径（勿重试）

| 路径 | 结果 |
|---|---|
| 本地端口 61132 / 64484（DoubaoWork）· 64690 / 49853（Doubao） | 有监听但路由全 404 / 无响应 ⇒ 非可用 API |
| 发送按钮 | **不存在** —— TipTap 编辑器靠 Enter 发送，勿再找按钮 |
| `app/bin/*` 类 CLI | 无（只有 relaunch_helper / saman_updater） |
| 传统 Electron CDP 选择器（aria-label="提示词" 等） | 不适用（它是 Chromium 外壳，不是 Electron） |

## 2026-11-26 首次实战派单（t641·用户 点名可派）补的四条

- **用户 平时点开的 App 不带调试口**（`ps` 可见 `--restart-for-update` 等参数、无 `--remote-debugging-port`）⇒ `status` 报 CDP 未开。架通道必须带调试口重开；**重开会丢落点**（回到启动首页，用户 刚切的项目与新建对话不保留）。顺序：先向 用户 报备要重开 → 重开 → 请 用户 再切项目、新建对话 → 读页面确认后才发。以后要用豆包，由 协调席 负责开 App，通道常在。
- **落点判据看页面底部状态栏**：`status` 里的「当前项目」读的是启动页侧栏草稿标题，**不是**当前对话所在项目，不可当落点凭据。真凭据＝`doubaowork-chat/chat` 页的 innerText 末尾「本地电脑 · <项目名> · 全部允许」一行，以及同一行的模型名与推理档。
- **读页面别用 `LC_ALL=C cut`**（把多字节截坏，看着像乱码）；用 `run_js` 取 innerText 后按关键字切片打印。
- **长派单发指针不发全文**：全文落当日夹票号目录，消息里给绝对路径＋一句目标＋要点编号，单条消息内不用换行。16:51 实测 842 字注入、编辑器清零、页面命中，退出码 0，随即开工。
- **落点核对必须「不过就不发」（18:13 踩过）**：把核对写在 `echo "$(python …)" && send` 里，核对脚本一抛异常，替换结果为空、`echo` 照样成功、`send` 照发——等于没核就发了（那次恰好落点没变，属侥幸）。正解：核对单独一条命令，退出码非 0 即停；`run_js` 返回值先用 `json.loads` 试、失败则按原串处理，不许让异常穿过去。

## 相关

- 套件总则与通用手法：`~/.agents/skills/agent-bridge/SKILL.md`
- 同族 CDP 分支：`branches/trae-cn/` · `branches/opencode/` · `branches/qoder-cn/` · `branches/codex/`
- DOM 探针：同目录 `probe_dom.py`（UI 改版后重新探测用）
**📐 直投前置检查（母本④条款）**：目标窗口 bounds.x 为负（副屏）时物理点击/粘贴全部不生效——先 `bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "<App名>"` 挪回主屏再操作。


**派单排队治理·全分支标准条款（2026-11-05 用户 明令，从 workbuddy 分支推广至全部分支）**——①发单前先 read 状态：对方 busy 则攒单不发；②多单必合并：手头有未消费派单时新指令合并为一条增量令（含最新完整优先级排序），禁碎片化连发；③顺序变更必须重申全序；④投递必验证＋挂卡必点发：每次 send 后核验消息真进入会话流；发现派单卡挂在输入区队列（WorkBuddy 为 .conversation-message-queue-item，各 App 类似结构）时用 CDP 定位队列项的第一个按钮（发送）逐张点发并核验队列清零，最后一个按钮通常是删除、禁碰；⑤点发送不中断对方当前轮，消息在本轮结束瞬间注入；⑥挂队 3 张以上＝派单节奏失控，追责派单方。永不留卡给 用户 手点。
## 🔴 监管巡航固定工作流 v4（全分支通用·2026-11-09 用户 钉死·正典详见母本）
**核心铁律·前后夹击**（用户 终版钉死）：desktop 视觉截图看「卡死/模型问题/节点问题」＝前端，终端探针看「心跳/diff/违规」＝后端——终端看不见窗口里的卡片，截图看不见趋势与违规，**两路缺一不可才算看完一个执行方**。
长任务在飞期间**每 15 分钟巡航复查一轮三查，缺一不可**：①**桌面视觉**＝agent-desktop 截图→vision 看（超时/确认卡片悬窗——终端探针看不见窗口里的卡片，结构性盲区必须用眼兜）；②**会话直读**＝读本分支执行方会话文件尾部实质事件→翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；③**终端探针**＝心跳行数＋工作区 diff＋新提交＋产物 mtime 违规。
**配套铁律**：死寂即异常（心跳 25 分钟无增长＋任务在飞＝报「心跳停滞」，静默≠平安）；卡死多因超时卡片悬窗——点「重试」即复活（重试＝重发最后 user 消息·上下文与工作区保留）；异常两级处置（能自动修的当场修＋补报·需 用户 的即时转呈）；GUI 直投坑＝点击前必 vision 裁剪图精读「输入框文字区」中心，禁按窗口几何比例盲点。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
