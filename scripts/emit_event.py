#!/usr/bin/env python3
"""Claude Code hook handler. Turns hook payloads into compact events in
state/events.jsonl (the dashboard tails it), keeps track of which subagents are live,
refreshes token counts, and runs the watchdog on PreToolUse (exit 2 = block the call).

Must never crash Claude Code: every error is swallowed and the call is allowed."""
import fcntl
import json
import sys
from pathlib import Path

sys.path.insert(0, __import__("os").path.dirname(__file__))
from common import PROJECT as _PROJECT, STATE_DIR, append_event, is_project, now, read_json, write_json  # noqa: E402


def common_project():
    return _PROJECT

LIVE = STATE_DIR / "agents_live.json"
COUNTER = STATE_DIR / "hook_counter.json"
AGENT_TOOLS = ("Agent", "Task")


def norm(name):
    """Plugin agents arrive as 'workflow:explorer'; show and store them as 'explorer'."""
    return name.split(":", 1)[1] if isinstance(name, str) and name.startswith("workflow:") else name


def short(v, n=200):
    s = v if isinstance(v, str) else json.dumps(v, default=str)
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1] + "…"


def tool_summary(tool, tin):
    if not isinstance(tin, dict):
        return short(tin)
    for k in ("command", "file_path", "pattern", "path", "url", "query", "description", "task"):
        if tin.get(k):
            return short(tin[k], 160)
    return short(tin, 160)


def who(data, live):
    """Which agent made this call? Claude Code puts agent_id/agent_type on every call made
    inside a subagent, so a call without them comes from the main session."""
    if data.get("agent_type"):
        return norm(data["agent_type"])
    aid = data.get("agent_id")
    if aid:
        return live.get("names", {}).get(aid, f"agent-{aid[:6]}")
    return "supervisor"


def meta_for(data, aid):
    """Claude Code's <session>/subagents/agent-<id>.meta.json: toolUseId, parentAgentId, spawnDepth.
    Not there yet at SubagentStart, but it is by the agent's first tool call."""
    try:
        if data.get("agent_transcript_path"):
            return read_json(Path(data["agent_transcript_path"]).with_suffix(".meta.json"), {})
        if aid and data.get("transcript_path"):
            d = Path(data["transcript_path"]).with_suffix("") / "subagents"
            return read_json(d / f"agent-{aid}.meta.json", {})
    except (OSError, ValueError, TypeError):
        pass
    return {}


def link(live, aid, key, parent=None, parent_id=None):
    """Remember which live entry and which parent belong to agent_id."""
    entry = live["live"].get(key)
    if entry:
        entry["agent_id"] = aid
        parent, parent_id = entry.get("parent"), entry.get("parent_id")
    if not parent:
        return {}
    links = live.setdefault("parents", {})
    links[aid] = {"parent": parent, "parent_id": parent_id}
    for old in list(links)[:-300]:
        del links[old]
    return links[aid]


def parent_of(data, live, aid):
    """{"parent": role, "parent_id": agent_id or None} for a subagent, {} if it can't be known."""
    if not aid:
        return {}
    known = live.get("parents", {}).get(aid)
    if known:
        return known
    meta = meta_for(data, aid)
    if not meta:
        return {}
    pid = meta.get("parentAgentId")
    parent = live["names"].get(pid, f"agent-{pid[:6]}") if pid else "supervisor"
    return link(live, aid, meta.get("toolUseId"), parent, pid)


def caller_fields(data, live, field="parent"):
    """Extra event fields for a call made inside a subagent (nothing for the main session)."""
    aid = data.get("agent_id")
    if not aid:
        return {}
    out = {"agent_id": aid}
    parent = parent_of(data, live, aid).get("parent")
    if parent:
        out[field] = parent
    return out


def last_text(transcript_path, limit=600):
    """Final assistant text of a subagent transcript (its report to the supervisor)."""
    try:
        lines = open(transcript_path, encoding="utf-8", errors="replace").read().splitlines()
    except (OSError, TypeError):
        return ""
    for line in reversed(lines[-200:]):
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = d.get("message") or {}
        if d.get("type") == "assistant" or msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, list):
                content = " ".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
            if content:
                return short(content, limit)
    return ""


