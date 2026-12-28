# Agent Bridge Skills

[English](./README.md) | [简体中文](./README.zh-CN.md)

![Version](https://img.shields.io/badge/version-v1.0.0-blue)
![Branches](https://img.shields.io/badge/branches-22-brightgreen)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Python%203%20%7C%20Node.js-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

**A multi-agent direct coordination bus that dispatches tasks to 22 AI agent branches, reads back conversations, and closes the loop with structured two-checkpoint reporting.**

---

## Core Architecture and Tool Triad

Agent Bridge Skills operates as one pillar inside a three-part control workflow:

- **Agent Bridge Skills** handles inter-agent dispatch, conversation readback, drafting, and structured reporting across desktop apps, CLIs, and web chats.
- **OmniBridge MCP** gives cloud agents local execution hands on macOS: reading and writing local files, running terminal commands, and invoking local skills so a cloud controller can actually write to disk and verify real artifacts.
- **Agent Desktop** reads the operating system accessibility tree, presents desktop UI elements in a structured form, and drives frontend controls. It serves as the fallback dispatch channel whenever direct CLI or CDP routes are unavailable, and performs visual UI state inspection to classify each seat as working, done, stalled, blocked by popup, or drifted.

Together, Agent Bridge Skills connects agents, OmniBridge MCP provides local execution, and Agent Desktop provides desktop UI visibility and control.

![Agent Bridge Skills Architecture](./assets/architecture.svg)

---

## Flexible Controller Mechanism

The controller role is neither fixed nor exclusive. Any of the 22 branches can take the controller seat depending on the current division of labor. Dispatcher, coordinator, and verifier roles are variables assigned per workflow.

Two representative controllers illustrate different strengths:

- **Hermes via Feishu Terminal**: Connects across desktop and mobile devices through Feishu. Anyone with a phone and internet access can assign tasks and follow progress at low barrier to entry. Feishu cloud documents, images, and videos support online review and approval, making large media files and film reviews convenient across devices. Note on data usage: cloud hosting reduces redundant local file transfers and copying, while streaming video or viewing images on a phone still consumes mobile data when away from Wi-Fi.
- **Muse Cloud Console**: A cloud-native controller with multi-device sync and a dedicated mobile app. Main chat, side threads, and memory stay shared across sessions, and Muse can spawn sub-agents to track multiple parallel return streams simultaneously, reducing missed updates and dropped handoffs.

---

## Five Core Functions

Every branch aligns to five standard functions:

1. **Create and Delete Conversations in a Target Project Space**: Open clean sessions inside the intended workspace or projectId and delete misplaced sessions cleanly, verified by readback.
2. **Dispatch to a Specific Conversation**: Route tasks directly into an exact session ID or thread ID. Delivery is verified by reading the prompt back from the target conversation, never by exit code alone.
3. **Read a Specific Conversation**: Inspect user prompts, assistant replies, tool activity, and live progress from local session files, APIs, or browser DOM.
4. **Draft Without Sending**: Place prepared text into the target composer without hitting send, read it back, and clear it safely when human review is needed first.
5. **Report to a Specified Destination**: Require the executing agent to perform two-checkpoint reporting to a chosen Feishu conversation or Muse thread. The start report confirms delivery and kickoff, and the final report delivers conclusions and artifact paths. Replying only inside the agent's own window does not count as reporting.

---

## Transport Priority and Technical Roadmap

Branches choose the highest reliable channel available and fall back cleanly when needed:

1. **Tier 1, Official CLI, Local RPC, and Gateway API**: Highest stability, scriptable, structured readback.
2. **Tier 2, Chrome DevTools Protocol**: Isolated debug ports for desktop apps and cloud web chats, zero focus stealing, DOM readback.
3. **Tier 3, Agent Desktop and Computer Use**: Accessibility tree inspection, screenshots, and controlled frontend input when direct channels are unavailable or a popup blocks execution.

![Technical Roadmap and Channel Priority](./assets/technical-roadmap.svg)

---

## Branch Inventory: All 22 Branches

Status notes are based on real branch documentation and local audits.

### Cloud Web Isolated Chrome, 4 Branches

| Branch | Channel | Status | Notes |
|---|---|---|---|
| `muse` | CDP 9333 with dedicated profile | Ready | Cloud controller representative with mobile app and shared memory |
| `aws-web` | CDP 9334 with OmniBridge OAuth | Verified | Separate web account isolated from desktop `aws-quick` |
| `gemini-web` | CDP 9335 with GemBridge MCP | Verified | Five-step verified with local tool mounting |
| `chatgpt-web` | CDP 9336 with OmniBridge MCP | Verified | Five-step verified with native MCP connector |

### Desktop App CDP, 10 Branches

| Branch | Channel | Status | Notes |
|---|---|---|---|
| `codex` | CDP 9229 and rollout SQLite | Ready | Project-space ownership check and exact thread targeting |
| `workbuddy` | CDP 9226 and ACP | Ready | Space-targeted dispatch with session guard |
| `workbuddy-ai` | CDP 9227 | Ready | International desktop edition |
| `grok-bot` | CDP 9239 and local blob read | Ready | Direct DOM injection and schema blob readback |
| `aws-quick` | CDP and OmniBridge MCP | Ready | Desktop edition paired with standalone MCP |
| `minimax` | CDP dynamic port | Ready | Busy/idle check and real pointer click dispatch |
| `qoder-cn` | CDP 9225 and session logs | Usable | Available for dispatch and readback; requires debug port at launch |
| `trae-cn` | CDP and structured event logs | Usable | Available for dispatch; local database is encrypted so delivery uses event-chain proof |
| `doubao-work` | CDP and page state | Ready | Project-space targeting with DOM readback |
| `zcode` | CDP renderer injection | Ready | Local symlink maintained separately from public release |

### Native CLI, Local RPC, and Gateway API, 8 Branches

| Branch | Channel | Status | Notes |
|---|---|---|---|
| `claude-code` | Official CLI and JSONL | Ready | Non-interactive resume and direct session log readback |
| `cursor-cli` | Official `cursor-agent` | Ready | Terminal-first sessions tracked by local registry |
| `kimi-code` | Official CLI and shared App store | Ready | Workspace-bound sessions shared with desktop app |
| `opencode` | Backend CLI and CDP | Ready | Explicit model selection recommended for long tasks |
| `antigravity` | Local App RPC | Verified | Dynamic port discovery, spawn, deliver, read, delete |
| `antigravity-ide` | IDE API | Legacy | Deprecated in favor of `antigravity` desktop RPC |
| `kiro-crew` | Gateway HTTP API 5476 | Ready | Token via env var, supports steer injection |
| `phanthywork` | Local sidecar API and WS | Verified | Steer-first dispatch with dynamic port lookup |

### QoderCN and TraeCN Availability

- **QoderCN**: Usable. Start the app with CDP port `9225` enabled for atomic inject-and-send dispatch and session log readback.
- **TraeCN**: Usable. CDP injection works directly. Because the local `database.db` store is encrypted, message verification relies on structured log events and runtime evidence rather than raw database text.

Feedback is welcome. If you hit edge cases or want support for an additional AI agent branch, please open an issue or submit a pull request so we can expand the catalog together.

---

## Autonomous Workflow and Direct vs Group-Chat Mode

![Autonomous Workflow and Group-Chat Comparison](./assets/workflow.svg)

Key workflow pillars:

- **24-Hour Automated Patrol**: Lightweight background loops monitor session logs, file modification times, and desktop UI states to catch stalls, timeouts, or modal dialogs early.
- **Automated Approval**: Routine checkpoints proceed automatically, while high-risk actions and red-line violations escalate immediately to the Owner.
- **Automated Execution**: End-to-end task handoff from dispatch and kickoff report to local artifact verification and final report.
- **Multi-Device Interconnection**: Coordinate from desktop, cloud console, or mobile phone with online document and media approval.
- **On-Demand Memory Loading**: Each seat reads only the brief and memory slices needed for its current task, cutting prompt token consumption sharply.

### Why Direct Bridge Mode Beats Group-Chat Mode

| Dimension | Agent Bridge Direct Mode | Traditional Group-Chat Mode |
|---|---|---|
| Routing | Targeted 1-to-1 into an exact conversation ID | Broadcasts every message to all seats |
| Token Cost | On-demand brief and memory slices | Repeated full-history replay inflates tokens |
| Interference | Minimal cross-talk and clear ownership | Collisions, interruptions, and out-of-turn replies |
| Auditability | Readback proof and two-checkpoint reports | Harder to verify exact delivery and completion |

---

## Local Source of Truth and One-Command Sync

- The local directory `~/.agents/skills/agent-bridge/` is the single source of truth for daily execution.
- Private files including `local-config.md`, `data/`, `**/evidence/`, `conversations.json`, `omnibridge-mcp.json`, backups, bytecode caches, and local external symlinks such as `omnibridge` and `zcode` are excluded by `.gitignore`.
- Local runtime behavior stays untouched by publishing; ports, logged-in browser profiles, Feishu chat IDs, and project spaces are supplied via `local-config.md` and environment variables.
- View the configured remote URL with `git remote get-url origin`.

### Quick Sync Commands

```bash
# Daily one-command sync: privacy guard, commit, pull --rebase, push
bash ~/.agents/skills/agent-bridge/scripts/sync-github.sh "your commit message"

# Privacy preflight check only, no commit or push
bash ~/.agents/skills/agent-bridge/scripts/sync-github.sh --check
```

If `git pull --rebase` detects a conflict, the script stops immediately without force-pushing. Resolve the conflicting files manually, then run `git add <file> && git rebase --continue && git push origin main`, or abort with `git rebase --abort`.

---

## Version and Release

- Current release: **`v1.0.0`**
- See `RELEASE-MANIFEST.md` for the exact published and excluded file inventory.
- See `SKILL.md` and `总纲_分支职能与五步验收.md` for full operational rules and acceptance checklists.

## Security Boundary

- Bridge scripts execute local commands and read/write local files. Run them only on machines and agents you trust.
- Never place API keys, tokens, cookies, or personal identifiers inside dispatch briefs or public commits.
- Destructive actions, external sends, and paid operations require explicit Owner approval.

## License

MIT License. See [LICENSE](./LICENSE).
