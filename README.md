# WORKFLOW

This is an automation tool for role-based automation of development work.

It is a multi-agent SDLC pipeline on Claude Code. Claude Code is the supervisor: it plans, builds, tests, debugs and deploys through a team of subagents. Free LLM APIs (optional) take the low-risk text work. A watchdog script enforces the token budget and catches loops. A live agent map shows everything as it happens.

## Quick start

```bash
cd WORKFLOW
cp .env.example .env              # optional: add free LLM keys
python3 dashboard/server.py       # agent map → http://localhost:8765 (leave it running)
claude --add-dir /path/to/your/code-repo   # open Claude HERE (the control room), with access to your code repo
```

**First start only** (one-time clicks that Claude Code asks of you, for security):
- **Trust this folder** when asked. Until you do, Claude Code ignores the project's permission rules (for example the free-LLM tool allow-list).
- **Approve the `free-llm` MCP server** when asked (or later with `/mcp`).

Then, in Claude Code:

1. `/intake`: fill `intake/profile.md` (once), then `goal.md` and `resources.md`. You can also edit the files by hand.
2. `/run-goal`: runs the whole pipeline and stops at the 3 human gates. Say `continue` (or `/run-goal`) to resume at any time. The state lives in `state/state.json`.

Open Claude in this WORKFLOW folder, not in your code repo. The code repo's path goes in `intake/resources.md` (`local_path:`). Free LLM keys are optional: without them, Claude does all the work.

## The pipeline

| # | Stage | Who |
|---|---|---|
| 0 | intake check | supervisor |
| 1 | prerequisites (tools, repo, keys, MCPs) | `scripts/prereqs.py` |
| 2 | plan | explorer → architect → `state/plan.md` |
| 3 | **Gate 1: plan approval** (loops until you approve; request changes in plain words) | you |
| 4 | build, up to 3 tasks in parallel on worktrees | developer / domain-* |
| 5 | auto test ↔ debug (max 3 rounds) + review | tester, debugger, reviewer |
| 6 | **Gate 2: your review and manual testing** → `intake/human_feedback.md` | you |
| 7 | fix your feedback → retest → back to Gate 2 | debugger, developer, tester |
| 8 | polish (the "finetuning" pass): your prompt-based edits → `intake/polish_requests.md` | developer, tester, docs |
| 9 | **Gate 3: deploy approval** (deploy / PR only / not yet) | you |
| 10 | deploy, with health check and auto-rollback | deployer |
| 11 | retro → `state/lessons.md` (used by the next plan) + token report | supervisor |

## Where tokens are saved

- Agents pass short handoff files (`state/handoffs/`), not chat history. Agent replies are 8 lines at most.
- Model per job: opus for plan and review only, sonnet for code, haiku for exploring, running tests and docs.
- The free-LLM MCP server (`mcp/free-llm-router`) takes docs, PR and commit text, summaries and log triage.
- The watchdog is a plain script, so it costs 0 tokens.
- `python3 scripts/token_report.py` shows per-agent usage.

## Free LLMs and privacy

`privacy:` in `intake/resources.md` controls everything:
- `secret`: never used.
- `internal`: only Groq and Cerebras, with redacted text.
- `open`: all providers.

Secrets, keys, emails and credentials in URLs are always redacted. The router falls back to the next provider on rate limits, and finally to Claude.
After adding keys, run `python3 mcp/free-llm-router/server.py --check`. Free model names change often, so edit `providers.json` if a provider reports a model missing.

## Plugins and MCP servers per goal

At the prereqs stage, `scripts/tool_setup.py plan` reads the goal and scans the repo, and suggests at most 5 plugins from the official marketplace (`claude-plugins-official`). Examples:
- Python files → `pyright-lsp`
- "TensorRT" in the goal → `nvidia-skills`
- a web UI → `playwright`
- `*.tf` files → `terraform`

Anything you list under "Extra MCP servers / tools wanted" in `resources.md` comes first: either a plugin name, or `name: https://url` for a remote MCP server.

You tick which ones to install. They install at **local scope** (this project only, nothing committed). Then:
- restart Claude to load them;
- log in with `/mcp` where needed (`tool_setup.py verify` tells you which ones).

All agents use `disallowedTools` instead of fixed tool lists, so they get every MCP tool, including new ones. Read-only agents still can't edit, and no agent can start further agents.

At the end (retro), `tool_setup.py remove` uninstalls them, because each plugin costs context tokens in every session.

```bash
python3 scripts/tool_setup.py plan | install <names> | verify | status | remove
```

## Watchdog

The watchdog runs on every tool call, through the PreToolUse hook. It pauses the run if any of these happen:
- tokens go over the budget (`budget:` in goal.md)
- the same call repeats 6 times in the last 25
- a subagent runs for more than 45 minutes

Tune the limits in `state/watchdog.json` (keys: `loop_repeats`, `loop_window`, `subagent_timeout_min`, `enabled`).

```bash
python3 scripts/watchdog.py status
python3 scripts/watchdog.py resume [--budget 2000000]
```

## Layout

```
intake/        your input templates: profile, goal, resources, human_feedback, polish_requests
.claude/       agents/ (8 core + 4 domain packs), skills/ (run-goal, intake), settings.json (hooks, permissions)
.mcp.json      registers the free-llm MCP server
mcp/           free-llm-router (stdlib MCP server + providers.json)
scripts/       state.py, check_intake.py, prereqs.py, emit_event.py (hooks), watchdog.py, tokens.py, token_report.py
dashboard/     server.py + index.html (agent map, communication stream, click an agent for details)
state/         run state, events.jsonl, handoffs, reports (git-ignored)
```
