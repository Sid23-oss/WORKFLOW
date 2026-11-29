---
name: intake
description: Fill in or check this project's workflow intake files (.workflow/intake/goal.md and resources.md) and the engineer's profile (~/.workflow/profile.md) by asking short questions. Use when the user says "new goal", "set up my profile", "/workflow:intake", or when run-goal finds an intake file incomplete.
---

# Intake

Goal: get three complete, compact input files with as few questions as possible.

If `wf check-intake` says this is not a workflow project, tell the user to run `wf init` in this folder (or `! wf init`) and stop.

1. Run `wf check-intake`. It lists every file that is missing or still has empty required fields. If it reports all OK, tell the user and stop.
2. **~/.workflow/profile.md** (filled once per engineer, shared by all projects): if it is incomplete, ask for the missing parts in at most 2 AskUserQuestion calls. Use multiSelect for "Domains I work in". Write the answers into the file under the existing headings.
3. **.workflow/intake/goal.md**: ask the user to describe the task in their own words, in free text. Then draft every section of goal.md from that description yourself, including the task split and testable acceptance criteria. Show the draft path and ask for the 1–3 things you could not infer (deadline, deploy target, token budget). Don't interrogate the user section by section.
4. **.workflow/intake/resources.md**: the code repo is this folder (`local_path: .`) unless the user names others. Ask for the privacy level (open/internal/secret, and explain each in one line), and the build/test commands if they can't be read from the repo. Fill the commands in by inspecting the repo where possible (package.json, pyproject, Makefile, CMakeLists, package.xml).
5. Run `wf check-intake` again and repeat for anything still missing.

Keep the files' headings exactly as they are, because the agents parse them. Never write secrets into these files: key names go in resources.md, and the values go in `~/.workflow/.env`.

`.workflow/intake/` is committed with the project, so the history shows what was asked; `.workflow/state/` is not.
