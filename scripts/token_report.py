#!/usr/bin/env python3
"""Per-agent token report for the current run (Claude tokens + free-LLM tokens)."""
import json

from common import EVENTS, TOKENS, goal_budget, read_json

t = read_json(TOKENS, {})
agents = t.get("agents", {})
print(f"{'agent':<22}{'model':<22}{'budget tok':>12}{'cache read':>12}")
for name, a in sorted(agents.items(), key=lambda kv: -kv[1].get("budget_tokens", 0)):
    print(f"{name:<22}{a.get('model', '')[:21]:<22}{a.get('budget_tokens', 0):>12,}{a.get('cache_read', 0):>12,}")
print(f"{'TOTAL':<44}{t.get('total_budget_tokens', 0):>12,}{t.get('total_cache_read', 0):>12,}")
print(f"budget: {goal_budget():,}")

free_calls, free_tok, by_provider = 0, 0, {}
if EVENTS.exists():
    for line in EVENTS.read_text().splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if e.get("kind") == "free_llm" and e.get("ok"):
            free_calls += 1
            free_tok += e.get("tokens", 0)
            by_provider[e.get("provider")] = by_provider.get(e.get("provider"), 0) + 1
print(f"free-LLM calls: {free_calls} ({free_tok:,} tokens not spent on Claude) {by_provider or ''}")
