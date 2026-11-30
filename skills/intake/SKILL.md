---
name: intake
description: Fill in or check this project's workflow intake files (.workflow/intake/goal.md and resources.md) and check that the engineer's own profile file is set (read-only) by asking short questions. Use when the user says "new goal", "set up my profile", "/workflow:intake", or when run-goal finds an intake file incomplete.
---

# Intake

Goal: get three complete, compact input files with as few questions as possible.

If `wf check-intake` says this is not a workflow project, tell the user to run `wf init` in this folder (or `! wf init`) and stop.

1. Run `wf check-intake`. It lists every file that is missing or still has empty required fields. If it reports all OK, tell the user and stop.
2. **The engineer's profile** is the user's own .md/.txt file, kept wherever they like. WORKFLOW only reads it: never edit, rewrite, copy or create it, and never ask the user to fill in a template. WORKFLOW finds it by itself: a project override, else a profile file the user put in `.workflow/intake/` (any .md/.txt that isn't goal/resources/human_feedback/polish_requests), else their profile for all projects. If `wf check-intake` says none was found, ask the user where it is and have them run `! wf profile set <path> --project` (this project) or `! wf profile set <path>` (every project), or put the file in `.workflow/intake/`. Then run `wf profile show` and Read the file to learn their domains, stack and preferences.
3. **.workflow/intake/goal.md**: ask the user to describe the task in their own words, in free text. Then draft every section of goal.md from that description yourself, including the task split and testable acceptance criteria. Show the draft path and ask for the 1–3 things you could not infer (deadline, deploy target, token budget). Don't interrogate the user section by section.
4. **.workflow/intake/resources.md**: the code repo is this folder (`local_path: .`) unless the user names others. Ask for the privacy level (open/internal/secret, and explain each in one line), and the build/test commands if they can't be read from the repo. Fill the commands in by inspecting the repo where possible (package.json, pyproject, Makefile, CMakeLists, package.xml).
5. Run `wf check-intake` again and repeat for anything still missing.

Keep the files' headings exactly as they are, because the agents parse them. Never write secrets into these files: key names go in resources.md, and the values go in `~/.workflow/.env`.

`.workflow/intake/` is committed with the project, so the history shows what was asked; `.workflow/state/` is not.
