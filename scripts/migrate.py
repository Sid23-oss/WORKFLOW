#!/usr/bin/env python3
"""Keep each project's WORKFLOW files up to date when WORKFLOW gets a new version.

Each project records what it has in .workflow/project.json:  {"schema": N, "engine_version": "x.y.z", ...}
Projects made before this existed count as schema 1. When the engine's SCHEMA is newer, the
steps below run in order. Rules for every step:
  - only ADD what is missing; never overwrite something the user changed
  - back up every file before touching it (.workflow/state/backups/<time>/...)
  - never commit; the user sees the changes in `git status`

Runs automatically (quietly) from the SessionStart hook and from `wf start`.
  migrate.py              upgrade this project if needed, print what changed
  migrate.py --all        upgrade every project registered in ~/.workflow/projects.json
  migrate.py --check      only say whether an upgrade is needed
"""
import json
import shutil
import sys
import time
from pathlib import Path

import common

SCHEMA = 2  # bump when a release needs a new step below, and add the step


def engine_version():
    return common.read_json(common.ENGINE / ".claude-plugin" / "plugin.json", {}).get("version", "?")


def project_info(proj: Path):
    return common.read_json(proj / ".workflow" / "project.json", {"schema": 1})


def register(proj: Path):
    """Remember every workflow project, so `wf upgrade --all` can find them."""
    reg = common.read_json(common.WF_HOME / "projects.json", {"projects": []})
    p = str(proj.resolve())
    if p not in reg["projects"]:
        reg["projects"].append(p)
        common.write_json(common.WF_HOME / "projects.json", reg)


class Upgrade:
    def __init__(self, proj: Path):
        self.proj = proj
        self.stamp = time.strftime("%Y%m%d-%H%M%S")
        self.changes = []

    def backup(self, path: Path):
        if path.exists():
            dst = self.proj / ".workflow" / "state" / "backups" / self.stamp / path.relative_to(self.proj)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)

    # --- steps (each idempotent) -------------------------------------------------
    def settings(self):
        """Add new permission rules and the usage status line from the current template."""
        f = self.proj / ".claude" / "settings.json"
        tmpl = json.loads((common.ENGINE / "templates" / "project-settings.json").read_text())
        cur = common.read_json(f, {})
        before = json.dumps(cur, sort_keys=True)
        perms = cur.setdefault("permissions", {})
        added = []
        for kind in ("allow", "deny"):
            lst = perms.setdefault(kind, [])
            for rule in tmpl["permissions"].get(kind, []):
                if rule not in lst:
                    lst.append(rule)
                    added.append(rule)
        if "statusLine" not in cur and "statusLine" in tmpl:
            cur["statusLine"] = tmpl["statusLine"]
            added.append("statusLine (plan usage)")
        if json.dumps(cur, sort_keys=True) != before:
            self.backup(f)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(cur, indent=2) + "\n")
            self.changes.append(f".claude/settings.json: added {', '.join(added)}")

    def intake_files(self):
        """New intake templates that didn't exist when the project was made."""
        for t in sorted((common.ENGINE / "templates" / "intake").glob("*.md")):
            dst = self.proj / ".workflow" / "intake" / t.name
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(t, dst)
                self.changes.append(f".workflow/intake/{t.name}: added")

    def folders(self):
        for d in ("state/handoffs", "state/drafts/agents", "state/drafts/skills"):
            p = self.proj / ".workflow" / d
            if not p.exists():
                p.mkdir(parents=True)
        gi = self.proj / ".workflow" / ".gitignore"
        if not gi.exists():
            gi.write_text("# run data: logs, tokens, handoffs, drafts (intake/ IS committed)\nstate/\n")
            self.changes.append(".workflow/.gitignore: added")

    STEPS = {2: ["settings", "intake_files", "folders"]}

    def run(self, force=False):
        info = project_info(self.proj)
        have = int(info.get("schema", 1))
        if have >= SCHEMA and not force:
            return []
        for target in range(have + 1, SCHEMA + 1):
            for step in self.STEPS.get(target, []):
                getattr(self, step)()
        # the generic steps are idempotent: run them on force too
        if force:
            for step in ("settings", "intake_files", "folders"):
                getattr(self, step)()
        hist = info.get("history", [])
        hist.append({"from": have, "to": SCHEMA, "engine": engine_version(), "at": self.stamp,
                     "changes": self.changes})
        common.write_json(self.proj / ".workflow" / "project.json",
                          {**info, "schema": SCHEMA, "engine_version": engine_version(), "history": hist[-20:]})
        register(self.proj)
        return self.changes


def upgrade(proj: Path, quiet=False):
    changes = Upgrade(proj).run()
    if changes and not quiet:
        print(f"{proj.name}: upgraded to WORKFLOW {engine_version()} (backups in .workflow/state/backups/)")
        for c in changes:
            print("  -", c)
    return changes


def needs_upgrade(proj: Path):
    return int(project_info(proj).get("schema", 1)) < SCHEMA


def main(argv):
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv and argv[0] == "--all":
        reg = common.read_json(common.WF_HOME / "projects.json", {"projects": []})
        if not reg["projects"]:
            print("no registered projects yet (they register on wf init / wf start / first session)")
        for p in reg["projects"]:
            path = Path(p)
            if not (path / ".workflow").is_dir():
                print(f"{p}: gone, skipped")
                continue
            if not upgrade(path):
                print(f"{path.name}: up to date")
        return 0
    if not common.is_project():
        print("not inside a workflow project")
        return 1
    if argv and argv[0] == "--check":
        print("upgrade needed" if needs_upgrade(common.PROJECT) else "up to date")
        return 0
    if not upgrade(common.PROJECT):
        print(f"{common.PROJECT.name}: up to date (schema {SCHEMA}, WORKFLOW {engine_version()})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
