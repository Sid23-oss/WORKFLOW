#!/usr/bin/env python3
"""New agents and skills drafted by the architect, waiting for the human's approval (Gate 1).

Drafts live in .workflow/state/drafts/ and are NOT used by Claude until approved:
  .workflow/state/drafts/agents/<name>.md
  .workflow/state/drafts/skills/<name>/SKILL.md   (plus optional supporting files)
Approving moves them into the project's .claude/agents/ or .claude/skills/ (this project only;
`wf promote` can later copy them into WORKFLOW for every project).

  drafts.py list                       what is waiting, and whether each draft is valid
  drafts.py validate                   check every draft (exit 1 if any problem)
  drafts.py show agent|skill <name>    print a draft
  drafts.py approve agent|skill <name>   (or: approve --all)   move into .claude/ (human said yes)
  drafts.py reject agent|skill <name>  move to drafts/rejected/
  drafts.py examples                   local skill/agent files to learn the format from (read-only)
  drafts.py sources                    the only web sources the architect may read for reference
"""
import json
import re
import shutil
import sys
import time
from pathlib import Path

import common

sys.path.insert(0, str(common.ENGINE / "dashboard"))
import agents_api  # noqa: E402

D = common.STATE_DIR / "drafts"
MAX_SKILL_LINES = 200  # preloaded skills are injected whole into the agent's context: keep them short
SECRET_RX = re.compile(r"(sk-[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY)")
REFERENCE_SOURCES = [
    "https://github.com/anthropics/skills",
    "https://github.com/anthropics/claude-plugins-official",
]


def drafts():
    out = []
    for f in sorted((D / "agents").glob("*.md")):
        out.append(("agent", f.stem, f))
    for f in sorted((D / "skills").glob("*/SKILL.md")):
        out.append(("skill", f.parent.name, f))
    return out


def problems(kind, name, path):
    text = path.read_text(errors="replace")
    meta, body = agents_api.parse(text)
    p = []
    if not agents_api.NAME_RX.match(name):
        p.append("name: lowercase letters, digits and '-', 2-41 chars")
    if meta.get("name") and meta["name"] != name:
        p.append(f"frontmatter name '{meta['name']}' differs from the file name '{name}'")
    if not meta.get("description"):
        p.append("missing description (it tells Claude when to use it)")
    if SECRET_RX.search(text):
        p.append("looks like it contains a secret key: remove it")
    if kind == "agent":
        if any(a["name"] == name for a in agents_api.list_agents()):
            p.append(f"an agent named {name} already exists in this project")
        model = meta.get("model", "")
        if model not in agents_api.MODELS and not re.match(r"^claude-[a-z0-9.\-]+$", model):
            p.append(f"model must be one of {', '.join(sorted(agents_api.MODELS))}")
        blocked = [t.strip() for t in str(meta.get("disallowedTools", "")).split(",")]
        if "Agent" not in blocked:
            p.append("disallowedTools must include Agent (agents may not start more agents)")
        if meta.get("tools"):
            p.append("use disallowedTools, not a tools list (a tools list hides MCP tools)")
        if "handoffs/" not in body:
            p.append("instructions must include the handoff protocol (.workflow/state/handoffs/...)")
        skills = meta.get("skills") if isinstance(meta.get("skills"), list) else []
        draft_skills = {n for k, n, _ in drafts() if k == "skill"}
        for sk in skills:
            if sk not in draft_skills and agents_api.find_skill(sk)[0] is None:
                p.append(f"skill '{sk}' is neither a draft nor an existing skill")
    else:
        lines = body.count("\n") + 1
        if lines > MAX_SKILL_LINES:
            p.append(f"{lines} lines: keep skills under {MAX_SKILL_LINES} (they are loaded whole into the agent)")
        if (common.PROJECT / ".claude" / "skills" / name).exists():
            p.append(f"a skill named {name} already exists in this project")
    return p


