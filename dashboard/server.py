#!/usr/bin/env python3
"""Agent-map dashboard. Stdlib only, localhost only.

  python3 dashboard/server.py [--port 8765]   → open http://localhost:8765

GET /               the page
GET /api/snapshot   state.json + tokens + the last events + the byte offset to stream from
GET /api/graph      nodes and edges for the Graph tab (read-only)
GET /api/stream     Server-Sent Events: new lines of state/events.jsonl as they are written
GET /api/file?path= read a file under state/ or intake/ (handoffs, plan, reports)
"""
import json
import os
import secrets
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import common  # noqa: E402  (finds the project from $WF_PROJECT / the current folder)
from agent_meta import claude_dirs, meta_files, project_slug, short_role  # noqa: E402,F401

if not common.is_project():
    sys.exit("not a workflow project: run `wf init` in the project folder, then `wf start`")
ROOT = common.PROJECT
STATE = common.STATE_DIR
EVENTS = STATE / "events.jsonl"
SNAPSHOT_EVENTS = 1500
TOKEN = secrets.token_hex(16)  # new each start; only pages served by this server know it
PORT = 8765
sys.path.insert(0, str(HERE))
import agents_api  # noqa: E402
import graph_data  # noqa: E402

ALLOWED_DIRS = [common.STATE_DIR.resolve(), common.INTAKE.resolve()]


