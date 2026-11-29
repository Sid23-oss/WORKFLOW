# WORKFLOW vs a software factory: where it stands, what's missing, ideas

This file lives on the `VERSIONING` branch. It is a list of ideas and gaps, not finished work.
Each idea, once picked, is built the normal way: `release/vX.Y.Z` branch → PR → merge → tag.

Last updated: 2026-11-29 (main = v0.2.0, `release/v0.3.0` in progress).

---

## 1. What a good orchestration needs

| # | Quality | Plain meaning |
|---|---|---|
| 1 | **Strong verification** | Tests, acceptance criteria, reviewers and CI decide what "done" is. More agents without stronger checks just makes wrong code faster. This matters most. |
| 2 | **Clear specs** | Every task says what "done" means in a way that can be tested. |
| 3 | **Small, clean context** | Each agent gets only what it needs (short handoffs, not whole chats). Drives quality and cost. |
| 4 | **Durable state** | A crash, limit or restart resumes the run instead of starting over. |
| 5 | **Isolation, least privilege** | Agents can't overwrite each other or reach what they don't need. |
| 6 | **Guardrails** | Budgets, loop detection, kill switch, human gates before anything irreversible. |
| 7 | **Observability** | You can see who did what, why, and what it cost. |
| 8 | **Cost routing** | Cheap models do cheap work. |
| 9 | **Measurement** | Known success rate, cost per goal, how often a human had to step in. Without numbers it's a demo. |
| 10 | **Learning loop** | Failures change the prompts, roles and checks for next time. |

## 2. What a "software factory" is

The step from "AI helps me code" to "work goes in, verified changes come out, at volume":
- tickets or issues go in automatically;
- many runs happen in parallel, in cloud sandboxes;
- verification is strong enough that humans review **outcomes**, not every line;
- PRs come out, with a report;
- throughput and quality are tracked as numbers.

The extreme version ("dark factory") has no human code review at all.

## 3. Maturity levels, and where WORKFLOW is

| Level | What it is | WORKFLOW |
|---|---|---|
| L0 | Chat assistant | |
| L1 | One agent in the editor or terminal | |
| **L2** | **Role-based pipeline with human gates, run by one engineer** | **← here (top end)** |
| L3 | Measured, sandboxed, triggered by issues, runs unattended between gates | next target |
| L4 | Software factory: many runs in parallel in the cloud, judged by verification, throughput metrics | not needed for one engineer yet |
| L5 | Dark factory: no human review | not wanted for production robotics, cloud or ML code |

**Target: L3.** L4 would cost more and add risk without much gain for one engineer working across several projects.

## 4. Scorecard: WORKFLOW vs a factory

| Quality | WORKFLOW today | Factory | Gap |
|---|---|---|---|
| Verification | Auto test → debug loop, reviewer, Gate 2 human test. Depends on each project's own tests | Strong automatic checks; humans review outcomes | **Big** |
| Specs | `goal.md` with acceptance criteria and "done when" | Same, often from tickets | Small |
| Context | Short handoff files, hub-and-spoke, `repo_map.md` | Same | Small |
| Durable state | `state.json`, resumable, usage-saver pauses cleanly | Same plus job queues | Small |
| Isolation | Git worktrees; agents run as your user on your machine | Container or VM per run, network limits | **Big** |
| Guardrails | Script watchdog (budget, loop, timeout, usage), 3 human gates, `Agent` blocked in subagents | Same | None (WORKFLOW is better than most here) |
| Observability | Live map, stream, per-agent tokens, hub, plan-usage pill | Traces plus outcome dashboards | Medium (no outcome numbers) |
| Cost routing | Opus/Sonnet/Haiku per role, free LLMs by privacy level, saver mode | Same, often API billing | Small |
| Measurement | Token counts only | Success rate, cycle time, cost per change, human-fix rate | **Biggest** |
| Learning loop | `lessons.md` written at retro; effect not measured | Evals drive prompt and role changes | Medium |
| Intake | Intake files filled by hand | Tickets/issues pulled automatically | Medium |
| Output | Branches, commits, deploy after Gate 3 | PR with a report, CI status read back | Medium |
| Parallelism | Several projects at once; one supervisor session each; subagents can't start subagents | Many runs per project in the cloud | Medium (plan-limited) |
| Unattended running | Needs an open interactive session | Headless runners and queues | Medium |
| WORKFLOW's own quality | No test suite, no CI for the engine itself | Tested and versioned tooling | **Big** |
| Extensibility | Agents, skills, drafts approved at Gate 1, promote, plugin suggestions (v0.3) | Similar | Small |

### Strengths to keep (don't lose these when adding features)
- Human gates at the right points: plan, review, polish, deploy.
- Zero-token script watchdog.
- Hub-and-spoke (workers report to the supervisor), so it's cheap and easy to debug.
- Free LLMs get work based on privacy level, with secrets redacted first.
- Usage-saver: slows down and stops cleanly before the plan limit.
- WORKFLOW is versioned, and projects upgrade automatically, with backups (v0.3).
- You approve every new agent and skill (v0.3).
- Logins and permissions happen only in the main Claude window. Nothing types into Claude or auto-approves.

---

## 5. Ideas, grouped into proposed versions

Order = value per effort. Version numbers are only a proposal.

### v0.4.0: Measure it (closes the biggest gap)
- **`wf bench`**: 5–10 small fixed goals on sample repos (a Python CLI, a FastAPI service, a ROS 2 node, a small CV/ML script). Runs stages 2→5 without you, with Gates 1/2 auto-answered **only inside the bench sandbox**.
  - Records: pass/fail against acceptance criteria, Claude tokens, free-LLM calls, debug rounds, wall time, watchdog stops.
  - Results go to `bench/results/<version>.json`.
