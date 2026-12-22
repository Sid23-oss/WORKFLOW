#!/usr/bin/env python3
"""Claude Code's per-agent agent-<id>.meta.json files, shared by the dashboard, the hook and the watchdog.
Only .meta.json files are read here, never transcripts."""
import json
import os
import re
from pathlib import Path


def claude_dirs():
    """Claude Code config folders: $CLAUDE_CONFIG_DIR plus every ~/.claude* (several accounts)."""
    if os.environ.get("WF_CLAUDE_DIRS"):  # tests
        return [Path(d) for d in os.environ["WF_CLAUDE_DIRS"].split(os.pathsep) if d]
    dirs = [Path(os.environ["CLAUDE_CONFIG_DIR"])] if os.environ.get("CLAUDE_CONFIG_DIR") else []
    home = Path.home()
    dirs += sorted(d for d in home.glob(".claude*") if d.is_dir())
    seen, out = set(), []
    for d in dirs:
        r = d.resolve()
        if r not in seen:
            seen.add(r)
            out.append(d)
    return out


def project_slug(path):
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def short_role(name):
    return name.split(":", 1)[1] if isinstance(name, str) and name.startswith("workflow:") else (name or "agent")


def meta_files(root):
    """<config>/projects/<slug>/<session>/subagents/**/agent-<id>.meta.json of this project."""
    slug, out = project_slug(root), []
    for d in claude_dirs():
        base = d / "projects" / slug
        if base.is_dir():
            out += base.glob("*/subagents/**/agent-*.meta.json")
    return out


def ended_ids(root):
    """toolUseIds and agent ids of every agent whose meta says it finished."""
    ids = set()
    for f in meta_files(root):
        try:
            m = json.loads(f.read_text())
            if m.get("finished"):
                ids.update(i for i in (m.get("toolUseId"), f.name[len("agent-"):-len(".meta.json")]) if i)
        except (OSError, ValueError, AttributeError):
            continue
    return ids
