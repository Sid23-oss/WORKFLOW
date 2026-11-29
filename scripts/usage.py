#!/usr/bin/env python3
"""Usage-saver: make one Claude plan go further, and stop cleanly before its limit.

Where the numbers come from: Claude Code passes the real plan usage to the status-line
command (rate_limits.five_hour / seven_day: used_percentage and resets_at, for Pro/Max).
`wf init` sets this script as the project's status line, so every Claude session updates
~/.workflow/usage.json. All projects share one account, so the file is account-wide.

Modes (highest window wins; thresholds in ~/.workflow/usage_config.json):
  normal    below saver threshold                       → work as usual
  saver     5h ≥ 60%  or 7d ≥ 75%                       → cheaper models, one agent at a time,
                                                          free LLMs for all drafting, short handoffs
  critical  5h ≥ 85%  or 7d ≥ 92%                       → no new agents; finish, save, pause
  limit     the plan limit was hit (StopFailure hook)   → paused until the window resets

  usage.py statusline         (status-line command: reads JSON on stdin, prints one line)
  usage.py                    show usage, mode and the rules for the current mode
  usage.py mode               print only the mode name
  usage.py set saver=60 critical=85 week_saver=75 week_critical=92
"""
import json
import sys
import time

from common import STATE_DIR, WF_HOME, append_event, is_project, load_state, read_json, write_json

USAGE = WF_HOME / "usage.json"
CONFIG = WF_HOME / "usage_config.json"
DEFAULTS = {"saver": 60, "critical": 85, "week_saver": 75, "week_critical": 92}
ORDER = ["normal", "saver", "critical", "limit"]

RULES = {
    "normal": "Work as usual.",
    "saver": (
        "SAVER MODE: make the plan go further.\n"
        "- Pass `model` on each Agent call: opus roles (architect, reviewer) run as \"sonnet\"; explorer, tester, docs as \"haiku\".\n"
        "- Run ONE agent at a time (no parallel batches).\n"
        "- Run reviewer only once, on the whole goal (skip per-task reviews).\n"
        "- Send all drafting (docs, PR/commit text, log summaries) to the free-LLM tools if privacy allows.\n"
        "- Handoffs at most 15 lines; read agents' .out.md files only when a reply says blocked/failed.\n"
        "- Don't re-run explorer if .workflow/state/repo_map.md exists."),
    "critical": (
        "CRITICAL MODE: stop at a safe point.\n"
        "- Start no new agents (the watchdog blocks new delegations).\n"
        "- Let running agents finish, record their tasks with `wf state task ...`.\n"
        "- Run `wf state note \"paused for plan usage\"` and tell the user the reset time shown above.\n"
        "- Suggest the user turns on auto-continue (/rate-limit-options), or types /workflow:run-goal after the reset.\n"
        "- Then stop. The run resumes from .workflow/state/state.json."),
}
RULES["limit"] = RULES["critical"].replace("CRITICAL MODE: stop at a safe point.", "LIMIT REACHED: the plan limit was hit.")


def cfg():
    c = dict(DEFAULTS)
    c.update(read_json(CONFIG, {}))
    return c


def current(now=None):
    """Usage with expired windows dropped. Returns dict with five_hour/seven_day/limit_hit."""
    now = now or time.time()
    u = read_json(USAGE, {})
    for w in ("five_hour", "seven_day"):
        win = u.get(w)
        if win and win.get("resets_at") and win["resets_at"] <= now:
            u[w] = {"used_percentage": 0.0, "resets_at": None, "expired": True}
    lim = u.get("limit_hit")
    if lim and (lim.get("until") or lim["at"] + 5 * 3600) <= now:
        u["limit_hit"] = None
    return u


def mode(u=None):
    u = current() if u is None else u
    if u.get("limit_hit"):
        return "limit"
    c = cfg()
    h = (u.get("five_hour") or {}).get("used_percentage") or 0
    w = (u.get("seven_day") or {}).get("used_percentage") or 0
    if h >= c["critical"] or w >= c["week_critical"]:
        return "critical"
    if h >= c["saver"] or w >= c["week_saver"]:
        return "saver"
    return "normal"


