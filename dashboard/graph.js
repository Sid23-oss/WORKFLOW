/* Graph tab: the whole run as one tree (who started whom) plus message lines. Read-only: it only GETs /api/graph.
   Uses $, esc, time, dur, roleColor, SC, showTab and S from index.html. */
(() => {
const W = 246, H = 44, GAPX = 34, GAPY = 10, IND = 22;
const svg = $("graphSvg"), root = $("graphRoot"), detail = $("graphDetail");
let data = null, last = "", sel = null, view = null, box = {w: 1, h: 1}, timer = null, on = false;

const color = n => n.kind === "run" ? `var(${{running: "--run", paused: "--wait", done: "--done", failed: "--block"}[n.status] || "--idle"})`
  : `var(${{human: "--human", supervisor: "--accent", peer: "--free"}[n.kind] || "--idle"})`;
const took = n => n.kind !== "run" ? "" : n.status === "running" || n.status === "paused" ? dur(Date.now() / 1000 - n.start)
  : n.timed === false || !n.end ? (n.end ? "ended " + time(n.end).slice(0, 5) : "—") : dur(n.end - n.start);
const cut = (s, n) => s.length > n ? s.slice(0, n - 1) + "…" : s;

// runs hang in columns under their root; inside a column it reads like a file tree
function layout() {
  const pos = {}, lines = [], kids = {}, byId = Object.fromEntries(data.nodes.map(n => [n.id, n]));
  data.nodes.forEach(n => { if (n.kind === "run") (kids[n.parent] ||= []).push(n); });
  const size = (n, seen = new Set()) => seen.has(n.id) ? 0 : (seen.add(n.id), 1 + (kids[n.id] || []).reduce((s, k) => s + size(k, seen), 0));
  const tops = kids.supervisor || [], total = tops.reduce((s, n) => s + size(n), 0);
  const ncol = Math.max(1, Math.min(tops.length, Math.round(Math.sqrt(total * (H + GAPY) * 1.6 / (W + GAPX)))));
  const cols = [];
  let col = null, used = 0;
  for (const n of tops) {
    if (!col || (used >= total * cols.length / ncol && cols.length < ncol)) cols.push(col = {root: "supervisor", items: []});
    col.items.push(n); used += size(n);
  }
  data.nodes.forEach(n => { if (n.kind !== "human" && n.kind !== "supervisor" && n.kind !== "run" && kids[n.id]) cols.push({root: n.id, items: kids[n.id]}); });
  const HEAD = 3 * (H + 36), mid = Math.max(0, (cols.filter(c => c.root === "supervisor").length * (W + GAPX) - GAPX - W) / 2);
  pos.human = {x: mid, y: 0};
  pos.supervisor = {x: mid, y: H + 36};
  let px = mid + W + 90;
  data.nodes.filter(n => n.kind === "peer" && !kids[n.id]).forEach(n => { pos[n.id] = {x: px, y: H + 36}; px += W + GAPX; });
  lines.push(`M${mid + W / 2} ${H}V${H + 36}`);
  const placed = new Set();
  const walk = (list, px0, py, x, y) => {  // px0,py: bottom of the parent's trunk
    for (const n of list) {
      if (placed.has(n.id)) continue;
      placed.add(n.id); pos[n.id] = {x, y};
      lines.push(`M${px0} ${py}V${y + H / 2}H${x}`);
      y = walk(kids[n.id] || [], x + IND / 2, y + H, x + IND, y + H + GAPY);
    }
    return y;
  };
  let x = 0;
  for (const c of cols) {
    let trunkY = 2 * H + 36;
    if (c.root === "supervisor") {
      const bus = 2 * H + 54;
      lines.push(`M${mid + W / 2} ${trunkY}V${bus}H${x + 8}V${bus}`);
      walk(c.items, x + 8, bus, x + IND, HEAD);
    } else {
      pos[c.root] = {x, y: HEAD};
      walk(c.items, x + 8, HEAD + H, x + IND, HEAD + H + GAPY);
    }
    const depth = Math.max(...c.items.map(function deepest(n) { return Math.max(pos[n.id]?.x + W - x, ...(kids[n.id] || []).map(deepest)); }), W);
    x += depth + GAPX;
  }
  return {pos, lines, byId};
}

function messagePath(a, b) {
  const x1 = a.x + W / 2, y1 = a.y + H / 2, x2 = b.x + W / 2, y2 = b.y + H / 2;
  if (Math.abs(y1 - y2) < 4) return `M${x1} ${a.y}Q${(x1 + x2) / 2} ${a.y - 50} ${x2} ${b.y}`;
  return `M${x1} ${y1}C${x1 + 60} ${(y1 + y2) / 2} ${x2 + 60} ${(y1 + y2) / 2} ${x2} ${y2}`;
}

function draw() {
  const {pos, lines} = layout();
  const msgs = data.edges.map((e, i) => e.type === "message" && pos[e.from] && pos[e.to]
    ? `<path class="gmsg" data-e="${i}" d="${messagePath(pos[e.from], pos[e.to])}"><title>${esc(`${e.count} message(s)`)}</title></path>` : "").join("");
  const nodes = data.nodes.filter(n => pos[n.id]).map(n => {
    const p = pos[n.id], sub = n.kind === "run" ? `${n.status} · ${took(n)}` : "";
    return `<g class="gn${sel === n.id ? " sel" : ""}" data-id="${esc(n.id)}" transform="translate(${p.x} ${p.y})" style="--c:${color(n)}">
      <title>${esc(n.task)}</title><rect class="gbox" width="${W}" height="${H}" rx="7"/>
      <rect width="5" height="${H - 12}" x="5" y="6" rx="2" fill="${n.kind === "run" ? roleColor(n.role) : color(n)}"/>
      <text x="17" y="18" font-weight="600">${esc(cut(n.role, 18))}</text>
      <text class="sub" x="${W - 8}" y="18" text-anchor="end" data-t="${esc(n.id)}" style="fill:${color(n)}">${esc(sub)}</text>
      <text class="sub" x="17" y="35">${esc(cut(n.task || "—", 36))}</text></g>`;
  }).join("");
  root.innerHTML = `<path class="gdel" d="${lines.join("")}"/>${msgs}${nodes}`;
  const all = Object.values(pos);
  box = {w: Math.max(...all.map(p => p.x)) + W, h: Math.max(...all.map(p => p.y)) + H};
  $("gInfo").textContent = `${data.nodes.filter(n => n.kind === "run").length} agent runs` +
    (data.unplaced ? ` · ${data.unplaced} message(s) not drawn (sender or receiver unknown)` : "");
}

const apply = () => root.setAttribute("transform", `translate(${view.x} ${view.y}) scale(${view.k})`);
function fit() {
  const r = svg.getBoundingClientRect();
  const k = Math.min((r.width - 40) / box.w, (r.height - 70) / box.h, 1.5) || 1;
  view = {k, x: (r.width - box.w * k) / 2, y: 50}; apply();
}
function zoom(f, cx, cy) {
  if (!view) return;
  const r = svg.getBoundingClientRect(), px = cx ?? r.width / 2, py = cy ?? r.height / 2;
  const k = Math.max(0.05, Math.min(4, view.k * f));
  view = {k, x: px - (px - view.x) * k / view.k, y: py - (py - view.y) * k / view.k}; apply();
}

function show() {
  if (!sel) return;
  const list = items => items.map(t => `<div><span class="t">${time(t.ts)}</span>${esc(t.text)}</div>`).join("") || "<div>none</div>";
  const names = Object.fromEntries(data.nodes.map(n => [n.id, n.kind === "peer" ? n.task : n.kind === "run" ? `${n.role}: ${n.task}` : n.role]));
  const scroll = detail.scrollTop;
  if (typeof sel === "object") {
    const e = data.edges.find(x => x.type === "message" && x.from === sel.from && x.to === sel.to);
    if (!e) return;
    detail.innerHTML = `<h2>Messages</h2><div class="kv"><b>from</b><span>${esc(names[e.from])}</span><b>to</b><span>${esc(names[e.to])}</span>
      <b>count</b><span>${e.count}</span></div><h3>Latest</h3><div class="list">${list(e.texts.slice().reverse())}</div>`;
  } else {
    const n = data.nodes.find(x => x.id === sel);
    if (!n) return;
    const kv = (k, v) => v ? `<b>${k}</b><span>${esc(v)}</span>` : "";
    const msgs = data.edges.filter(e => e.from === n.id || e.to === n.id).flatMap(e => e.texts.map(t => ({ts: t.ts,
      text: `${e.from === n.id ? "→ " + names[e.to] : "← " + names[e.from]}: ${t.text}`}))).sort((a, b) => b.ts - a.ts).slice(0, 25);
    detail.innerHTML = `<h2>${esc(n.role)}</h2><div class="kv">${kv("task", n.task)}${n.kind === "run" ? kv("status", n.status) +
      kv("duration", took(n)) + kv("parent", names[n.parent]) + kv("started", n.timed === false ? "" : time(n.start)) +
      kv("ended", n.end ? time(n.end) : "") + kv("model", n.model) + kv("agent id", n.id) + kv("session", (n.session || "").slice(0, 8)) : ""}
      ${kv("also known as", (n.aliases || []).join(", "))}${kv("children", data.nodes.filter(k => k.parent === n.id).map(k => `${k.role} (${k.status})`).join(", "))}</div>
      ${n.prompt ? `<h3>Prompt</h3><pre class="doc">${esc(n.prompt)}</pre>` : ""}
      ${n.report ? `<h3>Report</h3><pre class="doc">${esc(n.report)}</pre>` : ""}
      <h3>Messages</h3><div class="list">${list(msgs)}</div>`;
  }
  detail.scrollTop = scroll;
}

async function load() {
  try {
    const text = await (await fetch("/api/graph")).text();
    if (text !== last) {
      data = JSON.parse(text); last = text;
      draw(); if (view) apply(); else fit();
      show();
    }
  } catch { $("gInfo").textContent = "server not reachable"; }
  clearTimeout(timer);
  if (on) timer = setTimeout(load, 3000);
}
setInterval(() => {  // running durations tick without a server call
  if (!on || !data) return;
  data.nodes.filter(n => n.status === "running" || n.status === "paused").forEach(n => {
    const el = root.querySelector(`[data-t="${CSS.escape(n.id)}"]`);
    if (el) el.textContent = `${n.status} · ${took(n)}`;
  });
}, 1000);

let drag = null;
svg.addEventListener("pointerdown", e => { if (view) drag = {x: e.clientX - view.x, y: e.clientY - view.y, sx: e.clientX, sy: e.clientY, target: e.target, moved: false}; });
addEventListener("pointermove", e => {
  if (!drag) return;
  if (Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) > 4) { drag.moved = true; svg.classList.add("drag"); }
  if (drag.moved) { view.x = e.clientX - drag.x; view.y = e.clientY - drag.y; apply(); }
});
addEventListener("pointerup", () => {
  if (drag && !drag.moved) {
    const n = drag.target.closest(".gn"), m = drag.target.closest("[data-e]");
    if (n || m) {
      sel = n ? n.dataset.id : {from: data.edges[m.dataset.e].from, to: data.edges[m.dataset.e].to};
      root.querySelectorAll(".gn").forEach(g => g.classList.toggle("sel", g.dataset.id === sel));
      detail.scrollTop = 0; show();
    }
  }
  drag = null; svg.classList.remove("drag");
});
svg.addEventListener("wheel", e => {
  e.preventDefault();
  const r = svg.getBoundingClientRect();
  zoom(Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top);
}, {passive: false});
$("gIn").onclick = () => zoom(1.25);
$("gOut").onclick = () => zoom(0.8);
$("gFit").onclick = fit;

window.graphTab = visible => {
  if (visible === on) return;
  on = visible; clearTimeout(timer);
  history.replaceState(null, "", "#" + (on ? "graph" : S.view));
  if (on) { last = ""; load(); }
};
$("tabGraph").onclick = () => showTab("graph");
if (location.hash === "#graph") showTab("graph");
})();
