# Agent Bridge Skills

[English](./README.md) | [简体中文](./README.zh-CN.md)

![Version](https://img.shields.io/badge/version-v1.0.1-blue)
![Branches](https://img.shields.io/badge/branches-22%20dirs-brightgreen)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Python%203%20%7C%20Node.js-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

**A multi-agent direct coordination toolkit spanning 22 branch directories, built to dispatch tasks into specific conversations, read back replies, and close the loop with configurable reporting.**

---

## Quick Start

1. Clone this repository into your local skills directory:
   ```bash
   git clone <repository-url> ~/.agents/skills/agent-bridge
   ```
2. Configure your local values in `local-config.md` or shell environment variables, such as `AGENT_BRIDGE_FEISHU_CHAT_ID` and browser profile paths. Keep real IDs and credentials out of git.
3. Pick an installed and logged-in agent branch under `branches/<name>/` and read its `SKILL.md`.
4. Run a read-only status check first to confirm the channel is reachable. Example with `claude-code`:
   ```bash
   python3 ~/.agents/skills/agent-bridge/branches/claude-code/claude_code_bridge.py status
   ```
5. Assemble a brief from `examples/dispatch-template.md`, specify your chosen report destination, send the first task, and read back the target conversation to verify delivery.

---

## Optional Companion Tools

Agent Bridge Skills works **standalone** and does not lock you into a required bundle. Two optional companions can extend it when needed:

- **OmniBridge MCP** [optional]: A separate MCP server that gives cloud agents without local tools access to file read/write, shell commands, and local skills on macOS. Install and configure it separately in your MCP client when a cloud seat needs disk execution.
- **Agent Desktop** [optional]: A desktop automation tool that reads the system accessibility tree, exposes structured UI elements, and drives frontend controls as a fallback when CLI or CDP routes are unavailable, while helping inspect desktop window states.

![Agent Bridge Skills Architecture](./assets/architecture.svg)

---

## Flexible Controller Examples

The controller role is flexible and not bound to any single agent. Any active branch can dispatch, coordinate, or verify tasks depending on your setup. Two representative examples:

- **Hermes via Feishu**: Uses Feishu for desktop and mobile coordination with online document, image, and video review. Cloud hosting keeps large files accessible across devices, though streaming media on mobile still uses mobile data.
- **Muse Cloud Console**: Coordinates through a cloud console and mobile app with shared session context and parallel follow-up across multiple agent threads.

---

## Five Core Functions

1. **Create and Delete Conversations in a Target Project Space**: Create clean sessions in the intended workspace or project space; deletion is available on branches whose underlying API or store supports it.
2. **Dispatch to a Specific Conversation**: Deliver prompts directly into a pinned session or thread ID, verified by reading the prompt back from the target conversation.
3. **Read a Specific Conversation**: Read user messages, assistant replies, and status signals from local session logs, APIs, or browser DOM.
4. **Draft Without Sending** [optional]: Insert text into a composer without sending when manual review is preferred before submission.
5. **Report to a Configurable Destination**: Instruct the executing agent to send start and final reports to whichever destination you configure, such as a Feishu chat or a Muse thread.

---

## Channel Priority and Classification

Branches are grouped below by their **primary transport tier**. Hybrid branches combine more than one channel, as noted in the table.

1. **Tier 1, Official CLI, Local RPC, and Gateway API**: Structured, scriptable, and preferred when available.
2. **Tier 2, Chrome DevTools Protocol**: Connects to desktop apps or isolated browser profiles over configurable debug ports with DOM readback.
3. **Tier 3, UI Fallback**: Uses accessibility tree inspection and frontend input when direct channels are unavailable or blocked by dialogs.

![Channel Priority and Five Core Functions](./assets/technical-roadmap.svg)

---

## Branch Inventory: 22 Directories

The repository contains 22 branch directories: 21 active or general-purpose branches and 1 deprecated legacy entry kept for reference.

Status definitions:
- **Verified**: End-to-end tested across the core workflow checks.
- **Ready**: Bridge script and documentation are prepared; verify locally before production dispatch.
- **External Setup**: Public repository excludes the standalone local implementation; supply it locally before use.
- **Deprecated**: Retained for historical reference; use the recommended replacement instead.

### Cloud Web Isolated Chrome, 4 Directories

| Branch | Primary Channel | Hybrid / Notes | Status |
|---|---|---|---|
| `muse` | CDP, dedicated profile | Cloud console representative; configurable debug port | Ready |
| `aws-web` | CDP, dedicated profile | Optional OmniBridge OAuth integration; isolated web account | Verified |
| `gemini-web` | CDP, dedicated profile | Optional MCP tool mounting for local commands | Verified |
| `chatgpt-web` | CDP, dedicated profile | Optional native MCP connector support | Verified |

### Desktop App CDP, 10 Directories

| Branch | Primary Channel | Hybrid / Notes | Status |
|---|---|---|---|
| `codex` | CDP, configurable port | Hybrid with local rollout and SQLite ownership check | Ready |
| `workbuddy` | CDP, configurable port | Hybrid with ACP and project-space targeting | Ready |
| `workbuddy-ai` | CDP, configurable port | International desktop edition | Ready |
| `grok-bot` | CDP, configurable port | Hybrid with local blob readback | Ready |
| `aws-quick` | CDP, configurable port | Hybrid with optional standalone MCP | Ready |
| `minimax` | CDP, configurable port | Dynamic port discovery and busy/idle check | Ready |
| `qoder-cn` | CDP, configurable port | Hybrid with local session log readback | Ready |
| `trae-cn` | CDP, configurable port | Hybrid with structured event logs; local DB is encrypted | Ready |
| `doubao-work` | CDP, configurable port | Project-space targeting and DOM readback | Ready |
| `zcode` | CDP renderer injection | Standalone local implementation not bundled here | External Setup |

### Native CLI, Local RPC, and Gateway API, 8 Directories

| Branch | Primary Channel | Hybrid / Notes | Status |
|---|---|---|---|
| `claude-code` | Official CLI | Hybrid with local JSONL session readback | Ready |
| `cursor-cli` | Official `cursor-agent` | Local registry tracks terminal sessions | Ready |
| `kimi-code` | Official CLI | Hybrid with shared desktop app session store | Ready |
| `opencode` | Backend CLI | Hybrid with CDP; pass explicit model for long tasks | Ready |
| `antigravity` | Local App RPC | Dynamic port discovery; supports conversation deletion | Verified |
| `antigravity-ide` | IDE API | Legacy entry replaced by `antigravity` | Deprecated |
| `kiro-crew` | Local HTTP API | Token injected via environment variable; supports steer | Ready |
| `phanthywork` | Local sidecar API and WS | Dynamic port lookup; steer-first dispatch | Verified |

Feedback and contributions are welcome. If you encounter compatibility issues or want support for another agent tool, please open an issue or submit a pull request.

---

## Example Control Workflow and Mode Comparison

The diagram below illustrates an **example workflow** users can assemble on top of Agent Bridge Skills. Scheduled patrol, review gates, and mobile notifications are optional user-side orchestration patterns rather than a built-in hosted service.

![Example Control Workflow and Mode Comparison](./assets/workflow.svg)

Passing only the task brief and relevant context slice to a targeted conversation helps keep unrelated history separate and avoids unnecessary prompt growth.

| Dimension | Direct Bridge Mode | Shared Group-Chat Mode |
|---|---|---|
| Message Routing | Targeted delivery to a chosen conversation ID | Broadcast visibility across the room |
| Context Scope | Per-task brief and selected context slices | Shared thread grows with every reply |
| Best Fit | Isolated task execution with clear ownership | Open discussion and brainstorming |
| Verification | Target conversation readback and reporting | Room-level visibility without per-thread readback |

---

## Contributing and Local Sync

Contributors maintaining a local working copy alongside a public fork can run the included sync script, which checks for accidental private identifiers before committing and pushing:

```bash
bash scripts/sync-github.sh "your commit message"
bash scripts/sync-github.sh --check
```

If `git pull --rebase` encounters conflicts, the script stops without force-pushing. Resolve conflicts, then run `git add <file> && git rebase --continue && git push origin main`, or abort with `git rebase --abort`.

---

## Version and Security

- Current release: **`v1.0.1`**
- Bridge scripts execute local commands and read or write local files. Use them only on trusted machines and agents.
- Never commit API keys, tokens, cookies, or personal identifiers.
- Require explicit user confirmation for destructive, external, or paid actions.

## License

MIT License. See [LICENSE](./LICENSE).
