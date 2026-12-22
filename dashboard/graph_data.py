"""Data for the Graph tab: one node per agent run, peer sessions, delegation and message edges.
Pure functions over the snapshot's agents and the events. A parent that can't be known stays unknown."""
import re

CROSS = re.compile(r"^<cross-session-message\b([^>]*)>\s*(.*?)\s*(?:</cross-session-message>.*)?$", re.S)
FAILED = re.compile(r"^\W*(?:status\W+)?(?:failed|blocked)\b", re.I)
ECHO_SECS = 300  # a sent message shows up as the receiver's prompt within this time
ECHO_CHARS = 60
MAX_TEXTS = 20  # messages kept per edge
UNKNOWN = "unknown"


def cross_message(e):
    """(sender session name, body) of an incoming cross-session message, else None."""
    if e.get("kind") != "message" or e.get("from") != "human":
        return None
    m = CROSS.match(e.get("text") or "")
    if not m:
        return None
    name = re.search(r'from-name="([^"]*)"', m.group(1)) or re.search(r'from="([^"]*)"', m.group(1))
    return (name.group(1), m.group(2)) if name and name.group(1) else None


def sessions(messages):
    """Who is who among session names. A SendMessage whose text arrives as a cross-session prompt names its
    sender: sent by the supervisor, the name is our own session; sent by a role, a peer with that role.
    Returns (own names, {peer name: role or ""}, indexes of sends already seen on the receiving side)."""
    own, peers, echoed, incoming = set(), {}, set(), []
    for i, e in enumerate(messages):
        c = cross_message(e)
        if not c:
            continue
        name, body = c
        head = body.rstrip("…").strip()[:ECHO_CHARS]
        sent = next((j for j, s in enumerate(messages)
                     if j not in echoed and s.get("from") != "human" and len(head) >= 20
                     and abs(e.get("ts", 0) - s.get("ts", 0)) <= ECHO_SECS
                     and (s.get("text") or "").startswith(head)), None)
        role = messages[sent]["from"] if sent is not None else ""
        incoming.append((i, name, role, sent))
        if sent is not None:
            echoed.add(sent)
        if role == "supervisor":
            own.add(name)
    for _, name, role, _ in incoming:
        if name not in own:
            peers[name] = role or peers.get(name, "")
    # our own messages: the send is the record (it names the receiver); the echo on the other side is dropped.
    # a peer's messages: the received prompt is the record, so its send is dropped.
    skip = set()
    for i, name, _, sent in incoming:
        if name in own:
            skip.add(i)
        elif sent is not None:
            skip.add(sent)
    return own, peers, skip


def run_nodes(events, agents, live, paused):
    reports = {e["id"]: e for e in events if e.get("kind") == "report" and e.get("id")}
    delegates = {e["id"]: e for e in events if e.get("kind") == "delegate" and e.get("id") and e.get("to") != "free-llm"}
    runs = [dict(a) for a in agents]
    seen = {a.get("tool_use_id") for a in runs}
    for key, d in delegates.items():  # runs Claude Code left no record of; one never heard of again is not shown
        if key in seen or (key not in reports and key not in live):
            continue
        runs.append({"id": key, "tool_use_id": key, "role": d.get("to"), "task": d.get("text", ""),
                     "parent_id": d.get("parent_id"), "depth": 1 if d.get("from") == "supervisor" else 2,
                     "start": d.get("ts"), "end": None, "timed": True, "model": "", "session": "",
                     "status": "running" if key in live else "done"})
    nodes = []
    for a in runs:
        key = a.get("tool_use_id")
        r, d = reports.get(key), delegates.get(key)
        status, end = a["status"], a.get("end")
        # a report ends the run, unless its transcript was written well after it (resumed)
        if r and not (status == "running" and a.get("last_write", r["ts"]) > r["ts"] + 30):
            status, end = "done", end or r.get("ts")
        if status == "done" and r and FAILED.match(r.get("text", "")):
            status = "failed"
        if status == "running" and paused:
            status = "paused"
        nodes.append({"id": a["id"], "kind": "run", "role": a["role"], "task": a.get("task", ""), "status": status,
                      "start": a.get("start"), "end": None if status in ("running", "paused") else end,
                      "timed": a.get("timed", True), "model": a.get("model", ""), "session": a.get("session", ""),
                      "parent_id": a.get("parent_id"), "depth": a.get("depth", 1),
                      "from": (d or {}).get("from"), "report": (r or {}).get("text", ""),
                      "prompt": (d or {}).get("prompt", "")})
    return sorted(nodes, key=lambda n: n["start"] or 0)


