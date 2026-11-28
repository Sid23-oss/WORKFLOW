"""Shared paths and helpers for the workflow scripts (stdlib only)."""
import json
import os
import time
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parent.parent)
STATE_DIR = ROOT / "state"
EVENTS = STATE_DIR / "events.jsonl"
STATE = STATE_DIR / "state.json"
TOKENS = STATE_DIR / "tokens.json"
PAUSE = STATE_DIR / "PAUSED"
HANDOFFS = STATE_DIR / "handoffs"
GOAL = ROOT / "intake" / "goal.md"

STAGES = [
    "intake", "prereqs", "plan", "gate1_plan_approval", "build", "auto_test",
    "gate2_human_review", "fix", "polish", "gate3_deploy_approval", "deploy", "retro", "done",
]


def now() -> float:
    return round(time.time(), 3)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def append_event(event: dict) -> None:
    """One JSON object per line. The dashboard tails this file."""
    EVENTS.parent.mkdir(parents=True, exist_ok=True)
    event.setdefault("ts", now())
    with EVENTS.open("a") as f:
        f.write(json.dumps(event, default=str) + "\n")


def load_state() -> dict:
    return read_json(STATE, {})


def goal_budget() -> int:
    """Token budget: state.json overrides goal.md's 'budget: N' line."""
    st = load_state()
    if st.get("token_budget"):
        return int(st["token_budget"])
    try:
        for line in GOAL.read_text().splitlines():
            s = line.strip().lower()
            if s.startswith("budget:"):
                return int(s.split(":", 1)[1].strip().replace("_", "").replace(",", ""))
    except (FileNotFoundError, ValueError):
        pass
    return 1_500_000