def read_json(p, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def nesting(events, live):
    """{parent role: [child agents]} for agents started by another agent, live and finished."""
    kids = {}
    for e in events:
        if e.get("kind") == "delegate" and e.get("to") != "free-llm" and (e.get("parent") or e.get("from")):
            parent = e.get("parent") or e.get("from")
            if parent != "supervisor":
                kids[e.get("id")] = {"agent": e.get("to"), "parent": parent, "task": e.get("text", ""), "running": False}
    for key, v in live.get("live", {}).items():
        if v.get("parent") not in (None, "supervisor"):
            kids[key] = {"agent": v.get("agent"), "parent": v["parent"], "task": v.get("task", ""), "running": True}
    tree = {}
    for key, k in kids.items():
        tree.setdefault(k.pop("parent"), []).append(dict(k, id=key))
    return tree


RUNNING_SECS = 600  # no "finished" in meta and transcript touched this recently: still running
MAX_META = 2000


def claude_agents(events, root=None, now=None):
    """Every agent Claude Code started in this project, from <config>/projects/<slug>/<session>/subagents/
    agent-<id>.meta.json. Reads only the .meta.json files and file times, never transcripts. Claude Code's
    internal side agents have no .meta.json, so they never appear."""
    now = now or time.time()
    delegates = {e["id"]: e for e in events if e.get("kind") == "delegate" and e.get("id")}
    metas = sorted(meta_files(root or ROOT), key=lambda f: f.stat().st_mtime)[-MAX_META:]
    agents = {}
    for f in metas:
        try:
            m = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        aid = f.name[len("agent-"):-len(".meta.json")]
        transcript = f.with_name(f"agent-{aid}.jsonl")
        mt = f.stat().st_mtime
        tt = transcript.stat().st_mtime if transcript.exists() else mt
        d = delegates.get(m.get("toolUseId"), {})
        finished = bool(m.get("finished"))
        status = "done" if finished else "running" if now - tt < RUNNING_SECS else "stopped"
        agents[aid] = {"id": aid, "role": short_role(m.get("agentType")), "parent_id": m.get("parentAgentId"),
                       "depth": m.get("spawnDepth") or (2 if m.get("parentAgentId") else 1),
                       "session": f.parts[len(f.parts) - 1 - f.parts[::-1].index("subagents") - 1],
                       "tool_use_id": m.get("toolUseId"), "task": d.get("text") or m.get("description", ""),
                       "start": d.get("ts") or min(mt, tt), "last_write": tt, "end": max(mt, tt) if status != "running" else None,
                       "status": status, "model": m.get("model", ""),
                       "timed": bool(d)}  # False: no start event, so start is only the last file write
    for a in agents.values():
        p = agents.get(a["parent_id"])
        a["parent"] = p["role"] if p else "supervisor"
    return sorted(agents.values(), key=lambda a: a["start"])


def prune_live(live, agents):
    """agents_live.json without the entries whose agent is known to be no longer running."""
    ended = {a["tool_use_id"] for a in agents if a["status"] != "running" and a["tool_use_id"]}
    return dict(live, live={k: v for k, v in live.get("live", {}).items() if k not in ended})


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self):
        # blocks DNS-rebinding: only localhost names may talk to this server
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("localhost", "127.0.0.1", "[::1]")

    def do_GET(self):
        if not self._host_ok():
            return self._send(403, '{"error":"bad host"}')
        url = urlparse(self.path)
        if url.path == "/":
            html = (HERE / "index.html").read_text().replace(
                "</head>", f'<meta name="wf-token" content="{TOKEN}">\n</head>', 1)
            return self._send(200, html, "text/html")
        if url.path == "/api/agents":
            return self._send(200, json.dumps({"agents": agents_api.list_agents(), "models": sorted(agents_api.MODELS),
                                               "mcp_servers": mcp_servers(), "skills": agents_api.list_skills(),
                                               "drafts": drafts_info()}))
        if url.path in ("/api/skill", "/api/agentfile", "/api/draft"):
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path == "/api/skill":
                    return self._send(200, json.dumps(agents_api.read_skill(q.get("name", ""))))
                if url.path == "/api/agentfile":
                    a = next((x for x in agents_api.list_agents() if x["name"] == q.get("name")), None)
                    return self._send(200, open(a["file"]).read(), "text/plain") if a else self._send(404, "no such agent", "text/plain")
                import drafts
                kind, name = q.get("kind", ""), q.get("name", "")
                if kind not in ("agent", "skill") or not agents_api.NAME_RX.match(name):
                    return self._send(400, "bad draft", "text/plain")
                f = drafts.D / "agents" / f"{name}.md" if kind == "agent" else drafts.D / "skills" / name / "SKILL.md"
                return self._send(200, f.read_text(), "text/plain") if f.exists() else self._send(404, "no such draft", "text/plain")
            except agents_api.Bad as e:
                return self._send(404, str(e), "text/plain")
        if url.path == "/api/snapshot":
            return self.snapshot()
        if url.path == "/api/graph":
            return self.graph()
        if url.path == "/graph.js":
            return self._send(200, (HERE / "graph.js").read_bytes(), "text/javascript")
        if url.path == "/api/stream":
            q = parse_qs(url.query)
            return self.stream(int(q.get("from", ["0"])[0]))
        if url.path == "/api/file":
            return self.file(parse_qs(url.query).get("path", [""])[0])
        self._send(404, '{"error":"not found"}')

    def do_POST(self):
        # writes need: a localhost Host, a same-origin Origin (if sent), and the page's secret token
        origin = self.headers.get("Origin")
        if (not self._host_ok() or self.headers.get("X-WF-Token") != TOKEN
                or (origin and origin not in (f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}"))):
            return self._send(403, '{"error":"forbidden"}')
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 100_000:
                raise agents_api.Bad("request too large")
            body = json.loads(self.rfile.read(n) or b"{}")
            path = urlparse(self.path).path
            if path == "/api/agents/save":
                res = agents_api.save(body.get("name", ""), body.get("description", "").strip(), body.get("model", ""),
                                      body.get("disallowedTools", []), body.get("body", ""), body.get("skills"))
            elif path == "/api/agents/new":
                res = agents_api.create(body.get("name", ""), body.get("base", ""))
            elif path == "/api/promote":
                kind, name = body.get("kind"), body.get("name", "")
                if kind not in ("agent", "skill") or not agents_api.NAME_RX.match(name):
                    raise agents_api.Bad("bad promote request")
                import subprocess
                r = subprocess.run([sys.executable, str(common.ENGINE / "scripts" / "promote.py"), kind, name],
                                   capture_output=True, text=True, timeout=120, env=dict(os.environ, WF_PROJECT=str(ROOT)))
                if r.returncode:
                    raise agents_api.Bad((r.stdout + r.stderr).strip()[-600:])
                res = r.stdout.strip()
            elif path == "/api/agents/revert":
                res = agents_api.revert(body.get("name", ""))
            elif path == "/api/agents/toggle":
                res = agents_api.toggle(body.get("name", ""), bool(body.get("enabled")))
            else:
                return self._send(404, '{"error":"not found"}')
            self._send(200, json.dumps({"ok": True, "result": res}))
        except (agents_api.Bad, ValueError) as e:
            self._send(400, json.dumps({"ok": False, "error": str(e)}))

    def snapshot(self):
        events, offset = [], 0
        if EVENTS.exists():
            raw = EVENTS.read_bytes()
            offset = len(raw)
            for line in raw.decode(errors="replace").splitlines()[-SNAPSHOT_EVENTS:]:
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        agents = claude_agents(events)
        live = prune_live(read_json(STATE / "agents_live.json", {}), agents)
        body = {"children": nesting(events, live), "agents_all": agents, "project": {"name": ROOT.name, "path": str(ROOT)},
                "state": read_json(STATE / "state.json", {}),
                "tokens": read_json(STATE / "tokens.json", {}),
                "live": live,
                "paused": read_json(STATE / "PAUSED", None) if (STATE / "PAUSED").exists() else None,
                "budget": budget(), "events": events, "offset": offset, "usage": usage_info()}
        self._send(200, json.dumps(body, default=str))

    def graph(self):
        events = []
        if EVENTS.exists():
            for line in EVENTS.read_text(errors="replace").splitlines():
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        agents = claude_agents(events)
        live = prune_live(read_json(STATE / "agents_live.json", {}), agents)
        self._send(200, json.dumps(graph_data.build(events, agents, live, (STATE / "PAUSED").exists()), default=str))

    def stream(self, offset):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        last_beat = time.time()
        buf = b""
        try:
            while True:
                size = EVENTS.stat().st_size if EVENTS.exists() else 0
                if size < offset:  # file was reset
                    offset, buf = 0, b""
                    self.wfile.write(b"event: reset\ndata: {}\n\n")
                if size > offset:
                    with EVENTS.open("rb") as f:
                        f.seek(offset)
                        chunk = f.read(size - offset)
                    offset = size
                    buf += chunk
                    *lines, buf = buf.split(b"\n")
                    for line in lines:
                        if line.strip():
                            self.wfile.write(b"data: " + line + b"\n\n")
                    self.wfile.flush()
                if time.time() - last_beat > 15:
                    self.wfile.write(b": beat\n\n")
                    self.wfile.flush()
                    last_beat = time.time()
                time.sleep(0.4)
        except (BrokenPipeError, ConnectionResetError):
            return

    def file(self, rel):
        try:
            p = (common.DATA / rel).resolve()  # paths are relative to .workflow/
        except Exception:
            return self._send(400, "bad path", "text/plain")
        if not any(p.is_relative_to(d) for d in ALLOWED_DIRS) or p.name.startswith(".env"):
            return self._send(403, "only files under state/ and intake/", "text/plain")
        if not p.is_file():
            return self._send(404, "not written yet", "text/plain")
        self._send(200, p.read_text(errors="replace")[:200_000], "text/plain")


def mcp_servers():
    names = list(read_json(common.ENGINE / ".mcp.json", {}).get("mcpServers", {}))
    plugins = read_json(STATE / "tool_plan.json", {}).get("installed_by_workflow", [])
    return names + [f"plugin:{p}" for p in plugins]


def drafts_info():
    import drafts
    out = []
    for kind, name, path in drafts.drafts():
        meta, _ = agents_api.parse(path.read_text(errors="replace"))
        out.append({"kind": kind, "name": name, "description": str(meta.get("description", "")),
                    "problems": drafts.problems(kind, name, path)})
    return out


def usage_info():
    import usage
    u = usage.current()
    return {"mode": usage.mode(u), "summary": usage.summary(u)}


def budget():
    return common.goal_budget()


def main():
    global PORT
    port = PORT = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8765
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    print(f"agent map → http://localhost:{port}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
