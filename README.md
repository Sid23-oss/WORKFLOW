# WORKFLOW

This is an automation tool for role-based automation of development work.

It is a multi-agent SDLC pipeline on Claude Code, installed as a **Claude Code plugin**, so it works in **any project folder**, and in several projects at the same time. Claude Code is the supervisor: it plans, builds, tests, debugs and deploys through a team of subagents. Free LLM APIs (optional) take the low-risk text work. A watchdog script enforces the token budget and catches loops. Each project gets its own live agent map, and a hub lists them all.

```
WORKFLOW (this repo = the plugin, installed once)
   agents · skills · hooks · free-llm router · dashboard · wf command
        │
        ├── ~/projects/app-a/          ~/projects/app-b/        ← your projects
        │     .workflow/intake/          .workflow/intake/        (goal, resources, feedback: committed)
        │     .workflow/state/           .workflow/state/         (run data: git-ignored)
        │     dashboard :8765            dashboard :8766
        │
        └── hub http://localhost:8760 lists every running project
~/.workflow/   config.json (where your profile is) · .env (free-LLM keys) · hub.json
your profile   your own .md/.txt file, anywhere: WORKFLOW only reads it
```

## Setup (once per machine)

```bash
git clone https://github.com/Sid23-oss/WORKFLOW.git ~/sidarth/SID-OSS-GIT/WORKFLOW-REPO/WORKFLOW   # if not cloned yet
~/sidarth/SID-OSS-GIT/WORKFLOW-REPO/WORKFLOW/bin/wf setup
```

`wf setup` does four things:
- creates `~/.workflow/` with a `.env` for free-LLM keys (it copies your old `WORKFLOW/.env` if there is one);
- links `wf` into `~/.local/bin`;
- adds this repo as a plugin marketplace;
- installs the `workflow` plugin for your user.

Because the marketplace is this local folder, Claude runs the plugin straight from it: `git pull` updates every project.

**Moved the folder?** Run `bin/wf setup` from the new place. It fixes the `wf` link and the plugin marketplace path. If you use a dev worktree, also run `git worktree repair ../WORKFLOW-dev` from the new folder. Then restart your Claude sessions.

## Your profile (once)

Your profile is your own Markdown or text file (a resume, notes, anything). WORKFLOW finds it in this order:
1. a profile set for this project: `wf profile set <path> --project`;
2. a profile file you put in the project's **intake folder** (`.workflow/intake/my-resume.md`: any .md/.txt that isn't goal, resources, human_feedback or polish_requests; names with profile/resume/cv win). Note: the intake folder is committed with the project, so keep the file elsewhere and use 1. if it shouldn't be in that repo;
3. your profile for every project: `wf profile set <path>`.


```bash
wf profile set ~/path/to/my-profile.md             # used by every project
wf profile set ~/path/to/robotics.md --project     # optional: this project only (run inside it)
wf profile show                                    # which one this project uses
wf check-intake --summary                          # everything the run will use
```

- WORKFLOW **only reads** it. It never edits, copies or commits it, and the hooks block Claude and every agent from editing it.
- `wf start` prints what the run will use: project folder, intake folder, profile path, goal and resources.
- `/workflow:run-goal` shows you the same list and **asks you to confirm it before planning**. Then it records the profile's fingerprint.
- **If the profile changes during a run** (you edit it, or set another one), the next stage stops and asks: re-plan with the new profile, or keep the current plan.
- Write it however you like: role, domains, stack, style, things agents must never do. `templates/profile.md` is only an example of what's useful.
- It must be outside the WORKFLOW folder (Claude Code copies that folder into its plugin cache).

## Start a project (new or existing folder)

```bash
wf init ~/projects/myapp      # once per project: .workflow/ + git (with a first commit) if needed
cd ~/projects/myapp
wf start                      # this project's dashboard + the hub + the split Terminator window
```

Then, in the **main Claude pane** (Claude now runs inside your project folder):
1. `/workflow:intake`: describe the task; it fills `.workflow/intake/goal.md` and `resources.md`, and reads your profile.
2. `/workflow:run-goal`: runs the pipeline and stops at the 3 human gates. Say `continue` to resume any time.

