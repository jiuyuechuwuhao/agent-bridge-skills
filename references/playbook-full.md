# Agent Bridge 完整规程全本（原 SKILL.md 正文，2026-11-02 为通过 Cursor 校验移入）

# Agent Bridge · 多智能体直连总线

## 🔴 派单前置四步规程（用户 2026-10-24 定案 · 所有分支派单前强制执行）

**🔴 墨迹熔断铁律（用户 2026-11-01 定案 · 全分支通用）**：单次派单尝试 **超过两轮仍未送达**，立即停止折腾——把委托原文直接交给 用户 转发，并明说"桥不通，原文给你"。**禁止当着 用户 的面连续试错**（2026-11-01 MiniMax 首派实战：AX 注入假 ok→盲点坐标→剪贴板失灵，连错五轮被 用户 裁定"墨迹"，教训=桥失败要熔断转人工，不是换姿势再试）。每次桥实战后必须把新通路固化进分支脚本（当晚 MiniMax 分支即由此催生），下次必须一条命令可达。

> 背景：曾把外审派进"不从属任何空间"的孤儿会话（WorkBuddy）。从此派单必须先铺垫、后投递。

1. **① 打开 Agent**：确保 App 在跑；WorkBuddy/ZCode 走 CDP 时须带调试端口启动（重启前先 `pkill` 清零进程，否则 `open --args` 的参数被吞）。**⚠ 带口重启＝杀掉在跑会话：执行方正忙时（读最新会话 jsonl 的最后事件类型与心跳判定）禁止为开调试口而重启它的 App——改派别的执行方或等收口**（实证：WorkBuddy 收尾环节二期间，用户 明令不得为派单重启/打扰它）。
2. **② 找到指定工作区/空间**：
   - WorkBuddy：侧栏「空间(N)」分组 → 目标空间是 collapsible-section-label（文本=空间名）；磁盘映射 = `~/.workbuddy/projects/<路径编码>/`（空间下全部会话 jsonl 都在这里，**磁盘 ls = 全量真源**，不受 UI"查看更多"分页限制）。
   - ZCode：`deliver -w <工作区路径>` 原生支持按工作区新建会话。
   - **⚠ 未指定空间时，先问 用户"在哪个工作区"，禁止默认乱放。**
3. **③ 列空间下会话、判断新建还是续用**：
   - 磁盘 `ls projects/<编码>/*.jsonl`（mtime 排序=最近优先）+ 侧栏 DOM 卡片交叉核对；
   - **智能判断**：持续在做的任务 → **派进上一会话**（最新 jsonl），不新建；很久没做/新任务 → **空间内新建**——WorkBuddy 唯一正解 = 点**空间分组头部**的「新建任务」按钮（DOM：空间 collapsibleSection 内 `[class*=wb-button]` 且 title=新建任务），新会话生来归属该空间；ZCode 用 `deliver -w`；Antigravity 用 `spawn "<单>" "<项目文件夹>"`（空会话不实体化、deliver 进不去手建空会话，spawn 自带 projectId/workspaces 回读校验，详见 branches/antigravity/SKILL.md「空会话与空态探测」）。
4. **④ 投递 + 回读验证**：唯一判据 = 会话 jsonl/rollout 出现原文（各家详见分支文档）；`delivered:true`/exit 0 一律不算证据。产物落盘判定靠自己巡检交付目录（`ls -lt` / `find -newermt`），不靠等收工通知——通知链路会绕路会丢，磁盘是真的。

**🔴 收工简报送达形态铁律（全分支通用）**：巡航/哨兵/核验产生的简报，唯一合法送达形态 = **以 用户 身份出现在 用户–飞书指定对话里**（走 webhook 订阅的 deliver+mirror 通道，或 lark-cli `--as user` 发主对话）。**禁止用机器人凭据向任何飞书群发帖**——发群绕过 用户 且 协调席 看不到正文，等于白干。技能/订阅 prompt 里不得保留可执行的发群配方（规则禁令+配方拆除双保险，只留规则会被照旧执行）。

**⚠ WorkBuddy 空间归属是创建时定死、云端权威（2026-10-24 实测）**：本地搬 jsonl、改 sidebar-list-snapshot.json 都会被云端重建覆盖，**本地改不动**。所以归属正确性只能靠第③步"从对的入口建会话"保证。会话不在指定空间时：功能若不依赖空间上下文可让它跑完，**下一单走对入口**，不要试图搬移。



不经人工转达，直接读各智能体在干什么、直接向它投递指令。
**每个智能体 = 一条分支**，各分支实现同一组动作，上层调用方式完全一致。

## When to Use（何时用）

- 要知道某个智能体正在干什么 / 干到哪了（不靠用户转述）
- 要把指令、返修单直接投给它，不让用户当中间人
- 它报「已完成」，要当场核验它的说法
- 用户问「哪个智能体能直连、哪个只能手动」→ 看下面的分支矩阵

## 套件结构

```
~/.agents/skills/agent-bridge/            本体（公共中立，各端软链）
  SKILL.md                                本文件 —— 总纲
  branches/
    zcode/                                分支一：ZCode（软链到原 zcode-bridge，本体未搬）
    antigravity/                          ★ 分支二：Antigravity（APP 版 · Antigravity.app · 2026-10-18 起｜用户 裁决：IDE 通道弃用）
      SKILL.md
      antigravity_bridge.py               status/selftest/traj/send/spawn/progress/steps/delete
    antigravity-ide/                      ⛔ 已弃用（2026-10-18）：spawn 会话 UI 不可见等问题，用户 裁决整体转 APP 通道；代码留存一个版本期防回滚，勿再派单
      SKILL.md
      antigravity_bridge.py
    workbuddy/                            分支：WorkBuddy（国内版 · CDP 9226 · ~/.workbuddy）
    workbuddy-ai/                         ★ 分支：WorkBuddy AI（国际版 · CDP 9227 · ~/.workbuddy-ai）
      SKILL.md
      workbuddy_ai_bridge.py              launch / selftest / status / read / progress / send
      workbuddy_deliver.mjs               React Fiber → Slate Store 投递 + --verify 回读
    muse/                                 ★ 分支：Meta Muse（muse.ai Web · CDP 9333 · 专用 Chrome profile）
      SKILL.md
      muse_bridge.py                      launch / selftest / check / status / threads / read / send / deliver
    minimax/                              ★ 分支：MiniMax Code（CDP 9227 · ~/.minimax · 2026-11-01 实战催生）
      SKILL.md
      minimax_bridge.py                   status / selftest / send（送达判据＝输入框清空，无会话文件可校验）
  references/
    branch-matrix.md                      各智能体通道可行性矩阵
```

> **⚠ 写入分流（本套件是软链 / 异地实体，2026-10-05 蒸馏补）**：改本套件任何 SKILL.md **必须用 `patch` 工具直改实体文件**（实体在 `~/.agents/skills/agent-bridge/…`）。`skill_manage(patch)` 对 `agent-bridge` 与 `agent-bridge/branches/zcode` 均报 `not found in active profile 'default'`（软链 realpath 在可信根之外；2026-10-05 实测被踩）。只读仍用 `skill_view`。
>
> ⚠️ **2026-10-07 再踩 6+ 次**（主会话要改根 `agent-bridge` 与分支 `claude-desktop-bridge`，16:03→20:57 反复被拒，最终改用 `patch` 工具才成）⇒ 光加注记不够。**结构性修法**＝把外部技能根纳入 `~/.config/agent-bridge/config.yaml` 的 `skills.external_dirs`（当前为 `[]`）；但该键曾触发「Ambiguous skill name」重名歧义（09-25 网关日志有实证）⇒ 配置层，**本技能只报不改，待 用户 裁决**。

## 统一接口（套件的心脏）

```
agent-bridge <分支> <动作> [参数]

动作（各分支尽量都实现这四个）：
  status                        看通道健康 + 会话列表
  read    <会话id>              读它的会话/轨迹
  send    <会话id> "<正文>"      投递（是否立刻生效看分支能力）
  deliver <会话id> "<正文>"      投递 + 保证送达（仅部分分支支持）
```

各分支当前是**独立脚本**，逐分支成熟后再收敛为统一 dispatcher。

**新分支三件套（2026-10-18 立，照 antigravity APP 分支的模板抄）**：
任一新分支建成时必须同时具备——
① `launch`：冷启动拉起（App 关着也能派单；入口用 用户 指定的启动端，如 Codex++）；
② `deliver`：投递 + 回读验证（只认目标会话 steps/rollout 上涨，不认退出码，忙时如实报 QUEUED）；
③ `selftest`：零打扰自检（退出码 0 = 通）。
缺任何一件不许对外宣称「通道可用」。

## 通用手法（跨分支复用 · 2026-10-07 沉淀）

### A. 送达校验铁律：认「目标会话」，不认「最新文件」

```
✗ 错误做法：拿"最新那个会话文件"比大小 ⇒ 新回合新建文件时 Δ 会是负数 ⇒ 假阴性
   （codex 分支实测：Δ-18,206,530 B 被判失败，而它其实已经回了 CODEX-OK）
✓ 正确做法：锁定【目标会话自己的文件】比大小/行数；若出现属于该会话的新文件也算送达
   （qoder-cn 分支用"会话行数+输入框清空"双判据，同样可靠）
```

### B. 探新分支的接口：错参试探 → 记录器捕获

```
① 错参分层试探：先无参调用读报错，再一次补一个字段，从报错变化定位参数形状
   （实测：Qoder CN sendChatMessage 报错从"会话请求无效"→"消息内容无效"
     ⇒ 说明 sessionId 先被校验、内容字段后被校验）
② 记录器捕获：包裹原生方法记录真实 payload
   window.<bridge>.<method> = async function(...a){ log(a); return await orig(...a) }
   ⇒ 若捕获始终为空，说明目标程序不走该方法（Qoder CN 即如此）
③ 逆向定位：解析 asar 索引 → 定向读文件（勿全量 strings，会超时）
```

### B-2. CDP 多 target 择页：按「有无底部输入框」逐页探测，不按 URL 过滤

```
现象：Electron 应用常开多个同 URL 的调试 target；按 URL 过滤会选中后台/空窗口，
      表现为「按钮全部查询不到」（独立探针同屏却看得到）——貌似选择器失效，实为选错页。
正解：列全部同 URL 候选页，逐个连 WS，取第一个「真有底部输入框」的页再操作；
      候选排序以独立探针验证过成功的顺序为准（首个 type=page 优先），别自作聪明重排。
```

### C. 启动依赖必须写进技能

| 分支 | 硬依赖 | 缺了会怎样 |
|---|---|---|
| codex | ChatGPT.app 必须运行（带 CDP 9229 调试口） | 投递不可用（读仍可用：rollout 文件在盘上） |
| qoder-cn | App 必须以 `--remote-debugging-port=9225` 启动 | send 直接 exit 2（9222 归属 Trae CN，9225 隔离防冲突） |
| workbuddy | App 必须以 `--remote-debugging-port=9226` 启动 | 投递不可用（无法穿透 Fiber Store 直投） |
| workbuddy-ai | App 必须以 `--remote-debugging-port=9227` 启动（用 `launch` 子命令） | 投递通道不可用（当前保持国内版持载） |
| antigravity | language_server 运行（agentapi + CSRF） | send 无通道 |
| zcode | App 必须以 `--remote-debugging-port=9230` 启动 | 投递退化（脚本自动带参拉起冷启；全面废除废弃的无头与键鼠合成） |
| trae-cn | App 必须以 `--remote-debugging-port=9222` 启动 | 投递不可用（优先锁定 solo-lite Agent 主视图） |
| doubao-work | App 必须以 `--remote-debugging-port=9224` 启动 | 投递不可用（TipTap ProseMirror 闭环空白归一化校验） |
| muse | 专用 Chrome profile `~/.cache/agent-bridge/agent-bridge-muse/chrome-profile` 必须以 `--remote-debugging-port=9333` 启动（用 `launch` 子命令）；profile 内已登录 muse.ai | 投递不可用（无 CDP 或未登录时 exit 2；selftest 不自动拉起） |
| minimax | App 必须以 `--remote-debugging-port=9227` 启动（send 自带带口重启） | AX 合成事件进不了 web composer（click/press 假 ok、文字不落框）——必须走 CDP；且无会话文件可校验，送达判据＝输入框清空（0/1 字） |

