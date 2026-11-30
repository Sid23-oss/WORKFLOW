#!/usr/bin/env python3
"""Your engineer profile: your own .md/.txt file, wherever you keep it. WORKFLOW only READS it.

WORKFLOW never edits, moves or copies your profile, and never commits it anywhere. The hooks also
block Claude and every agent from editing it (Edit/Write/NotebookEdit). Each run reads the file as
it is at that moment, so your changes apply to the next run.

Which profile a project uses:
  1. the project's own override, if set   (.workflow/project.json → "profile")
  2. otherwise a profile file you put in the project's intake folder
     (.workflow/intake/<any name>.md or .txt that is not goal/resources/human_feedback/polish_requests;
      names with profile/resume/cv win if there are several)
  3. otherwise your profile for all projects   (~/.workflow/config.json → "profile")
  4. otherwise an old ~/.workflow/profile.md, if you filled it in (v0.2)

A run confirms the profile with you before planning, then records its fingerprint. At every stage
`check` compares the file with that fingerprint, so an edit or a new path is never missed.

  profile.py set <path>              your profile for every project
  profile.py set <path> --project    this project only (overrides the one above)
  profile.py unset [--project]       forget the path (your file is not touched)
  profile.py show                    which profile this project uses, and when it last changed
  profile.py path                    print only the path (exit 1 if none)
  profile.py lock                    record path + fingerprint for this run (after the user confirmed it)
  profile.py check                   exit 0 unchanged · 3 CHANGED since lock · 4 not confirmed yet
"""
import hashlib
import os
import re
import sys
import time
from pathlib import Path

import common

CONFIG = common.WF_HOME / "config.json"
LEGACY = common.WF_HOME / "profile.md"
TEMPLATE = common.ENGINE / "templates" / "profile.md"
SUFFIXES = {".md", ".markdown", ".txt"}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
INTAKE_FILES = {"goal.md", "resources.md", "human_feedback.md", "polish_requests.md", "readme.md"}
LIKELY = re.compile(r"profile|resume|cv", re.I)


def intake_candidates(proj=None):
    """Profile-like files the user put in the project's intake folder, most likely first."""
    proj = proj or common.PROJECT
    if not proj:
        return []
    d = Path(proj) / ".workflow" / "intake"
    files = [f for f in d.glob("*") if f.is_file() and f.suffix.lower() in SUFFIXES
             and f.name.lower() not in INTAKE_FILES and not f.name.startswith(".")]
    return sorted(files, key=lambda f: (not LIKELY.search(f.name), f.name.lower()))


def _project_file(proj):
    return Path(proj) / ".workflow" / "project.json"


def _display(p):
    p = str(p)
    home = str(Path.home())
    return "~" + p[len(home):] if p.startswith(home + "/") else p


def resolve(proj=None):
    """(path, source) for the profile this project uses; (None, None) if there is none.
    source is "project", "all projects" or "old ~/.workflow/profile.md"."""
    proj = proj or common.PROJECT
    if proj:
        p = common.read_json(_project_file(proj), {}).get("profile")
        if p:
            return Path(p).expanduser(), "project"
        cands = intake_candidates(proj)
        if cands:
            return cands[0], "intake folder"
    p = common.read_json(CONFIG, {}).get("profile")
    if p:
        return Path(p).expanduser(), "all projects"
    if LEGACY.exists() and TEMPLATE.exists() and LEGACY.read_text() != TEMPLATE.read_text():
        return LEGACY, "old ~/.workflow/profile.md"
    return None, None


def problem(path):
    """Why this path can't be used as a profile, or None."""
    if not path.exists():
        return f"{_display(path)} does not exist"
    if not path.is_file():
        return f"{_display(path)} is not a file"
    if path.suffix.lower() not in SUFFIXES:
        return f"{_display(path)}: use a Markdown or text file ({', '.join(sorted(SUFFIXES))})"
    try:
        path.resolve().relative_to(common.ENGINE.resolve())
        return ("it is inside the WORKFLOW folder, which Claude Code copies into its plugin cache: "
                "keep your profile outside WORKFLOW")
    except ValueError:
        pass
    if not path.read_text(errors="replace").strip():
        return f"{_display(path)} is empty"
    return None


def is_protected(file_path):
    """True if file_path is the profile in use (agents may read it, never change it)."""
    if not file_path:
        return False
    prof, _ = resolve()
    if not prof:
        return False
    try:
        return Path(file_path).expanduser().resolve() == prof.resolve()
    except OSError:
        return False


