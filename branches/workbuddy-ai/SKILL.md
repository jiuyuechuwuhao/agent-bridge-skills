---
name: agent-bridge-workbuddy-ai
description: WorkBuddy AI（国际版）分支：读它的动作流、投递派单（不碰它在跑的活）。
version: 0.1.0
author: <your-username>
license: MIT
metadata:
  coordinator:
    tags: [workbuddy-ai, agent-bridge, bridge-branch, dispatch]
    related_skills: [agent-bridge, agent-bridge-workbuddy]
---

# Agent Bridge · 分支：WorkBuddy AI（国际版）

## When to Use（何时用）

- 要投递派单给 **WorkBuddy AI（国际版）**
- 要知道它在不在跑、干到哪了
- 要判断通道是活是断（投递前先 selftest）

> ⚠️ **两个 App 别搞混**：
> - `WorkBuddy.app`（国内版）→ 用分支 `workbuddy`
> - `WorkBuddy AI.app`（**国际版**）→ 用本分支 `workbuddy-ai`

## 通道事实（全部实测）

```
本体      ：/Applications/WorkBuddy AI.app（Electron）
bundleId  ：com.workbuddy.workbuddy-ai
数据目录  ：~/.workbuddy-ai
            ├── sessions/<pid>.json      活跃会话索引
            ├── audit-log/<date>.jsonl   安全审计流
            └── logs/{main,daemon,renderer}.log
调试口    ：9227（★ 必须带参数启动，否则投递通道不可用）
投递机制  ：穿透 React Fiber → Slate Store API → setText() + send()
            （与国内版同源；实测 shell 可用，非 CLI 替手）
```

## 快速开始

```bash
# 0) 带调试口启动（没开就先跑这个；已开则秒返回）
python3 workbuddy_ai_bridge.py launch

# 1) 通道自检（投递前必跑；零 token）
python3 workbuddy_ai_bridge.py selftest

# 2) 状态：在不在跑 / 忙闲 / 活跃会话
python3 workbuddy_ai_bridge.py status

# 3) 读最近动作与产物
python3 workbuddy_ai_bridge.py read
python3 workbuddy_ai_bridge.py progress

# 4) 投递派单（长文本走文件更稳）
python3 workbuddy_ai_bridge.py send -- "$(cat /path/to/dispatch.txt)"

# 5) 只读回读（送达判据）：确认某段文本是否已出现在界面
node workbuddy_deliver.mjs --verify "被投递文本的前 24 字" 9227
```

> `send` 在 CDP 通道下会【自动】做 DOM 只读回读：
> 确认到 ⇒ 退出码 0；未确认 ⇒ 退出码 6（"已发出但未确认"，≠ 没发出去）。

## 🔴 铁律

```
1. ★ 只走 App（CDP 9227 + React Fiber），不回退 CLI：
   codebuddy CLI 会新建独立会话，不能冒充 App 投递成功。
2. ★ 通道不可用（9227 无应答）⇒ 先 launch，再 selftest；
   仍不通 ⇒ 判"通道未就绪"，不判"投递失败"。
3. ★ 送达判据 = 回读（DOM 里真的出现你的消息 / 会话里出现回复），
   不是"投递函数返回 ok"。
4. ★ 不打断它正在跑的那条会话（投递前先 status 看忙闲）。
5. ★ 任何密钥/令牌不打印、不落盘。
```

## 端口与启动（为什么必须带参数）

Electron 的 `--remote-debugging-port` 是**启动参数**，不是配置文件项：
关掉 App 后重新以该参数启动才生效。`launch` 子命令已封装：

```bash
open -a "/Applications/WorkBuddy AI.app" --args --remote-debugging-port=9227
```

## 与国内版分支的差异