def cmd_list(validate_only=False):
    ds = drafts()
    if not ds:
        print("no drafts waiting")
        return 0
    bad = 0
    for kind, name, path in ds:
        meta, body = agents_api.parse(path.read_text(errors="replace"))
        pr = problems(kind, name, path)
        bad += bool(pr)
        extra = ""
        if kind == "agent":
            sk = meta.get("skills") if isinstance(meta.get("skills"), list) else []
            extra = f" model={meta.get('model', '?')} skills={', '.join(sk) or '-'}"
        else:
            extra = f" {body.count(chr(10)) + 1} lines"
        print(f"{kind:<6}{name:<28}{'OK' if not pr else 'FIX':<5}{extra}")
        print(f"      {str(meta.get('description', ''))[:110]}")
        for x in pr:
            print(f"      ! {x}")
        print(f"      file: {path.relative_to(common.PROJECT)}")
    return 1 if (validate_only and bad) else 0


def _find(kind, name):
    path = D / "agents" / f"{name}.md" if kind == "agent" else D / "skills" / name / "SKILL.md"
    if not path.exists():
        sys.exit(f"no {kind} draft named {name}")
    return path


def approve(kind, name, approved_now=()):
    path = _find(kind, name)
    pr = problems(kind, name, path)
    if kind == "agent":  # its draft skills must be approved first (or in the same --all)
        meta, _ = agents_api.parse(path.read_text())
        pending = [s for s in (meta.get("skills") or []) if (D / "skills" / s).exists() and s not in approved_now]
        if pending:
            pr.append(f"approve its draft skills first: {', '.join(pending)}")
    if pr:
        print(f"{kind} {name}: not approved:\n  ! " + "\n  ! ".join(pr))
        return False
    if kind == "agent":
        dst = common.PROJECT / ".claude" / "agents" / f"{name}.md"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), dst)
    else:
        dst = common.PROJECT / ".claude" / "skills" / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path.parent), dst)
    common.append_event({"kind": "note", "agent": "human", "text": f"approved new {kind}: {name}"})
    print(f"{kind} {name}: approved → {dst.relative_to(common.PROJECT)}")
    return True


def reject(kind, name):
    path = _find(kind, name)
    src = path if kind == "agent" else path.parent
    dst = D / "rejected" / f"{kind}-{name}-{int(time.time())}"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), dst)
    common.append_event({"kind": "note", "agent": "human", "text": f"rejected new {kind}: {name}"})
    print(f"{kind} {name}: rejected (kept in {dst.relative_to(common.PROJECT)})")


def examples():
    roots = [Path.home() / ".claude" / "plugins" / "marketplaces"]
    shown = 0
    print("Local, read-only examples of good skills/agents (format and style only, never copy secrets or install):")
    for r in roots:
        for f in sorted(r.glob("*/plugins/*/skills/*/SKILL.md"))[:12] + sorted(r.glob("*/plugins/*/agents/*.md"))[:6]:
            print(f"  {f}")
            shown += 1
    if not shown:
        print("  (none found: run `claude plugin marketplace update claude-plugins-official`)")
    return 0


def sources():
    print("Web sources the architect may READ for reference (never install, never send project code):")
    for s in REFERENCE_SOURCES:
        print(f"  {s}")
    known = common.read_json(Path.home() / ".claude" / "plugins" / "known_marketplaces.json", {})
    for name, m in known.items():
        src = (m.get("source") or {})
        repo = src.get("repo") or src.get("url")
        if repo and name not in ("claude-plugins-official",):
            print(f"  {repo if str(repo).startswith('http') else 'https://github.com/' + str(repo)}   (marketplace you added: {name})")
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[0] not in ("examples", "sources") and not common.is_project():
        print("not inside a workflow project")
        return 1
    cmd = argv[0]
    if cmd == "list":
        return cmd_list()
    if cmd == "validate":
        return cmd_list(validate_only=True)
    if cmd == "show" and len(argv) == 3:
        print(_find(argv[1], argv[2]).read_text())
        return 0
    if cmd == "approve" and argv[1:] == ["--all"]:
        ok, done = True, []
        for kind in ("skill", "agent"):  # skills first, so agents that use them can follow
            for k, n, _ in drafts():
                if k == kind:
                    if approve(k, n, approved_now=done):
                        done.append(n)
                    else:
                        ok = False
        return 0 if ok else 1
    if cmd == "approve" and len(argv) == 3:
        return 0 if approve(argv[1], argv[2]) else 1
    if cmd == "reject" and len(argv) == 3:
        reject(argv[1], argv[2])
        return 0
    if cmd == "examples":
        return examples()
    if cmd == "sources":
        return sources()
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
