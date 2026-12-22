# Changelog

All notable changes to WORKFLOW. Versions follow `MAJOR.MINOR.PATCH`. Each version is built on a `release/vX.Y.Z` branch, merged into `main` by pull request, and tagged `vX.Y.Z` (`git checkout v0.1.0` to go back).

## [0.3.0] — in progress (branch `release/v0.3.0`, not merged yet)

### Added
- **Graph tab** (next to Map and Agents, read-only): one tree of human → supervisor → every agent run → its children, peer sessions as their own nodes, dashed lines for messages, a "parent unknown" node for runs without a known parent, click for details, zoom / pan / fit, live update. New `GET /api/graph`.
- **Board view of the agent map** (new default; replaces the Tree view): a "Now" strip with every running agent as a card (role, task, live elapsed timer, last tool call, model, running children), then collapsible lanes per goal / stage (current goal, research, plugin work W*, earlier goals, other) with per-lane counts and progress, children nested under parents, search and role/status filters with counts. Light plain-CSS/JS animation: pulsing running cards, a flow along parent ↔ child when an agent starts or finishes, flashes on status changes, new stream rows slide in; all off under `prefers-reduced-motion`. Loop arrows now join the actual agents of each auto-test / review round (only inside the auto test / fix / polish stages for auto-test steps).
- **Every agent on the map**: the map's new Tree view (default) draws supervisor → agents → their children from Claude Code's own `subagents/agent-<id>.meta.json` records (all sessions of the project, every `~/.claude*` and `$CLAUDE_CONFIG_DIR`; transcripts are never read), live and finished, so agents started before the hooks or by an older plugin show too. Same-role siblings fold into one "role ×n" node you can expand (from 25 agents). Pipeline loops are drawn as numbered arcs (developer → tester → debugger → tester, reviewer → debugger/developer) with the auto-test round and gate loops in a side box. A Table view lists every agent with parent, role, task, status and duration.
- **Child agents on the map**: a child shows under its parent with a "child of <role>" tag (live and finished), events record the parent, the hub counts children, and roles must start children as WORKFLOW roles. Claude Code's internal side agents no longer appear as stray `general-purpose` reports.
- **Child agents**: every role except the deployer may start up to 3 child agents per task (one level deep, set per handoff with `children:`). Child reports go to their parent on the agent map, and the loop check counts each agent separately. New projects get a default token budget of 3,000,000.
- **Usage-saver mode**: reads the real Claude plan usage (5-hour and weekly) from Claude Code's status line, which `wf init` now sets per project.
  - Four modes: normal, saver, critical, limit.
  - Saver: cheaper models per role, one agent at a time, more free-LLM drafting.
  - Critical/limit: the watchdog blocks new agents so work stops at a safe point. The supervisor saves the state and tells you the reset time.
  - Plan limit hits are recorded with the `StopFailure` hook.
  - Shown in the status line, the STATUS pane, the dashboard header and the hub. Thresholds can be set with `wf usage set`.
- `wf usage` command.
- **Automatic project upgrades**: each project records its WORKFLOW schema in `.workflow/project.json`.
  - Outdated projects are upgraded on session start and on `wf start`: only missing things are added, with backups, and nothing is committed.
  - `wf upgrade [--all]`; `~/.workflow/projects.json` lists every project.
- **Developer skill/agent plugins** in the tool plan: `pr-review-toolkit`, `feature-dev`, `claude-security`, `code-modernization`, `commit-commands`, each shown with what it ships.
- **Installed plugin agents** appear in `wf agents` and the dashboard (e.g. `pr-review-toolkit:code-reviewer`), so the architect can plan with them.
- **Agent skills**: agents can preload skills (`skills:`). The dashboard shows each agent's `.md` plus its skills; the editor has a Skills field; there is a Project skills section.
- **Architect drafts new roles and skills** when no role fits (`.workflow/state/drafts/`), using only local examples and approved reference sources. `wf drafts list|validate|show|approve|reject|examples|sources`. Drafts are approved or rejected per item at Gate 1.
- **`wf promote agent|skill <name>`** and a Promote button: copies a project role or skill into WORKFLOW on a `release/` branch in a dev worktree (never main, never pushed).

