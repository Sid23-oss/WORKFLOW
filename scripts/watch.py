#!/usr/bin/env python3
"""Live terminal views of the run (read the event log only: zero tokens).

  watch.py stream            every message and tool call, as it happens (all agents)
  watch.py agent <name>      one agent only (e.g. developer)
  watch.py board             one block per agent: status, task, last actions (refreshes)
  watch.py status            stage, gates, tokens vs budget, watchdog, waiting messages (refreshes)
"""
import json
import os
import sys
import time

from common import EVENTS, PAUSE, STATE_DIR, TOKENS, goal_budget, load_state, read_json

C = {"reset": "\033[0m", "dim": "\033[2m", "bold": "\033[1m", "blue": "\033[34m", "green": "\033[32m",
     "red": "\033[31m", "yellow": "\033[33m", "magenta": "\033[35m", "cyan": "\033[36m"}
if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
    C = {k: "" for k in C}
KIND_COLOR = {"delegate": "blue", "report": "green", "message": "cyan", "gate": "yellow", "stage": "yellow",
              "watchdog": "red", "free_llm": "magenta", "error": "red", "note": "dim", "tool": "reset"}
SKIP = {"tokens", "idle"}


def fmt(e):
    t = time.strftime("%H:%M:%S", time.localtime(e.get("ts", time.time())))
    who = f"{e['from']} → {e['to']}" if e.get("from") and e.get("to") else e.get("agent", "")
    tool = f"{e['tool']} · " if e.get("tool") else ""
    col = C[KIND_COLOR.get(e.get("kind"), "reset")]
    return f"{C['dim']}{t}{C['reset']} {col}{e.get('kind', ''):<8}{C['reset']} {who:<26.26} {tool}{e.get('text', '')}"


def follow(match=lambda e: True):
    pos = 0
    print(f"{C['dim']}waiting for events in {EVENTS} …{C['reset']}", flush=True)
    while True:
        if EVENTS.exists():
            size = EVENTS.stat().st_size
            if size < pos:
                pos = 0
            if size > pos:
                with EVENTS.open() as f:
                    f.seek(pos)
                    chunk = f.read()
                    pos = f.tell()
                for line in chunk.splitlines():
                    try:
                        e = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if e.get("kind") not in SKIP and match(e):
                        print(fmt(e)[:400], flush=True)
        time.sleep(0.5)


def involved(e, name):
    return name in (e.get("agent"), e.get("from"), e.get("to"))


def recent_events(n=4000):
    if not EVENTS.exists():
        return []
    out = []
    for line in EVENTS.read_text(errors="replace").splitlines()[-n:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def board():
    while True:
        evs = recent_events()
        live = {v["agent"] for v in read_json(STATE_DIR / "agents_live.json", {}).get("live", {}).values()}
        agents, order = {}, []
        for e in evs:
            for name in {e.get("agent"), e.get("to") if e.get("kind") == "delegate" else None} - {None, "human", "watchdog"}:
                if name not in agents:
                    agents[name] = {"last": [], "task": "", "status": "idle"}
                    order.append(name)
            a = agents.get(e.get("agent"))
            if e.get("kind") == "delegate" and e.get("to") in agents:
                agents[e["to"]].update(task=e.get("text", ""), status="running")
            if e.get("kind") == "report" and e.get("from") in agents:
                head = (e.get("text") or "").lower()[:80]
                agents[e["from"]]["status"] = "blocked" if "blocked" in head else "failed" if "failed" in head else "done"
            if a is not None and e.get("kind") in ("tool", "delegate", "report", "free_llm"):
                a["last"] = (a["last"] + [e])[-4:]
        for n in live:
            agents.setdefault(n, {"last": [], "task": "", "status": "running"})["status"] = "running"
        os.system("clear")
        print(f"{C['bold']}AGENTS{C['reset']}  {time.strftime('%H:%M:%S')}  (running first)\n")
        rank = {"running": 0, "blocked": 1, "failed": 1, "done": 2, "idle": 3}
        for n in sorted(agents, key=lambda k: (rank.get(agents[k]["status"], 4), order.index(k) if k in order else 99)):
            a = agents[n]
            col = {"running": "blue", "done": "green", "blocked": "red", "failed": "red"}.get(a["status"], "dim")
            print(f"{C[col]}● {n:<20}{C['reset']} {a['status']:<8} {C['dim']}{a['task'][:60]}{C['reset']}")
            for e in a["last"][-3:]:
                print(f"    {C['dim']}{(e.get('tool') or e.get('kind'))}: {(e.get('text') or '')[:90]}{C['reset']}")
        if not agents:
            print("no agents yet: start a run with /run-goal")
        time.sleep(1.5)


def status():
    while True:
        st, tok = load_state(), read_json(TOKENS, {})
        used, budget = tok.get("total_budget_tokens", 0), goal_budget()
        pct = min(1.0, used / budget) if budget else 0
        bar = "█" * int(pct * 30) + "░" * (30 - int(pct * 30))
        os.system("clear")
        print(f"{C['bold']}RUN{C['reset']}  {st.get('goal', 'no run yet')}")
        print(f"stage  {C['yellow']}{st.get('stage', '-')}{C['reset']}")
        for g, v in (st.get("gates") or {}).items():
            print(f"  {g}: {v.get('status')}")
        col = "red" if pct > .9 else "yellow" if pct > .7 else "green"
        print(f"tokens {C[col]}{bar}{C['reset']} {used:,} / {budget:,}")
        wd = read_json(PAUSE, {}).get("reason") if PAUSE.exists() else None
        print(f"watchdog {C['red'] + 'PAUSED: ' + wd if wd else C['green'] + 'ok'}{C['reset']}")
        import usage
        um = usage.mode()
        ucol = {"normal": "green", "saver": "yellow", "critical": "red", "limit": "red"}[um]
        print(f"plan   {C[ucol]}{usage.summary()}{C['reset']}")
        live = [v["agent"] for v in read_json(STATE_DIR / "agents_live.json", {}).get("live", {}).values()]
        print(f"running now: {', '.join(live) or 'none'}")
        tasks = st.get("tasks") or {}
        if tasks:
            print("tasks  " + "  ".join(f"{k}:{v.get('status')}" for k, v in tasks.items()))
        time.sleep(2)


def main(argv):
    try:
        if not argv or argv[0] == "stream":
            follow()
        elif argv[0] == "agent" and len(argv) > 1:
            follow(lambda e: involved(e, argv[1]))
        elif argv[0] == "board":
            board()
        elif argv[0] == "status":
            status()
        else:
            print(__doc__)
            return 1
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
