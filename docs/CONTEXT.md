# WORKFLOW: context for new Claude sessions

Read this before changing anything. It explains what exists, why it is built this way, and the traps already found.

## What it is
A multi-agent SDLC orchestration for Claude Code, shipped as a **plugin** (`workflow`, installed from the local marketplace `sid-workflow`). It works like this:
- The main Claude session is the **supervisor**. It runs the `/workflow:run-goal` skill: intake → prereqs → plan → **Gate 1** → build → auto test/debug → **Gate 2** (human review) → fix → polish → **Gate 3** (deploy approval) → deploy → retro.
- 12 role agents do the work: explorer, architect, developer, tester, debugger, reviewer, docs, deployer, plus the domain specialists cloud-infra, robotics-ros, cv-ml and llm-app.
- Free LLM APIs take low-risk text work.
- A zero-token watchdog script enforces the budget and catches loops.
- A live dashboard shows each project, and a hub lists all running projects.

History:
- v0.1.0: single project (WORKFLOW itself was the control room).
- v0.2.0: multi-project plugin.

## Three places
| Place | What lives there |
|---|---|
| **ENGINE** = this repo | agents/, skills/, hooks/hooks.json, .mcp.json, scripts/, dashboard/, mcp/free-llm-router/, templates/, bin/wf, terminal/pane.sh |
| **PROJECT** = any folder with `.workflow/` | `.workflow/intake/` (goal, resources, human_feedback, polish_requests: committed), `.workflow/state/` (state.json, events.jsonl, tokens.json, handoffs/, PAUSED, agents_live.json: git-ignored), `.workflow/agents_off.json`, `.claude/agents/<name>.md` (per-project overrides), `.claude/settings.json` (permission allow-list written by `wf init`) |
| **WF_HOME** = `~/.workflow/` | `config.json` (path of the user's profile), `.env` (free-LLM keys, chmod 600), `hub.json` (running dashboards) |
| **PROFILE** = the user's own .md/.txt, anywhere | READ-ONLY. Resolved by `scripts/user_profile.py`: project override (`.workflow/project.json` "profile") → a profile-like file in `.workflow/intake/` → `~/.workflow/config.json` "profile" → old filled `~/.workflow/profile.md`. The PreToolUse hook blocks Edit/Write on it; SessionStart tells Claude its path. run-goal stage 0 shows `wf check-intake --summary` and waits for the user's yes, then `wf profile lock`; every stage runs `wf profile check` (exit 3 = changed → ask re-plan/keep). Never make WORKFLOW write to it or ask the user to fill a template. |

`scripts/common.py` is the single source of these paths. The project is found from `$WF_PROJECT`, then `$CLAUDE_PROJECT_DIR`, then the current folder, walking up to the first folder with `.workflow/`. `WF_HOME` can be overridden for tests.

## Key files
- `bin/wf`: the CLI.
  - `setup` (marketplace add + plugin install at user scope + `~/.workflow`), `init`, `start` (dashboard on a free port 8765+, hub :8760, Terminator layout), `stop`, `list`, `hub`.
  - Passthroughs the supervisor uses: `state`, `check-intake`, `prereqs`, `agents`, `tools`, `tokens`, `watch`, `watchdog`, `free-llm-check`.
- `scripts/emit_event.py`: the hook handler.
  - Writes compact events to `events.jsonl` and tracks live subagents.
  - Refreshes tokens, and runs the watchdog on PreToolUse (exit 2 blocks the call).
  - Takes a file lock, because parallel agents fire hooks at the same moment.
  - Returns immediately outside projects.
- `scripts/tokens.py`: counts tokens from the transcripts (main + `<session>/subagents/agent-*.jsonl`, using `.meta.json` for agentType), deduped by message id. Budget tokens = input + output + cache_write.
- `scripts/tool_setup.py`: suggests up to 5 plugins from the official marketplace (from goal text and repo files), installs only the ticked ones at local scope, `verify` (flags needed logins), `remove`.
- `dashboard/server.py`: one per project. Writes need localhost Host, same Origin and a per-start token. `agents_api.py` handles plugin defaults, project overrides, revert and switch-off. `hub.py` lists projects.
- `mcp/free-llm-router/server.py`: a stdlib MCP server.
  - Tools: draft, summarize, triage_logs.
  - The project's `privacy:` (open/internal/secret) picks the providers. Redaction is always on; providers fall back on 429, and finally return `FREE_LLM_UNAVAILABLE`.
  - `providers.json` has an `enabled` flag per provider.

## Facts verified by tests (don't re-learn them)
- **Plugin naming**:
  - Agents are `workflow:<name>`. A project file `.claude/agents/<name>.md` is a *separate* agent `<name>`, not an override, so the supervisor picks the name `wf agents` prints.
  - Skills are `/workflow:<skill>`.
  - Plugin MCP tools are `mcp__plugin_workflow_free-llm__<tool>`.
  - Hooks get `CLAUDE_PLUGIN_ROOT` (= this folder for a local marketplace) and `CLAUDE_PROJECT_DIR` (= the project).
- **Local-marketplace plugins run live from the source folder**:
  - Hook scripts and `wf` changes apply immediately.
  - Agents, skills, hooks.json and .mcp.json apply on the next Claude session.
  - Dashboards need `wf stop`, then `wf start --no-term`.
- **Subagent tools**:
  - A fixed `tools:` list hides all MCP tools from a subagent.
  - `disallowedTools:` keeps all MCP tools (including newly installed plugins) while blocking specific tools. A blocked tool really fails ("No such tool available").
  - All agents use `disallowedTools`. Read-only roles block `Edit, NotebookEdit`; only the deployer (and new drafted or custom roles) block `Agent`.
  - A subagent can start a child agent (verified). Child transcripts sit flat in the same `subagents/` folder, with `parentAgentId` and `spawnDepth` in `.meta.json`. The 3-child, depth-1 limit is in the agents' instructions only.
- **Subagent hooks**:
  - No hook payload has a parent field (seen on 2.1.355). Inside a subagent: `agent_id`, `agent_type`. PostToolUse(Agent) `tool_response` has `agentId`. `.meta.json` has `toolUseId`, `parentAgentId`, `spawnDepth`; it does not exist yet at SubagentStart, but does by the agent's first tool call.
  - Claude Code's internal side agents fire SubagentStop with no transcript or meta file.
  - Hooks fire inside subagents with `agent_id` and `agent_type`. A call without `agent_id` comes from the main session.
  - Background agents return `isAsync: true` in PostToolUse. The real end is `SubagentStop` (which has `agent_transcript_path`; its `.meta.json` gives `toolUseId`).
- **Steering**:
  - Text injected into an agent through a hook's `additionalContext` is (correctly) treated as prompt injection and ignored.
  - Typing into the main pane by script was blocked as undermining oversight.
  - The working path: the user types `[to <agent>] …` in the main window, and the supervisor relays it with SendMessage (the agent received it mid-task).
- **Trust**: Claude Code ignores a project's `permissions.allow` until the user accepts the trust dialog for that folder. In headless tests, pass `--allowedTools` instead. Never accept the trust dialog for the user.
- **Plugin MCP servers** load without an approval prompt. A project `.mcp.json` server needs the user's approval.

## Usage-saver (v0.3.0)
- The only official source of plan usage is the **status line** stdin JSON: `rate_limits.five_hour` / `rate_limits.seven_day` → `used_percentage` (0–100), `resets_at` (epoch seconds).
  - It is there only for Pro/Max/Ultra, and only after the first API response in a session. A window drops out after its reset time.
  - Hooks do **not** get usage data. `StopFailure` fires on API errors (matcher or error type includes `rate_limit`).
  - Claude Code can auto-continue after a reset (`autoContinueAtUsageLimit`, `/rate-limit-options`). That is the user's setting to change, not ours.
- `scripts/usage.py statusline` saves to `~/.workflow/usage.json` (account-wide, since all projects share one plan). `usage.mode()` returns normal / saver / critical / limit.
- The watchdog blocks only **new Agent/Task calls** in critical or limit mode, so running work can still finish and save.
- Headless `claude -p` runs don't run the status line. Simulate usage by piping status-line JSON into `wf usage statusline`.
- The user has two Pro accounts. Automatically rotating accounts to get around limits was **declined** (likely against Anthropic's terms); the usage-saver is the chosen approach.

## Project upgrades, skills, drafts (v0.3.0)
- **Project schema**: `scripts/migrate.py` (`SCHEMA`, `STEPS`). Every release that changes what `wf init` writes into projects must bump `SCHEMA` and add an idempotent step. Steps only add, back up first, and never commit. The step runs from the SessionStart hook and from `wf start`.
- **The installed plugin runs live** from the source folder (the MCP server path was checked in a live session). But Claude Code also copies the folder, **including untracked files like `.env`**, into `~/.claude/plugins/cache/<market>/<plugin>/<version>/`. So keys must never be kept in the WORKFLOW folder.
- **Preloaded skills**: agent frontmatter `skills:` (a YAML list). Verified: a project skill (`bag-replay`) and a plugin skill, by both `tp:mango` and plain `mango`, are injected into the subagent. Subagents can still call other skills through the Skill tool.
- **Installed plugins**: `~/.claude/plugins/installed_plugins.json` → `installPath`, plus scope / project path. `agents_api.installed_plugin_roots()` lists user-scope plugins and this project's local-scope ones.
- **Drafts**: the architect writes to `.workflow/state/drafts/`, and `wf drafts validate` enforces the rules. A real haiku architect produced valid drafts when asked. When it wasn't asked, it reasonably chose "none".
- In headless tests, subagents' `wf` calls may be refused if they combine commands (`cd … && wf`), so the instructions say to run plain `wf` commands.

## How to test
```bash
SB=<scratch>/t; export WF_HOME=$SB/home
<repo>/bin/wf init $SB/app-a && cd $SB/app-a && <repo>/bin/wf start --no-term
PATH=<repo>/bin:$PATH claude -p "<task>" --model haiku --plugin-dir <repo> \
  --allowedTools "Bash(wf:*)" "mcp__plugin_workflow_free-llm__draft" < /dev/null
# then look at $SB/app-a/.workflow/state/events.jsonl; stop with wf stop
```
- **pgrep/pkill self-match**: never `pkill -f "<pattern>"` in a command line that also contains the pattern as plain text, because it kills its own shell (this happened twice). Use `pgrep -f "x[.]py"` with no other plain mention of `x.py` in the same command.
- In headless runs, Python output is buffered when killed by `timeout`. Use `timeout -s INT` and `python3 -u`.
- Clean up afterwards: uninstall test plugins (`--scope local`), remove test marketplaces, stop test servers, delete scratch folders.

## Free-LLM state (2026-11-29)
- **Switched on:**
  - Groq `openai/gpt-oss-120b`: allowed for internal code.
  - NVIDIA `nvidia/nemotron-3-ultra-550b-a55b`: open only, because its data terms are unverified.
- **Switched off:**
  - Cerebras, OpenRouter: no keys.
  - Google: the key works, but the model was overloaded.
  - Mistral: needs the free "Experiment" plan activated.
  - Cloudflare: needs the account ID; the token must use the **Workers AI** template, not the read-everything token the user first made.
- Model ids change often; check them with `wf free-llm-check`.

## Open ideas the user may ask for
- `wf update` (pull main, refresh the plugin, restart dashboards, list sessions to restart).
- A plugin icon (`.claude-plugin/icon.png`).
- Testing the Terminator window itself with the user present.
