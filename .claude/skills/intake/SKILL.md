---
name: intake
description: Fill in or check the workflow intake files (intake/profile.md, intake/goal.md, intake/resources.md) by asking the engineer short questions. Use when the user says "new goal", "set up my profile", "/intake", or when /run-goal finds an intake file incomplete.
---

# Intake

Goal: get three complete, compact input files with as few questions as possible.

1. Run `python3 scripts/check_intake.py`. It lists every file that is missing or still has empty required fields. If it reports all OK, tell the user and stop.
2. **profile.md** (filled once per engineer): if it is incomplete, ask for the missing parts in at most 2 AskUserQuestion calls. Use multiSelect for "Domains I work in". Write the answers into the file under the existing headings.
3. **goal.md**: ask the user to describe today's task in their own words, in free text. Then draft every section of goal.md from that description yourself, including the task split and testable acceptance criteria. Show the draft path and ask for the 1–3 things you could not infer (deadline, deploy target, token budget). Don't interrogate the user section by section.
4. **resources.md**: ask for the repo path(s), the privacy level (open/internal/secret, and explain each in one line), and the build/test commands if they can't be read from the repo. Fill the commands in by inspecting the repo where possible (package.json, pyproject, Makefile, CMakeLists, package.xml).
5. Run `check_intake.py` again and repeat for anything still missing.

Keep the files' headings exactly as they are, because the agents parse them. Never write secrets into these files: key names go in resources.md, and the values go in `.env`.
