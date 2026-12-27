---
name: agent-bridge-branch-building
description: Use when 给新 Agent 建桥接分支：先找本地 gateway/CLI，再退 CDP，五步验收算通。
tags: [agent-bridge, 桥接, 验收]
related_skills: [kiro-crew, claude-code, agent-bridge/branches/gemini-web]
---

# 给新 Agent 建桥（分支构建方法论）

给一个还没接过桥的 Agent（新 App、新 Web 端、新 CLI）建通道时，按本流程走。目标是**五步验收全绿**，不是「能发一条消息」。

## 一、先勘探，别急着开 CDP

按代价从低到高探，命中即停：

```
1) <app-cli> --help                  # 有没有 gateway / token / status / run 子命令
2) ls ~/Library/Logs/<app>/          # gateway-launch.log 常直接写着端口
3) curl 127.0.0.1:<port>/api/health  # 200 + {"ok":true} 就是活网关
4) 数据家：~/Library/Application Support/<app>/、~/.<app>/、日志里写的 data-home
```

**很多 Electron 桌面 Agent 自带本地 HTTP gateway**（内部给自家仪表盘用）。找到它就等于拿到了读写全通道：新建、发消息、读历史全有端点，比维护 `--remote-debugging-port` 稳得多——CDP 会被 App 重启、端口占用、页面结构改版反复弄断，HTTP 接口不会。

真实例：Kiro Crew 的 `kirocrew token` 直接打印带签名的仪表盘 URL，`/api/chat` 发、`/api/sessions/dashboard_<slot>` 读。整套桥不到 150 行，零 CDP。

## 二、认证与实体名先实测，别照搬经验

- **认证形态要试**：`Authorization: Bearer <t>` 返 403 而 `?token=<t>` 返 200 ⇒ 只认后者。token 一般有效期短，**每次调用现取，禁缓存**。
- **实体名不可猜**：新建会话时通常要指定 agent/member 名。猜错（或干脆不传）会被绑到一个不可用的默认成员，之后每条消息都报 `Bot '<x>' is unavailable`，整条会话废掉只能重建。先 `GET /api/agents` 或读配置文件拿真实名字。
- **会话 key 与读取路径常不同形**：列表给 `chat-3-1796512144`，读却是 `dashboard_chat-3-…`。桥里做一层归一化，别让调用方记两种写法。

## 三、桥的形态（照这个骨架写）

```
status   环境判活＋会话数（先 status 再干活，端口不在就先报）
slots    会话清单（key / agent / messages / title）
new      "正文"        → 新建并返回 slot
send     <slot> "正文" → 定向投递（等回复再返回）
read     <slot> [N]    → 回读最近 N 条
selftest 只读自检（不发送、不导航）
```

约定：发送接口返回 SSE 时，认最后一条 `type=assistant` 作回复、`type=error` 一律按失败抛；长文走「短指令 + 绝对路径」（多数注入链路有 1–2k 字上限，超了会静默丢字）。

## 四、五步验收（2026-12-28 Owner 定版：第一项补删除对话，第四项起草可选，必验项缺一即未验收）

| 步 | 做什么 | 判据 |
|---|---|---|
| 1 新建、删除 | 指定项目空间内开干净新会话；删除对话含指定对话删除 | 拿到 key 且能回一句话；删后回读确认不在列表 |
| 2 指定派单 | 投进**指定的那一条** | 目标会话落盘出现派单原文，随后同回合有回复 |
| 3 读取 | 回读正文 | 能看到用户消息＋工具调用＋助手回复全文 |
| 4 起草只插不发（可选） | 草稿进输入框不发送 | 能读回、能清空，消息数不增 |
| 5 回报飞书/Muse 指定对话 | 让**该 Agent 自己**跑 lark-cli 或 muse_bridge.py | 飞书收到消息 message_id 一致，或回报实际到达派单所在 Muse 对话 |

第 5 步是关键：桥能发不等于能用——要让被接的 Agent 自己有能力回飞书，它才是「席位」而不是「聊天窗口」。

## 五、坑

- **不要把「点击成功／exit 0／它说发了」当送达**：只认回读落盘与 message_id。
- **不要在 CDP 端口上开机就把 IPC 桥拆了重建**：先在原桥上加一个 `gateway` 后端，验通了再切，避免回退路径消失。
- **不要用界面自动化代替接口**：AX 对 WebView 输入框会回假成功（文字根本没进去），这类假绿最贵。
- **一单一人一树**：建桥本身可以改仓（新分支目录），但别和施工线共用同一棵树。
- **建桥必查 steer／引导语义**（2026-12-11 血证）：Kiro Crew 默认 `POST /api/chat` 在会话在跑时排队，等整轮结束；源码有 `steer` 字段，传 `true` 才插进当前轮（实测 4.5s vs 数分钟）。凡目标产品有「引导／插话」能力，桥必须默认用它，否则派单看起来永远像没送到。

## 六、验收后要做的两件事

1. 分支目录落 `SKILL.md`：命令清单 + 五步验收证据 + 坑（照 kiro-crew 的写法）。
2. 在 agent-bridge 总纲的分支清单里登记「✅ 五步全绿」与证据（message_id、日期），不只口头说通。
