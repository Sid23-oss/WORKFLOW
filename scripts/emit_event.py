#!/usr/bin/env python3
"""Claude Code hook handler. Turns hook payloads into compact events in
state/events.jsonl (the dashboard tails it), keeps track of which subagents are live,
refreshes token counts, and runs the watchdog on PreToolUse (exit 2 = block the call).

Must never crash Claude Code: every error is swallowed and the call is allowed."""
import json
import sys

sys.path.insert(0, __import__("os").path.dirname(__file__))
from common import STATE_DIR, append_event, now, read_json, write_json  # noqa: E402

LIVE = STATE_DIR / "agents_live.json"
COUNTER = STATE_DIR / "hook_counter.json"
AGENT_TOOLS = ("Agent", "Task")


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
    """Which agent made this call? Prefer fields from Claude Code, else infer."""
    if data.get("agent_type"):
        return data["agent_type"]
    aid = data.get("agent_id")
    if aid and aid in live.get("names", {}):
        return live["names"][aid]
    running = list(live.get("live", {}).values())
    if len(running) == 1:
        return running[0]["agent"]
    if len(running) > 1:
        return "subagents"  # parallel subagents and no id in the payload
    return "supervisor"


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
        append_event({"kind": "message", "from": "human", "to": "supervisor", "agent": "human",
                      "text": short(data.get("prompt", ""), 300)})

    elif ev == "PreToolUse" and tool in AGENT_TOOLS:
        target = tin.get("subagent_type") or "general-purpose"
        src = who(data, live)
        key = data.get("tool_use_id") or f"{target}-{now()}"
        live["live"][key] = {"agent": target, "start": now(), "task": short(tin.get("description", ""), 120)}
        append_event({"kind": "delegate", "from": src, "to": target, "agent": src, "id": key,
                      "text": short(tin.get("description", ""), 120),
                      "prompt": short(tin.get("prompt", ""), 600)})
        blocked, msg = __import__("watchdog").check(src, data)
        if blocked:
            live["live"].pop(key, None)
            block_msg = msg

    elif ev == "PostToolUse" and tool in AGENT_TOOLS:
        key = data.get("tool_use_id")
        info = live["live"].pop(key, None) if key else None
        target = (info or {}).get("agent") or tin.get("subagent_type") or "general-purpose"
        resp = data.get("tool_response")
        if isinstance(resp, dict):
            content = resp.get("content") or resp
            if isinstance(content, list):
                content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
            resp = content
        append_event({"kind": "report", "from": target, "to": "supervisor", "agent": target, "id": key,
                      "text": short(resp, 600),
                      "seconds": round(now() - info["start"], 1) if info else None})
        refresh_tokens = True

    elif ev == "PreToolUse":
        src = who(data, live)
        e = {"kind": "tool", "agent": src, "tool": tool, "text": tool_summary(tool, tin)}
        if tool.startswith("mcp__free-llm__"):
            e.update({"kind": "delegate", "from": src, "to": "free-llm", "text": f"{tool.split('__')[-1]}: "
                      + short(tin.get("task") or tin.get("focus") or "", 120)})
        append_event(e)
        blocked, msg = __import__("watchdog").check(src, data)
        if blocked:
            block_msg = msg

    elif ev == "SubagentStart":
        aid, atype = data.get("agent_id"), data.get("agent_type")
        if aid and atype:
            live["names"][aid] = atype

    elif ev == "SubagentStop":
        aid = data.get("agent_id")
        if aid and data.get("agent_type"):
            live["names"][aid] = data["agent_type"]
        refresh_tokens = True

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


def main():
    try:
        data = json.load(sys.stdin)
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
