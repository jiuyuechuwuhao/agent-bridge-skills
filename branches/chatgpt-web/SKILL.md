---
name: chatgpt-web
description: 给 ChatGPT 网页版派单与回读：专用 Chrome 实例，CDP 9336。
---

# chatgpt-web · ChatGPT 网页派单通道

## 何时用
- 要给 ChatGPT 网页版派单（轻量外审/查询席：免费版上下文 27K，大活不派）。
- 用户 指定某一个 ChatGPT 对话线程时（默认回到原线程，不新开）。

## 通道事实
1. **专用 Chrome 实例 + CDP 9336**（2026-12-26 建，照 gemini-web 转化）：
   - profile：通用版占位 `<CHATGPT_PROFILE>`，本地实际值见 `local-config.md` 并由桥脚本默认读取，禁止手写 user-data-dir 路径拉起，防开到无登录态的新 profile；端口 `9336`（`CHATGPT_CDP_PORT` 可覆盖）。
   - 与日常 Dia/Chrome 完全隔离，不污染、不抢页面；端口冲突换本分支端口，绝不杀其他 Chrome。
   - 拉起（已在跑就别重复开，统一走桥脚本 launch，它按本地配置选带登录态的 profile）：
     ```bash
     python3 ~/.agents/skills/agent-bridge/branches/chatgpt-web/chatgpt_web_bridge.py launch
     ```
2. **登录须 用户 手动**：专用窗口首次打开由 用户 本人登录（密码/验证码桥不碰），登录态存 profile 长期保持。Cloudflare/Turnstile 弹验证时同样叫 用户 点。
3. **原生 MCP 默认在位（与 gemini-web 的关键区别，2026-12-26 用户 指出）**：OmniBridge MCP 是原生装进该 ChatGPT 账号的连接器，默认具备本地手能力——不像 Gemini Web 每单必须带 `@Gembridge` 芯片挂载、不挂就 NO_LOCAL_TOOL。派单正文不用带工具芯片、不用记忆自持令，新对话开局即有本地手。权限已设 Allow all，调用不弹窗。
   - 边界：工具在位不等于模型必调。是否主动调工具仍看任务表述，派单写明「用 OmniBridge 读/写 <具体路径>」更稳，不要只写「看看本地文件」让它猜。

## 固定用法（照抄，不要自创）
```bash
B=~/.agents/skills/agent-bridge/branches/chatgpt-web/chatgpt_web_bridge.py

python3 $B status               # 端口/页面/登录态/编辑器，先 status 再干活
python3 $B attach <会话片段>     # 切到已有指定对话（派单先 attach，禁新开）
python3 $B send  /path/to/brief.md   # 插入并发送，带回读断言
python3 $B insert /path/to/brief.md  # 只插入不发送（草稿）
python3 $B read 3               # 读最后 3 条助手回复
python3 $B text                 # 读正文末尾 2000 字
python3 $B open                 # 新开对话（仅 用户 明确要新话题时）
```

## 五项职能（ChatGPT 特有设计，不照抄 Gemini）
| 职能 | 操作方法 | 判据 | ChatGPT 注意事项 |
|---|---|---|---|
| 一、新建对话 | open 开 chatgpt.com 首页，send 文件发首句即建会话，URL 变 /c/<ID> | 新 /c/ ID + 回复回读 | ChatGPT 有 Project（侧栏项目），但免费席 27K 上下文、定位轻量查询，默认不进 Project、不挂项目文件；用户 指定项目时才进对应 Project 新建。无 Gemini 的芯片挂载，工具靠已装 OmniBridge MCP |
| 二、指定对话派单 | attach <会话ID>（标签在则切前台，不在则现有页导航 /c/<ID>，不新开标签）后 send 文件 | 桥打印 SUBMITTED+DELIVERED，回读 URL 同 ID 且正文含派单文字 | 派单正文要短（27K）；长材料让它用 OmniBridge 分段读本地文件，不要整段贴进对话 |
| 三、读取具体对话 | attach <ID> 后 read [N] 读最后 N 条助手回复，text 读正文末尾 | 回复原文命中 | 新版 DOM 无 data-message-author-role，read 按 ChatGPT 说标记分段（旧选择器优先回退）；改版失效先核 DOM |
| 四、只插不发 | insert 文件 | 编辑器有草稿、msgs 不增；清空 selectAll+delete | 输入框 div.ProseMirror[contenteditable=true]（无 prompt-textarea id，2026-12-26 实测）；草稿留在该对话，send 会先清空再插入 |
| 五、回报 | 派单要求它用 OmniBridge shell_exec 跑 muse_bridge.py send --thread <派单 Muse 对话ID> --text 抬头+结论；或按菜单第 2 项 feishu 工具回报飞书指定对话（派单指定时） | muse_bridge 退出码 0 且目标对话实际收到；飞书只认 message_id。桥读 DOM 是拉取，不算回报通道 | 已装 OmniBridge 且 Allow all，可直接调 shell_exec；回报正文短 |