**First start in each project folder** (one-time clicks Claude Code asks of you, for security): **trust the folder**. Until you do, Claude Code ignores the project's permission rules that `wf init` wrote to `.claude/settings.json`.

### Several projects at once
Run `wf start` in each project folder. Each one gets:
- its own Claude window, so its context and tokens are separate;
- its own run state;
- its own dashboard on the next free port (8765, 8766, …).

`wf list` prints them all, and the **hub** at http://localhost:8760 shows each project's stage, running agents, tokens, and whether a gate is waiting for you. `wf stop` stops a project's dashboard.

## The split terminal

```
┌───────────────────────────┬──────────────────────────────┐
│ MAIN CLAUDE · myapp       │ AGENTS: each agent's status,  │
│ the only place you type,  │ task and last actions         │
│ approve, log in and answer├──────────────────────────────┤
│ the gates                 │ STREAM: every message and     │
│                           │ tool call, live               │
│                           ├───────────────┬──────────────┤
│                           │ STATUS: stage,│ HELP         │
│                           │ tokens, guard │              │
└───────────────────────────┴───────────────┴──────────────┘
```

The right-hand panes only read the event log, so they cost **no tokens**. You can also run them anywhere in the project:
- `wf watch stream`
- `wf watch board`
- `wf watch status`
- `wf watch agent developer`

Without Terminator, `wf start --no-term` starts the dashboards only; then run `claude` in the project folder yourself.

## Steering one agent while it works

Type this in the **main Claude pane**:

```
[to developer] use int8 calibration, not fp16
```

The supervisor forwards it to the running agent with SendMessage (tested: the agent receives it mid-task), or puts it in that agent's next handoff if it isn't running. In the dashboard, click an agent and use **Steer this agent**: it copies the line for you to paste into the main window.

Why only through the main window? Agents rightly ignore instructions that appear inside tool output, because that is how prompt injection works. Nothing is allowed to type into the main window for you either, or an agent could approve its own permission prompts. So you stay the only approver.

## Keeping projects up to date

When WORKFLOW gets a new version, the files it put in each project (permissions, status line, templates) can be out of date. They are upgraded **automatically**:
- when you open Claude in the project (SessionStart hook), and on `wf start`;
- each project records its version in `.workflow/project.json`;
- only missing things are added, so your own edits are kept;
- every changed file is backed up to `.workflow/state/backups/<time>/`;
- nothing is committed for you, so you see the changes in `git status`.

```bash
wf upgrade            # this project now
wf upgrade --all      # every project you have initialised (~/.workflow/projects.json)
```

## Agents (view, edit per project, create, switch off)

Every default role except the deployer may start up to 3 **child agents** for a task (one level only: children start none). The parent splits the work, checks the results and stays responsible; read-only roles get read-only children. The supervisor writes `children: max 3` or `children: 0` in each handoff. These limits are instructions to the agents, not enforced by the watchdog. Children spend the same token budget, so a run with them can use it faster.

The dashboard's **Agents** tab shows every role: its model, MCP access, whether it can edit code, its blocked tools, and where it comes from:
- **default**: the plugin's agent. Claude uses it as `workflow:<name>`.
- **edited for this project**: your override, in the project's `.claude/agents/<name>.md`. Claude uses it as `<name>`. Use **Revert to default** to drop it.
- **this project only**: a new role you created for this project.

Agents from **installed plugins** (for example `pr-review-toolkit:code-reviewer`) are listed too. You can't edit them, but you can create a project role as a copy of one.

**Skills per agent:** an agent can preload skills (`skills:` in its file). The card shows them, **View** shows the agent's `.md` file plus the full text of each skill, and **Edit** lets you change the list. The **Project skills** section lists every skill and which agents use it.