### Fixed
- Stale "live" agents: entries are cleared on SubagentStop by agent id, expired when Claude Code's meta says the agent finished (hook, watchdog and dashboard), so a finished agent no longer triggers a false "over 45 min" watchdog pause.
- The watchdog loop check counts identical calls per agent instance, not per role, so parallel agents of one role making the same call no longer pause the run. Optional per-role `roles` overrides in `state/watchdog.json`.

### Changed
- `wf start` opens its split window even when another Terminator window is already open (it starts Terminator with `-u`; before, the running copy ignored the layout and showed an empty terminal).
- Your home folder is no longer mistaken for a project because it has `~/.workflow/` (before, hooks logged sessions under `~` into `~/.workflow/state/`). `wf init ~` is refused.
- **Your profile is your own file, read-only** (`wf profile set <path>`, optional `--project` override, `wf profile show`).
  - WORKFLOW never edits, copies or commits it; the hooks block agents from editing it.
  - `wf start` and each Claude session in a project show which profile is used; no template to fill in any more.
  - A profile file in the project's intake folder is found by itself.
  - `wf start` and the start of `/workflow:run-goal` show the project, intake folder, profile, goal and resources (`wf check-intake --summary`); the run waits for your yes before planning.
  - The profile's fingerprint is checked at every stage: if it was edited or replaced, the run stops and asks to re-plan or keep the plan.
- **Moving the WORKFLOW folder**: `wf setup` now repairs a moved folder. It re-points a broken `~/.local/bin/wf` link and moves the `sid-workflow` marketplace to the new place (only when the old folder no longer exists).
- Free-LLM keys are read only from `~/.workflow/.env`, no longer from the WORKFLOW folder (Claude Code copies that folder, untracked files included, into its plugin cache). `wf setup` warns if an old `.env` is still there.
- The supervisor pastes `wf agents` into the architect's handoff.

## [0.2.0] — multi-project plugin

### Added
- **Plugin install**: WORKFLOW is now a Claude Code plugin (`.claude-plugin/`, `agents/`, `skills/`, `hooks/`, `.mcp.json`). `wf setup` installs it once, and every project folder gets `/workflow:intake`, `/workflow:run-goal`, the agents, hooks and free-LLM tools.
- **`wf` command**: `setup`, `init`, `start`, `stop`, `list`, `hub`, plus `state`, `check-intake`, `prereqs`, `agents`, `tools`, `tokens`, `watch`, `watchdog`, `free-llm-check`.
- **Per-project data** in `<project>/.workflow/`. `intake/` is committed with the project; `state/` is git-ignored.
- **Several projects at once**: one Claude window and one dashboard per project (ports 8765+), plus a **hub** at :8760 listing every running project (stage, running agents, tokens, waiting gates).
- **Per-project agent overrides**: editing an agent in the dashboard saves `<project>/.claude/agents/<name>.md`; "Revert to default" drops it; "Switch off" is per project. `wf agents` tells the supervisor which `subagent_type` to use for each role.
- `~/.workflow/` for things that belong to you: `profile.md`, `.env` (free-LLM keys), `hub.json`.
- `CHANGELOG.md` and the versioning process (`release/vX.Y.Z` branch → PR → main → tag).
- `CLAUDE.md` + `docs/RULES.md` + `docs/CONTEXT.md`: rules and context that every Claude session opened in this repo loads automatically.

### Changed
- Skills are namespaced: `/workflow:intake`, `/workflow:run-goal`. The free-LLM tools are `mcp__plugin_workflow_free-llm__*`.
- Agents and skills use `.workflow/...` paths and `wf ...` commands.
- `wf init` writes the permission allow-list to the project's `.claude/settings.json`.

### Removed
- `workflow.sh`, `bin/watch` (replaced by `wf start` and `wf watch`), the repo-level `.claude/` folder and the top-level `intake/` folder (now `templates/intake/`).

## [0.1.0] — single project

The first working version, which used WORKFLOW itself as the control room for one project at a time:
- 12 agents, the `/intake` and `/run-goal` skills with 3 human gates
- free-LLM router (Groq, NVIDIA, …) with privacy levels, redaction and fallback
- zero-token watchdog (budget, loop, timeout)
- live agent map dashboard with the Agents editor
- Terminator split view
- per-goal plugin and MCP setup (`tool_setup.py`)
