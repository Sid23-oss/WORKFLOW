"""Agent definitions for one project (used by server.py and `wf agents`).

  plugin defaults   ENGINE/agents/<name>.md          → Claude sees them as  workflow:<name>
  project override  PROJECT/.claude/agents/<name>.md → Claude sees it as    <name>
  project-only      PROJECT/.claude/agents/<new>.md  (a new role made for this project)
  switched off      PROJECT/.workflow/agents_off.json (the supervisor skips these)

Editing a plugin agent in the dashboard writes a project override, so other projects keep
the default. "Revert" deletes the override (a backup is kept). Claude Code picks up changes
for the next agent it starts.
"""
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common  # noqa: E402

BASE = common.ENGINE / "agents"
PLUGIN = "workflow"
NAME_RX = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
MODELS = {"haiku", "sonnet", "opus", "fable", "inherit"}
TOOL_RX = re.compile(r"^[A-Za-z0-9_*().:/ \-]+$")


class Bad(ValueError):
    pass


def proj_dir():
    if not common.is_project():
        raise Bad("not inside a workflow project (run `wf init` first)")
    return common.PROJECT / ".claude" / "agents"


def off_file():
    return common.DATA / "agents_off.json"


LIST_KEYS = {"skills"}


def parse(text):
    """Simple frontmatter: `key: value` lines, plus YAML lists (`key:` then `  - item`) for skills."""
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    meta, last = {}, None
    for line in m.group(1).splitlines():
        item = re.match(r"^\s+-\s+(.+)$", line)
        if item and last:
            if not isinstance(meta.get(last), list):
                meta[last] = []
            meta[last].append(item.group(1).strip().strip('"').strip("'"))
        elif ":" in line:
            k, v = line.split(":", 1)
            last = k.strip()
            v = v.strip()
            if last in LIST_KEYS and v:  # inline form: skills: a, b  or  [a, b]
                v = [x.strip().strip('"').strip("'") for x in v.strip("[]").split(",") if x.strip()]
            meta[last] = v
    return meta, m.group(2).lstrip("\n")


def render(meta, body):
    order = ["name", "description", "model", "disallowedTools", "tools", "skills"]
    keys = [k for k in order if meta.get(k)] + [k for k in meta if k not in order and meta[k]]
    lines = []
    for k in keys:
        v = meta[k]
        if isinstance(v, list):
            lines.append(f"{k}:")
            lines += [f"  - {x}" for x in v]
        else:
            lines.append(f"{k}: {v}")
    return "---\n" + "\n".join(lines) + "\n---\n" + body.strip() + "\n"


# ---------------------------------------------------------------- skills
def skill_dirs():
    """Where a skill named in an agent's `skills:` list can come from, in Claude's order of use."""
    dirs = []
    if common.is_project():
        dirs.append(("project", common.PROJECT / ".claude" / "skills"))
    dirs.append(("user", Path.home() / ".claude" / "skills"))
    return dirs


def find_skill(name):
    """Path to SKILL.md for a skill name (project/user skills, or plugin:skill from installed plugins)."""
    if ":" in name:
        plugin, skill = name.split(":", 1)
        for pl, root in installed_plugin_roots():
            if pl == plugin and (root / "skills" / skill / "SKILL.md").exists():
                return root / "skills" / skill / "SKILL.md", f"plugin {pl}"
        return None, "missing"
    for where, d in skill_dirs():
        f = d / name / "SKILL.md"
        if f.exists():
            return f, where
    return None, "missing"


def list_skills():
    """Project skills, with which agents preload them."""
    out = []
    users = {}
    for a in list_agents():
        for sk in a["skills"]:
            users.setdefault(sk, []).append(a["name"])
    seen = set()
    for where, d in skill_dirs():
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*/SKILL.md")):
            name = f.parent.name
            if name in seen:
                continue
            seen.add(name)
            meta, body = parse(f.read_text(errors="replace"))
            out.append({"name": name, "where": where, "description": meta.get("description", ""),
                        "lines": body.count("\n") + 1, "used_by": users.get(name, []), "path": str(f)})
    for sk, agents in users.items():  # referenced but not a project/user skill (plugin or missing)
        if sk not in seen:
            f, where = find_skill(sk)
            out.append({"name": sk, "where": where, "description": "", "lines": 0, "used_by": agents,
                        "path": str(f) if f else ""})
    return out


