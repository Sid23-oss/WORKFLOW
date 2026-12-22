#!/usr/bin/env python3
"""Hub: one page listing every workflow project with a running dashboard (read-only).

  python3 dashboard/hub.py [--port 8760]     (wf start launches it for you)
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import common  # noqa: E402

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Workflow hub</title>
<style>
:root{--bg:#f6f7f9;--panel:#fff;--ink:#1b1f24;--muted:#5d6673;--line:#d9dde3;--accent:#2f6fde;--ok:#1f8a4c;--warn:#b7791f;--bad:#c8372d}
@media (prefers-color-scheme:dark){:root{--bg:#111418;--panel:#1a1e24;--ink:#e6e9ee;--muted:#9aa3ae;--line:#2c323a;--accent:#6b9cff;--ok:#4cc38a;--warn:#e0a84a;--bad:#ff6b5e}}
body{margin:0;font:14px/1.45 system-ui,sans-serif;background:var(--bg);color:var(--ink)}
header{padding:14px 22px;border-bottom:1px solid var(--line);background:var(--panel);display:flex;gap:16px;align-items:baseline}
h1{font-size:16px;margin:0} .muted{color:var(--muted)}
main{padding:22px;display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:14px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px;display:grid;gap:8px;text-decoration:none;color:inherit}
.card:hover{border-color:var(--accent)} .card h2{margin:0;font-size:15px;display:flex;justify-content:space-between}
.bar{height:6px;background:var(--line);border-radius:3px;overflow:hidden}.bar i{display:block;height:100%;background:var(--accent)}
.pill{font-size:12px;border:1px solid var(--line);border-radius:999px;padding:1px 8px}
.gate{color:var(--warn);border-color:var(--warn)} .paused{color:var(--bad);border-color:var(--bad)}
.path{font:12px ui-monospace,monospace;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;direction:rtl;text-align:left}
.empty{color:var(--muted);padding:40px}
</style></head><body>
<header><h1>Workflow hub</h1><span class="muted" id="n"></span><span class="pill" id="plan" title="Claude plan usage, shared by all projects on this account">plan: …</span></header>
<main id="list"><div class="empty">loading…</div></main>
<script>
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
async function load(){
  const d=await (await fetch("/api/projects")).json();
  document.getElementById("n").textContent=d.projects.length+" running";
  const pl=document.getElementById("plan"); pl.textContent="plan: "+d.usage.summary;
  pl.className="pill "+({saver:"gate",critical:"paused",limit:"paused"}[d.usage.mode]||"");
  document.getElementById("list").innerHTML=d.projects.length?d.projects.map(p=>{
    const pct=Math.min(100,p.tokens/p.budget*100);
    return `<a class="card" href="http://localhost:${p.port}" target="_blank" rel="noopener">
      <h2>${esc(p.name)}<span class="muted">:${p.port}</span></h2>
      <div class="path">${esc(p.path)}</div>
      <div>${esc(p.goal||"no run yet")}</div>
      <div><span class="pill ${p.stage.startsWith("gate")?"gate":""}">${esc(p.stage)}</span>
        ${p.waiting?`<span class="pill gate">waiting for you</span>`:""}
        ${p.paused?`<span class="pill paused">watchdog paused</span>`:""}</div>
      <div class="muted">running (${p.count}): ${esc(p.running.join(", ")||"none")}</div>
      <div class="bar"><i style="width:${pct}%"></i></div>
      <div class="muted">${p.tokens.toLocaleString()} / ${p.budget.toLocaleString()} Claude tokens</div></a>`}).join("")
    :`<div class="empty">No dashboards running. In a project folder: <code>wf start</code></div>`;
}
load(); setInterval(load,3000);
</script></body></html>"""


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def projects():
    reg = common.read_json(common.HUB, {"projects": {}}).get("projects", {})
    out = []
    for path, e in reg.items():
        if not alive(e.get("pid")):
            continue
        st_dir = Path(path) / ".workflow" / "state"
        st = common.read_json(st_dir / "state.json", {})
        tok = common.read_json(st_dir / "tokens.json", {})
        live = common.read_json(st_dir / "agents_live.json", {}).get("live", {})
        budget = int(st.get("token_budget") or 0)
        if not budget:
            try:
                line = next(l for l in (Path(path) / ".workflow" / "intake" / "goal.md").read_text().splitlines()
                            if l.strip().lower().startswith("budget:"))
                budget = int(line.split(":", 1)[1].strip().replace(",", "").replace("_", ""))
            except Exception:
                budget = 1_500_000
        out.append({"name": e.get("name"), "path": path, "port": e.get("port"), "goal": st.get("goal", ""),
                    "stage": st.get("stage", "-"), "running": sorted({v["agent"] + (f" (child of {v['parent']})"
                                                        if v.get("parent") not in (None, "supervisor") else "")
                                       for v in live.values()}),
                    "count": len(live),
                    "waiting": any(g.get("status") == "waiting" for g in (st.get("gates") or {}).values()),
                    "paused": (st_dir / "PAUSED").exists(),
                    "tokens": tok.get("total_budget_tokens", 0), "budget": budget})
    return sorted(out, key=lambda p: p["port"])


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if (self.headers.get("Host") or "").split(":")[0] not in ("localhost", "127.0.0.1", "[::1]"):
            return self.send(403, "forbidden", "text/plain")
        if self.path == "/":
            return self.send(200, PAGE, "text/html")
        if self.path == "/api/projects":
            import usage
            u = usage.current()
            return self.send(200, json.dumps({"projects": projects(),
                                              "usage": {"mode": usage.mode(u), "summary": usage.summary(u)}}),
                             "application/json")
        self.send(404, "not found", "text/plain")


def main():
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8760
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    srv.daemon_threads = True
    print(f"hub → http://localhost:{port}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