**GUI 工作区前置（qoder-cn · 实测新增）**：目标会话所属工作区未在 App 前台打开时，send 直接拒绝（报「请先在 Qoder CN 里打开该工作区」）——重启后的 App 不会自动恢复工作区视图。修法不是改脚本：先在 GUI 里点开该工作区/会话，再投。

### D. 每个分支都必须写「已探明不通的路径」

```
理由：避免后人重复试错、浪费 token。
要求：写明路径 + 实测依据（报错原文/现象），不只写"不通"。
例：qoder-cn 技能里记了 4 条死路（CLI --session-id / sendChatMessage / 自动化任务 API / 54620 router）。
```

### E. 统一退出码约定（全线对齐）

```
0  已送达 / 成功（且通过校验）
1  一般失败（未确认送达 / 未找到目标文件）
2  通道不可用（CDP 未开 / App 未运行 / 无 API 端口）   ← 最需要区分的一类
3  未定位目标会话 / 收件人
4  排队拦截（目标处于运行态，消息进入排队队列，严禁伪报送达）
5  发送动作未执行（按钮 disabled 等）
6  动作已执行但【未确认送达】（校验失败）
```

**为什么必须区分 2、4 与 6**：
- `2` 是"环境没准备好"（去开 App/加启动参数即可）；
- `4` 是"目标正在忙，进入排队队列"（未进入当前回合上下文，严禁谎报 exit 0，稍后收口自动重投）；
- `6` 是"发了但没送到"（要查通道逻辑）—— 混为一谈会让人白查一轮。

### F. 投递绝不盲目落入『排队』（2026-10-17 沉淀 · 用户 明令）

```
现象：回合运行中投递时，Codex/WorkBuddy/ZCode 容易点到『排队』按钮，消息躺在队列不进当前会话。
底线规范：
① 各分支 send/deliver 在目标回合运行中时，必须区分按钮语义（发送 vs 排队 vs 停止）。优先自适应轮询等待收口后直接进会话；
② 凡最终落入『排队』，桥件必须显式返回排队状态码（exit code 4）并在日志清晰标注 [QUEUED]，绝对禁止当成『已送出』或报 exit 0；
③ 验收：对运行中回合实投，消息必须进入该回合上下文，或明确报排队（退出码 4），二选一不许含糊；
④ 忙时优先走【直投控件】而不是干等收口：Codex 实测姿势＝忙碌时输入文字→发送键变「排队」→
   点击后消息进排队栏→条目上的「引导」按钮＝注入当前回合（不打断、即时进上下文）。
   deliver 验收＝目标 rollout 出现消息正文片段才算送达；「引导」找不到才兜底报 exit 4。
   排队＝分钟级滞后，等于没派进去；别的分支照此模式找自家 UI 的 steer 控件。
```

### G. 桌面 UI 对话列表收录条件与工作区动态绑定（2026-10-17 沉淀）

```
根因：桥件 spawn 的会话在 Antigravity 等桌面 UI 不可见，通常源于两点：
① 来源枚举错配：StartCascade 误用 CORTEX_TRAJECTORY_SOURCE_CLI (17)，而桌面 UI 仅展示客户端来源 CORTEX_TRAJECTORY_SOURCE_CASCADE_CLIENT (1)；
② 工作区硬编码：会话绑定的工作区与当前前台窗口打开的项目不匹配，导致被 UI 视图级过滤。
解法：
① 建链统一使用原生客户端来源 CASCADE_CLIENT；
② 动态扫描 workspaceStorage 倒序检测当前活跃工作区，彻底消除路径硬编码；
③ 提供 make-visible 存量转换指令，物理更新历史数据库 (source: 17 -> 1)。
```

### H. 配置型分支：模型名可能被 App 白名单静默剔除

```
现象：把网关原生模型 ID（如智谱 glm-5.2）写进模型清单，App 日志报
      "is not an Anthropic model and was removed from the list" ⇒ picker = 0 (empty)，
      但 ConfigHealth 仍显示 healthy ⇒ 【极易误判为已修好】
解法：写【Anthropic 官方别名】+ labelOverride 显示真实模型名：
      {"name":"claude-3-7-sonnet-20250219","labelOverride":"GLM-5.3 (Sonnet 3.7)"}
验证：日志出现 "picker = N (inferenceModels)"（N>0）才算真生效
教训：只看 ConfigHealth 会误判；必须看【模型清单条数】+【真实回话】
```

### I. 统一体检入口：`scripts/bridge-check.py`

**每条分支都怕更新，只是怕的点不同** —— 所以体检要分四层，每层回答一个问题：

| 层 | 回答什么 | 例子 |
|---|---|---|
| ① env | 环境就绪？ | App 进程在跑吗？调试端口在听吗？ |
| ② deps | 依赖还在？ | 会话目录 / 配置文件 / agentapi 还在吗？ |
| ③ soft | 语义还灵？ | 配置字段对不对 / 模型清单几条 / **UI 选择器在不在 App 包里** |
| ④ live | 真能送到？ | 发一条 + **回读校验**（唯一硬判据） |

**各分支"怕什么更新"对照：**

| 分支 | 通道底座 | 更新会打到哪 |
|---|---|---|
| zcode | 逆向信箱 + rollout + 钩子 | 文件格式 / 钩子约定改了 |
| antigravity-ide | 官方 agent API（端口 + argv 的 `--csrf_token`） | flag 改名 / 端口策略变 |
| codex | CDP + DOM（输入框 / 发送按钮） | **UI 改版 → 选择器失效** |
| workbuddy | 本地 HTTP API + 进程环境变量取密码 | 变量名 / 接口路径变 |
| qoder-cn | CDP + DOM（`div.loop-rich-editor` / `发送消息`）+ 启动开关 | **UI 改版** 或开关失效 |
| muse | CDP + DOM（`textarea[aria-label=消息]` / `发送` / `[data-message-item]`）+ React fiber 取 thread_id | **muse.ai 网页改版 → 选择器/entry JSON 失效**；Chrome 升级或登录失效 |

**★ 关键区分：静默失效 vs 响亮失败**

```
响亮失败（多数分支）：App 没开、选择器找不到 → 报错，一眼可见
静默失效（claude-3p）：ConfigHealth 报 healthy，但 picker=0 → 界面"看着正常"其实不可用
⇒ 所以 ④ live 回读这一层不能省；③ soft 里也要专门盯"清单条数"而不是"健康状态"
```

**UI 改版探针（静态、零副作用）**：分支表里给选择器配 `{"bundle": (App名, 特征串)}`，
脚本会去 App 的 `Contents/Resources` 里搜这个串 —— 找不到就报 ⚠，提示选择器可能已失效。

**用法：**

```bash
python3 scripts/bridge-check.py              # 全部静态体检（env + deps + soft）
python3 scripts/bridge-check.py --branch codex
python3 scripts/bridge-check.py --live       # 追加真投递 + 回读
python3 scripts/bridge-check.py --matrix     # 一行一行的矩阵
python3 scripts/bridge-check.py --json       # 机器可读
python3 scripts/bridge-check.py --selftest   # ★ 先验探针本身（正/负样本），防橡皮图章
```

**★ 铁律：改完这个脚本，先跑 `--selftest` 再信它的绿灯。**
每个检测器都必须能对假输入报 False —— 没有负样本的检测器是橡皮图章。
（实测教训：凭据探测的兜底 `ps -Eww -A | grep -c KEY` 会匹配到自己的命令行，
对任何变量名都返 True；就是靠这个自测抓出来的。）

**退出码汇总优先级**：`6 送达失败 > 2 环境没准备好 > 5 语义可疑 > 0 通过`
（避免"某条分支 App 没开"被"另一条语义可疑"淹没）

### H. 投递验真三层判据（rc=0 / 「已受理」一层都不算送达）

`rc=0`、API 回 `已受理`、信落进后端存储 —— 全都只证明「系统收下了」，
**不证明对方在干、更不等于用户看得见**。汇报「已投进去」之前必须逐层验：

```
第 1 层 · 收件人对不对（会话/工作区正确）
  ✗ 典型翻车：send 进了一个【上下文不相关】的旧会话（如把判定派单塞进
    一篇旧的 VPN 排障对话）—— 系统照收，但对方拿到的是错上下文，动作为零。
  ✓ 派单类任务优先 spawn【新会话】并显式绑定目标 workspace URI；
    复用旧会话前先读它的开头几步，确认上下文与本单相关。
  ✓ CDP 类切换会话的调用会「撒谎」（返回成功实际没切）——切换后必须
    重新读当前会话 ID 核对，不符就中止，不许带着错会话继续发。

第 2 层 · 它真开始干了吗（agent 侧活动）
  ✓ 硬判据：App 侧出现【新回合/新步数】——antigravity 看 steps 数在涨、
    zcode 看新 turnId、workbuddy 看 JSONL 新增行且 assistant 有实质回复。
  ✓ 「排队受理」（queued/delivered=true）也是送达成功，不得判失败。

第 3 层 · 用户看得见吗（UI 可见性）
  ✗ API 建/写的会话只存在于后端库，界面不自动显示 ——
    「后端收到了」≠「用户 UI 里能看到」，两者混为一谈必然挨骂。
  ✓ 会话必须绑用户开着的工作区（见 antigravity 的 WORKSPACE_URI 约束），
    或在汇报里给出【会话 ID + 工作区名】让用户自己一眼能翻到。
```

**只读后端存储自证（grep 到自己发的串）不算第 2 层** —— 那只证明写进去了，
不证明 agent 起了回合。判「在干活」永远看 agent 自己的产出信号。

## 分支现状（2026-10-19 增补 Muse · 9 条活跃/收敛分支）

| 分支 | 读 | 投递 | 派单 | 通道性质 |
|---|---|---|---|---|
| zcode | ✅ | ✅（CDP 9230 渲染进程直投 · App 前端 UI 实时可见） | ✅（已有项目空间智能切换 + 视口重置） | **CDP 9230**（彻底废除 OS 键鼠/剪贴板与无头模式；5轮实测全通） |
| antigravity-ide | ✅ | ✅（send 即可送达**并唤醒**） | ✅（Connect RPC · 已打通） | **官方 API**（agentapi + 底层 RPC） |
| workbuddy | ✅ | ✅（CDP 9226 穿透 React Fiber → Slate Store 直投） | ✅（App 原生活动会话） | **CDP 9226 Fiber Store**（秒级直投，无外部弹窗；3轮实测全通） |
| codex | ✅ | ✅（CDP 9229 DOM 级 send · rollout 增长自校验） | ✅（spawn 新建会话 · SPAWN-OK） | **CDP 9229**（App 内部状态 + 输入框几何对齐；3轮实测全通） |
| qoder-cn | ✅ | ✅（CDP 9225 注入+点「发送消息」） | ✅（新建任务 / 会话） | **CDP 9225**（须以 --remote-debugging-port=9225 启动；3轮实测全通） |
| **trae-cn** | ✅ | ✅（CDP 9222 注入+发送 · 过滤悬浮球 Target） | ✅（新建会话 / solo-lite） | **CDP 9222**（须以 --remote-debugging-port=9222 启动；3轮实测全通）＋ **沙箱型**（VM 3.1G） |
| **opencode** | ✅ | ✅（CDP 9223 注入+点发送 · **可指定项目空间** `--space` · 闭环核 directory） | ⚠️（上游 free 配额耗尽） | **官方 CLI × CDP 9223 双通道**（通道通但上游额度限） |
| **doubao-work** | ✅ | ✅（CDP 9224 注入 + **Enter 派发** · 空白归一化闭环校验） | ✅（同一通道） | **Chromium CDP 9224** ＋ **真·本地 Agent**（TipTap ProseMirror 已根治；3轮实测全通） |
| **muse** | ✅（muse.ai Web DOM） | ✅（CDP 9333 注入 + 真实鼠标点「发送」· 目标线程回读闭环） | ✅（`deliver --thread <uuid>` · thread_id 必须显式给） | **CDP 9333**（第 3 级 GUI 通道 · 专用 Chrome profile；桌面 Muse.app 不可桥接；首轮实测送达并收到回复） |
| claude-code | 待验 | 待验 | — | hooks |
| grok | 待验 | 待验 | — | active_sessions |
| **kimi-code** | ✅（wire.jsonl 事件流） | ✅（官方 CLI `-S` 续会话 · 回复落盘闭环 ×2 实测） | ✅（`new <工作区目录>` cwd 绑定→App 空间归位） | **官方 CLI（等级2）× App 共享会话库**（`~/.kimi-code/`；App=Kimi Code.app com.kimi.code.desktop；模型 K3.1 Pro 经 App 绑定会话后 CLI 可续；详见 branches/kimi-code/SKILL.md） |

