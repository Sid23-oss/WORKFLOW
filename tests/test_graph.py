#!/usr/bin/env python3
"""Graph tab data (/api/graph): one node per run, unknown parents, peer sessions. Run: python3 tests/test_graph.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp())
PROJ = TMP / "proj"
STATE = PROJ / ".workflow" / "state"
STATE.mkdir(parents=True)
CFG = TMP / "cfg"
SUB = CFG / "projects" / "".join(c if c.isalnum() else "-" for c in str(PROJ)) / "s1" / "subagents"
SUB.mkdir(parents=True)
ENV = dict(os.environ, WF_PROJECT=str(PROJ), WF_HOME=str(TMP / "home"), WF_CLAUDE_DIRS=str(CFG))
T = time.time() - 100


def meta(aid, **kw):
    m = {"agentType": "workflow:developer", "toolUseId": "tu-" + aid, "description": aid, **kw}
    (SUB / f"agent-{aid}.meta.json").write_text(json.dumps(m))
    (SUB / f"agent-{aid}.jsonl").write_text("")


def msg(sender, to, text, ts):
    return {"kind": "message", "from": sender, "to": to, "text": text, "ts": T + ts}


def cross(name, text, ts):
    return msg("human", "supervisor", f'<cross-session-message from="uds:/x" from-name="{name}"> {text}', ts)


meta("a1", finished=True)
meta("a2")                                   # same role again: a second node
meta("kid", parentAgentId="a1", spawnDepth=2)
meta("orphan", parentAgentId="gone", spawnDepth=2)
meta("deep", spawnDepth=2)                   # a child, but of whom is not recorded
events = [
    {"kind": "delegate", "from": "supervisor", "to": "developer", "id": "tu-a1", "text": "first", "ts": T},
    {"kind": "report", "from": "developer", "id": "tu-a1", "text": "failed: tests are red", "ts": T + 5},
    {"kind": "delegate", "from": "tester", "to": "developer", "id": "tu-x", "text": "no meta, by a role", "ts": T},
    {"kind": "report", "from": "developer", "id": "tu-x", "text": "(finished)", "ts": T + 2},
    {"kind": "delegate", "from": "supervisor", "to": "developer", "id": "tu-blocked", "text": "never ran", "ts": T},
    msg("researcher", "my-session", "Please add the extra graph page to the dashboard", 10),
    cross("peer-55", "Please add the extra graph page to the dashboard", 10.1),
    msg("supervisor", "peer-55", "Supervisor: the graph page has been started now", 11),
    cross("my-session", "Supervisor: the graph page has been started now", 11.1),
    msg("supervisor", "a2", "use port 8783", 12),
    msg("supervisor", "nobody-known", "lost", 13),
    msg("human", "supervisor", '<agent-message from="a1"> [Subagent hand-back] done', 14),
]
(STATE / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events) + "not json\n")

PORT = 8791
srv = subprocess.Popen([sys.executable, str(REPO / "dashboard" / "server.py"), "--port", str(PORT)], env=ENV,
                       stdout=subprocess.DEVNULL)
try:
    for _ in range(50):
        try:
            g = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/graph"))
            break
        except OSError:
            time.sleep(0.1)
    assert b"graphTab" in urllib.request.urlopen(f"http://127.0.0.1:{PORT}/graph.js").read()
finally:
    srv.terminate()
    srv.wait()

nodes = {n["id"]: n for n in g["nodes"]}
runs = {k: n for k, n in nodes.items() if n["kind"] == "run"}
assert sorted(runs) == ["a1", "a2", "deep", "kid", "orphan", "tu-x"], sorted(runs)  # one node per run
assert {k: n["parent"] for k, n in runs.items()} == {
    "a1": "supervisor", "a2": "supervisor", "kid": "a1", "orphan": "unknown", "deep": "unknown", "tu-x": "unknown"}, runs
assert "unknown" in nodes and runs["a1"]["status"] == "failed" and runs["a2"]["status"] == "running", runs
assert [n["task"] for n in g["nodes"] if n["kind"] == "peer"] == ["peer-55"] and nodes["peer:peer-55"]["role"] == "researcher"
assert nodes["supervisor"]["aliases"] == ["my-session"]
dashed = {(e["from"], e["to"]): e["count"] for e in g["edges"] if e["type"] == "message"}
assert dashed == {("peer:peer-55", "supervisor"): 1, ("supervisor", "peer:peer-55"): 1, ("supervisor", "a2"): 1}, dashed
assert g["unplaced"] == 1, g["unplaced"]
assert not [e for e in g["edges"] if e["from"] == "human" and e["count"]], "a hand-back is not the human typing"
print("OK: graph data: one node per run, unknown parents kept unknown, peer sessions")
