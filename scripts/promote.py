#!/usr/bin/env python3
"""Promote a project's own agent or skill into WORKFLOW, so every project gets it.

Follows the versioning rule: it NEVER writes to main and never pushes. It copies the file into
a WORKFLOW worktree on a `release/vX.Y.Z` branch (an existing one, else it creates
../WORKFLOW-dev on the next minor version) and commits it there. You finish that version and
open the PR as usual.

  promote.py agent <name> [--force]    .claude/agents/<name>.md  → agents/<name>.md
  promote.py skill <name> [--force]    .claude/skills/<name>/    → skills/<name>/
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import common


def git(*args, cwd=None, check=True):
    return subprocess.run(["git", *args], cwd=cwd or common.ENGINE, capture_output=True, text=True, check=check).stdout


def release_worktree():
    """(path, branch) of a WORKFLOW worktree on a release/ branch; create one if none."""
    cur, found = None, []
    for line in git("worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            cur = Path(line.split(" ", 1)[1])
        elif line.startswith("branch refs/heads/release/"):
            found.append((cur, line.split("refs/heads/", 1)[1]))
    if found:
        return found[0]
    ver = json.loads((common.ENGINE / ".claude-plugin" / "plugin.json").read_text())["version"]
    major, minor, _ = (int(x) for x in re.findall(r"\d+", ver)[:3])
    branch = f"release/v{major}.{minor + 1}.0"
    path = common.ENGINE.parent / "WORKFLOW-dev"
    if path.exists():
        sys.exit(f"{path} exists but is not a release/ worktree; move it or create the worktree yourself")
    git("fetch", "-q", "origin", check=False)
    base = "origin/main" if git("rev-parse", "--verify", "-q", "origin/main", check=False).strip() else "main"
    git("worktree", "add", "-q", str(path), "-b", branch, base)
    print(f"created {path} on new branch {branch} (from {base})")
    return path, branch


def main(argv):
    if len(argv) < 2 or argv[0] not in ("agent", "skill"):
        print(__doc__)
        return 1
    if not common.is_project():
        print("run this inside the project that owns the agent/skill")
        return 1
    kind, name, force = argv[0], argv[1], "--force" in argv
    if kind == "agent":
        src = common.PROJECT / ".claude" / "agents" / f"{name}.md"
    else:
        src = common.PROJECT / ".claude" / "skills" / name
    if not src.exists():
        print(f"{src} not found (only approved project agents/skills can be promoted)")
        return 1
    dev, branch = release_worktree()
    dst = dev / ("agents" if kind == "agent" else "skills") / (f"{name}.md" if kind == "agent" else name)
    if dst.exists() and not force:
        print(f"WORKFLOW already has {kind} '{name}' ({dst}). Use --force to replace the default for all projects.")
        return 1
    if kind == "agent":
        shutil.copy2(src, dst)
        text = dst.read_text()
        skills = re.findall(r"^\s+-\s+([a-z0-9-]+)\s*$", text.split("---", 2)[1], re.M) if text.startswith("---") else []
        missing = [s for s in skills if not (dev / "skills" / s).exists()]
        if missing:
            print(f"note: this agent preloads project skills not in WORKFLOW yet: {', '.join(missing)}. "
                  f"Promote them too: wf promote skill <name>")
    else:
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)
    git("add", str(dst.relative_to(dev)), cwd=dev)
    git("commit", "-q", "-m", f"Promote {kind} '{name}' from project {common.PROJECT.name}", cwd=dev)
    common.append_event({"kind": "note", "agent": "human", "text": f"promoted {kind} {name} to WORKFLOW ({branch})"})
    print(f"promoted {kind} '{name}' → {dst}  (committed on {branch}, not pushed)")
    print("It reaches all projects after that version is finished, merged into main and pulled.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