- **Compare versions**: `wf bench --compare v0.3.0 v0.4.0` shows whether a WORKFLOW change helped or hurt.
- **Outcome numbers in every real run's retro**:
  - tests passing on the first try;
  - number of debug rounds;
  - Gate 2 issues found by you;
  - polish rounds;
  - cost per acceptance criterion.
- **Hub shows trends** across projects (success rate, cost per goal, human-fix rate).
- **Done when:** a change to an agent prompt can be shown, with numbers, to be better or worse.

### v0.5.0: Verify harder
- **Tests first**: the tester writes failing tests from the acceptance criteria **before** the developer writes code. The developer is done only when those tests pass.
- **Quality gates**, set per project in `resources.md`:
  - coverage floor;
  - lint and typecheck;
  - security scan (e.g. `bandit`/`semgrep`, dependency audit);
  - optional mutation testing on changed files.
- **Second-opinion review**: the reviewer runs on a different model from the developer. Optionally a free LLM gives a quick extra review on `open` repos.
- **Domain verifiers** (matching the profile):
  - **robotics**: rosbag/MCAP replay tests, sim (Gazebo/Isaac) smoke runs, launch-file checks;
  - **CV/ML**: a fixed eval set with a metric threshold (e.g. mAP must not drop more than 1%);
  - **LLM apps**: a prompt eval set with pass rate;
  - **cloud**: `terraform plan` / `validate`, `kubeval`, dry-run deploy to staging.
- **Done when:** a goal can't reach Gate 2 unless every gate in `resources.md` passed.

### v0.6.0: Isolate
- **Container sandbox (optional)** for the developer, debugger and tester agents: devcontainer or Docker, with the repo mounted, `~/.workflow` and secrets **not** mounted, and network limited to an allowlist.
- **Per-task worktrees** with an automatic merge step and conflict handling by the supervisor.
- **Deny lists**: per-agent deny rules for paths (`~/.ssh`, `~/.aws`, `.env*`).
- **Done when:** a developer agent can't read your keys or reach the internet beyond the allowlist.

### v0.7.0: Issue in, PR out
- **`wf intake --from-issue <n>`**: turns a GitHub issue into `goal.md`, filling in the acceptance criteria from the issue's checklist.
- **PR output**: after Gate 2 or 3, opens a PR with a run report (what changed, tests, metrics, cost, gate decisions). You still merge it yourself.
- **CI feedback**: reads CI results back; if CI fails, the debugger gets the logs (triaged by a free LLM).
- **Optional label trigger**: a `wf:ready` label queues the issue in the hub.

### v0.8.0: Run unattended between gates
- **Headless runner**: stages 4–5 (build, auto test, debug) run in `claude -p` background jobs. The run stops and notifies you at each gate. Permissions are still set by you, never auto-approved.
- **Queue in the hub**: goals wait and start when plan usage allows (fits the usage-saver; e.g. "start after the 5h reset").
- **Phone notification** when a gate is waiting, using the existing Notification hook.
- **Done when:** you write `goal.md`, approve the plan, walk away, and come back to Gate 2.

### v0.9.0: Learn
- **Use `lessons.md`**: lessons are fed into the architect's planning, and their effect is checked in `wf bench`.
- **Failure taxonomy**: every watchdog stop and Gate 2 issue is tagged (spec unclear, test missing, wrong tool, flaky env…). The hub shows the top causes.
- **Role tuning**: agents or skills that keep failing get a suggested prompt change, which you approve the same way as v0.3 drafts.

### Later (L4 ideas, only if needed)
- Cloud runners (Claude Code on the web / remote sessions) for many runs in parallel.
- API billing as an option next to the Pro plan, with a hard cost cap per goal.
- Team mode: several engineers, shared hub, login on the dashboard.
- Release orchestration: canary deploy, metric watch, automatic rollback.

---

## 6. Small items and housekeeping
- [ ] **Tests and CI for WORKFLOW itself**: unit tests for `scripts/` (watchdog rules, usage modes, migrate, drafts validation, router redaction), plus a GitHub Action that runs them on every PR. This is a big gap: today the engine is tested by hand in sandboxes.
- [ ] **Delete the old key copies**: `WORKFLOW/.env` and `~/.claude/plugins/cache/sid-workflow/workflow/0.2.0/.env`. The keys belong only in `~/.workflow/.env`.
- [ ] **`wf update`**: one command that pulls main, reinstalls the plugin and runs `wf upgrade --all`.
- [ ] **Plugin icon**.
- [ ] **Test the Terminator split view** with you present.
- [ ] **Dashboard**: a light theme, plus a "copy run report" button.
- [ ] **Free-LLM health**: show each provider's last error and cooldown in the dashboard.
- [ ] **Docs**: a 5-minute quick-start GIF in the main README.

## 7. Decisions already made (don't re-open without a reason)
- **Claude Code is the orchestrator.** Free LLMs are only an MCP helper for low-risk text.
- **Hub-and-spoke**: agents never start other agents.
- **No account rotation** between the two Pro accounts. Usage-saver mode was chosen instead (v0.3).
- **Nothing types into Claude, approves prompts or accepts the trust dialog for you.**
- **Plugins are installed only when you tick them**, and only from the official marketplace or your own marketplaces. GitHub is a read-only reference.
- **Every change** goes on `release/vX.Y.Z` → PR → merge by you → tag. Never commit to main.
