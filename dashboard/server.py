#!/usr/bin/env python3
"""Agent-map dashboard. Stdlib only, localhost only.

  python3 dashboard/server.py [--port 8765]   → open http://localhost:8765

GET /               the page
GET /api/snapshot   state.json + tokens + the last events + the byte offset to stream from
GET /api/stream     Server-Sent Events: new lines of state/events.jsonl as they are written
GET /api/file?path= read a file under state/ or intake/ (handoffs, plan, reports)
"""
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATE = ROOT / "state"
EVENTS = STATE / "events.jsonl"
SNAPSHOT_EVENTS = 1500
ALLOWED_DIRS = [(ROOT / "state").resolve(), (ROOT / "intake").resolve()]


def read_json(p, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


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

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/":
            return self._send(200, (HERE / "index.html").read_bytes(), "text/html")
        if url.path == "/api/snapshot":
            return self.snapshot()
        if url.path == "/api/stream":
            q = parse_qs(url.query)
            return self.stream(int(q.get("from", ["0"])[0]))
        if url.path == "/api/file":
            return self.file(parse_qs(url.query).get("path", [""])[0])
        self._send(404, '{"error":"not found"}')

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
        body = {"state": read_json(STATE / "state.json", {}),
                "tokens": read_json(STATE / "tokens.json", {}),
                "live": read_json(STATE / "agents_live.json", {}),
                "paused": read_json(STATE / "PAUSED", None) if (STATE / "PAUSED").exists() else None,
                "budget": budget(), "events": events, "offset": offset}
        self._send(200, json.dumps(body, default=str))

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
            p = (ROOT / rel).resolve()
        except Exception:
            return self._send(400, "bad path", "text/plain")
        if not any(p.is_relative_to(d) for d in ALLOWED_DIRS) or p.name.startswith(".env"):
            return self._send(403, "only files under state/ and intake/", "text/plain")
        if not p.is_file():
            return self._send(404, "not written yet", "text/plain")
        self._send(200, p.read_text(errors="replace")[:200_000], "text/plain")


def budget():
    st = read_json(STATE / "state.json", {})
    if st.get("token_budget"):
        return int(st["token_budget"])
    try:
        for line in (ROOT / "intake" / "goal.md").read_text().splitlines():
            if line.strip().lower().startswith("budget:"):
                return int(line.split(":", 1)[1].strip().replace("_", "").replace(",", ""))
    except Exception:
        pass
    return 1_500_000


def main():
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8765
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    print(f"agent map → http://localhost:{port}  (Ctrl+C to stop)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
