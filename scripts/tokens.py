"""Count Claude tokens from Claude Code transcript files, per agent, since the run started.

Budget tokens = input + output + cache_creation (cache reads are cheap and shown separately).
Handles both layouts: subagent turns inside the main transcript (isSidechain) and separate
files in <session>/subagents/*.jsonl."""
import json
from datetime import datetime
from pathlib import Path

from common import TOKENS, load_state, now, read_json, write_json


def _ts(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def _scan(path: Path, since: float, default_agent: str, agent_names: dict, totals: dict, seen: set):
    try:
        fh = path.open()
    except FileNotFoundError:
        return
    with fh:
        for line in fh:
            if '"usage"' not in line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            msg = d.get("message") or {}
            usage = msg.get("usage")
            if not usage or _ts(d.get("timestamp", "")) < since:
                continue
            mid = msg.get("id") or d.get("uuid")
            if mid in seen:  # streamed messages repeat the same usage on several lines
                continue
            seen.add(mid)
            agent = default_agent
            if d.get("isSidechain") and default_agent == "supervisor":
                aid = d.get("agentId", "")
                agent = agent_names.get(aid, f"agent-{aid[:6]}" if aid else "subagent")
            t = totals.setdefault(agent, {"input": 0, "output": 0, "cache_write": 0,
                                          "cache_read": 0, "model": msg.get("model", "")})
            t["input"] += usage.get("input_tokens", 0) or 0
            t["output"] += usage.get("output_tokens", 0) or 0
            t["cache_write"] += usage.get("cache_creation_input_tokens", 0) or 0
            t["cache_read"] += usage.get("cache_read_input_tokens", 0) or 0
            t["model"] = msg.get("model", t["model"])


def update(transcript_path: str) -> dict:
    """Recount and save state/tokens.json. Returns the saved dict."""
    if not transcript_path:
        return read_json(TOKENS, {})
    since = float(load_state().get("started", 0))
    live = read_json(TOKENS.parent / "agents_live.json", {})
    agent_names = live.get("names", {})  # agent_id -> agent_type
    main = Path(transcript_path)
    totals, seen = {}, set()
    _scan(main, since, "supervisor", agent_names, totals, seen)
    subdir = main.with_suffix("") / "subagents"
    if subdir.is_dir():
        for f in sorted(subdir.glob("*.jsonl")):
            aid = f.stem.removeprefix("agent-")
            meta = read_json(f.with_suffix(".meta.json"), {})  # Claude Code writes agentType here
            name = meta.get("agentType") or agent_names.get(aid, f"agent-{aid[:6]}")
            name = name.split(":", 1)[1] if name.startswith("workflow:") else name
            _scan(f, since, name, agent_names, totals, seen)
    for t in totals.values():
        t["budget_tokens"] = t["input"] + t["output"] + t["cache_write"]
    data = {"updated": now(), "agents": totals,
            "total_budget_tokens": sum(t["budget_tokens"] for t in totals.values()),
            "total_cache_read": sum(t["cache_read"] for t in totals.values())}
    write_json(TOKENS, data)
    return data
