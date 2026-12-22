#!/usr/bin/env python3
"""Every agent Claude Code recorded (.meta.json) reaches the snapshot with its parent.
Run: python3 tests/test_all_agents.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp())
PROJ = TMP / "my proj.x"
(PROJ / ".workflow" / "state").mkdir(parents=True)
CFG1, CFG2 = TMP / "cfg1", TMP / "cfg2"  # two Claude config folders (two accounts)
SLUG = "".join(c if c.isalnum() else "-" for c in str(PROJ))


def meta(cfg, session, aid, role, tool_use_id, parent=None, finished=True, age=0, sub=""):
    d = cfg / "projects" / SLUG / session / "subagents" / sub
    d.mkdir(parents=True, exist_ok=True)
    m = {"agentType": role, "toolUseId": tool_use_id, "description": f"desc {aid}",
         "spawnDepth": 2 if parent else 1, "model": "opus"}
    if parent:
        m["parentAgentId"] = parent
    if finished:
        m["finished"] = True
    f, t = d / f"agent-{aid}.meta.json", d / f"agent-{aid}.jsonl"
    f.write_text(json.dumps(m))
    t.write_text("{}\n")  # never read: only its mtime matters
    then = time.time() - age
    os.utime(f, (then, then))
    os.utime(t, (then, then))


meta(CFG1, "s1", "dev1", "workflow:developer", "tu1", age=900)
meta(CFG1, "s1", "tes1", "tester", "tu2", age=800)
meta(CFG1, "s1", "kid1", "workflow:explorer", "tu3", parent="dev1", age=850)
meta(CFG1, "s1", "kid2", "workflow:tester", "tu4", parent="dev1", finished=False, age=5, sub="nested")
meta(CFG2, "s2", "dbg1", "debugger", "tu5", finished=False, age=3000)  # stale, never finished
(CFG1 / "projects" / SLUG / "s1" / "subagents" / "agent-side.jsonl").write_text("{}\n")  # side agent: no meta
meta(TMP / "cfg3", "s3", "other", "developer", "tu9")  # a folder we were not told about

events = [{"kind": "delegate", "from": "supervisor", "to": "developer", "id": "tu1", "text": "T1 build it", "ts": 100.0}]
code = ("import json,sys; sys.path.insert(0,'dashboard'); import server as s;"
        "print(json.dumps(s.claude_agents(json.loads(sys.argv[1]))))")
env = dict(os.environ, WF_PROJECT=str(PROJ), WF_HOME=str(TMP / "home"), WF_CLAUDE_DIRS=f"{CFG1}{os.pathsep}{CFG2}")
out = json.loads(subprocess.check_output([sys.executable, "-c", code, json.dumps(events)], cwd=REPO, env=env, text=True))
got = {a["id"]: a for a in out}
assert set(got) == {"dev1", "tes1", "kid1", "kid2", "dbg1"}, sorted(got)
want = {"dev1": ("developer", None, "supervisor", 1, "done"), "tes1": ("tester", None, "supervisor", 1, "done"),
        "kid1": ("explorer", "dev1", "developer", 2, "done"), "kid2": ("tester", "dev1", "developer", 2, "running"),
        "dbg1": ("debugger", None, "supervisor", 1, "stopped")}
for aid, w in want.items():
    a = got[aid]
    assert (a["role"], a["parent_id"], a["parent"], a["depth"], a["status"]) == w, (aid, a)
assert got["dev1"]["task"] == "T1 build it" and got["dev1"]["start"] == 100.0, got["dev1"]  # linked by toolUseId
assert got["tes1"]["task"] == "desc tes1" and got["tes1"]["timed"] is False, got["tes1"]
assert got["kid2"]["end"] is None and got["kid1"]["end"], got
assert got["kid2"]["session"] == "s1" and got["dbg1"]["session"] == "s2", got
assert out[0]["id"] == "dev1", [a["id"] for a in out]  # ordered by start
print(f"OK: {len(out)} agents from .meta.json with correct parents")
