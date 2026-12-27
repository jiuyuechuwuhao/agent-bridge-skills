---
name: agent-bridge-aws-web
description: Agent Bridge 分支 AWS Quick 网页端新账号派单，与 APP 端 aws-quick 分开。
---
# AWS Quick 网页端分支（2026-12-19 建）
- 账号：网页端新账号 my<your-username>@gmail.com，OmniBridge OAuth 已连 42 工具读写始终允许，与 APP 端旧账号不同。
- 对话地址：`https://quick.aws.com/sn/account/<AWS_ACCOUNT_ID>/start/chat`
- 派单：Mac Chrome 打开对话，输入框注入正文发送，回读正文在场才算送达。
- 前提：Mac Chrome 须保持该账号登录；2026-12-19 17:13 实测会话过期跳登录页，须 用户 在 Mac Chrome 重新登录后才能派单。
- 回报：派单写明通道与抬头三件套；它经 OmniBridge feishu_report 或 muse_bridge 回报，按派单给定。
汇报方占位填法：【汇报方】后填你自己的席位名，如 Antigravity、AWS Quick、ChatGPT Web，哪个 Agent 回报就填哪个 Agent 的名字。禁止填 Owner，禁止照抄模板里的示例名，模板不硬编码任一席位名。
- 红线：派单文本禁密钥签名凭据类字眼，触发其内容过滤。
- 实测通过（2026-12-19 17:20）：用户 用 Muse for Chrome 分享已登录标签页，Muse 在输入框发送测试派单，回读在场，Quick 回复通道已通、OmniBridge 42 工具。对话 conversationId=<conversation-id>。派单机制：已登录浏览器标签页注入发送，不走 APP CDP。
- 固定独立实例（2026-12-19 用户 定）：aws-web 始终用独立 Chrome 实例，用户目录 ~/.aws-web-chrome，调试端口 9334，启动脚本 launch.sh；不重启主 Chrome。首次在独立实例登录新账号后保持登录，终端经 CDP 9334 注入派单。
- 终端派单实测通过（2026-12-19 17:29）：deliver.py 经 CDP 9334 注入独立实例输入框发送，Quick 回复终端派单已通。命令：python3 ~/.agents/skills/agent-bridge/branches/aws-web/deliver.py 正文。送达判据回读正文在场。
## 四绿核验（2026-12-19 17:32）
- 启动固定实例：launch.sh 独立目录与 9334 端口，实测窗口与 CDP 响应
- 终端派单：deliver.py 注入发送，回读在场，Quick 回复已通
- 读取会话：read.py 读页面尾部，实测命中回复
- 健康探测：health.sh 列页面标题与地址，实测 Quick 对话页
## 五项职能操作方法（2026-12-19 实测）
一、新建对话：python3 ops.py new 点新对话，再 deliver.py 正文发送。网页端无项目空间概念，新对话即新线，首单完整交底。
二、指定对话派单：python3 ops.py goto 对话ID，再 deliver.py 正文。
三、读取对话：python3 read.py。
四、草稿只插不发：python3 ops.py draft 正文，清除 ops.py clear。
五、回报飞书：派单写明 feishu_report 与 chat_id 及抬头三件套，它调用后回 message_id。2026-12-19 实测触发 OmniBridge 授权框，须 用户 在独立实例完成授权后复测。
- 五步全绿（2026-12-19 17:37）：用户 授权后飞书回报已通，抬头三件套在场。
- 长期计划（2026-12-19 用户 定）：AWS Web 使用 OmniBridge 中发现的问题，汇总后派 Antigravity 修复单反哺提升 MCP，Muse 复测。边用边查，不为空测而测。
## 首单交底固定条款
新建对话首单必须写明：你已连接 OmniBridge MCP（42 工具），终端、文件、Obsidian、飞书回报等本机工作一律经 OmniBridge 调用执行，不要说做不到；先回执复述此规矩。例：请用 OmniBridge shell_exec 跑命令、files_read 读文件、feishu_report 回报。
- 通道铁律（2026-12-19 用户 纠正）：AWS Web 副线回报只回 Muse 主对话 muse_bridge，永不推飞书；飞书为菜单第 2 项、派单指定才用。派单禁止交叉任务。
- 两线分清：AWS Web=网页新账号，副线白模导演台，回报 Muse 主对话；AWS APP=桌面旧账号，主线项目工作区核验，回报目的地按派单菜单选定。任务不交接不重复不交叉。

> 配置说明（通用版）：文中端口、profile 路径、会话 ID 均为可配置默认值，部署时按本机实际改配置；回报目的地从主 SKILL「回报目的地菜单」选定，默认中控站；二次回报两检查点必守，开始回报接手即报、结尾回报报结论与产物，每次带汇报方/汇报时间/汇报事项三件套，命令以派单原文为准，本分支回报手段个性不变。