| 项 | workbuddy（国内） | workbuddy-ai（国际） |
|---|---|---|
| App | /Applications/WorkBuddy.app | /Applications/WorkBuddy AI.app |
| 数据目录 | ~/.workbuddy | ~/.workbuddy-ai |
| CDP 端口 | 9226 | **9227** |
| 投递机制 | React Fiber → Slate | 同源（复用） |

## 已知坑

- **App 未带参数启动** ⇒ 9227 无应答 ⇒ selftest 报断链。解法：`launch`。
- **多实例复用**：若已有实例在跑，`open --args` 可能不生效。
  解法：先退出 App 再 `launch`。
- **投递返回 ok ≠ 送达**：必须以 DOM 回读确认（见铁律 3）。
- ★ **免费模型会"卡住"，那不是故障（用户 亲述 2026-10-12）**：本分支默认跑 tokenharbor
  免费模型（如 `claude-haiku-5.5:free`），模型侧偶发访问问题会让会话突然停住不动。
  **处置＝原样再投一次「请继续进行」即可恢复**，它就会接着干。
  ⇒ 不要判定为失败、不要因此换执行方、不要重开任务。
  ⇒ "真卡住"的观察窗口：status 显示忙 而 产物/日志长时间零变化（≥10 分钟）。
  ⇒ 同期已知：它还可能中途 `refusal`（拒答一次）——同样重投即可继续。
  ⇒ 它本身很靠谱：会主动纠正派单里的错误、如实自曝"未完成/泛化未验证"。
**📐 直投前置检查（母本④条款）**：目标窗口 bounds.x 为负（副屏）时物理点击/粘贴全部不生效——先 `bash ~/.agents/skills/agent-bridge/scripts/move2main.sh "<App名>"` 挪回主屏再操作。


**派单排队治理·全分支标准条款（2026-11-05 用户 明令，从 workbuddy 分支推广至全部分支）**——①发单前先 read 状态：对方 busy 则攒单不发；②多单必合并：手头有未消费派单时新指令合并为一条增量令（含最新完整优先级排序），禁碎片化连发；③顺序变更必须重申全序；④投递必验证＋挂卡必点发：每次 send 后核验消息真进入会话流；发现派单卡挂在输入区队列（WorkBuddy 为 .conversation-message-queue-item，各 App 类似结构）时用 CDP 定位队列项的第一个按钮（发送）逐张点发并核验队列清零，最后一个按钮通常是删除、禁碰；⑤点发送不中断对方当前轮，消息在本轮结束瞬间注入；⑥挂队 3 张以上＝派单节奏失控，追责派单方。永不留卡给 用户 手点。
## 🔴 监管巡航固定工作流 v4（全分支通用·2026-11-09 用户 钉死·正典详见母本）
**核心铁律·前后夹击**（用户 终版钉死）：desktop 视觉截图看「卡死/模型问题/节点问题」＝前端，终端探针看「心跳/diff/违规」＝后端——终端看不见窗口里的卡片，截图看不见趋势与违规，**两路缺一不可才算看完一个执行方**。
长任务在飞期间**每 15 分钟巡航复查一轮三查，缺一不可**：①**桌面视觉**＝agent-desktop 截图→vision 看（超时/确认卡片悬窗——终端探针看不见窗口里的卡片，结构性盲区必须用眼兜）；②**会话直读**＝读本分支执行方会话文件尾部实质事件→翻译成「它在干什么」人话（任何时刻答得上"它现在在干嘛"）；③**终端探针**＝心跳行数＋工作区 diff＋新提交＋产物 mtime 违规。
**配套铁律**：死寂即异常（心跳 25 分钟无增长＋任务在飞＝报「心跳停滞」，静默≠平安）；卡死多因超时卡片悬窗——点「重试」即复活（重试＝重发最后 user 消息·上下文与工作区保留）；异常两级处置（能自动修的当场修＋补报·需 用户 的即时转呈）；GUI 直投坑＝点击前必 vision 裁剪图精读「输入框文字区」中心，禁按窗口几何比例盲点。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
