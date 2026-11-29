#!/usr/bin/env python3
"""free-llm: an MCP server (stdio, stdlib only) that sends low-risk text work to free
OpenAI-compatible LLM APIs, so Claude tokens are saved.

Tools: draft, summarize, triage_logs.
- The privacy flag in intake/resources.md decides which providers may be used
  (secret = none). Input is always redacted for secrets and capped in size.
- Providers are tried in order. On a rate limit, an error or a timeout, the next one is
  tried, and a rate-limited provider cools down for 60 s.
- If none works, the tool returns FREE_LLM_UNAVAILABLE, and Claude does the task itself
  with a cheap model.

  python3 server.py           run as MCP server (Claude Code starts it via .mcp.json)
  python3 server.py --check   test each configured provider with a tiny request
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or HERE.parent.parent)
CONF = json.loads((HERE / "providers.json").read_text())
EVENTS = ROOT / "state" / "events.jsonl"
COOLDOWN = {}

SYSTEM = ("You are a precise technical writing assistant for a software engineer. "
          "Use only the facts given. Never invent APIs, file names, numbers or results. "
          "If information is missing, write [TODO: ...]. Be concise.")

REDACT = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "[REDACTED_PRIVATE_KEY]"),
    (re.compile(r"\b(sk|pk|rk)-[A-Za-z0-9_\-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), "[REDACTED_SLACK_TOKEN]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"), "[REDACTED_JWT]"),
    (re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key|access[_-]?key)\b(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|\S+)"), r"\1\2[REDACTED]"),
    (re.compile(r"(?i)\b[a-z]+://[^\s:/@]+:[^\s@]+@"), "[REDACTED_URL_CREDS]@"),
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
]


def load_env():
    env = dict(os.environ)
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def privacy():
    p = ROOT / "intake" / "resources.md"
    if p.exists():
        m = re.search(r"^privacy:\s*(\w+)", re.sub(r"<!--.*?-->", "", p.read_text(), flags=re.S), re.M)
        if m:
            return m.group(1)
    return "internal"


def redact(text):
    for pat, rep in REDACT:
        text = pat.sub(rep, text)
    return text


def log(event):
    try:
        EVENTS.parent.mkdir(parents=True, exist_ok=True)
        event.setdefault("ts", round(time.time(), 3))
        event.setdefault("agent", "free-llm")
        with EVENTS.open("a") as f:
            f.write(json.dumps(event) + "\n")
    except OSError:
        pass


def resolve(p, env):
    """Copy of provider p with {VAR} in base_url filled from env; None if a needed var is missing."""
    if any(not env.get(v) for v in p.get("extra_env", [])):
        return None
    q = dict(p)
    q["base_url"] = re.sub(r"\{(\w+)\}", lambda m: env.get(m.group(1), ""), p["base_url"])
    return q


def call_provider(p, key, messages, max_tokens):
    body = json.dumps({"model": p["model"], "messages": messages,
                       "max_tokens": max_tokens, "temperature": 0.2}).encode()
    req = urllib.request.Request(p["base_url"].rstrip("/") + "/chat/completions", data=body, headers={
        "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        "User-Agent": "free-llm-router/1.0"})
    with urllib.request.urlopen(req, timeout=CONF.get("timeout_s", 60)) as r:
        d = json.loads(r.read())
    text = d["choices"][0]["message"]["content"] or ""
    usage = d.get("usage") or {}
    return text, (usage.get("prompt_tokens", 0) or 0) + (usage.get("completion_tokens", 0) or 0)


def complete(prompt, max_tokens=1200):
    level = privacy()
    if level == "secret":
        return None, "privacy is 'secret' in intake/resources.md, so free LLMs are disabled"
    env = load_env()
    limit = CONF.get("max_input_chars", 24000)
    clean = redact(prompt)
    if len(clean) > limit:
        clean = clean[: limit // 3] + "\n...[truncated]...\n" + clean[-(2 * limit // 3):]
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": clean}]
    errors = []
    for p in CONF["providers"]:
        if not p.get("enabled", True) or level not in p["allowed_privacy"]:
            continue
        key = env.get(p["key_env"])
        p = resolve(p, env) if key else None
        if not p:
            continue
        if COOLDOWN.get(p["name"], 0) > time.time():
            errors.append(f"{p['name']}: cooling down")
            continue
        t0 = time.time()
        try:
            text, tok = call_provider(p, key, messages, max_tokens)
            log({"kind": "free_llm", "provider": p["name"], "model": p["model"], "ok": True,
                 "tokens": tok, "seconds": round(time.time() - t0, 1),
                 "text": f"{p['name']} answered ({tok} tok)"})
            return f"[via {p['name']}/{p['model']} — verify before use]\n{text}", None
        except urllib.error.HTTPError as e:
            if e.code == 429:
                COOLDOWN[p["name"]] = time.time() + 60
            errors.append(f"{p['name']}: HTTP {e.code}")
        except Exception as e:  # timeout, DNS, bad JSON
            errors.append(f"{p['name']}: {type(e).__name__}")
        log({"kind": "free_llm", "provider": p["name"], "ok": False, "text": errors[-1]})
    return None, "; ".join(errors) or f"no provider has a key in .env for privacy level '{level}'"


TOOLS = [
    {"name": "draft",
     "description": "Draft low-risk text with a free LLM: docs, README sections, changelog, PR or commit "
                    "messages, test-case ideas, boilerplate. Give the facts in `context`. Never use for "
                    "architecture, core code or review. Output must be checked before use.",
     "inputSchema": {"type": "object", "properties": {
         "task": {"type": "string", "description": "What to write, and the format"},
         "context": {"type": "string", "description": "Facts to use (compact; no whole source files when privacy is internal)"},
         "max_tokens": {"type": "integer", "default": 1200}},
         "required": ["task", "context"]}},
    {"name": "summarize",
     "description": "Summarize long text (logs, docs, discussions) with a free LLM to save Claude tokens.",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"},
         "focus": {"type": "string", "description": "What the summary should focus on"},
         "max_tokens": {"type": "integer", "default": 600}},
         "required": ["text"]}},
    {"name": "triage_logs",
     "description": "First-pass triage of a test or build log tail: groups failures and gives a likely cause "
                    "for each. Verify against the real log.",
     "inputSchema": {"type": "object", "properties": {
         "log_tail": {"type": "string", "description": "The last few hundred lines of the log"}},
         "required": ["log_tail"]}},
]


def run_tool(name, args):
    if name == "draft":
        prompt = f"TASK:\n{args.get('task', '')}\n\nFACTS:\n{args.get('context', '')}"
        mt = int(args.get("max_tokens", 1200))
    elif name == "summarize":
        prompt = f"Summarize the text below. Focus: {args.get('focus', 'key points, decisions, errors')}.\n\n{args.get('text', '')}"
        mt = int(args.get("max_tokens", 600))
    elif name == "triage_logs":
        prompt = ("Group the failures in this log. For each group give: test or step name, error line, "
                  "likely cause, file:line if shown. Output a markdown list, max 25 lines.\n\n" + args.get("log_tail", ""))
        mt = 900
    else:
        return f"unknown tool {name}", True
    text, err = complete(prompt, mt)
    if text is None:
        return f"FREE_LLM_UNAVAILABLE: {err}. Do this task yourself (or with a haiku subagent).", False
    return text, False


def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def serve():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        mid, method = req.get("id"), req.get("method", "")
        if mid is None:  # notification
            continue
        if method == "initialize":
            ver = (req.get("params") or {}).get("protocolVersion", "2025-06-18")
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": ver, "capabilities": {"tools": {}},
                "serverInfo": {"name": "free-llm", "version": "1.0.0"}}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            params = req.get("params") or {}
            try:
                text, is_err = run_tool(params.get("name"), params.get("arguments") or {})
            except Exception as e:
                text, is_err = f"error: {e!r}", True
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": text}], "isError": is_err}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        else:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}})


def check():
    env, level = load_env(), privacy()
    print(f"privacy level: {level}")
    for p in CONF["providers"]:
        if not p.get("enabled", True):
            print(f"  {p['name']:<11} off      (set \"enabled\": true in providers.json to use it)")
            continue
        if not env.get(p["key_env"]):
            print(f"  {p['name']:<11} no key   → {p['signup']}  (set {p['key_env']} in .env)")
            continue
        allowed = "" if level in p["allowed_privacy"] else f"  [not used at privacy={level}]"
        q = resolve(p, env)
        if not q:
            print(f"  {p['name']:<11} key set, but missing {', '.join(p.get('extra_env', []))} in .env")
            continue
        p = q
        try:
            text, tok = call_provider(p, env[p["key_env"]], [{"role": "user", "content": "Reply with: ok"}], 50)
            print(f"  {p['name']:<11} OK      model {p['model']} replied {text.strip()[:20]!r}{allowed}")
        except urllib.error.HTTPError as e:
            hint = " (model id may have changed: edit providers.json)" if e.code in (400, 404) else ""
            print(f"  {p['name']:<11} HTTP {e.code}{hint}{allowed}")
        except Exception as e:
            print(f"  {p['name']:<11} {type(e).__name__}: {e}{allowed}")


if __name__ == "__main__":
    check() if "--check" in sys.argv else serve()
