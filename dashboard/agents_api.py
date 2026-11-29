"""Read / edit / create / switch off agent definitions in .claude/agents/ (used by server.py).
Claude Code picks up changes for the next agent it starts (no restart needed)."""
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AGENTS = ROOT / ".claude" / "agents"
BACKUPS = ROOT / "state" / "agent_backups"
NAME_RX = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
MODELS = {"haiku", "sonnet", "opus", "fable", "inherit"}
TOOL_RX = re.compile(r"^[A-Za-z0-9_*().:/ \-]+$")
READONLY_NOTE = "Edit, NotebookEdit, Agent"


class Bad(ValueError):
    pass


def parse(text):
    m = re.match(r"^---\n(.*?)\n---\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, m.group(2).lstrip("\n")


def render(meta, body):
    order = ["name", "description", "model", "disallowedTools", "tools"]
    keys = [k for k in order if meta.get(k)] + [k for k in meta if k not in order and meta[k]]
    return "---\n" + "\n".join(f"{k}: {meta[k]}" for k in keys) + "\n---\n" + body.strip() + "\n"


def path_of(name, enabled=True):
    return AGENTS / (f"{name}.md" if enabled else f"{name}.md.off")


def list_agents():
    out = []
    for f in sorted(AGENTS.glob("*.md")) + sorted(AGENTS.glob("*.md.off")):
        meta, body = parse(f.read_text(errors="replace"))
        name = meta.get("name") or f.name.split(".")[0]
        blocked = [t.strip() for t in meta.get("disallowedTools", "").split(",") if t.strip()]
        allowed = [t.strip() for t in meta.get("tools", "").split(",") if t.strip()]
        mcp = ("only: " + ", ".join(t for t in allowed if t.startswith("mcp__"))) if allowed else \
              ("none" if any(b in ("mcp__*",) for b in blocked) else "all MCP servers")
        out.append({"name": name, "file": f.name, "enabled": f.suffix == ".md",
                    "description": meta.get("description", ""), "model": meta.get("model", "inherit"),
                    "disallowedTools": blocked, "tools": allowed, "mcp": mcp,
                    "can_edit_code": "Edit" not in blocked and (not allowed or "Edit" in allowed),
                    "body": body, "mtime": f.stat().st_mtime})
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


def save(name, description, model, disallowed, body):
    disallowed = [t.strip() for t in disallowed if t.strip()]
    _check(name, description, model, disallowed, body)
    target = path_of(name, True) if path_of(name, True).exists() or not path_of(name, False).exists() \
        else path_of(name, False)
    meta = {}
    if target.exists():
        old = target.read_text()
        BACKUPS.mkdir(parents=True, exist_ok=True)
        (BACKUPS / f"{name}-{int(time.time())}.md").write_text(old)
        meta, _ = parse(old)
    meta.update({"name": name, "description": description, "model": model,
                 "disallowedTools": ", ".join(disallowed)})
    meta.pop("tools", None) if "tools" in meta and not meta["tools"] else None
    target.write_text(render(meta, body))
    return target.name


def create(name, base):
    if path_of(name, True).exists() or path_of(name, False).exists():
        raise Bad(f"an agent named {name} already exists")
    src = next((a for a in list_agents() if a["name"] == base), None)
    if base and not src:
        raise Bad(f"no agent named {base} to copy")
    if src:
        body = src["body"]
        desc = f"(new role based on {base}) Describe when the supervisor should use this agent."
        return save(name, desc, src["model"], src["disallowedTools"], body)
    body = ("You are a <role>. Describe the job, the rules, and what 'done' means.\n\n"
            "## Handoff protocol\n- Read `state/handoffs/<TASK>.in.md` first.\n"
            "- Write `state/handoffs/<TASK>.out.md` (max 40 lines) when finished.\n"
            "- Reply to the supervisor in max 8 lines: done / blocked / failed + reason + path.\n")
    return save(name, "Describe when the supervisor should use this agent.", "sonnet", ["Agent"], body)


def toggle(name, enabled):
    on, off = path_of(name, True), path_of(name, False)
    if enabled and off.exists():
        off.rename(on)
    elif not enabled and on.exists():
        on.rename(off)
    elif not on.exists() and not off.exists():
        raise Bad(f"no agent named {name}")
    return enabled