**New roles and skills, drafted by the architect:**
- When no existing role fits, the architect drafts a new agent and/or skill into `.workflow/state/drafts/`. It prefers adding a skill to an existing role, because that costs fewer tokens.
- For format and style it may read **only** local examples and `wf drafts sources` (Anthropic's skills repo, the official marketplace, and marketplaces you added). It never installs anything from them.
- `wf drafts validate` checks every draft.
- At **Gate 1** you see each draft (and can read it in the dashboard under "Waiting for approval"), and approve or reject each one. Only approved drafts move to the project's `.claude/`.

**Promote** copies a project agent or skill into WORKFLOW for every project. It commits on a `release/` branch in a separate dev folder (never `main`, never pushed), and it reaches all projects after that version is merged.

Edits never change other projects. **Switch off** hides a role from this project's supervisor (listed in `.workflow/agents_off.json`). The supervisor reads `wf agents` at the start of each run to pick the right `subagent_type` for every role. Changes apply to the next agent it starts, with no restart. Old versions are kept in `.workflow/state/agent_backups/`.

The page only accepts changes from itself: localhost only, with a per-start secret token.

## The pipeline

| # | Stage | Who |
|---|---|---|
| 0 | intake check | supervisor |
| 1 | prerequisites (tools, repo, keys, plugins for this goal) | `wf prereqs`, `wf tools plan` |
| 2 | plan | explorer → architect → `.workflow/state/plan.md` |
| 3 | **Gate 1: plan approval** (loops until you approve; request changes in plain words) | you |
| 4 | build, up to 3 tasks in parallel on git worktrees | developer / domain-* |
| 5 | auto test ↔ debug (max 3 rounds) + review | tester, debugger, reviewer |
| 6 | **Gate 2: your review and manual testing** → `.workflow/intake/human_feedback.md` | you |
| 7 | fix your feedback → retest → back to Gate 2 | debugger, developer, tester |
| 8 | polish (the "finetuning" pass): your prompt-based edits → `.workflow/intake/polish_requests.md` | developer, tester, docs |
| 9 | **Gate 3: deploy approval** (deploy / PR only / not yet) | you |
| 10 | deploy, with health check and auto-rollback | deployer |
| 11 | retro → `.workflow/state/lessons.md` + token report | supervisor |

## Where tokens are saved

- Agents pass short handoff files (`.workflow/state/handoffs/`), not chat history. Agent replies are 8 lines at most.
- Model per job: opus for plan and review only, sonnet for code, haiku for exploring, running tests and docs.
- The free-LLM MCP server takes docs, PR and commit text, summaries and log triage.
- The watchdog is a plain script, so it costs 0 tokens.
- `wf tokens` shows per-agent usage.

## Free LLMs and privacy

Keys live in `~/.workflow/.env`, shared by all projects and never inside a repo. Don't keep a `.env` in the WORKFLOW folder: Claude Code copies the plugin folder (including untracked files) into its plugin cache. `privacy:` in each project's `.workflow/intake/resources.md` controls what that project may send:
- `secret`: never used.
- `internal`: only providers allowed for company code (Groq), with redacted text.
- `open`: all switched-on providers.

Secrets, keys, emails and credentials in URLs are always redacted. The router falls back to the next provider on rate limits, and finally to Claude.

- `wf free-llm-check` tests each provider.
- Switch providers on or off, or change model names, in `mcp/free-llm-router/providers.json`.

## Plugins and MCP servers per goal

At the prereqs stage, `wf tools plan` reads the goal and scans the repo, and suggests at most 6 plugins from the official marketplace (each with what it ships: agents, skills, commands, MCP). Examples:
- Python files → `pyright-lsp`
- "TensorRT" in the goal → `nvidia-skills`
- a web UI → `playwright`
- `*.tf` files → `terraform`
- production / review work → `pr-review-toolkit` (6 review agents)
- a new feature → `feature-dev`
- login, auth or security → `claude-security` (17 agents, 6 skills)
- legacy or refactoring → `code-modernization`

Anything under "Extra MCP servers / tools wanted" in `resources.md` comes first.

You tick which ones to install. They install at **local scope** (this project only). Restart Claude to load them, and log in with `/mcp` where `wf tools verify` says so. At retro, `wf tools remove` uninstalls them again.

All agents use `disallowedTools` instead of fixed tool lists, so they get every MCP tool. Read-only agents still can't edit. The deployer cannot start other agents.

## Usage-saver (plan limits)

Claude Pro/Max has a 5-hour limit and a weekly limit, **shared by all your projects**. The usage-saver gets more done per window and stops cleanly instead of failing mid-task.

- **Where the numbers come from:** `wf init` sets a status line for the project. Claude Code passes it your real plan usage (5-hour and weekly %, plus reset times), and it is saved to `~/.workflow/usage.json`. You see it at the bottom of Claude, in the STATUS pane, in the dashboard header and on the hub.
- **Modes:**

| Mode | When | What the workflow does |
|---|---|---|
| normal | below the saver threshold | works as usual |
| saver | 5h ≥ 60% or week ≥ 75% | opus roles run as sonnet, explorer/tester/docs as haiku, one agent at a time, a single final review, all drafting to free LLMs, short handoffs |
| critical | 5h ≥ 85% or week ≥ 92% | starts no new agents (the watchdog blocks them), lets running ones finish, saves the state, tells you the reset time, and stops |
| limit | the limit was hit | the same as critical, until the window resets |

- **After a pause:** type `/workflow:run-goal` after the reset time. Or turn on Claude Code's own auto-continue (`/rate-limit-options`) and it resumes by itself.

```bash
wf usage                                  # usage, mode and the rules for that mode
wf usage set saver=60 critical=85 week_saver=75 week_critical=92
```

Projects set up before v0.3.0 get the status line by running `wf init` again in the project (it only adds what is missing).

## Watchdog

Runs on every tool call (PreToolUse hook) and pauses the run if:
- tokens go over the budget (`budget:` in goal.md)
- the same call repeats 6 times in the last 25
- a subagent runs for more than 45 minutes

```bash
wf watchdog status
wf watchdog resume [--budget 2000000]
```

The hooks run in every Claude session (that is how plugins work), but they do nothing in folders without `.workflow/`.

## Versioning (for changes to WORKFLOW itself)

Every change gets its own **version branch**. `main` only receives complete versions.

```
main ──●─────────────────────●──────────────────●──   (only complete versions)
        \                   / tag v0.2.0        /  tag v0.3.0
         release/v0.2.0 ──●                    /
                            release/v0.3.0 ──●──●
```

1. Start the next version from an up-to-date main:
   ```bash
   git switch main && git pull
   git switch -c release/v0.3.0
   ```
   The branch is `release/vX.Y.Z`, not a bare `vX.Y.Z`, which would clash with the tag of the same name.
2. Make all the changes for that version on the branch, in as many commits as needed.
3. When the version is complete:
   - set `version` in `.claude-plugin/plugin.json`;
   - add the entry to `CHANGELOG.md`;
   - push the branch and open a pull request into `main`, so every change of the version can be read on GitHub.
4. Merge into `main`, then tag it:
   ```bash
   git switch main && git pull
   git tag -a v0.3.0 -m "v0.3.0: ..." && git push origin v0.3.0
   ```

To go back to any version: `git checkout v0.1.0`.

**The installed plugin runs live from this folder**, so whatever branch is checked out here is what all your projects use. Keep this folder on `main` and develop in a second working folder:
```bash
git worktree add ../WORKFLOW-dev -b release/v0.3.0
```
To try the dev version in a test project, run `claude --plugin-dir ../WORKFLOW-dev` (it applies to that session only).

## Layout

```
CLAUDE.md         loaded by every Claude session in this repo → docs/RULES.md (how to change WORKFLOW) + docs/CONTEXT.md (design, facts, testing)
.claude-plugin/   plugin.json (name, version) · marketplace.json (lets `wf setup` install from this folder)
agents/           8 core + 4 domain roles (plugin defaults)
skills/           run-goal, intake            (/workflow:run-goal, /workflow:intake)
hooks/hooks.json  event log, tokens, watchdog (no-op outside .workflow projects)
.mcp.json         free-llm MCP server
mcp/              free-llm-router (stdlib MCP server + providers.json)
scripts/          common.py (paths), state, check_intake, prereqs, tool_setup, emit_event, watchdog,
                  tokens, token_report, watch, usage (plan usage-saver)
dashboard/        server.py (one per project) · hub.py · agents_api.py · index.html
bin/wf            the command: setup · init · start · stop · list · hub · state · agents · tools · …
terminal/         pane.sh (Terminator panes)
templates/        intake/*.md (copied by wf init) · profile.md (an example only) · project-settings.json
```
