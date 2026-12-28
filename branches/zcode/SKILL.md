---
name: zcode-bridge
description: ZCode 直连协作：CDP 渲染进程派单（指定项目空间新建/指定对话续聊/草稿只插不发）、读会话、二次回报。免人工转达。
version: 2.0.0
---

# ZCode 桥（通用化实体版）

本体：`~/.agents/skills/agent-bridge/branches/zcode/`（实体目录，与其他分支一致）
脚本：`scripts/zcode_cdp_dispatch.py`（派单）／`scripts/zcode_cdp.py`（CDP 库）／`scripts/zcode-bridge.py`（读会话/续聊）／`scripts/zcode-sentinel.py`（哨兵监控）
通道：CDP 直连 ZCode 渲染进程。端口不写死，解析顺序：环境变量 → 持久化 `~/.zcode-bridge/port.json` → 9230 至 9249 扫描；每候选验归属（页面 URL 含 `ZCode.app` 才算自己的，`app://` 是 Electron 通用 scheme 不算），被其他应用占用时自动跳下一端口并持久化。
App 无调试口时 `ensure_app_cdp` 自动优雅退出后带调试端口重启。

## 目标对话配置

- 项目空间：`<PROJECT_SPACE>`（工作区 `<WORKSPACE_PATH>`）
- 对话 id：`<session-id>`

## 五项职能与具体方法

一、在指定项目空间内新建对话（首派）：
`python3 scripts/zcode_cdp_dispatch.py -f <派单文件.md> -p "<PROJECT_SPACE>"`
脚本自动：ensure CDP → new_task → pick_project 切空间 → 注入正文 → Enter 或点发送键。
送达判据：composer 排空＋新会话落盘回读（`tasks-index.sqlite` 最新行 workspace 或 title 命中，或 read 读到工具调用）。退出码 0 只证明发出，不证明落点，必须回读。
提示：发送键 disabled 表示模型未选，正文会留在 composer。脚本已检测并报错留草稿；选好模型后手动按 Enter，或重跑脚本。

二、指定对话派单（续聊）：
`python3 scripts/zcode-bridge.py send -s <对话id> -f <正文文件.md>`
邮箱投递＋CDP 唤醒；送达判据：read 回读到新回合。

三、读取对话：
`python3 scripts/zcode-bridge.py read -s <对话id> -n <条数>`（最近模型调用与工具）
`python3 scripts/zcode-bridge.py sessions`（会话列表；v4 新会话以 `tasks-index.sqlite` 为准：
`sqlite3 "file:$HOME/.zcode/v2/tasks-index.sqlite?mode=ro" "SELECT task_id,workspace_path,title,task_status,model FROM tasks ORDER BY updated_at DESC LIMIT 3;"`）

四、起草只插不发（可选）：
`python3 scripts/zcode_cdp_dispatch.py -f <文件.md> -p "<PROJECT_SPACE>" --draft`
正文插入 composer 不发送，由使用者选模型后手动 Enter。

五、二次回报（按主 SKILL 回报目的地菜单选定项，默认中控站 `muse_bridge.py`；派单指定飞书时跑下例）：
`~/.npm-global/bin/lark-cli im +messages-send --as user --chat-id <FEISHU_CHAT_ID> --text "<抬头三件套＋正文>"`
抬头：【汇报方】<你的席位名>｜【汇报时间】date 实测｜【汇报事项】<任务名>。

## 已修缺陷

1. CDP 默认端口防撞：改用动态扫描与持久化 `~/.zcode-bridge/port.json`。
2. `ensure_app_cdp` 主进程查找：改 `pgrep -x ZCode` 找主进程并结束主 pid，避免只命中 Helper。
3. 模型未选时发送键 disabled：脚本预检发送键状态并明确报错，新增 `--draft` 只插不发。

## 核验要点

| 步 | 职能 | 判据 |
|---|---|---|
| 一 | 指定空间新建 | `cdp_dispatch -p <PROJECT_SPACE>`，新会话 workspace 命中 |
| 二 | 指定对话派单 | 正文注入并排空，目标会话回读命中 |
| 三 | 读取对话 | `read` 或 `tasks-index.sqlite` 可见最新事件 |
| 四 | 草稿只插不发 | `--draft` 插入后不发送，字数与正文一致 |
| 五 | 二次回报 | 按派单选定目的地实际收到回报 |

## 使用提醒

`zcode-bridge.py send` 在新版本仅入邮箱不自动唤醒前台对话，真派单优先使用 `scripts/zcode_cdp_dispatch.py -f <派单文件> -p <PROJECT_SPACE>`；App 无调试口先带口重启，composer 排空且回读命中才算送达。

> 回报口径：目的地从主 SKILL 回报目的地菜单选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方、汇报时间、汇报事项三件套，命令以派单原文为准。