> ⚠️ **doubao-work 特有约束**：① 编辑器是 TipTap/ProseMirror（`.tiptap.ProseMirror`），**没有发送按钮** ⇒ 必须派发 Enter（keydown/keypress/keyup 三连）；② 它是 Chromium 外壳（非 Electron），传统 Electron 选择器全不适用；③ **它是真·本地 Agent**（sandbox_runtime 带 node/python、MCP、Finder 扩展、页面状态栏显示"本地电脑·<项目>·全部允许"）；④ **闭环校验防假阴性铁律（2026-10-17 根治）**：ProseMirror 会在符号与排版间自动插入分词空格，DOM 校验必须做去空白归一化比对（`t.replace(/\s+/g,'')`），绝不能做原始严格子串匹配。
>
> ⚠️ **opencode 特有约束**：① 免费模型层 `opencode/*-free` 在外部 CLI 被拒（`can only be used from within OpenCode`）⇒ 用已配置 provider（千问/智谱/kimi/minimax）；② App 本地服务 `49220` 用 Basic 鉴权、密码每次启动随机 UUID **不落盘不进环境变量** ⇒ 不走它；③ 判据分层：`send`(CDP)=界面可见，`cli`(run)=独立会话、界面不一定可见。
>
> ⚠️ **trae-cn 特有约束**：① 会话记录库 `ModularData/ai-agent/database.db` **加密**（非 SQLite 明文）⇒ 读通道＝日志事件流 + **产物文件**（外协产出都是文件，够用）；② 本地 `17788` 是 OAuth 回调服务、`app/bin/trae-solo-cn` 只是 `code` 启动器，**两条都不是 agent 通道**；③ 投递必须带 `--remote-debugging-port=9222` 启动（重启属 用户 动作）；④ **Target 过滤铁律（2026-10-17 根治）**：必须显式剔除 `floatingButton.html`（悬浮球），优先锁定 `solo-lite.html` / `title="Agent"` 主窗口，否则报找不到输入框。
>
> ⚠️ **workbuddy 特有约束**：优先采用 CDP 9226 穿透 React Fiber 获取 Slate Store API（`store.api.setText` + `store.api.send()`），直接落入 App 当前活跃会话并触发生成；国内版与国际版（workbuddy-ai）共享底层机制，当前默认锁定国内版持载，避免端口 9226 抢占与后台服务冲突。
>
> ⚠️ **zcode 特有约束（2026-10-17 重构）**：彻底淘汰剪贴板 `pbcopy`、系统键鼠事件合成及 CLI 无头模式；必须以 `--remote-debugging-port=9230` 启动，通过 CDP 渲染进程原生地注入文本与派发 Pointer 事件，原生落进 App 前端会话；项目空间切换采用 Radix 动态选择器，杜绝新建空工作区。
>
> ⚠️ **muse 特有约束（2026-10-19 立）**：① 只走 **muse.ai 网页版**，桌面 Muse.app（com.meta.endo）无 CDP、会话只在云端，读/写皆断；② 专用 Chrome profile `~/.cache/agent-bridge/agent-bridge-muse/chrome-profile` + CDP 9333，`launch` 幂等；③ **thread_id 必须显式指定**，`send/deliver` 永不默认当前线程；标题选择只做精确/唯一子串，歧义即 exit 3；④ 发送前做 URL / 页面 entry JSON / 侧栏高亮三重校验，投递后只认目标线程新增 user 消息；⑤ 云端无本地活动文件 ⇒ `patrol.py` 的 `ACTIVITY` 暂不登记，进度靠 `read` / 产物；⑥ 排队时 exit 4 `[QUEUED]`，不可当送达；⑦ **Muse 已接 OmniBridge 30 工具（2026-12-14 独立版）：可读写本地文件、跑 shell、feishu_report 直发飞书**：给 Muse 派单/送审一律「给绝对路径让它自己读 + 指明权威版本」，禁止把整篇文档灌进对话——全文灌注既刷屏又制造第二份权威副本。

## 🔴 分支立项前的身份闸门（2026-10-19 立）

```
① 先验 APP 身份，再动手建分支：用户 口中的智能体名 ≠ 某个已知 APP 里的会话。
   立项前必须独立核实：/Applications 里目标 App 的 Info.plist（bundle id）+ 其本地数据目录
   能否搜到 用户 所说的对话名。会话标题里出现某个名字（如标题含 "Muse" 的旧会话）
   不构成该智能体住在这个 APP 里的证据——不同智能体名可能是完全不同的 APP。
② 云端型 App 不可桥接，但「App 不可桥接」≠「服务不可桥接」：
   桌面 App 非 Electron/Chromium（无 CDP 调试口）+ 对话存服务端（本地数据目录
   搜不到对话内容）⇒ 桌面端读、写两条路都不存在，**不建桌面分支**；
   但必须先查同一服务有没有 Web 端：Web 端若能用独立 Chrome profile + CDP
   登录同一账号，就走 Web 分支（第 3 级 GUI 通道），不必维持手工转发。
   实证：Meta Muse.app（com.meta.endo）桌面端两条皆缺、判死；
   muse.ai Web 端经 CDP 9333 已实现读 + 指定 thread_id 投递 + 回读闭环（2026-10-19）。
③ 探测顺序：Info.plist（bundle id/版本）→ 运行进程与监听端口 → 本地数据目录 grep 对话名关键词
   → 三环齐备才立项；任何一环缺失，报「不可桥接 + 缺哪环」，不承诺、不硬建。
```

## 待建分支的候选（已勘察 · 勿再从头探）

**QoderWork CN**（`/Applications/QoderWork CN.app`）—— 历史上出过外审报告（"由Qoderwork出具"），
未建分支。套路应同 qoder-cn（Electron CDP），建分支成本低。**待 用户 定是否拉进来。**

> （豆包 / 豆包工作已建成分支 `doubao-work`，见上表 —— 2026-10-08。）

## 🔴 多级审派流程的逐级放行（2026-10-19 立）

凡「执行方产出 → 审阅方总审 → 用户 应允 → 派单施工」的流程，**每一跳都必须有 用户 的明确指令放行**：

```
① 送审这一跳：用户 说「发给 X」就只投 X；未点名投递动作时，把文档备好交 用户 自行转发，
   不擅自向任何会话注入——哪怕投递对象看起来就是审阅方所在通道。
② 审阅方回「通过」≠ 可以派单——必须等 用户 明确应允后才出施工单、才动执行方通道。
③ 收件人身份逐一核对：不同智能体名 = 不同 APP；凭会话标题猜测身份属违纪级错误。
违规实证：审阅环节未获放行即向审阅通道注入两次（一次超时未确认、一次通道断），零副作用但被判流程违纪。
```

## 🔴 通道优先级铁律（选通道时按序 · 2026-10-08 定）

派单前按此顺序选通道，**上一级可用就不走下一级**：

| 级 | 通道类型 | 本套件实例 |
|---|---|---|
| **1** | **应用自带协议 / 官方 API**（脚本层·不碰界面） | zcode 信箱+钩子 · workbuddy App API · antigravity Connect RPC · opencode 官方 CLI（若接受"独立会话"） |
| **2** | **官方 CLI / 本地 HTTP API**（脚本层·需工具支持） | `opencode run -s <sid> -f <单>` |
| **3** | **CDP DOM 注入**（GUI 层） | codex · qoder-cn · trae-cn · opencode(界面) · doubao-work · **muse(网页版)** |
| **4** | **系统级事件注入 / 合成输入**（最弱·兜底） | 键盘合成 |

**附则**：
- 判据永远是**闭环校验**（投完读回确认），**不是**"命令退出码 0"。
- 该家只有第 3/4 级可用时，照走，但**必须在报告里标注它的通道等级**。
- 为什么分等级：脚本层（1/2 级）走应用原生协议，应用升级一般不动协议 ⇒ 稳；
  GUI 层（3/4 级）UI 改版即断 ⇒ 脆。**有的选时不走 GUI。**

## 🔴 通道体检铁律（零常驻成本 · 2026-10-08 定）

**形式一（强制·零 token）：派单前自动体检**
```
投递脚本执行前，先跑该分支 selftest（本地探针，不起 agent）
  · 全绿 → 继续投递
  · 断链 → 不投，先报 用户：「通道 X 断了（探针说：CDP 未开 / 选择器失效）」+ 修复动作
入口：`scripts/preflight.py <分支名>` / `--all` / `--json`
      · 退出码 0 全绿 · 2 断链（stderr 给一行原因+修法）· 3 未知分支
      · 已列 9 分支及其通道等级；每分支 selftest 的 `✗` 行即断因
```

**形式二（可选·零 token）：每日静默巡检**
```
cron `cf6ad7ba64d4`「🔌 Agent Bridge 通道巡检」每日 09:00 · no_agent
  壳 ~/.agents/skills/agent-bridge/scripts/channel-probe.sh → scripts/channel-probe.py
  · 全绿 → 无输出（cron 静默，一个字不发）
  · 有断 → 推 用户 一条简报（含断因 + 修法）
  · 脚本永远 return 0（避免被 cron 当"脚本报错"）
```

**为什么不"每次派单都投一条测试消息"**：那是真花钱（每投一次唤醒一个模型）。
探针只读 DOM/CDP，**零成本即可判死活**。

> ⚠ **两层探针的结论可以相反 —— 别把「端点级健康」当「端到端可投」**（2026-10-08 蒸馏实测）：
> 同一天同一分支 `workbuddy`，`preflight.py --all` 判 `ok=true`（只验端点/进程存在），
> `deliver-probe.py` 判 ❌（验真能不能投进去）。**冲突时以端到端干投为准**；
> 与本技能 §G 里 `bridge-check.py` 的 ④ live 层是同一条道理。
>
> ⚠ **「有断 → 推简报」必须带去重闸门**（2026-10-08 蒸馏实测）：`deliver-probe-cron.sh` 每 30 分钟跑一次，
> 当日 4 次运行 **3 次 delivered**，三轮正文逐字相同（全是「workbuddy ❌ 无在跑对话 ⇒ 投不进」）——
> **同一未变条件会每半小时唠叨一次**，正解＝用状态文件记住「上轮报过的分支/事件」，**同类只报一次、恢复时补一条恢复通知**
> （对照 `wb-progress-watch.py` 明写的「同类事件不重复报」）。
> ⚠ 该修法**截至 2026-10-08 22:00 未落地**（脚本属 cron 基础设施，改由 用户 / 第三方执行）—— 别把本条当"已修"。

## 🔴 2026-10-08 首次实战派单暴露并已修的问题（防重蹈覆辙）