def status_line(proj=None):
    """One line for `wf start` and the session context."""
    path, src = resolve(proj)
    if not path:
        return "profile: none set. Tell WORKFLOW where yours is: wf profile set <path-to-your-profile.md>"
    pr = problem(path) if src != "old ~/.workflow/profile.md" else None
    if pr:
        return f"profile: PROBLEM: {pr}. Fix it with: wf profile set <path>"
    changed = time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))
    line = f"profile: {_display(path)}  ({src}; read-only; last changed {changed})"
    others = [f.name for f in intake_candidates(proj) if f != path]
    if others and src == "intake folder":
        line += f"  [other files in intake: {', '.join(others)}; pick one with wf profile set <path> --project]"
    return line


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]


def cmd_lock():
    path, src = resolve()
    if not path or not path.exists():
        print("no profile to confirm: wf profile set <path>")
        return 1
    st = common.load_state()
    st["profile"] = {"path": str(path), "source": src, "sha": fingerprint(path), "at": common.now()}
    common.write_json(common.STATE, st)
    common.append_event({"kind": "note", "agent": "human", "text": f"profile confirmed: {_display(path)}"})
    print(f"profile confirmed for this run: {_display(path)} (fingerprint {st['profile']['sha']})")
    return 0


def cmd_check():
    rec = common.load_state().get("profile")
    if not rec:
        print("NOT CONFIRMED: show the user the inputs (wf check-intake --summary), ask, then run wf profile lock")
        return 4
    path, _ = resolve()
    old = Path(rec["path"])
    if not path or not path.exists():
        print(f"CHANGED: the confirmed profile {_display(old)} is gone or no longer set")
        return 3
    if path.resolve() != old.resolve():
        print(f"CHANGED: the profile is now {_display(path)} (was {_display(old)} when confirmed)")
        return 3
    if fingerprint(path) != rec["sha"]:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))
        print(f"CHANGED: {_display(path)} was edited at {when}, after it was confirmed for this run")
        return 3
    print(f"unchanged: {_display(path)}")
    return 0


def cmd_set(path_arg, project):
    path = Path(path_arg).expanduser()
    if not path.is_absolute():
        path = Path(os.getcwd()) / path
    path = path.resolve()
    pr = problem(path)
    if pr:
        print(f"not set: {pr}")
        return 1
    if project:
        if not common.is_project():
            print("--project: run this inside a workflow project")
            return 1
        f = _project_file(common.PROJECT)
        info = common.read_json(f, {})
        info["profile"] = str(path)
        common.write_json(f, info)
        print(f"this project ({common.PROJECT.name}) now uses {_display(path)} (read-only)")
    else:
        common.WF_HOME.mkdir(parents=True, exist_ok=True)
        c = common.read_json(CONFIG, {})
        c["profile"] = str(path)
        common.write_json(CONFIG, c)
        print(f"every project now uses {_display(path)} (read-only; a project can override it with --project)")
    common.append_event({"kind": "note", "agent": "human", "text": f"profile set: {_display(path)}"})
    return 0


def cmd_unset(project):
    f = _project_file(common.PROJECT) if project and common.is_project() else CONFIG
    if project and not common.is_project():
        print("--project: run this inside a workflow project")
        return 1
    info = common.read_json(f, {})
    old = info.pop("profile", None)
    common.write_json(f, info)
    print(f"forgot {_display(old)} (the file itself was not touched)" if old else "nothing was set")
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    project = "--project" in argv
    args = [a for a in argv if a != "--project"]
    if args[0] == "set" and len(args) == 2:
        return cmd_set(args[1], project)
    if args[0] == "unset":
        return cmd_unset(project)
    if args[0] == "path":
        path, _ = resolve()
        if not path or not path.exists():
            print("none: wf profile set <path>")
            return 1
        print(path)
        return 0
    if args[0] == "lock":
        return cmd_lock()
    if args[0] == "check":
        return cmd_check()
    if args[0] == "show":
        print(status_line())
        path, src = resolve()
        if path and src == "project":
            other = common.read_json(CONFIG, {}).get("profile")
            print(f"  (your profile for all projects: {_display(other) if other else 'not set'})")
        print("  WORKFLOW only reads this file; agents are blocked from editing it.")
        return 0 if path else 1
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
