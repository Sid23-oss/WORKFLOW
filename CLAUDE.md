# WORKFLOW repository

This repo is the **WORKFLOW** multi-agent orchestration, installed as the Claude Code plugin `workflow`. The local folder is the **live** installed plugin, so changes here affect all of the user's projects.

Before changing anything, follow the rules and read the context:

@docs/RULES.md
@docs/CONTEXT.md

The short version of the most important rule: every change goes on a `release/vX.Y.Z` branch. When the version is complete, bump `.claude-plugin/plugin.json`, add the `CHANGELOG.md` entry, open a PR into `main`, and tag `vX.Y.Z` after the user merges it. Never commit to `main` directly.
