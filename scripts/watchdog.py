#!/usr/bin/env python3
"""Watchdog: zero-token supervisor safety net. Called from the PreToolUse hook via
emit_event.py; it can block a tool call, which pauses the whole run.

Rules (tune in state/watchdog.json):
  budget   Claude budget tokens since run start > token budget (goal.md / state.json)
  loop     one agent instance (agent_id, or the main session) repeats the same tool + input
           >= loop_repeats times in its last loop_window calls. Per-role overrides:
           {"roles": {"researcher": {"loop_repeats": 3, "loop_window": 10}}}
  timeout  a subagent has been running longer than subagent_timeout_min (agents whose
           meta says finished are dropped from the live list instead)

CLI (the user runs these, e.g. with `! wf watchdog resume`):
  watchdog.py status
  watchdog.py resume [--budget N]     clear the pause (optionally raise the budget)
  watchdog.py pause "<reason>"
"""
import hashlib
import json
import sys

from common import PAUSE, STATE_DIR, TOKENS, append_event, goal_budget, load_state, now, read_json, write_json

CFG = STATE_DIR / "watchdog.json"
MEM = STATE_DIR / "watchdog_mem.json"
DEFAULTS = {"loop_repeats": 6, "loop_window": 25, "subagent_timeout_min": 45, "enabled": True}
MAX_INSTANCES = 100  # loop memory: agent instances kept, least recently active dropped first
ALWAYS_ALLOWED = ("watchdog.py", "state.py show", "token_report.py", "wf watchdog", "wf state show", "wf tokens", "wf usage")


def cfg():
    c = dict(DEFAULTS)
    c.update(read_json(CFG, {}))
    return c


def pause(reason: str):
    PAUSE.write_text(json.dumps({"reason": reason, "ts": now()}))
    append_event({"kind": "watchdog", "agent": "watchdog", "status": "paused", "text": reason})


def _msg(reason):
    return (f"WATCHDOG PAUSED THE RUN: {reason}\n"
            "Supervisor: stop delegating and tell the user. They resume with "
            "`! wf watchdog resume` (add `--budget N` to raise the token budget).")


def check(agent: str, data: dict, live: dict = None):
    """Return (blocked: bool, message). `live` is the hook's agents_live dict, which it saves itself."""
    c = cfg()
    if not c["enabled"] or not load_state():
        return False, ""
    tool = data.get("tool_name", "")
    tin = data.get("tool_input") or {}
    if tool == "Bash" and any(a in str(tin.get("command", "")) for a in ALWAYS_ALLOWED):
        return False, ""

    # usage-saver: near or at the plan limit, no NEW agents (everything else still works,
    # so running work can finish and be saved)
    if tool in ("Agent", "Task"):
        import usage
        m = usage.mode()
        if m in ("critical", "limit"):
            u = usage.current()
            return True, (f"USAGE SAVER ({m}): {usage.summary(u)}. Don't start new agents. Let running agents "
                          f"finish, save the state, tell the user the plan resets at {usage.hhmm(usage.reset_time(u))}, "
                          "and stop. Run `wf usage` for the exact steps.")

    if PAUSE.exists():
        reason = read_json(PAUSE, {}).get("reason", "paused")
        return True, _msg(reason)

    # budget
    tokens = read_json(TOKENS, {})
    used, budget = tokens.get("total_budget_tokens", 0), goal_budget()
    if used > budget:
        r = f"token budget exceeded ({used:,} > {budget:,})"
        pause(r)
        return True, _msg(r)

    # loop
    # counted per agent instance: parallel agents of one role making the same call are not a loop
    aid = data.get("agent_id") or "main"
    rule = {**c, **c.get("roles", {}).get(agent, {})}
    sig = hashlib.sha1(f"{tool}|{json.dumps(tin, sort_keys=True)[:2000]}".encode()).hexdigest()[:12]
    by_agent = read_json(MEM, {}).get("by_agent", {})
    recent = (by_agent.pop(aid, []) + [sig])[-rule["loop_window"]:]
    by_agent[aid] = recent  # re-inserted last: the first keys are the oldest
    write_json(MEM, {"by_agent": dict(list(by_agent.items())[-MAX_INSTANCES:])})
    if recent.count(sig) >= rule["loop_repeats"]:
        r = f"loop detected: {agent} ({aid[:8]}) repeated the same {tool} call {recent.count(sig)}x"
        pause(r)
        return True, _msg(r)

    # timeout
    own = live is None
    if own:
        live = read_json(STATE_DIR / "agents_live.json", {})
    limit = c["subagent_timeout_min"] * 60

    def over():
        return [(k, a) for k, a in live.get("live", {}).items() if now() - a.get("start", now()) > limit]

    if over():
        before = len(live["live"])
        __import__("emit_event").expire_ended(live)  # finished agents must not count as running
        if own and len(live["live"]) != before:
            write_json(STATE_DIR / "agents_live.json", live)
    for key, a in over():
        r = f"{a.get('agent', key)} has run over {c['subagent_timeout_min']} min"
        pause(r)
        return True, _msg(r)
    return False, ""


def main(argv):
    if not argv or argv[0] == "status":
        t = read_json(TOKENS, {})
        print(f"paused: {read_json(PAUSE, {}).get('reason') if PAUSE.exists() else 'no'}")
        print(f"tokens: {t.get('total_budget_tokens', 0):,} / budget {goal_budget():,}")
        print(f"config: {json.dumps(cfg())}")
    elif argv[0] == "resume":
        if "--budget" in argv:
            n = int(argv[argv.index("--budget") + 1])
            st = load_state()
            st["token_budget"] = n
            write_json(STATE_DIR / "state.json", st)
        PAUSE.unlink(missing_ok=True)
        write_json(MEM, {"by_agent": {}})
        live = read_json(STATE_DIR / "agents_live.json", {})
        for a in live.get("live", {}).values():
            a["start"] = now()  # restart the timeout clock
        write_json(STATE_DIR / "agents_live.json", live)
        append_event({"kind": "watchdog", "agent": "watchdog", "status": "resumed",
                      "text": f"resumed by human (budget {goal_budget():,})"})
        print("resumed. Tell Claude: continue the run")
    elif argv[0] == "pause":
        pause(argv[1] if len(argv) > 1 else "paused by human")
        print("paused")
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