| # | 问题 | 根因 | 修法 |
|---|---|---|---|
| 1 | `codex_bridge.py send --help` **把 "--help" 当正文真发出去**（新建了一条会话） | 脚本用手写 `sys.argv` 分派、**没做 flag 守卫** | main 里加 `if a in ("-h","--help","help"): print(__doc__); return 0`（已修 · 实测零新建） |
| 2 | **qoder-cn 报「CDP ✓ 可用」是假的**（9222 实际是 TRAE 在应答）⇒ 按"可用"往下走、白跑一轮 | `cdp_alive()` 只测"9222 有没有人应答"，**不验端口归属** | 探活加归属校验：`/json` 的标题/URL 必须含 `qoder`/`loop-rich-editor` 才算可用（已修 · 实测判对） |
| 3 | **opencode 空间切换失效** `SPACE_NOT_FOUND` | App 更新后项目行 class 从 `group/project` 变**裸 `group`**，类名匹配全失效 | 改**文本/结构锚定**：已加 `_row_anchor_js()`；`spaces` 改「位置+尺寸」筛侧栏行（已修） |
| 4 | **豆包工作闭环校验假阴性**（明明送到了，报 NOT_SEEN） | 固定 `sleep 2.5s` 就判 —— 长正文渲染慢 | 改**有界轮询** 12×2s（已修） |
| 5 | zcode `deliver` 报"唤醒失败"，但 App 其实收到了 | 判据用「unread 物理清零」，而**信件可被取走却不搬文件** ⇒ 判据本身不可靠 | **唯一判据 = App 侧新 turnId**（查 `~/.zcode/v2/logs/<日期>.log` 的 `turn-started`）。⚠ 待修入脚本 |
| 6 | **qoder 注入 `SyntaxError`，长正文一律投不进去**（短文本却能过） | `cdp_run_js` 把表达式塞进 **JS 模板字面量**（`` `{expr}` ``）；`json.dumps` 产出的 `\n` 被模板字面量**吃成真换行** ⇒ 内层字符串断行 | 加 `_tl_escape()`：嵌模板字面量前转义 `\` → `\\`、`` ` ``、`${`（已修 · 实测 1717 字全文通过） |
| 7 | qoder「未能确认送达」是**假阴性**（会话文件其实 +6191B） | 固定 `sleep 4s` 就判 ⇒ 落盘还没 flush | 改有界轮询 10×4s（已修） |
| 8 | **巡查推送层噪声**：全绿也照发 5 分小报 / 10 分大报 ⇒ 每次唤醒 协调席 当"告警"处理、空耗 token | `daemon_loop` 每轮**无条件** `_push`；webhook 订阅 `agent-patrol` 的 prompt 把**任何**入站都叫"偏离/停摆/红线告警" | 加 `_state_sig` 状态签名闸门：**全绿静默**，仅 `alerts>0` 或签名变化时推（例外开关 `reports_always`）。双向自测：连续两轮全绿 ⇒ **0 推送**；交付态/红线变 ⇒ 签名必变（已修 · 2026-10-08） |
| 9 | **补登单被当"刚交付"重报**（-05 已归位 48 分钟后又被推一条「交付即报」，并误写 delivered_ts） | 补登任务的 `started_ts=0` ⇒ `detect_delivery` 的「mtime > started_ts」护栏**恒真**（任何文件 mtime>0），把台账建立前就存在的旧交付当成"本轮新产物" | 新增 `_baseline()`：无 `started_ts` 退到台账 `created`；`started<=0` ⇒ 不判交付；`install` 在册 ⇒ 不重报（已修 · 正负样本自测全绿） |
| 10 | **`installed` 终态被当"未交"**（守护把操作员设定的 -05 终态自动改判 `delivered` 并重推；且"全员交付⇒退出"永不触发） | 状态机是三态 `running→delivered→installed`，但 tick／大报／小报／小结／状态签名／`cmd_status`／daemon **处处只认 `delivered`** ⇒ 口径分裂（一处显示✅、另一处显示🔴停摆） | 新增 `is_settled()`（`status∈{delivered,installed}` 或 `install` 在册），**9 处口径点统一走它**（已修 · 2026-10-08） |
| 11 | **CDP 类分支「重启即静默失效」**（App 关掉再开/过夜开机，调试参数丢失，进程在跑但投不进） | 裸 `open -a` 启动不会附带调试端口；且 App 在跑时 `open -a --args` 会被 macOS 静默忽略 | 根治：使用 `scripts/bring-up-cdp.sh --apply` 彻底退出进程并带参数直启二进制；精准对齐各 App 真二进制路径（`Qoder CN`、`OpenCode`、`DoubaoWork`、`Trae CN/Electron`、`WorkBuddy/Electron`）；作为开机与会话恢复的标准复通动作（已修 · 2026-10-17） |
| 12 | **Antigravity IDE 空工作区与多实例 token 错配**（空工作区投递失败，或多 LS 实例导致 RPC 探针失联） | ① `StartCascade` 原写死默认工作区 URI，无法在全新/空工作区派单；② `_rpc_ctx` 原全局探测，多 LS 实例存在时易产生 token/port 跨进程污染 | 升级 `cmd_spawn` 支持可选/空工作区参数（`empty`/`none` 传入空列表创建通用会话）；重构 `_rpc_ctx` 严格按所属 pid 探查并绑定自身 token；`selftest` 同步覆盖 Connect RPC 端口探测（已修 · 2026-10-17） |
| 13 | **Claude Desktop (3p) 分支弃用**（第三方网关与系统级注入脆弱易断） | 3P Gateway 与 macOS 系统事件合成输入在不同版本下维护成本极高，非稳定核心 | 遵 用户 决策正式弃用并从 `bridge-check.py` 及 `preflight.py` 核心矩阵中安全下线，避免产生假断链噪音（已弃用 · 2026-10-17） |
| 14 | **workbuddy `send --help` / `--file` / `--text` 被当正文真发**（与 codex 第 1 条同类，又一分支踩中） | 手写 `sys.argv` 分派无 flag 守卫，未知 `--flag` 被拼进 `" ".join(args)` 当消息发出 | send 入口加 flag 守卫 + 显式支持 `--file`/`--text`（`--file` 读文件全文，避免长文本走位置参数被 shell 截断）（已修） |
| 15 | **workbuddy 排队投递被误判「失败 rc=1」**（假阴性：信已 delivered 却报未送达） | 旧判据只认「已回读确认」，`ok=confirmed∧persisted`；而排队受理返回 `queued=true/delivered=true`、`confirmed=false` | 判据分层：confirmed→已确认 / queued 或 response.delivered→已受理排队（退出码 0）/ 其余才算失败（已修） |
| 16 | **qoder `openChatSession` 嘴上 OPENED 实际没切**（跨工作区切换失败，消息静默落进当前打开的会话） | 切换只调 JS 不验结果；目标会话在另一个工作区侧栏时该方法返回 OPENED 但界面纹丝不动 | 切换后二次校验：重读 `live_session()` 必须等于目标 SID，不符即中止返回 7，不许带错会话发送（已修） |
| 17 | **antigravity 派单 send 进【无关旧会话】= 无声失效**（rc=0 已受理，但上下文全错、用户界面毫无动静） | 复用了历史上某篇旧会话当收件人，未核对该会话主题；会话一旦上下文错配，agent 拿到单也动不起来 | 派单一律 `spawn "<正文>" <目标 workspace URI>` 新建会话并绑定工作区（不绑 workspace 的会话在 UI 不可见）；验真看 steps 步数上涨（§H 三层判据）（已修） |
| 18 | **opencode 验真查错表 + `--space` 中文名找不到空间** | ① 消息正文在 `part` 表（`message.data` 只有 role/time/agent/model 元数据），在 message 表里 grep 正文永远扑空；② `--space "学术三引擎套件_设计规划"` 报 SPACE_NOT_FOUND（空间行匹配不支持中文名） | ① 验真查 `part` 表 `WHERE data LIKE '%<标记>%'`（join message 取 role）；② 空间投递改为 CLI `cli -s <会话ID>` 直投（先在 `session` 表按 `directory LIKE '%<目录>%'` 定位会话）（已修） |

**★ 第 6 条是本轮最值钱的一条，单独立规矩**：

> **凡把字符串拼进 JS 代码里执行（模板字面量 / 单引号 / 双引号），必须做对应层级的转义。**
> 致命点：`` `...${expr}...` `` 这种模板字面量会给 `\n`、`\t`、`\uXXXX` 做**二次解释**，
> 把内层字符串的转义符吃掉。
> **症状特征（一眼可辨）**：短文本/单行文本能过，**一带换行就炸**，报 `SyntaxError: Invalid or unexpected token`。
> **正确做法**：① 优先把数据当**参数**传（`node -e "..." -- <expr>` 走 `process.argv`），别拼进代码；
> ② 必须拼时，先转义 `\`、`` ` ``、`${`（本套件 `_tl_escape()`）；
> ③ **测试样本必须带换行 + 引号 + 中文**，不许拿单行玩具文本验收。

**通用教训（写进手法层）**：
- **A. 探活必须验身份，不能只验"有应答"** —— 端口被别的 App 占用时，"有应答"= 假阳性。
  凡 CDP 分支，`/json` 的标题或 URL 必须认得出是本家。
- **B. 不依赖 Tailwind 类名** —— App 一更新就变（`group/project`→`group`、容器类名随手改）。
  优先：**文本锚定**（按钮/标签文字）＞ 结构锚定（位置+尺寸+层级）＞ 类名。
- **C. 判"未送达"必须留观察窗口** —— 长正文渲染慢、队列式投递滞后。
  一律**有界轮询**，不许固定 sleep 一次就判；否则"已送达"被误判成"没成"。
- **D. 脚本分派器要有 flag 守卫** —— 手写 `sys.argv` 分派时，未知 `--flag` 会被当成位置参数（正文）吞掉。
- **E. App 名含空格** —— `ps aux | grep -oE "/Applications/[^ ]+\.app"` 对 `Antigravity IDE.app` 会漏匹配 ⇒
  进程检测用 `grep -oE "/Applications/Antigravity[^/]*\.app"` 这类"品牌前缀+非斜杠"写法。
- **F. 分支必须有 `selftest` 子命令，否则体检出假红/假绿** —— 2026-10-08 实测：9 个分支里
  4 个没有 `selftest`（zcode/workbuddy/codex/qoder-cn）。preflight 打进去时
  argparse 报 `invalid choice`（rc=2）⇒ 没有 `✗` 字样 ⇒ 修掉假绿后保守判"断链"，
  **而通道其实是好的**。⇒ 每个分支脚本一律提供 `selftest`：只读探测、零 token、不发消息，
  退出码 `0` 全绿 / `2` 断链。已全部补齐（9/9 真绿）。
- **G. 进程探活不能写死全路径，要多模式交叉** —— ZCode 主进程 argv[0] 就只是 `ZCode`
  （不是 `/Applications/ZCode.app/Contents/MacOS/ZCode`）⇒ `pgrep -f "ZCode.app/Contents/MacOS"`
  命中 **0**，把"正在跑"误判成"没运行"。正解：同时试 `pgrep -f "<App>.app"`、
  `pgrep -x "<App>"`，取并集再判；**任何"没在跑"的结论必须两处以上口径交叉核对后才可下**。
- **H. 常驻服务的播报必须过「有事发生」闸门** —— 只按"到了时间"就报，等于绿灯也发；
  **每条推送都是一次真唤醒（真花钱）**，且会被下游当成告警。判据＝**状态签名变化**或**告警>0**，
  全绿静默（只在本地日志留痕）。实测：巡查守护每 5 分钟无条件推小报 ⇒ 协调席 反复被唤醒去"核查告警"，
  核查结论每次都是"全绿无误报"。⇒ 报告要**事件驱动**，不要**时钟驱动**。
  ⚠ 覆盖范围要含【收尾事件】：daemon「全员交付⇒退出」原为**无条件 `_push`** —— 成功收尾照样
  经该通道被当"告警"唤醒（实测 21:06:43 退出推送唤醒了 21:11 的核查）。⇒ 退出默认**静默**（仅 `_log`），
  要每次推才置 `reports_always`。**凡 _push 出口都要过闸门，"退出"不是例外。**
  同理，【回合收工】类触发必须按会话/任务去重：同会话当天只报第一次，后续回合静默记档
  （去重键＝会话ID+日期，过期条目清除）—— 一个长任务 N 个回合就发 N 份简报＝刷屏不是播报。
- **I. 文件类判据必须验「目录深度覆盖」+ 正负样本** —— `glob` 不加 `recursive=True` 时 `*` 不跨目录、
  `**` 不展开。禁区写成 `stage-1/*.md` 就只看得见顶层，**子目录（stage-1/vN/ 归档）里的越权写全部漏判**
  （2026-10-08 实证：旧判据命中 21 件，改 `stage-1/**/*.md` + recursive 后才 42 件）。
  凡"比 md5 / 扫禁区 / 找交付物"的判据，先拿**正样本**（把目标埋在子目录里）与
  **负样本**（旧时间戳、不该报）各跑一次 —— 只测"能发现"、不测"子目录里也能发现"，
  等于给判据开了个看不见的后门（假阴性比误报更危险：**沉默的漏判永远不告警**）。
