# WorkBuddy 会话 JSONL 解析（读盘真源）

WorkBuddy 的会话真源在 `~/.workbuddy/projects/<路径编码工作区>/<会话uuid>.jsonl`，读盘与 App/CDP 状态无关。要提取「最后一次收尾回复」转投给下游智能体时，按以下 schema 解析。

## 行类型（type 字段）

| type | 含义 |
|---|---|
| `session-meta` / `ai-title` | 会话元数据（取首个即得 cwd/标题） |
| `user` | 用户输入（`content` 为文本） |
| `message`（`role:"assistant"`） | assistant 回复；正文在 `content[].text`，子项 `type:"output_text"` |
| `function_call` / `function_call_result` | 工具调用与结果（占绝大多数行，成对出现） |
| `file-history-snapshot` | 文件快照标记 |
| `reasoning` | 思考流 |

## 提取收尾回复的固定套路

1. **别按 `type=="assistant"` 过滤**——assistant 行的 type 是 `message`、`role` 才是 `assistant`；按 role 过滤。
2. **正文子项的 type 是 `output_text` 不是 `text`**——`content` 为 list，取 `x['text']` 且 `x.get('type') in ('output_text','text')`。
3. **过滤打断行**：被用户打断的半截回复正文是 `Interrupted by user`，按前缀剔除再取最后一条。
4. **最后几行常是 function_call/result**——那只说明它还在干活，不代表已收尾；真正的收尾回复是最后一条 `status=="completed"` 的 message。
5. `cwd` 在会话目录的 `state.json`（或行内 `cwd`/`_meta` 字段）；单文件可达十几 MB，流式逐行读，别整读。

## 投递闭环判据

拿到收尾回复后转投下游（如 Kimi Code）用对应 branch 的 deliver 通道；判据永远是下游 wire.jsonl 出现新回复正文，不信投递退出码。消息组装：自包含头部（上下文＋行动指引）＋ 原文全文 ＋ 出处脚注，原文零删改。
