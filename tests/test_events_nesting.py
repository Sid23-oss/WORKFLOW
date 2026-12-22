#!/usr/bin/env python3
"""Child agents are linked to their parent. Run: python3 tests/test_events_nesting.py"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp())
PROJ = TMP / "proj"
(PROJ / ".workflow" / "state").mkdir(parents=True)
ENV = dict(os.environ, WF_PROJECT=str(PROJ), WF_HOME=str(TMP / "home"))
TRANSCRIPT = TMP / "sess.jsonl"
SUB = TMP / "sess" / "subagents"
SUB.mkdir(parents=True)


def hook(event, aid=None, atype=None, **kw):
    data = {"hook_event_name": event, "transcript_path": str(TRANSCRIPT), **kw}
    if aid:
        data.update(agent_id=aid, agent_type=atype)
    subprocess.run([sys.executable, str(REPO / "scripts" / "emit_event.py")], input=json.dumps(data),
                   env=ENV, check=True, text=True, capture_output=True)


def spawn(key, role, **kw):
    hook("PreToolUse", tool_name="Agent", tool_use_id=key,
         tool_input={"subagent_type": role, "description": key}, **kw)


def start(aid, role, key, parent_id=None):
    hook("SubagentStart", aid, role)
    (SUB / f"agent-{aid}.jsonl").write_text("")  # Claude Code writes these after SubagentStart
    meta = {"toolUseId": key, **({"parentAgentId": parent_id} if parent_id else {})}
    (SUB / f"agent-{aid}.meta.json").write_text(json.dumps(meta))


def stop(aid, role):
    hook("SubagentStop", aid, role, agent_transcript_path=str(SUB / f"agent-{aid}.jsonl"))


def events(kind):
    lines = (PROJ / ".workflow" / "state" / "events.jsonl").read_text().splitlines()
    return [e for e in map(json.loads, lines) if e["kind"] == kind]


def snapshot_children():
    code = ("import json,sys; sys.path.insert(0,'dashboard'); import server as s;"
            "ev=[json.loads(l) for l in open(s.EVENTS)];"
            "print(json.dumps(s.nesting(ev, s.read_json(s.STATE/'agents_live.json', {}))))")
    return json.loads(subprocess.check_output([sys.executable, "-c", code], cwd=REPO, env=ENV, text=True))


spawn("t1", "workflow:debugger")
start("aaa", "workflow:debugger", "t1")
hook("PreToolUse", "aaa", "workflow:debugger", tool_name="Read", tool_input={"file_path": "x"})
spawn("t2", "workflow:tester", aid="aaa", atype="workflow:debugger")
start("bbb", "workflow:tester", "t2", "aaa")
spawn("t3", "workflow:tester")  # a top-level tester at the same time
start("ccc", "workflow:tester", "t3")
hook("PreToolUse", "bbb", "workflow:tester", tool_name="Bash", tool_input={"command": "ls"})

top, child, other = events("delegate")
assert (top["parent"], "parent_id" in top) == ("supervisor", False), top
assert (child["from"], child["to"], child["parent"], child["parent_id"]) == ("debugger", "tester", "debugger", "aaa"), child
assert other["parent"] == "supervisor", other
tools = events("tool")
assert (tools[0]["parent"], tools[-1]["parent"], tools[-1]["agent_id"]) == ("supervisor", "debugger", "bbb"), tools
assert snapshot_children() == {"debugger": [{"agent": "tester", "task": "t2", "running": True, "id": "t2"}]}

# Claude Code's internal side agent: no transcript, no meta. No report, and no real agent is closed
hook("SubagentStop", "zzz", "", agent_transcript_path=str(SUB / "agent-zzz.jsonl"))
assert events("report") == [], events("report")

stop("bbb", "workflow:tester")
# foreground agents: PostToolUse follows SubagentStop and must not report again or close a sibling
hook("PostToolUse", "aaa", "workflow:debugger", tool_name="Agent", tool_use_id="t2",
     tool_input={"subagent_type": "workflow:tester"}, tool_response={"status": "completed", "agentId": "bbb"})
(r,) = events("report")
assert (r["from"], r["to"], r["parent"], r["still"]) == ("tester", "debugger", "debugger", 0), r
assert snapshot_children()["debugger"][0]["running"] is False

# older Claude Code: no ids at all
hook("PreToolUse", tool_name="Read", tool_input={"file_path": "y"})
assert "parent" not in events("tool")[-1]
hook("SubagentStop", agent_type="workflow:debugger")
assert events("report")[-1]["to"] == "supervisor"
print("OK: child agents are nested under their parent")