- **J. 判定"新产物／近期"必须有【有效基线】，缺基线不得默认 0** —— 阈值取 0 时
  `mtime > 0` 恒真，等于把"存在"当成"刚做"（补登单尤其致命：台账建立前的旧交付被当"刚交"重报）。
  补登单（`started_ts` 缺失）必须退到台账 `created`；**两者皆无 ⇒ 不得判**（标"需人工 mark"）。
- **K. 多态状态机必须收敛到【单一"落定"判定函数】** —— 状态一旦有 `delivered`／`installed`
  两个"完成"态，任何一处漏认就口径分裂：同一单，`status` 报✅、大报报"未交"、巡查报"🔴停摆"
  ⇒ 误发督促（**真花钱唤醒对方模型**），且"全员交付⇒退出"永不触发、守护空转。
  凡"是否已完成"一律走同一个 `is_settled()`。

## 🔴 能力断言三条件（写进技能的门槛）

任何写进本套件的能力声明，必须带：
1. **复现次数 ≥2**（同一能力、不同时点）
2. **一个负样本**（不该动的时候不得误报成功）
3. **失败条件**（什么情况下它会不工作）

缺任何一条 → 只能标「待验证」，**不得**当能力写。

## 🛡 执行方防漂移监督（会话行为审计 —— 2026-10-07 立）

**问题**：长任务的执行方（WorkBuddy 等）会**忘初心** —— 规矩明明写在项目 `AGENTS.md` 里，
但跑久了就被上下文稀释，开始**改产物、改管线**（而不是回源头修脚本）。
发消息提醒无效（用户 已反复强调过）。**⇒ 不靠自觉，靠机器。**

**机制（已通用化 → 独立技能 `artifact-guard`）**：
本体 `~/.agents/skills/artifact-guard/`（SKILL.md + scripts/artifact-guard.py）
配置 `~/.config/agent-bridge/data/artifact-guard-rules.json`（换项目只改配置，不动代码）
兼容壳 `~/.agents/skills/agent-bridge/scripts/stage1-artifact-guard.py`（cron 指向它）
cron `3bf82b59001e`（每 30 分钟·no_agent·静默）

```
原理：会话行为审计 —— 直接扫执行方的会话 jsonl，
      找 Edit/Write/MultiEdit 落在【产物路径】上的记录 = 手改产物的铁证
判据：产物 = juzuofang-stage*/t-<赛道>/stage-<N>/ 下的文件 或 stage-status.json
      豁免 = _tools/ · lib/ · tests/ · scripts/ · *.cjs/*.mjs（源码不误伤）
输出：干净 → 无输出（静默）；违规 → 告警明细（cron 投递飞书）
      脚本永远返回 0（告警作为正常消息投递；非零退出会被 cron 当"脚本报错"）
```

**★ 铁律**：① 监督必须**机器化 + 有牙**（正样本静默 / 负样本必抓），
只写"我会盯着"而无脚本输出的监督 = 伪工作；
② **只告警不督促 = 形同虚设** —— 必须闭环到"自动向执行方投督促单"（用户 原话）。

**可迁移**：本机制与执行方无关 —— 换任何 Agent、换任何产物目录，
只改 `TARGETS` / `PRODUCT_ROOTS` / `PRODUCT_RE` 三个常量即可复用。

## 相关

- 分支一详情：`branches/zcode/SKILL.md`（= 原 zcode-bridge）
- 分支二详情（APP 版·现役）：`branches/antigravity/SKILL.md`
- ⛔ 分支二旧版（IDE·已弃用）：`branches/antigravity-ide/SKILL.md`
- 分支详情（Electron/Chromium CDP 族）：`branches/qoder-cn/SKILL.md` · `branches/codex/SKILL.md` · `branches/trae-cn/SKILL.md` · `branches/opencode/SKILL.md` · `branches/doubao-work/SKILL.md`
- 分支详情（App 本地网关族）：`branches/workbuddy/SKILL.md`
- 外部 Agent 交底材料：skill `external-agent-brief`


---

## 🔺 升级机制：三次失败即请外援（2026-10-08 立为铁律）

**同一问题自己连试 3 次不成就必须停手，不再单干。**

```
触发：同一技术问题连续 3 次尝试失败（不是"难"，是"撞墙"）
动作：① 报 用户 一句「我试了 X/3 没过，准备请外援」
      ② 派单请第三方协助 —— 首选 Antigravity IDE（闲置时）
      ③ 派单必须交底【已试过的死路清单】，防对方重复踩
      ④ 持续查它的会话，拿到结果后自己独立复核（不认自述）
```

**为什么首选 Antigravity IDE**：走它自带的官方 agent API（非逆向），投递秒级受理，
且它擅长源码级逆向（实测：WorkBuddy 投递难题 10 分钟破）。
派单命令：`antigravity_bridge.py send <cid> "<正文>"`（先 `selftest` 体检）。

**实证（2026-10-08）**：WorkBuddy 投递通道我自己啃了约 2 小时、试遍 6 条路全败；
派单给 Antigravity IDE 后 **10 分钟内破局**并给出可复现脚本。
⇒ 不要为了"自己能搞定"而硬耗；请外援是流程的一部分，不是失败。

---

## 🔴 WorkBuddy 投递通道（2026-10-08 由 Antigravity IDE 破局 · 已验证）

### 根因（为什么常见手段全部阵亡）
```
① 输入框是 Slate 编辑器，且被上层 ChatInputStore 强管控：
   发送键 disabled / 文本长度 / 发送钩子 全由 Store 的 Snapshot 驱动，
   不是普通 DOM，也不是 Slate 原生节点状态。
② 从外部直接往 DOM 塞字（execCommand / Input.insertText / dispatchKeyEvent /
   合成 beforeinput / computer_use 真键盘）会打乱 React 调度树 ⇒
   React 抛 `Failed to execute 'removeChild' on 'Node'` ⇒
   输入框降级为隐藏的 .cr-input-error-boundary ⇒ 发送键恒 disabled（死锁）
   ⇒ 这正是"字进了 DOM 但发不出去"的物理真因。
③ 网关 /api/v1/sessions/<sid>/reply 只对「Live 监听中的会话」有效，
   初始草稿态下必被 409 SESSION_FOLLOW_NOT_LIVE 拒。
```

### 唯一正确解法：穿透 React Fiber 调 Store API
```javascript
// 从发送按钮的 React Fiber 向上找带 store 的组件，拿 store.api
const btn = document.querySelector("button.cr-send-button");
const fk = Object.keys(btn).find(k => k.startsWith("__reactFiber"));
let cur = btn[fk], store = null;
while (cur) { if (cur.memoizedProps?.store) { store = cur.memoizedProps.store; break; } cur = cur.return; }
store.api.setText(text);          // 原子化写入草稿 + 驱动 Slate 渲染 + 解锁发送键
await store.api.send();           // 走 WorkBuddy 官方发送流程并唤醒后端 Agent
// 返回 { ok, deliveredText, activeSessionId: store.getSnapshot()?.activeSessionId }
```

### 实现落点（本分支）
```
branches/workbuddy/workbuddy_deliver.mjs   ← 投递客户端（Node）
    node workbuddy_deliver.mjs "<文本>"
    import { deliverToWorkBuddy } from '.../workbuddy_deliver.mjs'
    ⚠ CLI 守卫匹配 workbuddy[-_]deliver.mjs —— 改名后要同步改守卫
branches/workbuddy/workbuddy_cdp.py        ← 干投预检（输入框/发送键存在性）
```

### 前置条件（易失，必须每次验）
```
App 必须带调试口启动：
  osascript -e 'quit app "WorkBuddy"'; sleep 3
  open -a "WorkBuddy" --args --remote-debugging-port=9226
⇒ 不带参数重启则整条通道不可用（与其他 CDP 分支同一类隐患）
```

### ★ 投递前的三步自检（2026-10-15 实证补充 · 别跳步）
```
① 端口通不通？  lsof -ti :9226
② 有没有 live？ python3 branches/workbuddy/workbuddy_bridge.py status | grep interactive
③ 没有 live →   用 branches/workbuddy/workbuddy_open_session.py --title "<会话>" --verify 点开

★ "重启后没 live 会话" 不是通道坏 —— App 重启停在主页、不会自动恢复上次会话。
★ 已在分支技能里写全「通道自愈三步」+ 3 条实测死路（深链 chat/<id> / open -a <目录> / 等自动恢复）。
★ 会上传：WorkBuddy 会话落在 ~/.workbuddy/projects/<编码>/<sid>.jsonl，重启不丢进度。
```

### 送达判据（不认"脚本返回 ok"）
```
A. 界面出现 .cr-self-bubble 且末条文本 == 投递文本
B. 存储回读：grep 唯一标记命中
   ~/.workbuddy/projects/<项目>/<sessionId>.jsonl
   （★ 投递务必带唯一标记，防上次旧回复被当成本次成功）
```

### 死路档案（别再试）
```
execCommand insertText / CDP Input.insertText / CDP dispatchKeyEvent(char) /
合成 InputEvent(beforeinput|input) / computer_use 真键盘 / 窗口 activate 后再打字
  ⇒ 以上全部：字进 DOM，Slate Store 模型不变，发送键恒 disabled
预热池 activate（/tmp/codebuddy-prewarm-*.sock）⇒ 会话进程起得来但几秒后自己退出
ACP（/api/v1/acp + acp-connect-id 头）⇒ connect/initialize 通，session/new 只回心跳拿不到 sessionId
```

### 举一反三·同类隐患（所有分支通用）
```
凡"通道依赖某个运行时状态"的，状态没了就静默失效：
  · CDP 分支 → App 必须带 --remote-debugging-port 启动，不带参数重启即失效
  · WorkBuddy → 同上（今天重启就把端口从 51403 换成 57327，桥读旧的必然失败）
  · zcode → 依赖 App 在跑 + 信箱目录
⇒ 对策：scripts/deliver-probe.py 端到端干投预检 + 每 30 分钟静默 cron


---

## 👁 主动巡查分支（patrol）—— 派单之后的机制化盯人（2026-10-08 内置）

**为什么需要**：派单之后靠"口头盯着"必然漏 —— 盯人不可复现、会忘、会漏方向。
本机制把"盯人"固化成**台账 + 三轴判据 + 自动动作**，成为套件的一部分（不是临时 cron）。

### 心智模型
```
派单那一刻 → 写台账（谁·目标·主线·交付判据·可写区·禁区）
     ↓
每 N 分钟（默认 5）→ 三轴巡查
     ① 进度轴：它最近有没有活动（各分支自己的证据源）
     ② 方向轴：它在动的，是不是它的活（可写区命中 / 禁区被写即偏离）
     ③ 红线轴：送审产物 md5 有没有被动（对台账 baseline）
     ↓
偏离 → 自动督促（走该分支 send，无需请示）
停摆 → 【双条件】产物静默 + 会话也查不到活动，才催办（连续两轮确认）
       · 产物静默但会话 RPC RUNNING / 近 5 分钟有活动 / 步数在涨 ⇒ 长任务正常静默，不打扰
       · 督促后复查会话仍活跃 ⇒ 如实记入 state.false_positives 并撤销去重键
全绿 → 静默（一字不发）
     ↓
需要时出小结（digest：进展图 + 剩余 + 需调整项）
```

### 命令
```bash
P=~/.agents/skills/agent-bridge/scripts/patrol.py
python3 $P init                      # 建台账（自动带上送审产物 md5 基线）
python3 $P add --id <单号> --branch <分支> --agent <名> \
      --goal "<它要干什么>" --mainline "<主线，防忘初心>" \
      --deliver "<交付物>" --writes "<可写区 glob>" --forbidden "<禁区 glob>"