def reset_time(u):
    times = [x.get("resets_at") for x in (u.get("five_hour") or {}, u.get("seven_day") or {}) if x.get("resets_at")]
    if u.get("limit_hit") and u["limit_hit"].get("until"):
        times.append(u["limit_hit"]["until"])
    m = mode(u)
    if m in ("critical", "limit") and times:
        return min(times)
    return (u.get("five_hour") or {}).get("resets_at")


def hhmm(ts):
    return time.strftime("%H:%M", time.localtime(ts)) if ts else "?"


def summary(u=None):
    u = current() if u is None else u
    h, w = u.get("five_hour") or {}, u.get("seven_day") or {}
    parts = [f"5h {h.get('used_percentage', 0):.0f}%" + (f" (resets {hhmm(h['resets_at'])})" if h.get("resets_at") else "")]
    if w:
        parts.append(f"7d {w.get('used_percentage', 0):.0f}%")
    if not h and not w:
        parts = ["usage not known yet"]
    return f"{mode(u).upper()} · " + " · ".join(parts)


def record_limit_hit(project_note=""):
    """Called by the StopFailure hook when a turn ends with a rate_limit error."""
    u = read_json(USAGE, {})
    resets = [x.get("resets_at") for x in (u.get("five_hour") or {}, u.get("seven_day") or {})
              if x.get("resets_at") and x.get("used_percentage", 0) >= 95]
    u["limit_hit"] = {"at": time.time(), "until": min(resets) if resets else None, "where": project_note}
    write_json(USAGE, u)


def statusline():
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError:
        data = {}
    rl = data.get("rate_limits") or {}
    before = mode()
    if rl.get("five_hour") or rl.get("seven_day"):
        u = read_json(USAGE, {})
        for w in ("five_hour", "seven_day"):
            if rl.get(w):
                u[w] = {"used_percentage": float(rl[w].get("used_percentage") or 0),
                        "resets_at": rl[w].get("resets_at")}
        u["updated"] = time.time()
        if u.get("limit_hit") and (u.get("five_hour") or {}).get("used_percentage", 100) < 95:
            u["limit_hit"] = None  # a fresh window after the reset
        write_json(USAGE, u)
    after = mode()
    if after != before and is_project():
        append_event({"kind": "usage", "agent": "watchdog", "mode": after, "text": f"usage mode → {summary()}"})
    stage = load_state().get("stage", "") if is_project() else ""
    model = (data.get("model") or {}).get("display_name", "")
    icon = {"normal": "●", "saver": "◐", "critical": "◉", "limit": "■"}[after]
    line = f"{icon} wf {summary()}"
    if stage:
        line += f" · stage {stage}"
    if model:
        line += f" · {model}"
    print(line)


def main(argv):
    if argv and argv[0] == "statusline":
        statusline()
        return 0
    if argv and argv[0] == "mode":
        print(mode())
        return 0
    if argv and argv[0] == "set":
        c = read_json(CONFIG, {})
        for kv in argv[1:]:
            k, _, v = kv.partition("=")
            if k not in DEFAULTS:
                print(f"unknown setting {k}; use {', '.join(DEFAULTS)}")
                return 1
            c[k] = float(v)
        write_json(CONFIG, c)
        print("saved:", json.dumps({**DEFAULTS, **c}))
        return 0
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    u = current()
    m = mode(u)
    print(f"usage: {summary(u)}")
    if not (u.get("five_hour") or u.get("seven_day")):
        print("(plan usage appears after the first reply in an interactive Claude session that has the workflow status line)")
    if m in ("critical", "limit"):
        print(f"resets at: {hhmm(reset_time(u))}")
    if u.get("updated"):
        print(f"measured: {int((time.time() - u['updated']) / 60)} min ago")
    print(RULES[m])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