def report(live, key, agent, text, info):
    reported = live.setdefault("reported", [])
    if key in reported:
        return
    reported.append(key)
    del reported[:-300]
    # a child reports to the agent that started it; "still" counts other live agents of this role
    parent = (info or {}).get("parent") or "supervisor"
    still = sum(1 for v in live["live"].values()
                if v.get("agent") == agent and (v.get("parent") or "supervisor") == parent)
    append_event({"kind": "report", "from": agent, "to": parent, "parent": parent, "agent": agent, "id": key, "still": still,
                  "text": text or "(finished)", "seconds": round(now() - info["start"], 1) if info else None})


def expire_ended(live):
    """Drop (and report) live entries whose agent's meta says finished: their stop event never reached us."""
    if not live.get("live"):
        return
    ended = __import__("agent_meta").ended_ids(common_project())
    gone = [(k, live["live"].pop(k)) for k, v in list(live["live"].items()) if k in ended or v.get("agent_id") in ended]
    for key, v in gone:
        report(live, key, v.get("agent", key), "(finished; stop event not seen)", v)


def handle(data):
    ev = data.get("hook_event_name", "")
    live = read_json(LIVE, {"live": {}, "names": {}})
    live.setdefault("live", {})
    live.setdefault("names", {})
    tool = data.get("tool_name", "")
    tin = data.get("tool_input") or {}
    refresh_tokens = False
    block_msg = None

    if ev == "UserPromptSubmit":
        prompt = data.get("prompt", "")
        if prompt.lstrip().startswith(("<task-notification>", "<system-reminder>")):
            # Claude Code's own notices (e.g. a background agent finished), not the human typing
            append_event({"kind": "note", "agent": "supervisor", "text": "background task update"})
        else:
            append_event({"kind": "message", "from": "human", "to": "supervisor", "agent": "human",
                          "text": short(prompt, 300)})

    elif ev == "PreToolUse" and tool in AGENT_TOOLS:
        target = norm(tin.get("subagent_type") or "general-purpose")
        src = who(data, live)
        key = data.get("tool_use_id") or f"{target}-{now()}"
        live["live"][key] = {"agent": target, "start": now(), "task": short(tin.get("description", ""), 120),
                             "parent": src, "parent_id": data.get("agent_id")}
        nested = caller_fields(data, live, "from_parent")
        if nested:
            nested["parent_id"] = nested.pop("agent_id")
        append_event({"kind": "delegate", "from": src, "to": target, "agent": src, "id": key, "parent": src, **nested,
                      "text": short(tin.get("description", ""), 120),
                      "prompt": short(tin.get("prompt", ""), 600)})
        blocked, msg = __import__("watchdog").check(src, data, live)
        if blocked:
            live["live"].pop(key, None)
            block_msg = msg

    elif ev == "PostToolUse" and tool in AGENT_TOOLS:
        key = data.get("tool_use_id")
        target = (live["live"].get(key) or {}).get("agent") or norm(tin.get("subagent_type")) or "general-purpose"
        resp = data.get("tool_response")
        if key and isinstance(resp, dict) and resp.get("agentId"):
            link(live, resp["agentId"], key)
        if isinstance(resp, dict) and (resp.get("isAsync") or resp.get("status") in ("async_launched", "running")):
            # background agent: it is still working; SubagentStop reports when it really ends
            append_event({"kind": "note", "agent": target, "id": key, "text": f"{target} running in background",
                          "parent": (live["live"].get(key) or {}).get("parent") or "supervisor"})
        else:
            if isinstance(resp, dict):
                content = resp.get("content") or resp
                if isinstance(content, list):
                    content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
                resp = content
            report(live, key, target, short(resp, 600), live["live"].pop(key, None) if key else None)
        expire_ended(live)
        refresh_tokens = True

    elif ev == "PreToolUse" and tool == "SendMessage":
        # supervisor passing a message to a running agent (e.g. the human's "[to developer] ...")
        src = who(data, live)
        to = str(tin.get("to", ""))
        to = live["names"].get(to, to)
        append_event({"kind": "message", "from": src, "to": to, "agent": src, **caller_fields(data, live),
                      "text": short(tin.get("message") or tin.get("summary") or "", 300)})

    elif ev == "PreToolUse":
        src = who(data, live)
        e = {"kind": "tool", "agent": src, "tool": tool, "text": tool_summary(tool, tin), **caller_fields(data, live)}
        if tool.startswith(("mcp__free-llm__", "mcp__plugin_workflow_free-llm__")):
            e.update({"kind": "delegate", "from": src, "to": "free-llm", "text": f"{tool.split('__')[-1]}: "
                      + short(tin.get("task") or tin.get("focus") or "", 120)})
        append_event(e)
        up = __import__("user_profile")
        if tool in up.EDIT_TOOLS and up.is_protected(tin.get("file_path") or tin.get("notebook_path")):
            append_event({"kind": "alert", "agent": "watchdog", "text": f"blocked {src} from editing the profile"})
            return "The engineer's profile is read-only: WORKFLOW never changes it. Put the information in the handoff or plan instead."
        blocked, msg = __import__("watchdog").check(src, data, live)
        if blocked:
            block_msg = msg

    elif ev == "SubagentStart":
        aid, atype = data.get("agent_id"), norm(data.get("agent_type"))
        if aid and atype:
            live["names"][aid] = atype

    elif ev == "SubagentStop":
        aid, atype = data.get("agent_id"), norm(data.get("agent_type"))
        tpath = data.get("agent_transcript_path") or ""
        meta = meta_for(data, aid)
        key = meta.get("toolUseId")
        if not key:  # no link in meta: the entry linked to this agent_id
            key = next((k for k, v in live["live"].items() if aid and v.get("agent_id") == aid), None)
        # Claude Code's own side agents stop without a transcript, meta or Agent call: not ours to show
        phantom = not key and tpath and not Path(tpath).exists()
        if not phantom:
            atype = atype or "general-purpose"
            if aid:
                live["names"][aid] = atype
            if not key:  # older Claude Code: take the oldest unlinked live agent of this type
                key = next((k for k, v in sorted(live["live"].items(), key=lambda kv: kv[1]["start"])
                            if v["agent"] == atype and not v.get("agent_id")), f"{atype}-{aid}")
            up = parent_of(data, live, aid)
            info = live["live"].pop(key, None)
            report(live, key, atype, last_text(tpath), info or ({**up, "start": now()} if up else None))
        for k in [k for k, v in live["live"].items() if aid and v.get("agent_id") == aid]:
            del live["live"][k]  # other entries of the same agent
        expire_ended(live)
        refresh_tokens = True

    elif ev == "SessionStart":
        import migrate
        changes = migrate.upgrade(common_project(), quiet=True)
        migrate.register(common_project())
        global SESSION_CONTEXT
        SESSION_CONTEXT = ("WORKFLOW project. " + __import__("user_profile").status_line()
                           + ". Read the profile file when planning or delegating; never edit it.")
        if changes:
            append_event({"kind": "note", "agent": "supervisor",
                          "text": f"project upgraded to WORKFLOW {migrate.engine_version()}: " + "; ".join(changes)})

    elif ev == "StopFailure":
        err = json.dumps(data, default=str).lower()
        if "rate_limit" in err or "usage limit" in err or "session limit" in err or "weekly limit" in err:
            import usage
            usage.record_limit_hit(str(common_project()))
            append_event({"kind": "usage", "agent": "watchdog", "mode": "limit",
                          "text": "plan usage limit reached: run paused until the window resets"})
        else:
            append_event({"kind": "error", "agent": "supervisor", "text": "turn stopped by an API error"})

    elif ev == "Stop":
        append_event({"kind": "idle", "agent": "supervisor", "text": "supervisor waiting for human"})
        refresh_tokens = True

    elif ev == "Notification":
        append_event({"kind": "notify", "agent": "supervisor", "text": short(data.get("message", ""), 200)})

    write_json(LIVE, live)

    # refresh tokens on agent boundaries, and every 15 hook calls otherwise
    c = read_json(COUNTER, {"n": 0})
    c["n"] += 1
    write_json(COUNTER, c)
    if refresh_tokens or c["n"] % 15 == 0:
        import tokens
        t = tokens.update(data.get("transcript_path", ""))
        append_event({"kind": "tokens", "agent": "watchdog", "tokens": t.get("agents", {}),
                      "total": t.get("total_budget_tokens", 0)})

    return block_msg


SESSION_CONTEXT = None


def main():
    try:
        data = json.load(sys.stdin)
        if not is_project():
            return 0  # plugin hooks run in every Claude session: do nothing outside workflow projects
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        # parallel agents fire hooks at the same moment: take turns, or state updates get lost
        with open(STATE_DIR / ".hook.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            msg = handle(data)
    except Exception as e:  # never break Claude Code
        try:
            append_event({"kind": "error", "agent": "watchdog", "text": f"hook error: {e!r}"})
        except Exception:
            pass
        return 0
    if msg:
        print(msg, file=sys.stderr)
        return 2
    if SESSION_CONTEXT:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": SESSION_CONTEXT}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
