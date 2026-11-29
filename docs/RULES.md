# Rules for changing WORKFLOW

These rules apply to every Claude session that changes this repository. Follow them without being asked.

## 1. Versioning: every change goes through a version branch

`main` only receives **complete versions**. Never commit or push directly to `main`.

1. Start from an up-to-date main and create the version branch:
   ```bash
   git switch main && git pull
   git switch -c release/vX.Y.Z
   ```
   - Name it `release/vX.Y.Z`. A bare `vX.Y.Z` would clash with the tag of the same name.
   - If a `release/...` branch for the next version already exists and isn't merged, keep working on it instead of starting a new one.
   - Pick the number by the size of the change:
     - **patch** (0.2.1): fixes only
     - **minor** (0.3.0): new features
     - **major** (1.0.0): changes that break how existing projects work
2. Make all the changes for that version on the branch, in as many commits as needed. Give each commit a clear message about one logical change.
3. When the version is complete:
   - set `version` in `.claude-plugin/plugin.json` (and `metadata.version` in `.claude-plugin/marketplace.json`);
   - add the version's entry at the top of `CHANGELOG.md` (Added / Changed / Removed, in plain words);
   - update `README.md` if anything the user does changes;
   - push the branch and open a PR into `main` with `gh pr create`. The PR body lists what changed, the commits, what was tested, and the merge/tag steps.
4. The user reviews and merges. After the merge:
   ```bash
   git switch main && git pull
   git tag -a vX.Y.Z -m "vX.Y.Z: <one line>" && git push origin vX.Y.Z
   ```
   Only tag after the user says it's merged.

Don't rename a branch that has an open PR. GitHub closes the PR instead of moving it (that happened to PR #1).

### Project files
If a version changes anything `wf init` writes into projects (settings, templates, folders), bump `SCHEMA` in `scripts/migrate.py` and add an idempotent step. That step only adds what's missing, backs files up first, and never commits. Test it on a project made by the previous version.

## 2. The local folder is the live plugin

The `workflow` plugin is installed from this folder and runs **directly from it**, so whatever branch is checked out here is what all of the user's projects use.
- Develop in a separate worktree, so this folder can stay on `main`:
  ```bash
  git worktree add ../WORKFLOW-dev -b release/vX.Y.Z
  ```
- Test a dev version with `claude --plugin-dir ../WORKFLOW-dev` (it applies to that session only).
- If you must switch branches in this folder, tell the user, because their running projects pick up the change.

## 3. Test before opening the PR

- Test in a sandbox: a scratch folder, plus `WF_HOME=<scratch>/home` so `~/.workflow` isn't touched. Use `wf init`, `wf start --no-term`, and `claude -p ... --plugin-dir <repo>` for real runs. See CONTEXT.md, "How to test".
- Check that every Python file compiles and that `claude plugin validate .` passes.
- Report results honestly in the PR, including what was not tested.

## 4. Safety rules (never break these)

- **Never commit `.env` or keys.** Keys live in `~/.workflow/.env`; `.gitignore` covers `.env`.
- **The user is the only approver.** Never build anything that types into the Claude window, approves permission prompts, accepts the folder-trust dialog, or injects "messages from the human" into agents through tool output. Steering goes through the main window only (`[to agent] ...`, relayed with SendMessage).
- Never auto-install plugins or MCP servers without the user ticking them, and only from the official marketplace or URLs the user wrote.
- Hooks must stay a no-op outside folders that have `.workflow/`, because the plugin's hooks run in every Claude session.
- Don't print secret values when checking keys; report only the key names, lengths and format.

## 5. Talking to the user

The user (a software/robotics/CV/LLM engineer) writes quickly with typos. Answer in plain, simple English:
- short sections and tables;
- no jargon without explaining it;
- say clearly what was tested and what wasn't;
- ask before big design changes, using AskUserQuestion with a recommended option.