python3 $P status                    # 只读盘点
python3 $P tick                      # 跑一轮（cron 用；全绿静默）
python3 $P tick --verbose            # 人看
python3 $P digest                    # 阶段小结（进展图+剩余+需调整）
python3 $P mark --id <单号> --status delivered
python3 $P selftest                  # 双条件停摆/误报自检（临时目录，零真实消息）
```

### 双条件停摆判定（2026-10-19 根治误报）
产物静默只是【文件轴】证据。长任务（如全量重建索引）可能几十分钟不落中间产物，
但会话仍在跑 —— 只看产物必然误督促。现在产物静默达 `STALL_MIN` 后先走【会话轴】只读探测：
```
分支桥 probe（单行 JSON，不推进 progress 基线）
antigravity   antigravity_bridge.py probe <session>        RPC status + sqlite steps + db mtime
qoder-cn      qoder_cn_bridge.py probe --session <id>      jsonl size/mtime
trae-cn       trae_cn_bridge.py probe                      db / db-wal / snapshot mtime
```
判活条件（任一）：idle ≤ `LIVE_WINDOW_MIN`(5) / RPC `RUNNING` 且 idle ≤ 30 分钟 /
跨 tick `steps` 增长。probe 可用时**不再**用 agent 级文件活动兜底（防同 agent 其它单带热造假活）；
无 probe 能力的分支保持原产物静默判定不变。督促后强制复查一次，活跃即记
`state.false_positives`（含证据、原督促理由）并撤销 `stall:<agent>` 键，避免误报一次永久挡住下次真停摆。
原始误报案例：SEARCH-FIX（antigravity，全量重建索引，17:01 被判静默 49 分钟；实测 RPC RUNNING、步数 +848）。

### 分支活动源（进度轴的真凭据，不靠"进程在不在"）
```
trae-cn          Library/Application Support/TRAE SOLO CN/logs/*/window*/renderer.log
antigravity      ~/.gemini/antigravity/conversations/*.db      （桌面 APP，与 IDE 数据目录不同）
antigravity-ide  ~/.gemini/antigravity-ide/conversations/*.db
zcode            ~/.zcode/cli/rollout/*.jsonl
workbuddy        ~/.workbuddy/projects/*/*.jsonl   （agent 真干活的落盘）
codex            ~/.codex/sessions/*/*/*/rollout-*.jsonl
qoder-cn         ~/.qoder-cn/projects/*/*.jsonl
opencode         ~/.local/share/opencode/...
```
新增分支时在 `ACTIVITY` 表里加一行即可（**探活验身份，模式不要写窄**）。

### 铁律（沉淀的血泪）
```
· 判"停摆"必须有界观察 + 连续两轮确认 —— 一次采样就把"在思考"判死是误报之源
· 判"偏离"不能只看"在不在动" —— 在动≠做对（可能在改产物/在做别人的活）
· 同一偏差【只督促一次】（state.nudged 留痕）—— 反复催是刷屏，不是尽责
· 督促文案必须带【主线任务】原文 —— 这才是"防忘初心"的着力点
· 全绿静默 —— 巡检的价值在异常暴露，不在天天报平安
· 台账是真相基准：不写台账的派单 = 无法巡查 = 必然漏
· 判"交付"要看【新产物】不看【存在】—— 交付物若登记前就有、本轮未改，不得据此判 ✅交
  （否则任务方一停摆，活动轴变红的同时被自动发一张"合格证"，是最危险的一类假绿）
· 同一事实跨命令必须【同一口径】—— status / digest / 大报 对"已交"的判定须一致，
  不许一个显示 🔴停摆、另一个显示 ✅已交（口径分裂 = 比不报更坏的误导）
· 台账判据必须与【任务授权】逐字对齐 —— 任务是「改造/反哺/二次开发某目录」的，该目录
  【不得】写进 forbidden；否则每做一次合法动作都报假偏离，还连带误发督促冤枉执行方。
  （2026-10-15 实证：用户 授权"发现问题后解决问题、通过项目反哺技能"，台账却把技能目录
   设成禁区 ⇒ 每次反哺必报"禁区文件被写"，触发一次错误的自动督促）
· deliverables 必须写【真实路径 glob】，不许写描述性文字 —— "六步产物文件（…）"这类写法
  让交付轴完全失明：任务 10:00 就交完，台账还挂 running、巡查一直空转空报
· 以上两条已固化进 `patrol.py doctor` 的【③b 判据自洽性】自检（禁区∩可写区重叠 / 交付物非路径
  均报 ✗；正负样本自测已过）—— 派单后跑一次 doctor，判据不自洽当场暴露，别等它误报才查
· 判「偏离」前后必须读【任务授权原文】（派单消息 / 台账 goal+mainline），再看命中
  —— 授权内的动作不是偏离；只凭 glob 命中就报警 = 判据不严 = 噪声源
```

### 运行形态：**桥自带的常驻服务**（不是 cron！）

```
❌ 错：挂到 协调席 cron 上当"外部定时器" —— 与任务无关、永远在跑、冗长垃圾
✅ 对：巡查是 Bridge 套件自带的一个【有生命周期的常驻服务】

   · 随派单启动：patrol.py start（间隔取自台账 interval_min，默认 10 分钟）
   · 自己 loop：每 interval 分钟 tick 一次（不依赖任何外部调度器）
   · 全员交付 ⇒ 自动退出（不留常驻垃圾）；台账清空 ⇒ 也退出
   · 由桥自己管理：start / stop / running
   · 【事件】直达飞书：走 webhook 订阅 agent-patrol（HMAC 签名）⇒ 唤醒 agent 做独立核验
   · 【例行播报】走 webhook 订阅 agent-patrol-feed（deliver-only·零 LLM 直投）—— 见下「播报分流」
```

### 播报分流（双通道 · 2026-10-08 落地 · 由"待 用户 裁决"转为已实施）

```
铁律（monitoring-alert-hygiene §一）：一次 agent 唤醒 = 一个完整回合 = 真花钱。
播报要【按类型分流】，而不是一刀切静默：

  例行播报（用户要按频次收到，但无需推理）
    小报 · 大报 · 全线收工终局 · 台账空退出
      ⇒ _push_feed() → 路由 agent-patrol-feed（deliver-only·零 LLM 直投飞书）

  事件（需要独立核验 / 需人处置）—— ★ 2026-10-15 起走【用户身份进主对话】
    交付即报 · 偏离/停摆/红线告警 · 巡查动作（督促）
      ⇒ _push() → _push_user()（首选：lark-cli --as user 发进主对话，唤醒主会话）
                  失败才回退 agent-patrol webhook

  ❌ 反模式 A：所有 _push 都打 agent-patrol ⇒ 每 5–10 分钟烧一个 agent 回合，且被下游当"告警"唤醒。
  ❌ 反模式 B：为省钱把例行小报/大报直接静默掉 ⇒ 把用户明确要的需求消掉（实测被用户当场发现"收不到小报"）。
  ✅ 正解 = 分类到【不同通道】：消息照到、模型不醒。

新建 deliver-only 路由（一行）：
  coordinator webhook subscribe agent-patrol-feed --prompt "{text}" \
    --deliver feishu --deliver-chat-id "<chat>" --deliver-only --description "..."
  （--deliver-only ⇒ 渲染后的 prompt 作为消息体直投，零 LLM；必须配真实 --deliver，不能是 log）

生效：_push_feed 直接 POST 该路由；改 patrol.py 后须 patrol.py stop && start 载入新代码。

### ⚠ 两个已踩过的坑（派单时必看）

**坑1：`--deliver` 必须填【本单会改的文件】，不能沿用上一单的。**
  症状：单号照常派出去、也投递成功，但任务方交完了巡查判不出交付
  ⇒ 台账变 stalled ⇒ 不发交付即报 ⇒ 主会话零感知（用户会问"它交了你为什么不吭声"）。
  实例：R1 单是"改终稿 URL + 给自检器加 C11"，却把 deliver 写成上一单的 patrol.py
  （patrol.py 本单一个字没动）⇒ detect_delivery 盯一个不动的文件 ⇒ 永远判不出。
  自检：派单后跑 `patrol.py status`，确认 deliverables 是本单业务文件而非脚本。

**坑2：`tick` 不做交付检测 —— 别 `stop` daemon 去跑 tick。**
  分工：`daemon` 里才有"① 自动交付检测 → 交付即报"；
        `tick` 只查状态字段 + 活动轴，会判"停摆"并发【误督促】。
  实例：为手动跑 tick 先 `patrol.py stop` ⇒ 发交付即报的入口被停 ⇒ tick 判停摆、误督促执行方
  （对方明明已交完）⇒ 用户什么都没收到。
  正确：只在 daemon 停着时才手动 tick；要它报交付就 `start --keep` 让 daemon 跑。

### ★★ 事件通道的关键一环：以【用户身份】投递到主对话（2026-10-15 实证补）

**问题**（用户连续两轮指出："它收工了你也不吭声"）：
事件走 `agent-patrol` webhook，唤醒的是**独立的 webhook 会话**，
**不是**用户与 协调席 的**主对话** ⇒ 主会话永远不知道有事件。

**网关实证**（2026-10-15 11:51，两条交付即报）：
```
POST /webhooks/agent-patrol → 202 ✓
inbound message: platform=webhook user=agent-patrol     ← 唤醒了 agent
conversation turn: session=20261015_115120_f38016f3     ← 但开在另一个会话
conversation turn: session=20261015_115120_35dcb4c0     ← 甚至两个
⇒ 主对话零感知（用户看不到，协调席 也收不到）
```

**正解（实测成立）** —— 以用户身份发进主对话 ⇒ 网关按【入站消息】处理 ⇒ 主会话被唤醒：
```bash
lark-cli im +messages-send --as user --chat-id <主对话> --text "<事件正文>"
# 判据：lark-cli 回执 message_id == 主会话收到的入站消息 message_id
# 实测 2026-10-15 11:54 → <message-id>，一致 ✓
# 实测 2026-10-15 11:55 → _push_user() 发出的消息成功唤醒主会话 ✓
```
落点：`patrol.py` 的 `_push_user()`（事件首选通道）；`_push()` 先试它、失败回退 webhook。
常量：`LARK_CLI` / `LARK_CHAT`（主对话 chat_id）。
⚠ 前置：`lark-cli auth status` 里 **user 身份**须可用（`defaultAs` 可能是 bot，但 bot 常不可用；
`--as user` 显式指定即可）。
验证铁证（网关日志）：出现 `direct-deliver ... route=agent-patrol-feed`，其后【无 inbound message】；
  反之出现 `inbound message user=agent-patrol` 才是在唤醒 agent。
```

### 落地件
```
scripts/patrol.py           巡查器（三轴 + 督促 + 小结 + 常驻服务）
data/task-ledger.json       台账（派单时写；含 interval_min 默认 10）
data/patrol-state.json      状态（strikes / nudged / history / 运行间隔）
data/patrol.log             服务日志（每轮留痕）
~/.config/agent-bridge/webhook_subscriptions.json 里的 agent-patrol 订阅（事件出站到飞书·唤醒 agent）
                                   + agent-patrol-feed 订阅（例行播报直投·零 LLM，2026-10-08 建）
```

### 标准动作（派单时一条链）
```bash
P=~/.agents/skills/agent-bridge/scripts/patrol.py
python3 $P add --id <单号> --branch <分支> --agent <名> --goal "..." --mainline "..." \
      --deliver "..." --writes "<glob>" --forbidden "<glob>"
python3 $P start                    # 确保常驻巡查在跑（幂等）
# 需要时：
python3 $P running                  # 看服务状态
python3 $P digest                   # 阶段小结
python3 $P stop                     # 手工停（正常情况下它会自己退）
```


---

## 📦 产物归位三段式（2026-10-08 补建 · 此前是空白）

**问题（实测现况）**：此前没有规范 —— WorkBuddy 直接落正式管线、TraeWork 直接改正式源码、
Antigravity 先落 `/tmp` 靠 协调席 手工搬。后果：**未验收的件污染管线 / 合格件躺在临时区没人管 /
归位无记录不可追溯不可回滚。**

### 三段式

```
① 派单期 · 先落临时交付区（staging）
   staging = ~/Downloads/<轮次>/_staging/<单号>/
   派单里硬性写明："新脚本先落 staging，不许直接写正式路径"
   ★ 例外 —— 原地施工：任务本身就是改正式源码的（如引擎判据精修改 lib/*.cjs），
     不适用 staging；但必须交施工记录 + 验收后才算数（并作为"原地归位"登记）

② 验收期 · 交付即报 → 独立核验
   patrol 自动检测交付物落盘 → 立刻推送"交付即报"
   协调席 独立核验（**不认自述**）：正样本复现 ≥2 / 负样本 / 红线 md5 / 真输出

   ★★ 核验方必须【自持基线】—— 执行方重建的基线不算证据
      实测：执行方原基线放在 /tmp 被清掉，它自行"重建基线"再复算，报"全等"。
      这是【自己出题自己判】：基线由它生成，等于没验。
      ⇒ 派单时就该把红线基线【同时存一份在核验方手里】（如 ~/.cache/agent-bridge/scratch/），
        验收时用核验方那一份复算；对不上就以核验方为准。

   ★ 判"产物是否被手工修改"（不看它的话，看盘上痕迹）：
      · 时间戳模式 —— 一次任务的几件产物若落在【同一秒/同一两秒】内
        ⇒ 引擎批量写（正常）；若时间戳散开成几分钟间隔 ⇒ 疑似人工逐个修补
      · 引擎自己的过程记录（如 stage-status.json 的 attempts/state）
        —— attempts=1 且 state=awaiting-review ⇒ 跑一次即产出，无重试无人工干预
   ★ 判"是否真由引擎产出"：看回归报告自带的 executor / dispatchId / engineVersion
     字段是否与本轮派单号、引擎版本对得上（比读它的叙述可靠）。

③ 归位期 · 核验通过才安装（有记录、可回滚）
   python3 patrol.py install --id <单号> --verified            # 归位
   python3 patrol.py install --id <单号> --verified --to <目录> # 临时指定目标
   python3 patrol.py rollback --id <单号>                       # 回滚
   python3 patrol.py staging                                    # 盘点：谁交了没归位

   · 复制不移动（源件留原地 ⇒ 可回滚、可重归）
   · 写 install 记录（src / dst / md5 / ts / by）到台账
   · 未 delivered ⇒ 拦；未显式声明 --verified ⇒ 拦（★ 强制度化"核验后才归位"）
   · 不合格 ⇒ 留在 staging + 回执说明缺什么，不许"先装上再说"
```

### 台账字段（每单携带）
```
staging     临时交付区路径（原地施工写"无，属越位交付"）
install_to  验收合格后的归位目标目录
install     归位记录列表 [{src, dst, md5, ts, by}] —— 空 = 未归位
status      running → delivered → installed
             （delivered 但未 install ⇒ 归位盘点会点名提醒）
```

### 铁律
```
· 派单不写 staging/install_to = 事后无法归位 = 流程缺口（写台账时必填其一）
· 正式路径的门槛是【独立核验通过】，不是"脚本写完了"
· 归位用复制不用移动 —— 源件必须在，否则回滚是空话
· 原地施工也要登记"原地归位"记录 —— 否则审计时看不出它何时进了正式路径
· 媒体/二进制类交付物同样适用（md5 记录更必要）
```

### 「修完源头 → 重跑验证」类派单的判据写法（别把"跑完了"当验收）

修源头和执行是两件事，必须分两单；**第二单（重跑）的判据不是"跑成功"，而是"病灶消失"**：

```
✗ 弱判据：「REGRESSION: PASS / 产物已生成」—— 跑通不代表修复生效
✅ 强判据：把【修复前诊断出的具体病灶】逐条列成必检项，要求重跑后逐条消失
     例：修复前查出「A/B/C 三个人物在小传有档、大纲零出场」
         ⇒ 重跑判据写成「A/B/C 在大纲里的出现次数必须 >0，逐条给出次数」
   + 再加一层：同一判据用【核验方自己跑一遍】复现，不采信执行方的汇总数
```

**为什么**：修源码的人和跑源码的人可能是同一个，它自然会拿"跑通了"当交差。
只有把判据锚定在**修复前的具体症状**上，才能区分「真修好了」与「只是又跑了一遍」。

**同一轮还要挡住三件常见的假绿**：
```
① 旧轮产物红线（用核验方自持的基线复算）—— 证明它没顺手改产物
② 判据脚本全跑（引擎自测 / 对账器 / 各闸门）—— 证明修复没把别的地方弄坏
③ 退出码用重定向取 `$?`，不用 `| tail` —— 管道会把退出码换成 tail 的（永远 0）
④ 易碎时序测试（竞态/等待余量不到 1s）：验收＝连跑 ≥5 次全绿并贴退出码，单次全绿可能是运气；
   修法是把单点断言改成条件等待（轮询到状态再断言），不许只加大 sleep——余量式等待负载一抖就又挂
```


---

## 🧹 软件区资产治理（inventory · 2026-10-08 补建）

**用户的四个必答问题（此前全是空白）**：
```
① 每个脚本有没有接入管线？      → 台账的"状态"列
② 新脚本如何接入管线？          → register --wired + 真被调用 + 跑通验证
③ 已接入的如何健康运行？        → 定期跑 inventory，看孤立/超期
④ 淘汰的垃圾有没有及时清？      → --garbage 列超期孤立项；--retire 移废纸篓
```

### 工具
```bash
I=~/.agents/skills/agent-bridge/scripts/inventory.py
python3 $I                    # 一览表（32 件：谁接管线 / 谁孤立 / 谁超期）
python3 $I --garbage          # 只列疑似垃圾（孤立 > 7 天）
python3 $I --register <脚本> --purpose "..." --owner "..." --wired
python3 $I --retire <脚本>    # 移入废纸篓（不 rm；先查引用，被调度引用则拒绝）
```

### 三层判据（缺一层就假阴性）
```
a) 调度层  cron jobs / webhook 订阅里有没有引用它          ← 最强
b) 引用层  其他脚本/技能文档有没有提到它（含去扩展名匹配）  ← 防"cron 脚本调它"这类漏判
c) 登记层  manifest.json 的人工登记（purpose/owner/wired）  ← 最权威：手工运维脚本也认
```

### 首次普查结果（真实数据，2026-10-08）
```
清点 32 件 → 已接管线 12 · 被引用 11 · 孤立 8（其中 2 件超 7 天）
处置：
  · engine-regression.py → 登记为【阶段⑤回归主入口】= 接回管线 ✓
  · agent-patrol-cron.sh / agent-watch.sh / watch-wb-finish.sh / watch-tchidao.sh
    → 4 件已被取代 ⇒ 移入废纸篓（可恢复）
  · cold-gate.py → 登记（阶段⑤会用）
  · obsidian-link-bridge.py / model-sync.py → 登记为"待确认是否仍在用"（不擅自删）
⇒ 终态：✓ 无超期孤立脚本
```

### 铁律
```
· 交付物【放对目录 ≠ 接回管线】—— 必须"被调用 + 跑通"两条都验
· 派单时就写清三件事：临时区 / 归位目标 / 【接回管线的方式】
· 清理前先查引用；用废纸篓不用 rm；被调度引用的一律拒绝淘汰
· 假阴性最危险：判"孤立"必须三层判据齐上（曾把 journal_monitor.py 误判为孤立，
  实为 journal_monitor_cron.sh 在调 —— 靠"去扩展名匹配"才抓到）
· 定期普查（阶段收尾时跑一次 inventory）—— 资产腐化是渐进的，不查就烂


---

## 🎨 播报符号标志体系（单一真源 · 2026-10-08 立）

**目的**：一眼分辨"这是什么类型的播报"，不必读正文就知道当前进展到哪。

### 符号表（改只改 `patrol.py` 的 `SIG` 常量）
```
🔹 巡查小报    5 分钟 · 谁在跑/谁停/谁交 · ~50 字        （轻 · 高频）
🔷 巡查大报    10 分钟 · 进展/剩余/红线 · ~100 字        （中 · 概览）
🏁 全线收工    全部交付 · 完整进展图（终局汇报）          （重 · 终局）

—— 事件层（随时，语义符号）——
✅ 交付即报    某家刚交付 · 立刻通知
📦 归位完成    验收通过 → 装到正式路径
🔗 接回管线    已被调用 + 跑通验证
⚠️ 偏离告警    它在动，但动的不是它的活
🔴 停摆告警    连续两轮无活动
🚨 红线被破    送审产物被改
⚡ 巡查动作    已自动督促（无需请示）
```

### 设计原则
```
· 形状大小 = 报的粒度：小方块(🔹) < 大菱形(🔷) < 旗帜(🏁)
· 事件类用语义符号：好=✅📦🔗 / 坏=⚠️🔴🚨 / 动作=⚡
· 每条播报【开头必须是符号+中文标签+时间】—— 不允许例外
· 符号定义集中在 SIG 常量，禁止散落在各处硬编码
· 新增播报类型 ⇒ 先加 SIG 条目，再在文案里 tag("<kind>")
```

### 实现
```python
SIG = { "small": ("🔹","巡查小报","…"), "big": ("🔷","巡查大报","…"), … }
def tag(kind, extra=""):
    s, name, _ = SIG[kind]
    return f"{s} {name} · {HH:MM}" + (f" · {extra}" if extra else "")
```
所有出口（小报/大报/终局/交付即报/各类告警）一律走 `tag()` —— 口径单一，改一处全变。


---

## 🚫 播报价值判据（2026-10-08 用户 三次发火后钉死 · 最高优先）

**用户 原话**："他交就交了吗？你为什么一而再再而三的循环去发送？……你的这个巡查机制就是他妈的废物！"
"交过的你就不要去巡查了……现在正在运行的，你重点去巡查它运行的有什么问题？"

### 四条铁律（所有播报出口一律遵守）

```
① 已交付的 → 折叠成计数，绝不逐个复读
   ✗ "TraeWork✅交 · WorkBuddy✅交 · ZCode✅交"（每 5 分钟一模一样 = 复读机）
   ✓ "（4 家已交付，不再复读）"

② 在跑的分支 → 报【实质进展】，不是"还活着"
   ✗ "TraeWork🟢0′"（0 分钟前有心跳 —— 没有信息量）
   ✓ "TraeWork🟢 1 个产出区 · 共 34 件 md · 最后写入 1′前；近5分钟新增 6 件：…"

③ 内容与上次一字不差 → 一字不发（_content_sig 复读机闸门）
   价值 = 变化。没有变化就没有播报的必要。

④ 只有【异常】必须立刻报：停摆 / 偏离 / 红线被破
   这是唯一"宁可误报也不能漏"的类别。
```

### 自检口诀（写播报前问三句）
```
1. 这条和上一条有什么不同？       —— 没不同 ⇒ 别发
2. 收件人看完能多知道什么？       —— 只是"还在跑"⇒ 换成"跑到哪了"
3. 这是在报事实，还是在表演勤快？ —— 表演 ⇒ 别发
```

---

## ⏰ 定时任务卫生（cron 残骸防治 · 2026-10-08）

**用户 原话**："你智能化的去检查，哪些是我没有用的，全部废除……你老是在表演行动，发送一个东西都是废物。"

### 已废除的 16 个废物（2026-10-08 全量审查：28 → 12）
```
❌ 10 × boot-link-scan（一次性开机扫描，早跑完的残骸 —— 每次开机新建一个，堆积成灾）
❌ 2 × boot-notify（同上）
❌ 技能自进化蒸馏（用户 点名取消）
❌ 红色AI微短剧《暗渡》片源监测（8 月 16 日就停了）
❌ WorkBuddy守夜哨 / 项目工作区红线守门（已被 patrol 取代）
```

### 铁律（防再造残骸）
```
· 一次性任务（repeat=1）跑完必须【立刻删除】，不许留 state=completed 的残骸
   —— 尤其是"每次开机新建一个同名任务"的写法，会累积成灾
· 建定时任务前先 list 一遍，同名/同职能的必须先清旧的
· 定期全量审查：list → 逐个判【还在产出价值吗】→ 没用的删
· 判据：过去 30 天它产出的东西，有哪一条真正推动了工作？答不上来 ⇒ 删
```


---

## ⚙️ 巡查生命周期（2026-10-08 根治 · 判据驱动，不靠人喊停）

**用户 原话**："你不是立刻停，你是检查我们这个巡查机制，从根本上解决这个问题……
你从根本上让这个技能更加好用、循环好用、稳定好用，以后不要重蹈覆辙。"

### 生死规则（写死在 `lifecycle_decision()`，由台账状态驱动）

```
自动起：登记了 running 任务 ⇒ 该跑（"run"）
自动退：全部落定 / 台账空     ⇒ 该停（"stop"）—— 推一次 🏁 收工汇报后退出
一字不发：内容与上次一字不差   ⇒ 不发（_content_sig 复读机闸门）
```

### 六条根因（2026-10-08 全量修复记录 —— 别再犯）

```
① 判据 bug：交付物齐了也判不出交付
   根因：活动源 trae-cn/renderer.log 是【应用级心跳】（MCPOauth/ModelService 后台恒热）
        ⇒ "已静 3 分钟"永远不成立 ⇒ 台账永远 running ⇒ 永不退出 ⇒ 每 5 分钟空报
   修复：交付物含【报告类终件】（REGRESSION/report/施工记录/总结/收尾/验收）
        ⇒ 一落即判交付，不再依赖活动轴

② 活动源不可信（新概念 SOURCE_TRUST）
   铁律：判活必须用【只有真干活才写】的专属信号。
        应用级日志（恒热心跳）、自指日志（含自己的 patrol.log）一律【不得用于判活】。
   已标注不可信：trae-cn（renderer.log 恒热）/ coordinator-local（含 patrol.log 自指）

③ 生命周期无闭环 ⇒ 补 lifecycle_decision()：由台账状态驱动起/停

④ 无僵尸兜底 ⇒ 每轮自查 lifecycle_decision，全部落定即自动收工退出

⑤ doctor 查不出"活动源不可信" ⇒ 已加 ②b 自检项

⑥ 报的内容是废物 ⇒ 见「播报价值判据」四条铁律
```

### 自测清单（改完巡查必跑）

```bash
python3 patrol.py doctor        # 应全绿：活动源/督促通道/CLI 完整性/sleep 守卫/红线基线
python3 patrol.py status        # 台账口径一致（不出现 status 与大报打架）
# 生命周期：伪造全员落定 → lifecycle_decision 应返回 ("stop", …)
# 复读机：同一内容算两次 _content_sig → 必须相等
# 空转：起服务后 ps 看 %CPU，必须 ≈ 0（不是热循环）
```


---

## ★ 派单唯一入口：`patrol.py dispatch`（2026-10-15 立· BRIDGE-BUNDLE-20261015-01）

**用户 原话：「凡是派单，我们就把自动巡航去架起来。它们是完美捆绑在一起的。」**

### 为什么有这条命令（事故驱动，非设计洁癖）

2026-10-15：协调席 10:45 投递返修单→ 10:53 交付完成 → **11:16 用户问"它是不是收工了"才发现**，
中间 23 分钟无任何机制在盯。根因不是"忘了看"，而是**结构缺陷**：

```
旧结构：branches/*/ 的 send/deliver  ←→  patrol.py daemon
          （投递路径）完全不碰台账        （生命周期由台账状态驱动）
                    ↓ 两套互不知道的系统
          全靠人记得"投递完还要去登记 + 起巡航"
