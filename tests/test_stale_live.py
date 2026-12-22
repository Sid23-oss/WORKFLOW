#!/usr/bin/env python3
"""Finished agents do not stay "live". Run: python3 tests/test_stale_live.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp())
PROJ = TMP / "proj"
STATE = PROJ / ".workflow" / "state"
STATE.mkdir(parents=True)
(STATE / "state.json").write_text(json.dumps({"run": "t"}))  # the watchdog only acts during a run
CFG = TMP / "cfg"
SUB = CFG / "projects" / "".join(c if c.isalnum() else "-" for c in str(PROJ)) / "s1" / "subagents"
SUB.mkdir(parents=True)
ENV = dict(os.environ, WF_PROJECT=str(PROJ), WF_HOME=str(TMP / "home"), WF_CLAUDE_DIRS=str(CFG))
LIVE = STATE / "agents_live.json"
OLD = time.time() - 3 * 3600


def meta(aid, tool_use_id, finished):
    m = {"agentType": "workflow:architect", "toolUseId": tool_use_id, **({"finished": True} if finished else {})}
    (SUB / f"agent-{aid}.meta.json").write_text(json.dumps(m))
    (SUB / f"agent-{aid}.jsonl").write_text("")


def entry(start, **kw):
    return {"agent": "architect", "start": start, "task": "plan", "parent": "supervisor", **kw}


def set_live(entries):
    LIVE.write_text(json.dumps({"live": entries, "names": {}}))


def live():
    return json.loads(LIVE.read_text())["live"]


def hook(event, **kw):
    return subprocess.run([sys.executable, str(REPO / "scripts" / "emit_event.py")], env=ENV, text=True,
                          input=json.dumps({"hook_event_name": event, **kw}), capture_output=True)


def reports():
    f = STATE / "events.jsonl"
    return [e for e in map(json.loads, f.read_text().splitlines()) if e["kind"] == "report"] if f.exists() else []


meta("done1", "tu1", True)
meta("run1", "tu2", False)

# dashboard: a finished agent is not shown as live
set_live({"tu1": entry(time.time()), "tu2": entry(time.time()), "tu-new": entry(time.time())})
code = ("import json,sys; sys.path.insert(0,'dashboard'); import server as s;"
        "print(json.dumps(s.prune_live(s.read_json(s.STATE/'agents_live.json', {}), s.claude_agents([]))))")
out = json.loads(subprocess.check_output([sys.executable, "-c", code], cwd=REPO, env=ENV, text=True))
assert sorted(out["live"]) == ["tu-new", "tu2"], out

# SubagentStop: every entry linked to that agent goes, and so do entries whose meta says finished
set_live({"tu9": entry(time.time(), agent_id="zed"), "extra": entry(time.time(), agent_id="zed"),
          "tu1": entry(time.time()), "tu2": entry(time.time(), agent_id="run1")})
assert hook("SubagentStop", agent_id="zed", agent_type="workflow:architect").returncode == 0
assert list(live()) == ["tu2"], live()
assert [r["id"] for r in reports() if r["text"] == "(finished; stop event not seen)"] == ["tu1"], reports()

# timeout in the hook: an ended over-limit agent is dropped without a pause, matched by key or agent_id
set_live({"tu1": entry(OLD), "other": entry(OLD, agent_id="done1")})
(STATE / "events.jsonl").unlink()
(STATE / "agents_live.json").write_text(json.dumps({"live": live(), "names": {}, "reported": []}))
p = hook("PreToolUse", tool_name="Read", tool_input={"file_path": "a"})
assert p.returncode == 0 and not (STATE / "PAUSED").exists(), p.stderr
assert live() == {} and len(reports()) == 2, (live(), reports())

# the same without the hook's dict: the watchdog reads and writes the file itself
set_live({"tu1": entry(OLD)})
code = ("import sys; sys.path.insert(0,'scripts'); import watchdog as w;"
        "print(w.check('supervisor', {'tool_name':'Read','tool_input':{'file_path':'b'}})[0])")
assert subprocess.check_output([sys.executable, "-c", code], cwd=REPO, env=ENV, text=True).strip() == "False"
assert live() == {}, live()

# a running over-limit agent still pauses the run
set_live({"tu1": entry(OLD), "tu2": entry(OLD)})
p = hook("PreToolUse", tool_name="Read", tool_input={"file_path": "c"})
assert p.returncode == 2 and "has run over" in p.stderr, (p.returncode, p.stderr)
assert list(live()) == ["tu2"] and (STATE / "PAUSED").exists(), live()
print("OK: finished agents are dropped from the live list; running ones still time out")