def read_skill(name):
    f, where = find_skill(name)
    if not f:
        raise Bad(f"skill {name} not found (looked in project, user and installed plugins)")
    return {"name": name, "where": where, "path": str(f), "text": f.read_text(errors="replace")}


# ---------------------------------------------------------------- installed plugins' agents
def installed_plugin_roots():
    """(plugin, folder) for plugins installed for this user, or locally for this project."""
    reg = common.read_json(Path.home() / ".claude" / "plugins" / "installed_plugins.json", {}).get("plugins", {})
    proj = str(common.PROJECT) if common.is_project() else None
    out = []
    for pid, entries in reg.items():
        plugin = pid.split("@")[0]
        if plugin == PLUGIN:
            continue  # our own agents are listed from BASE
        for e in entries if isinstance(entries, list) else [entries]:
            where = e.get("projectPath") or e.get("project")
            if e.get("scope") in ("user",) or (where and proj and str(Path(where).resolve()) == proj):
                root = Path(e.get("installPath", ""))
                if root.is_dir():
                    out.append((plugin, root))
                    break
    return out


def _info(path, source, off):
    meta, body = parse(path.read_text(errors="replace"))
    name = meta.get("name") or path.stem
    blocked = [t.strip() for t in meta.get("disallowedTools", "").split(",") if t.strip()]
    allowed = [t.strip() for t in meta.get("tools", "").split(",") if t.strip()]
    mcp = ("only: " + ", ".join(t for t in allowed if t.startswith("mcp__"))) if allowed else "all MCP servers"
    return {"name": name, "source": source, "use_as": f"{PLUGIN}:{name}" if source == "plugin" else name,
            "enabled": name not in off, "description": meta.get("description", ""),
            "model": meta.get("model", "inherit"), "disallowedTools": blocked, "tools": allowed, "mcp": mcp,
            "can_edit_code": "Edit" not in blocked and (not allowed or "Edit" in allowed),
            "skills": meta.get("skills") if isinstance(meta.get("skills"), list) else [],
            "body": body, "file": str(path)}


def list_agents():
    off = set(json.loads(off_file().read_text())) if off_file().exists() else set()
    pdir = common.PROJECT / ".claude" / "agents" if common.is_project() else None
    out, seen = [], set()
    for f in sorted(BASE.glob("*.md")):
        over = pdir / f.name if pdir else None
        out.append(_info(over, "override", off) if over and over.exists() else _info(f, "plugin", off))
        seen.add(f.stem)
    if pdir and pdir.is_dir():
        for f in sorted(pdir.glob("*.md")):
            if f.stem not in seen:
                out.append(_info(f, "project", off))
    for plugin, root in installed_plugin_roots():
        for f in sorted(root.glob("agents/*.md")):
            a = _info(f, "installed", off)
            a["name"] = f"{plugin}:{a['name']}"
            a["use_as"] = a["name"]
            a["enabled"] = a["name"] not in off
            out.append(a)
    return out


def _check(name, description, model, disallowed, body):
    if not NAME_RX.match(name or ""):
        raise Bad("name: 2-41 chars, lowercase letters, digits and '-', starting with a letter")
    if not description or "\n" in description or len(description) > 600:
        raise Bad("description: one line, 1-600 chars (it tells the supervisor when to use this agent)")
    if model not in MODELS and not re.match(r"^claude-[a-z0-9.\-]+$", model or ""):
        raise Bad(f"model: one of {', '.join(sorted(MODELS))} or a full claude-* model id")
    for t in disallowed:
        if not TOOL_RX.match(t):
            raise Bad(f"blocked tool '{t}' has odd characters")
    if not body.strip() or len(body) > 30000:
        raise Bad("instructions: 1-30000 chars")


def _backup(path, name):
    if path.exists():
        b = common.STATE_DIR / "agent_backups"
        b.mkdir(parents=True, exist_ok=True)
        (b / f"{name}-{int(time.time())}.md").write_text(path.read_text())