```

`lifecycle_decision` 的判据是"台账里有 running 才跑"——没登记新单，即使巡航在跑也会立刻退出。
同类问题此前已两次（`deliver-probe-cron.sh` 半小时唠叨一次、daemon 无条件唤醒 agent）。
**第三次出现 ⇒ 在结构上根治，不再记教训。**

### 用法（以后正式派单就敲这一条）

```bash
python3 scripts/patrol.py dispatch \
  --id <单号> --branch <分支> --goal <目标> \
  --text <投递正文> --deliver <交付物路径> \
  [--session <会话id>] [--writes <可写区>] [--forbidden <禁区>] \
  [--marker-dir <完工标记目录>] [--interval <分钟>]
```

调用它必然同时发生五件事，**缺一即失败、不允许静默半成功**：

| 步 | 动作 | 自检方式（不认脚本自报） |
|---|---|---|
| ① 登记台账 | status=running· goal/mainline/deliver/writes/forbidden/**session** | 回读台账确认在册且状态对 |
| ①.5 盯梢契约 | 写 `auto-cruise/state/watches.json`：task/branch/session/**marker_dir**/期望文件名。目录按 `--marker-dir` > `--deliver/--writes/--install-to/--mainline` 最近 `markers/` 推导；推导不到落 `pending` | 契约登记失败 ⇒ 退出码 6，拒绝投递 |
| ② 确保巡航 | 幂等起daemon；已在跑则不重复起 | `os.kill(pid,0)` 探进程 |
| ③ 投递分支 | 走该分支既有通道（`SEND_TEMPLATE`），**不回退 CLI**；正文自动附完工要求（目录取自契约） | 通道 rc=0；CDP 类自动回填 sessionId |
| ④ 事后自检 | 四项独立复核（台账/巡航/投递/契约），任一不过即退出码 4 | 重新读台账 + 重新探进程 + 查契约 |

### 退出码（分层是为了让调用方知道该重试还是该报警）

| 码 | 含义 | 调用方动作 |
|:--:|---|---|
| 0 | 四步全成 | 无需动作 |
| 1 | **投递失败** | 任务没出去 ⇒ 立即手工补投 |
| 2 | 巡航未起 | 单已登记但无人盯 ⇒ 补 `patrol.py start` |
| 3 | 台账未写 | 巡航会立即退出 ⇒ 补 `patrol.py add` |
| 4 | 自检未通过 | 状态不明 ⇒ 查台账与进程 |
| 5 | 参数错误（分支无通道 / 缺注册表层） | 改用 `SEND_TEMPLATE` 里的分支；装回 `auto-cruise/bin/watch_registry.py` |
| 6 | **盯梢契约未登记** | 任务未投递；修好注册表（权限/锁）后重跑 dispatch |

### ⚠️ 硬规则

1. **正式派单一律走 `dispatch`。** 直接调 `branches/*/的 send/deliver` 或 `patrol.py add`
   **仅限调试**——那条路不登记台账、不架巡航，就是今天这个坑。
2. **台账必须存 sessionId + 分支名**，否则巡航定位不到该盯哪个会话。
   `dispatch` 会从通道回传的 `activeSessionId` 自动回填；通道不回传时须显式传 `--session`。
3. **`dispatch` 幂等**：同单号重复派不产生重复台账、不重复起巡航（已实测：派2 次 = 台账 1 条 + pid 不变）。
4. **不回退 CLI**（`codebuddy -p` 之类）——那会绕过 App 通道，且不受桥管控。
5. **★ `--deliver` 只能是可解析路径/glob**（2026-10-15 A1 加）：
   必须是绝对路径或 `~` 开头，且**至少命中一个已存在文件**。
   描述性文字（如"入口（patrol.py 或 scripts/dispatch.py）+ 修复"）会被 `dispatch` **当场拒绝**（退出码 5），
   `doctor` ③b 也会标为`【交付轴失明】`。
   **原因**：deliverables 被 `detect_delivery` 当 glob 用，解析不了就永远判不出交付
   ⇒ 永不触发交付即报 ⇒ 巡查还会因"全员落定"提前下班 ⇒ **派出去就失明**。
   描述性说明请放 `--mainline` / `--text`，**不要放 `--deliver`**。

   > 旧判据是 `if "/" not in d` —— 等于没有判据：
   > 描述里含 `/`（来自 "scripts/dispatch.py"）就判过 ⇒ **假绿**。
   > 新判据：① `isabs(expanduser(d))` ② `glob` 预跑至少命中一个，缺一即不可解析。

6. **★ 完工标记目录以盯梢契约为准（2026-10-19 · AUTO-CRUISE-SMART-WATCH）**
   `dispatch` 会按 `--deliver/--writes/--install-to/--mainline` 向上找工程自己的
   `markers/`，并把该目录写进 `watches.json` 契约；找不到则落 `pending`，
   由桥回执正文解析或 `watch_audit.py --repair` 补登。
   工程目录与交付目录分居两处（如交付在 `~/Downloads`、标记在 `~/arjudge/markers`）时，
   **显式传 `--marker-dir /abs/markers`**，不要让系统猜。
   查当前在册目录/契约：`python3 ~/.config/agent-bridge/skills/auto-cruise/bin/watch_registry.py list`。

### 自查命令

```bash
python3 scripts/patrol.py doctor      # 通道/CLI 完整性等，应全绿
python3 scripts/patrol.py running     # 巡航是否在跑
python3 scripts/patrol.py status      # 台账口径
```

---

## ⛔ 派单正文必备尾部：完工硬性要求（模板措辞 · 2026-10-15 立）

> **为什么单独立节**：系统有【两个派单入口】，该块一度只加在其中一个
> （`auto-cruise/bin/dispatch.sh`），而实际派单走的是**另一个**
> （`patrol.py _dispatch_send`）⇒ 执行方从没被告知要写标记
> ⇒ 声明式唤醒（A 套 done_watcher）全哑；只剩巡查轮询（B 套）能响。
> **现在两边都自动追加**；协调席 手写派单时**也要带上** ⇒ 三重保险。
> 措辞比脚本版更重 —— 文字能解释"为什么"，脚本只能写"必须"。

**派单正文末尾一律附上这段（ID 换成实际单号）**：

```markdown
---

## ⛔ 完工硬性要求（不写标记 = 视为未交付）

★ 这不是"建议"，是**验收判据的一部分**。

任务完成后，必须在【盯梢契约登记的 `marker_dir`】写一个文件：
`<marker_dir>/<你的任务ID>.done.json`

> 目录从哪来：`python3 ~/.config/agent-bridge/skills/auto-cruise/bin/watch_registry.py list`
> 查 `contracts[]` 里本单的 `marker_dir`。`patrol.py dispatch` 会自动把正确目录
> 写进正文与注册表；手写派单时以契约目录为准，**不要一律写死 legacy `state/markers/`**。
> 若契约仍是 `pending`，先补登记目录，再让执行方写标记。

内容（严格照抄格式，把 ID 换成你自己的）：
{"task_id": "<你的任务ID>", "status": "done", "round": 1,
 "completedAt": "<ISO8601时间，例 2026-10-15T14:30:00+08:00>",
 "summary": "一句话说清你交付了什么", "artifacts": ["产物绝对路径1", "产物绝对路径2"]}

**为什么必须写（不是形式主义）**：
- 系统靠这个文件知道"你做完了"，从而触发质检收口与后续流程
- **没写 = 系统不知道你做完了** ⇒ 你一定不会被验收 ⇒ 等于白干
- 产物落盘 ≠ 交付完成；**落盘 + 写标记 = 交付完成**

**写完自查**（两条都过才算交付）：
1. `ls -la <marker_dir>/<你的任务ID>.done.json` → 文件在
2. `artifacts` 里每个路径 `ls` 都能列出 → 不是编的
```

## 📮 派单自包含铁律（2026-10-09 立 · 新会话无记忆）

**用户 原话**："我给他开了一个新对话，然后你给他打进去的也是新对话。
那么他就之前的记录他就不知道，他能够通过你派单去完成我们的之前的任务吗？"

### 根因
```
★ 每个 Agent 的会话可能被新开 ⇒ 【它不知道任何历史背景】。
  派单不能假设"它还记得上一轮"。
  （实证 2026-10-09：TraeWork 新会话收到派单，但我漏写引擎根目录 + cookie 前置
    ⇒ 它一度卡在探索路径；且 cookie 当时不存在，不补就会撞"引擎不可达"。）
```

### 派单必带【自包含六件套】（缺一项就可能卡住）
```
① 目标物绝对路径（引擎根目录 / 工作区 / 脚手架路径）
② 前置条件与自检方法（cookie / 服务端口 / 依赖；附"失效了怎么重取"的命令）
③ 输入源绝对路径（样本 / 输入文件，逐个列）
④ 输出路径（新目录；并写明"不许覆盖哪些旧目录"）
⑤ 硬判据（可验证、可复算；附判据用到的基线文件路径）
⑥ 上一轮改了什么（若本单依赖前序修复，一句话交代 + "本单禁改源码"）
```

### 判据：派单发出前自问三句
```
1. 一个完全没上下文的 Agent，照着这份单能跑通吗？
2. 它需要的前置条件，我替它准备好了吗？（没准备的要写清怎么准备）
3. 它跑完我能独立复核吗？（判据里的基线/路径我留了吗）
```

### 配套动作（发单前必做）
```
· 前置条件代准备：cookie 先替它生成并验证（引擎可达 ok=True 再发单）
· 发完补一条"背景补充"消息（若单子里有遗漏），不要指望它自己猜
· 记基线：把复核要用的基线文件先落盘（如 pre-roundN-baseline.txt）
```