def build(events, agents, live=None, paused=None):
    """{"nodes": [...], "edges": [{from, to, type: delegate|message, count, texts}], "unplaced": n}"""
    live = (live or {}).get("live", {})
    messages = [e for e in events if e.get("kind") == "message"]
    own, peers, skip = sessions(messages)
    runs = run_nodes(events, agents, live, paused)
    by_id = {n["id"]: n for n in runs}
    nodes = [{"id": "human", "kind": "human", "role": "human", "task": "you"},
             {"id": "supervisor", "kind": "supervisor", "role": "supervisor", "task": "main session",
              "aliases": sorted(own)}]
    nodes += [{"id": "peer:" + name, "kind": "peer", "role": role or "session", "task": name}
              for name, role in sorted(peers.items())]
    edges = {("human", "supervisor", "delegate"): {"count": 0, "texts": []}}

    def edge(a, b, kind, text=None, ts=None):
        e = edges.setdefault((a, b, kind), {"count": 0, "texts": []})
        if text is not None:
            e["count"] += 1
            e["texts"] = (e["texts"] + [{"ts": ts, "text": text}])[-MAX_TEXTS:]

    for n in runs:
        parent, sender = n["parent_id"], n["from"]
        if parent:
            parent = parent if parent in by_id and parent != n["id"] else UNKNOWN
        elif n["depth"] > 1:
            parent = UNKNOWN
        elif sender in (None, "supervisor"):
            parent = "supervisor"
        else:  # started by a main session that is not the supervisor: only an unambiguous peer
            match = [p for p, role in peers.items() if role == sender]
            parent = "peer:" + match[0] if len(match) == 1 else UNKNOWN
        n["parent"] = parent
        edge(parent, n["id"], "delegate")
    if any(n["parent"] == UNKNOWN for n in runs):
        nodes.append({"id": UNKNOWN, "kind": "unknown", "role": "parent unknown", "task": "no known parent"})

    def one_run(role, ts):
        m = [n["id"] for n in runs if n["role"] == role and (n["start"] or 0) <= ts <= (n["end"] or float("inf"))]
        return m[0] if len(m) == 1 else None

    def target(name, ts):
        if name in by_id:
            return name
        if name in peers:
            return "peer:" + name
        if name in own or name in ("supervisor", "main"):
            return "supervisor"
        return one_run(name, ts)

    def source(e):
        sender, ts = e.get("from"), e.get("ts", 0)
        if sender == "supervisor":
            return "supervisor"
        if e.get("agent_id"):
            return e["agent_id"] if e["agent_id"] in by_id else None
        match = [p for p, role in peers.items() if role == sender]
        return "peer:" + match[0] if len(match) == 1 else one_run(sender, ts)

    unplaced = 0
    for i, e in enumerate(messages):
        if i in skip or (e.get("from") == "human" and (e.get("text") or "").startswith("<agent-message")):
            continue
        c = cross_message(e)
        if c:
            a, b, text = "peer:" + c[0], "supervisor", c[1]
        elif e.get("from") == "human":
            a, b, text = "human", "supervisor", e.get("text", "")
        else:
            a, b, text = source(e), target(e.get("to"), e.get("ts", 0)), e.get("text", "")
        if not a or not b or a == b:
            unplaced += 1
        elif a == "human":  # typed prompts belong to the human -> supervisor line
            edge(a, b, "delegate", text, e.get("ts"))
        else:
            edge(a, b, "message", text, e.get("ts"))
    return {"nodes": nodes + runs, "unplaced": unplaced,
            "edges": [{"from": a, "to": b, "type": k, **v} for (a, b, k), v in edges.items()]}