SKILL_RX = re.compile(r"^[a-z0-9][a-z0-9-]*(:[a-z0-9][a-z0-9-]*)?$")


def save(name, description, model, disallowed, body, skills=None):
    """Save for THIS project only (a plugin agent becomes a project override)."""
    if ":" in (name or ""):
        raise Bad(f"{name} belongs to an installed plugin and can't be edited; "
                  "create a project role as a copy of it instead")
    disallowed = [t.strip() for t in disallowed if t.strip()]
    _check(name, description, model, disallowed, body)
    skills = [x.strip() for x in (skills or []) if x and x.strip()]
    for sk in skills:
        if not SKILL_RX.match(sk):
            raise Bad(f"skill name '{sk}': lowercase letters, digits, '-' (and plugin:skill)")
    pdir = proj_dir()
    pdir.mkdir(parents=True, exist_ok=True)
    target = pdir / f"{name}.md"
    src = target if target.exists() else BASE / f"{name}.md"
    meta = parse(src.read_text())[0] if src.exists() else {}
    _backup(target, name)
    meta.update({"name": name, "description": description, "model": model,
                 "disallowedTools": ", ".join(disallowed)})
    if skills is not None:
        meta["skills"] = skills
    if not meta.get("skills"):
        meta.pop("skills", None)
    if not meta.get("tools"):
        meta.pop("tools", None)
    target.write_text(render(meta, body))
    return str(target)


def revert(name):
    """Drop this project's override; the plugin default is used again."""
    target = proj_dir() / f"{name}.md"
    if not (BASE / f"{name}.md").exists():
        raise Bad(f"{name} is not a plugin agent; nothing to revert to")
    if not target.exists():
        raise Bad(f"{name} has no override in this project")
    _backup(target, name)
    target.unlink()
    return f"{PLUGIN}:{name}"


def create(name, base):
    if not NAME_RX.match(name or ""):
        raise Bad("name: 2-41 chars, lowercase letters, digits and '-', starting with a letter")
    if any(a["name"] == name for a in list_agents()):
        raise Bad(f"an agent named {name} already exists")
    src = next((a for a in list_agents() if a["name"] == base), None)
    if base and not src:
        raise Bad(f"no agent named {base} to copy")
    if src:
        return save(name, f"(new role based on {base}) Describe when the supervisor should use this agent.",
                    src["model"], src["disallowedTools"] or ["Agent"], src["body"], src["skills"])
    body = ("You are a <role>. Describe the job, the rules, and what 'done' means.\n\n"
            "## Handoff protocol\n- Read `.workflow/state/handoffs/<TASK>.in.md` first.\n"
            "- Write `.workflow/state/handoffs/<TASK>.out.md` (max 40 lines) when finished.\n"
            "- Reply to the supervisor in max 8 lines: done / blocked / failed + reason + path.\n")
    return save(name, "Describe when the supervisor should use this agent.", "sonnet", ["Agent"], body)


def toggle(name, enabled):
    if not any(a["name"] == name for a in list_agents()):
        raise Bad(f"no agent named {name}")
    proj_dir()
    off = set(json.loads(off_file().read_text())) if off_file().exists() else set()
    (off.discard if enabled else off.add)(name)
    off_file().write_text(json.dumps(sorted(off)))
    return enabled


def table():
    """What the supervisor reads (wf agents): which subagent_type to use for each role."""
    rows = list_agents()
    w = max([len("use subagent_type")] + [len(a["use_as"]) for a in rows]) + 2
    lines = [f"{'use subagent_type':<{w}}{'source':<10}{'model':<9}{'status':<18}skills"]
    for a in rows:
        lines.append(f"{a['use_as']:<{w}}{a['source']:<10}{a['model']:<9}"
                     f"{'on' if a['enabled'] else 'OFF (do not use)':<18}{', '.join(a['skills']) or '-'}")
    lines.append("source: plugin = WORKFLOW default · override/project = this project · installed = another "
                 "installed plugin's agent")
    return "\n".join(lines)


if __name__ == "__main__":
    print(table())