## 硬规矩
- 发送判据：只认 `SUBMITTED` + `DELIVERED`（回读命中）；`CLICKED`/`ENTER` 不算送达，编辑器仍有正文即失败（exit 2/3），不得报送达。
- 长文本一律写文件再 `send`，不要命令行内联。
- 每次操作前先 `status` 确认 URL 属 chatgpt.com，防串号。
- 免费版上下文 27K：派单正文与回读材料都要短；读大文件让它分段读或只读摘要。

## 选择器（2026-12-26 调研口径，实测为准，改版失效时修这里）
- 输入 `div.ProseMirror[contenteditable=true]`（2026-12-26 实测无 prompt-textarea id，脚本两者都试；focus 后 selectAll+delete+insertText）
- 发送 `#composer-submit-button` / `[data-testid=send-button]`
- 回复：新版 DOM 无 role 属性，按 ChatGPT 说/你说标记分段（旧 role 选择器优先回退）

## 实测状态
- 2026-12-26 建分支并五步验收全绿（用户 手动登录专用 profile 后实测，会话 <conversation-id>）。

| 职能 | 结果 | 证据 |
|---|---|---|
| 新建对话 | ✅ | open+send 回复两个字：收到，新会话 /c/<conversation-id>，回复收到 |
| 指定对话派单 | ✅ | attach <conversation-id> 后 send 再回复两个字：明白，SUBMITTED+DELIVERED，回复明白，msgs 1 到 2 |
| 读对话 | ✅ | read 返回收到/明白，text 正文命中 |
| 只插不发 | ✅ | insert 草稿后编辑器有字、msgs 保持 2，清空后长度 0 |
| 回报+本地手 | ✅ | 用 OmniBridge 读 /tmp/chatgpt_local_test.txt 暗号测试，跑 muse_bridge send 回报 Muse 对话 <thread-id>，退出码 0 |

- 选择器修正（实测）：输入 div.ProseMirror[contenteditable=true]（prompt-textarea id 不存在，脚本两者都试）；发送走 Enter 回退（editor_left=0+回读为准）；回复无 role 属性，按 ChatGPT 说标记分段。
- 登录态存专用 profile，本地实际路径见 local-config.md，长期保持，禁止换新路径重开；Cloudflare/Turnstile 弹验证叫 用户 点，桥不碰密码验证码。
## 免费版上下文与边界
- 免费版上下文 27K：轻量外审/查询席，大活不派。

## 连接器刷新评估与现行流程（2026-01-01）
- 结论：暂不承诺全自动无人值守刷新 ChatGPT MCP 连接器。
- 边界原因：ChatGPT 网页版无公开 CLI 或 REST 接口刷新已装连接器工具清单；Settings 设置弹窗属 React SPA，按钮文案与 DOM 结构易随前端改版变化，且重新刷新可能触发 OAuth 授权确认框或 Cloudflare 验证，按安全纪律不得由脚本代点绕过。
- 现行终端加界面协同流程：
  1. `python3 ~/.agents/skills/agent-bridge/branches/chatgpt-web/chatgpt_web_bridge.py status` 确认专用实例与登录态在线。
  2. `python3 ~/.agents/skills/agent-bridge/branches/chatgpt-web/chatgpt_web_bridge.py attach chatgpt.com` 将专用 Chrome 切到前台。
  3. 手动打开 Settings → Connectors → 选择目标连接器点击 Refresh；若弹出授权或验证框由使用者亲手完成。
  4. 回到终端通过 `chatgpt_web_bridge.py send` 发送一条短自检指令，再用 `read 1` 回读确认新工具数量与调用返回一致。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
