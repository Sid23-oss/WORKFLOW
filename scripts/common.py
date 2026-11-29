"""Shared paths and helpers for the workflow scripts (stdlib only).

Three places:
  ENGINE    this repo (the plugin): agents, skills, scripts, dashboard, templates
  PROJECT   the folder you develop in; its run data lives in PROJECT/.workflow/
              .workflow/intake/   goal, resources, feedback, polish (committed with the project)
              .workflow/state/    run state, events, tokens, handoffs (git-ignored)
  WF_HOME   ~/.workflow/: things that belong to you, not to a project
              config.json (where your profile is), .env (free-LLM keys), hub.json (running dashboards)
  PROFILE   your own profile file, anywhere: only read, never edited (see user_profile.py)

The project is found like git finds a repo: $WF_PROJECT, else $CLAUDE_PROJECT_DIR, else the
current folder, then walking up to the first folder that has .workflow/.
"""
import json
import os
import time
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
WF_HOME = Path(os.environ.get("WF_HOME") or Path.home() / ".workflow")
PROFILE = WF_HOME / "profile.md"
HUB = WF_HOME / "hub.json"


def find_project(start=None):
    """Folder containing .workflow/, searching upward. None if not inside a workflow project."""
    p = Path(start or os.environ.get("WF_PROJECT") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    p = p.expanduser().resolve()
    home_data = WF_HOME.expanduser().resolve()
    for d in [p, *p.parents]:
        # ~/.workflow is your own settings folder, not a project: don't treat your home folder as one
        if (d / ".workflow").is_dir() and (d / ".workflow").resolve() != home_data:
            return d
    return None


PROJECT = find_project()
_BASE = PROJECT or Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
DATA = _BASE / ".workflow"
INTAKE = DATA / "intake"
STATE_DIR = DATA / "state"
EVENTS = STATE_DIR / "events.jsonl"
STATE = STATE_DIR / "state.json"
TOKENS = STATE_DIR / "tokens.json"
PAUSE = STATE_DIR / "PAUSED"
HANDOFFS = STATE_DIR / "handoffs"
GOAL = INTAKE / "goal.md"
ROOT = _BASE  # the project folder (kept for older call sites)

STAGES = [
    "intake", "prereqs", "plan", "gate1_plan_approval", "build", "auto_test",
    "gate2_human_review", "fix", "polish", "gate3_deploy_approval", "deploy", "retro", "done",
]


def is_project() -> bool:
    return PROJECT is not None


def now() -> float:
    return round(time.time(), 3)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, NotADirectoryError):
        return default


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def append_event(event: dict) -> None:
    """One JSON object per line. The dashboard tails this file. No-op outside a project."""
    if not is_project():
        return
    EVENTS.parent.mkdir(parents=True, exist_ok=True)
    event.setdefault("ts", now())
    with EVENTS.open("a") as f:
        f.write(json.dumps(event, default=str) + "\n")


def load_state() -> dict:
    return read_json(STATE, {})


def load_env() -> dict:
    """Free-LLM keys: ~/.workflow/.env, then the process env. Never the engine folder: Claude Code
    copies the plugin folder into its cache, so keys there would be copied too."""
    env = {}
    for p in (WF_HOME / ".env",):
        if p.exists():
            for line in p.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
    return {**env, **{k: v for k, v in os.environ.items() if k.endswith(("_API_KEY", "_API_TOKEN", "_ACCOUNT_ID"))}}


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
