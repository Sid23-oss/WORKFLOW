#!/usr/bin/env python3
"""Loop detection counts per agent instance. Run: python3 tests/test_watchdog_loop.py"""
import json
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp())
STATE = TMP / "proj" / ".workflow" / "state"
STATE.mkdir(parents=True)
(STATE / "state.json").write_text(json.dumps({"run": "t"}))
os.environ.update(WF_PROJECT=str(TMP / "proj"), WF_HOME=str(TMP / "home"), WF_CLAUDE_DIRS=str(TMP / "cfg"))
sys.path.insert(0, str(REPO / "scripts"))
import watchdog  # noqa: E402


def call(aid, role="researcher", query="x"):
    data = {"tool_name": "ToolSearch", "tool_input": {"query": query}, **({"agent_id": aid} if aid else {})}
    return watchdog.check(role, data)


def resume():
    watchdog.main(["resume"])
    assert json.loads(watchdog.MEM.read_text()) == {"by_agent": {}}


ids = [f"researcher-{i:02d}" for i in range(10)]
for _ in range(5):
    for aid in ids:
        assert call(aid) == (False, ""), aid
assert not watchdog.PAUSE.exists()

resume()
results = [call("abcdef123456")[0] for _ in range(6)]
assert results == [False] * 5 + [True], results
reason = json.loads(watchdog.PAUSE.read_text())["reason"]
assert reason == "loop detected: researcher (abcdef12) repeated the same ToolSearch call 6x", reason

resume()
assert [call(None, "supervisor")[0] for _ in range(6)][-1] and "(main)" in watchdog.PAUSE.read_text()

resume()
watchdog.CFG.write_text(json.dumps({"roles": {"researcher": {"loop_repeats": 3}}}))
assert [call("r1", "tester")[0] for _ in range(3)] == [False] * 3  # other roles keep the default
assert [call("r2")[0] for _ in range(3)] == [False, False, True]

resume()
watchdog.CFG.write_text(json.dumps({"roles": {"researcher": {"loop_repeats": 3, "loop_window": 2}}}))
assert not any(call("r3")[0] for _ in range(4))  # window smaller than repeats: never reaches 3

resume()
for i in range(watchdog.MAX_INSTANCES + 5):
    call(f"agent{i}", query=str(i))
mem = json.loads(watchdog.MEM.read_text())["by_agent"]
assert len(mem) == watchdog.MAX_INSTANCES and "agent0" not in mem and "agent104" in mem, len(mem)
print("OK: loops are counted per agent instance")
