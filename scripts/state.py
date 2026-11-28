#!/usr/bin/env python3
"""Run-state helper used by the /run-goal skill. Every change is also logged as an
event, so the dashboard shows stages, gates and tasks live.

  state.py show
  state.py init "<goal title>"
  state.py stage <stage>                 # one of common.STAGES
  state.py gate <name> waiting|approved|changes "<note>"
  state.py task <id> <status> [agent] ["title"]   # status: todo|doing|blocked|done
  state.py roster agent1,agent2,...      # agents chosen for this goal
  state.py set <key> <json-value>        # e.g. set auto_test_round 2
  state.py note "<text>"                 # free-form message on the dashboard stream
"""
import json
import sys

from common import STAGES, STATE, append_event, load_state, now, write_json


def save(st):
    st["updated"] = now()
    write_json(STATE, st)


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    st = load_state()

    if cmd == "show":
        print(json.dumps(st, indent=2) if st else "{} (no run yet: use init)")
    elif cmd == "init":
        title = args[0] if args else "untitled goal"
        st = {"goal": title, "stage": "intake", "started": now(), "tasks": {},
              "gates": {}, "roster": [], "history": []}
        save(st)
        append_event({"kind": "run", "agent": "supervisor", "text": f"run started: {title}"})
    elif cmd == "stage":
        stage = args[0]
        if stage not in STAGES:
            print(f"unknown stage {stage}; valid: {', '.join(STAGES)}", file=sys.stderr)
            return 1
        st.setdefault("history", []).append({"stage": stage, "ts": now()})
        st["stage"] = stage
        save(st)
        append_event({"kind": "stage", "agent": "supervisor", "stage": stage, "text": f"stage → {stage}"})
    elif cmd == "gate":
        name, status = args[0], args[1]
        note = args[2] if len(args) > 2 else ""
        st.setdefault("gates", {})[name] = {"status": status, "note": note, "ts": now()}
        save(st)
        append_event({"kind": "gate", "agent": "human", "gate": name, "status": status,
                      "text": f"{name}: {status}" + (f" — {note}" if note else "")})
    elif cmd == "task":
        tid, status = args[0], args[1]
        t = st.setdefault("tasks", {}).setdefault(tid, {})
        t["status"] = status
        if len(args) > 2 and args[2]:
            t["agent"] = args[2]
        if len(args) > 3:
            t["title"] = args[3]
        t["ts"] = now()
        save(st)
        append_event({"kind": "task", "agent": t.get("agent", "supervisor"), "task": tid,
                      "status": status, "text": f"{tid} {status} {t.get('title', '')}".strip()})
    elif cmd == "roster":
        st["roster"] = [a.strip() for a in args[0].split(",") if a.strip()]
        save(st)
        append_event({"kind": "roster", "agent": "supervisor", "roster": st["roster"],
                      "text": "roster: " + ", ".join(st["roster"])})
    elif cmd == "set":
        key, raw = args[0], args[1]
        try:
            st[key] = json.loads(raw)
        except json.JSONDecodeError:
            st[key] = raw
        save(st)
    elif cmd == "note":
        append_event({"kind": "note", "agent": "supervisor", "text": " ".join(args)})
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
