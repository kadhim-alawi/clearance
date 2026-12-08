/* Clearance Tower view. Plain JavaScript and SVG: no build step, no network beyond the daemon.
   Rule: every highlighted path is one the engine returned; the picture is the evidence. */
"use strict";

const CFG = window.CLEARANCE || { token: "", demo: false };
const $ = (s, el = document) => el.querySelector(s);
const SVGNS = "http://www.w3.org/2000/svg";
const LETTERS = "ABCDEF";

const state = {
  snap: null, layout: new Map(), layoutKey: "", selected: null, scrub: null,
  feedFilter: "verdicts", playing: null, radius: null, statement: null, view: { x: 0, y: 0, w: 1000, h: 700 },
  fitted: false, stale: false,
};

// ------------------------------------------------------------------ utilities
function el(tag, attrs = {}, ...children) {
  const n = tag.startsWith("svg:") ? document.createElementNS(SVGNS, tag.slice(4)) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.setAttribute("class", v);
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "style" && typeof v === "object") for (const [sk, sv] of Object.entries(v)) {
      if (sk.startsWith("--")) n.style.setProperty(sk, sv); else n.style[sk] = sv;
    }
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) n.append(c.nodeType ? c : document.createTextNode(String(c)));
  return n;
}
async function api(path, body) {
  const opts = { headers: { "X-Clearance-Token": CFG.token, "Content-Type": "application/json" } };
  if (body !== undefined) { opts.method = "POST"; opts.body = JSON.stringify(body); }
  const r = await fetch(path, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
const t = (s) => (s ? new Date(s).getTime() : NaN);
const hhmmss = (s) => (s ? new Date(s).toISOString().slice(11, 19) : "");
const sessColor = (slot) => `var(--s${(slot ?? 0) % 6})`;
const base = (p) => p.split("/").pop();
function hash(s) { let h = 2166136261; for (const c of s) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); } return (h >>> 0) / 4294967296; }
function sessionsById() { const m = new Map(); for (const s of state.snap?.sessions || []) m.set(s.id, s); return m; }
function edgeKey(a, b) { return a < b ? `${a}|${b}` : `${b}|${a}`; }
function hopText(e) {
  if (!e) return "";
  if ((e.why || []).includes("import")) return `${e.from} imports ${e.to}${e.co ? `, ${e.co} shared commits` : ""}`;
  return `changed together in ${e.co} commits, no import`;
}
function announce(text) { const a = $("#announce"); a.textContent = ""; setTimeout(() => (a.textContent = text), 30); }

// ------------------------------------------------------------------ layout
// Deterministic force layout, computed once per file set so the picture is stable between events.
function computeLayout(files, edges) {
  const n = files.length, idx = new Map(files.map((f, i) => [f.path, i]));
  const folders = [...new Set(files.map((f) => f.path.split("/").slice(0, -1).join("/") || "."))].sort();
  const fIdx = new Map(folders.map((d, i) => [d, i]));
  const R = 60 + 34 * Math.sqrt(n);
  const pos = files.map((f) => {
    const d = f.path.split("/").slice(0, -1).join("/") || ".";
    const a = (2 * Math.PI * fIdx.get(d)) / Math.max(1, folders.length) + hash(f.path) * 0.6;
    const r = R * (0.45 + 0.4 * hash(f.path + "r"));
    return { x: Math.cos(a) * r, y: Math.sin(a) * r, dx: 0, dy: 0 };
  });
  const links = edges.filter((e) => idx.has(e.a) && idx.has(e.b)).map((e) => [idx.get(e.a), idx.get(e.b)]);
  const sameFolder = files.map((f) => f.path.split("/").slice(0, -1).join("/"));
  // Fruchterman-Reingold: repulsion k^2/d, attraction d^2/k, plus gravity so unlinked files stay near.
  const k = 70;
  const iters = n > 400 ? 140 : n > 150 ? 240 : 360;
  let temp = 60;
  for (let it = 0; it < iters; it++) {
    for (const p of pos) { p.dx = 0; p.dy = 0; }
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
      const dx = pos[i].x - pos[j].x, dy = pos[i].y - pos[j].y, d2 = dx * dx + dy * dy + 0.01;
      if (d2 > 16 * k * k) continue; // short-range repulsion keeps unlinked files close
      const f = ((k * k) / d2) * (sameFolder[i] === sameFolder[j] ? 0.7 : 1.3);
      pos[i].dx += dx * f; pos[i].dy += dy * f; pos[j].dx -= dx * f; pos[j].dy -= dy * f;
    }
    for (const [a, b] of links) {
      const dx = pos[a].x - pos[b].x, dy = pos[a].y - pos[b].y, d = Math.sqrt(dx * dx + dy * dy) + 0.01;
      const f = (d / k) * 0.3;
      pos[a].dx -= dx * f; pos[a].dy -= dy * f; pos[b].dx += dx * f; pos[b].dy += dy * f;
    }
    for (let i = 0; i < n; i++) {
      const p = pos[i], fo = folders.length > 1 ? fIdx.get(sameFolder[i] || ".") ?? 0 : 0;
      const a = (2 * Math.PI * fo) / Math.max(1, folders.length), ax = Math.cos(a) * R * 0.5, ay = Math.sin(a) * R * 0.5;
      p.dx -= (p.x - ax) * 0.03 + p.x * 0.03; p.dy -= (p.y - ay) * 0.03 + p.y * 0.03;
      const d = Math.sqrt(p.dx * p.dx + p.dy * p.dy) + 0.01, s = Math.min(d, temp) / d;
      p.x += p.dx * s; p.y += p.dy * s;
    }
    temp = Math.max(1, temp * 0.985);
  }
  const out = new Map();
  files.forEach((f, i) => out.set(f.path, { x: pos[i].x, y: pos[i].y }));
  return out;
}

// ------------------------------------------------------------------ derived state
function eventsSorted() { return (state.snap?.events || []).slice().sort((a, b) => a.gseq - b.gseq); }
function cutoff() {
  if (state.scrub === null) return null;
  const ev = eventsSorted()[state.scrub];
  return ev ? ev : null;
}
function claimsNow() {
  const claims = state.snap?.claims || [];
  const cut = cutoff();
  if (!cut) return claims.filter((c) => c.active);
  const T = t(cut.at);
  return claims.filter((c) => t(c.granted_at) <= T && (!c.released_at || t(c.released_at) > T));
}
function adjacency() {
  const adj = new Map();
  for (const e of state.snap?.edges || []) {
    if (!adj.has(e.a)) adj.set(e.a, []); if (!adj.has(e.b)) adj.set(e.b, []);
    adj.get(e.a).push(e.b); adj.get(e.b).push(e.a);
  }
  return adj;
}
function withinHops(starts, hops) {
  const adj = adjacency(), seen = new Map();
  let frontier = [...starts]; frontier.forEach((s) => seen.set(s, 0));
  for (let h = 1; h <= hops; h++) {
    const next = [];
    for (const f of frontier) for (const n of adj.get(f) || []) if (!seen.has(n)) { seen.set(n, h); next.push(n); }
    frontier = next;
  }
  return seen;
}
function selectedEvent() {
  if (state.selected?.type !== "event") return null;
  return (state.snap?.events || []).find((e) => e.gseq === state.selected.gseq) || null;
}
function highlightFor(ev) {
  // The path the engine returned for this verdict, as edge keys and node paths.
  const out = { edges: new Map(), nodes: new Set() };
  if (!ev || !ev.evidence || !ev.verdict || ev.verdict === "CLEAR") return out;
  const cls = ev.verdict === "HOLD" ? "hl-hold" : "hl-adv";
  const ev2 = ev.evidence;
  out.nodes.add(ev.file);
  if (ev2.held_by) { out.nodes.add(ev2.held_by.file || ev.file); return out; }
  const nearby = ev2.nearby || [];
  nearby.forEach((n, i) => {
    if (i > 0 && ev.verdict === "HOLD" && !(n.hops === 1 && (n.mode === "interface"))) return;
    const c = i === 0 ? cls : "hl-adv";
    (n.path || []).forEach((p) => out.nodes.add(p));
    for (let j = 0; j + 1 < (n.path || []).length; j++) {
      const k = edgeKey(n.path[j], n.path[j + 1]);
      if (!out.edges.has(k) || c === "hl-hold") out.edges.set(k, c);
    }
  });
  return out;
}

// ------------------------------------------------------------------ rendering: graph
function renderGraph() {
  const svg = $("#canvas");
  const snap = state.snap;
  if (!snap) return;
  const key = snap.files.map((f) => f.path).join("\n") + "#" + snap.edges.length;
  if (key !== state.layoutKey) {
    const keepFiles = snap.files.slice(0, 600);
    state.layout = computeLayout(keepFiles, snap.edges);
    state.layoutKey = key;
    state.fitted = false;
  }
  const claims = claimsNow();
  const byFile = new Map(claims.map((c) => [c.file, c]));
  const sess = sessionsById();
  const ev = selectedEvent();
  const hl = highlightFor(ev);
  const radius = state.radius;
  const whole = $("#whole-repo").checked || state.layout.size <= 60;
  let visible;
  if (whole) visible = new Set(state.layout.keys());
  else {
    const near = withinHops(claims.map((c) => c.file), 2);
    visible = new Set([...near.keys()].filter((p) => state.layout.has(p)));
    hl.nodes.forEach((p) => visible.add(p));
    if (radius) radius.rows.forEach((r) => visible.add(r.file)), visible.add(radius.path);
    if (visible.size === 0) [...state.layout.keys()].slice(0, 80).forEach((p) => visible.add(p));
  }
  const focusNodes = new Set([...hl.nodes, ...(radius ? [radius.path, ...radius.rows.map((r) => r.file)] : [])]);
  const dimming = focusNodes.size > 0;

  if (!state.fitted) fitView(visible);
  svg.replaceChildren();
  const gEdges = el("svg:g"), gLabels = el("svg:g"), gNodes = el("svg:g"), gFolders = el("svg:g");
  // folder labels at the centroid of their visible files
  const groups = new Map();
  for (const p of visible) {
    const top = p.includes("/") ? p.split("/")[0] : null; if (!top) continue;
    const pt0 = state.layout.get(p); if (!pt0) continue; const pt = P(pt0);
    if (!groups.has(top)) groups.set(top, []); groups.get(top).push(pt);
  }
  for (const [name, pts] of groups) {
    if (pts.length < 2) continue;
    const cx = pts.reduce((s, p) => s + p.x, 0) / pts.length, minY = Math.min(...pts.map((p) => p.y));
    gFolders.append(el("svg:text", { class: "folder-label", x: cx, y: minY - 26 }, name + "/"));
  }
  for (const e of snap.edges) {
    if (!visible.has(e.a) || !visible.has(e.b)) continue;
    const a0 = state.layout.get(e.a), b0 = state.layout.get(e.b); if (!a0 || !b0) continue;
    const a = P(a0), b = P(b0);
    const k = edgeKey(e.a, e.b), hc = hl.edges.get(k);
    const history = !(e.why || []).includes("import");
    const onRadius = radius && (radius.edgeKeys.has(k));
    const cls = ["edge", history ? "history" : "", hc || "", dimming && !hc && !onRadius ? "dim" : ""].join(" ");
    gEdges.append(el("svg:line", { class: cls, x1: a.x, y1: a.y, x2: b.x, y2: b.y }));
    if (hc || onRadius) {
      const label = history ? `${e.co} shared commits` : e.co ? `import · ${e.co} commits` : "import";
      // Offset the label perpendicular to its edge so labels on short, adjacent hops do not collide.
      const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1, side = dx >= 0 ? 1 : -1;
      const ox = (-dy / len) * 14 * side, oy = (dx / len) * 14 * side;
      gLabels.append(el("svg:text", { class: "edge-label", x: (a.x + b.x) / 2 + ox, y: (a.y + b.y) / 2 + oy + 4, "text-anchor": "middle" }, label));
    }
  }
  const selPath = state.selected?.type === "file" ? state.selected.path : ev?.file;
  const radiusHops = new Map((radius?.rows || []).map((r) => [r.file, r.hops]));
  const files = new Map(snap.files.map((f) => [f.path, f]));
  for (const p of visible) {
    const pt0 = state.layout.get(p); if (!pt0) continue; const pt = P(pt0);
    const f = files.get(p) || {}, c = byFile.get(p), s = c ? sess.get(c.session) : null;
    const rh = radiusHops.get(p);
    const cls = ["node", c ? "claimed" : "", f.unindexed ? "unindexed" : "", p === selPath ? "selected" : "",
      hl.nodes.has(p) ? "onpath" : "", rh === 1 ? "ring1" : rh === 2 ? "ring2" : "",
      dimming && !focusNodes.has(p) && !c ? "dim" : ""].join(" ");
    const g = el("svg:g", { class: cls, transform: `translate(${pt.x},${pt.y})`, tabindex: 0, role: "button",
      "aria-label": `${p}${c ? `, held by ${c.agent}` : ""}`,
      onclick: () => selectFile(p), onkeydown: (e) => { if (e.key === "Enter") selectFile(p); },
      onmouseenter: (e) => showTip(e, p, f, c), onmouseleave: hideTip });
    const r = c ? 9 : 5 + Math.min(4, Math.sqrt(f.degree || 0));
    if (c) { g.style.setProperty("--c", sessColor(s?.slot)); g.append(el("svg:circle", { class: "halo", r: 26 })); }
    g.append(el("svg:circle", { class: "dot", r }));
    if (c) g.append(el("svg:text", { class: "letter", "text-anchor": "middle", dy: "0.35em", "font-size": 10 }, LETTERS[(s?.slot ?? 0) % 6]));
    const showLabel = c || hl.nodes.has(p) || p === selPath || rh || visible.size <= 40;
    if (showLabel) g.append(el("svg:text", { x: r + 5, dy: "0.35em" }, f.unindexed ? `${base(p)} (unindexed)` : (c || hl.nodes.has(p) || p === selPath) ? p : base(p)));
    gNodes.append(g);
  }
  svg.append(gFolders, gEdges, gNodes, gLabels);
  applyView();
}
// Fit by scaling positions into pixel space, so labels and dots keep their real size.
function fitView(visible) {
  const pts = [...visible].map((p) => state.layout.get(p)).filter(Boolean);
  const box = $("#canvas").getBoundingClientRect();
  const W = Math.max(300, box.width), H = Math.max(240, box.height);
  if (pts.length) {
    const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const s = Math.min((W - 320) / Math.max(1, x1 - x0), (H - 170) / Math.max(1, y1 - y0), 2.4);
    state.fit = { cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, s: Math.max(0.05, s) };
  }
  state.view = { x: -W / 2 + 70, y: -H / 2 + 10, w: W, h: H };
  state.fitted = true;
}
function P(pt) { const f = state.fit || { cx: 0, cy: 0, s: 1 }; return { x: (pt.x - f.cx) * f.s, y: (pt.y - f.cy) * f.s }; }
function applyView() { const v = state.view; $("#canvas").setAttribute("viewBox", `${v.x} ${v.y} ${v.w} ${v.h}`); }
function showTip(e, p, f, c) {
  const tip = $("#tooltip"), wrap = $(".canvas-wrap").getBoundingClientRect();
  tip.replaceChildren(el("div", { class: "mono" }, p), el("div", { class: "muted" },
    `${f.degree || 0} coupled file(s)${f.lang ? " · " + f.lang : ""}${c ? ` · held by ${c.agent} (${c.mode})` : ""}`));
  tip.hidden = false;
  tip.style.left = `${e.clientX - wrap.left + 14}px`; tip.style.top = `${e.clientY - wrap.top + 10}px`;
}
function hideTip() { $("#tooltip").hidden = true; }

// pan and zoom
(function panZoom() {
  const svg = $("#canvas"); let drag = null;
  svg.addEventListener("wheel", (e) => {
    e.preventDefault();
    const v = state.view, box = svg.getBoundingClientRect();
    const mx = v.x + ((e.clientX - box.left) / box.width) * v.w, my = v.y + ((e.clientY - box.top) / box.height) * v.h;
    const f = Math.exp(e.deltaY * 0.0012);
    state.view = { x: mx - (mx - v.x) * f, y: my - (my - v.y) * f, w: v.w * f, h: v.h * f }; applyView();
  }, { passive: false });
  svg.addEventListener("pointerdown", (e) => { if (e.target === svg) { drag = { x: e.clientX, y: e.clientY, v: { ...state.view } }; svg.classList.add("dragging"); } });
  window.addEventListener("pointermove", (e) => {
    if (!drag) return; const box = svg.getBoundingClientRect();
    state.view = { ...drag.v, x: drag.v.x - ((e.clientX - drag.x) / box.width) * drag.v.w, y: drag.v.y - ((e.clientY - drag.y) / box.height) * drag.v.h }; applyView();
  });
  window.addEventListener("pointerup", () => { drag = null; svg.classList.remove("dragging"); });
})();

// ------------------------------------------------------------------ rendering: strips, feed, status
function renderStrips() {
  const box = $("#strips"), sessions = state.snap?.sessions || [];
  $("#empty-strips").hidden = sessions.length > 0;
  const claims = claimsNow(), cut = cutoff(), T = cut ? t(cut.at) : Infinity;
  const lastVerdict = new Map();
  for (const e of eventsSorted()) if (t(e.at) <= T && e.verdict) lastVerdict.set(e.session, e);
  box.replaceChildren(...sessions.filter((s) => t(s.started_at) <= T).map((s) => {
    const mine = claims.filter((c) => c.session === s.id);
    const landed = s.ended_at && t(s.ended_at) <= T;
    const lv = lastVerdict.get(s.id);
    const holding = !landed && lv && !lv.kind?.match(/grant|renew|acknowledged/) && lv.verdict === "HOLD";
    const st = landed ? "landed" : holding ? "holding" : mine.length ? "active" : "idle";
    return el("button", { class: `strip ${st}`, style: { "--c": sessColor(s.slot) }, onclick: () => focusSession(s.id) },
      el("div", { class: "name" }, el("span", {}, el("span", { class: "badge" }, LETTERS[(s.slot ?? 0) % 6]), s.agent),
        el("span", { class: `state ${st}` }, st)),
      el("div", { class: "meta" }, `${s.branch || "no branch"} · ${s.kind || ""}`),
      s.intent ? el("div", { class: "intent" }, s.intent) : null,
      el("div", { class: "meta" }, mine.length ? mine.map((c) => c.file).join(", ") : "no claims"));
  }));
}
function eventLabel(e) {
  if (e.verdict) return e.verdict;
  return ({ register: "takeoff", resume: "resume", land: "landed", flight_plan: "plan", release: "release", expire: "expired",
    override: "override", edit: "edited", violation: "violation", note: "note" })[e.kind] || e.kind;
}
function renderFeed() {
  const f = state.feedFilter, cut = cutoff();
  let events = eventsSorted();
  if (cut) events = events.filter((e) => e.gseq <= cut.gseq);
  events = events.filter((e) => f === "all" ? true : f === "verdicts" ? !!e.verdict : e.verdict === f).reverse().slice(0, 300);
  const sess = sessionsById();
  $("#feed").replaceChildren(...events.map((e) => {
    const s = sess.get(e.session); const v = e.verdict;
    const ack = e.kind === "acknowledged" ? " ✓" : "";
    return el("li", {}, el("button", {
      class: state.selected?.type === "event" && state.selected.gseq === e.gseq ? "sel" : "",
      onclick: () => selectEvent(e.gseq), "aria-label": `${e.agent} ${eventLabel(e)} ${e.file || ""}` },
      el("span", { class: "t" }, hhmmss(e.at)),
      el("span", { class: "badge", style: { "--c": sessColor(s?.slot) } }, LETTERS[(s?.slot ?? 0) % 6]),
      el("span", { class: `k ${v || "other"}` }, eventLabel(e) + ack),
      el("span", { class: "f" }, e.file || (e.evidence?.intent ? `"${e.evidence.intent}"` : ""))));
  }));
}
function renderStatus() {
  const s = state.snap; if (!s) return;
  const d = $("#st-daemon");
  d.textContent = state.stale ? "daemon unreachable" : CFG.banner || s.banner ? "replay / demo" : "daemon live";
  d.className = state.stale ? "bad" : "ok";
  $("#st-store").textContent = s.store || "";
  $("#st-relate").textContent = `Relate ${s.relate} · Clearance ${s.version}`;
  const counts = { CLEAR: 0, ADVISORY: 0, HOLD: 0 };
  for (const e of s.events) if (e.verdict) counts[e.verdict]++;
  $("#st-counts").textContent = `${counts.CLEAR} clear · ${counts.ADVISORY} advisory · ${counts.HOLD} hold · ${s.total_files} files`;
  $("#st-latency").textContent = s.metrics?.p95_ms != null ? `p95 verdict ${s.metrics.p95_ms} ms` : "";
  const banner = s.banner || CFG.banner;
  $("#banner").hidden = !banner; $("#banner").textContent = banner || "";
  $("#stale").hidden = !state.stale;
}
function renderTimeline() {
  const n = eventsSorted().length, scrub = $("#scrub");
  scrub.max = Math.max(0, n - 1);
  scrub.value = state.scrub === null ? scrub.max : state.scrub;
  const cut = cutoff();
  $("#scrub-label").textContent = cut ? `${hhmmss(cut.at)} · ${cut.agent} ${eventLabel(cut)} ${cut.file || ""}` : "live";
  $("#live").disabled = state.scrub === null && !state.playing;
}
function renderAll() { renderGraph(); renderStrips(); renderFeed(); renderStatus(); renderTimeline(); }

// ------------------------------------------------------------------ inspector
function itabs(names, active, onpick) {
  return el("div", { class: "itabs", role: "tablist" }, names.map((n) =>
    el("button", { role: "tab", "aria-selected": String(n === active), onclick: () => onpick(n) }, n)));
}
function chainView(n, verdict) {
  const out = el("div", { class: "chain" });
  const sess = sessionsById();
  (n.path || []).forEach((p, i) => {
    const isHeld = i === n.path.length - 1;
    const s = isHeld ? [...sess.values()].find((x) => x.agent === n.agent) : null;
    if (i > 0) {
      const a = n.path[i - 1], e = (n.edges || []).find((x) => edgeKey(x.from, x.to) === edgeKey(a, p));
      out.append(el("div", { class: `link ${verdict === "HOLD" && n.hops === 1 ? "hold" : "adv"}` }, hopText(e)));
    }
    out.append(el("div", { class: `chip ${isHeld ? "held" : ""}`, style: { "--c": sessColor(s?.slot) } },
      p, isHeld ? `  ·  held by ${n.agent}` : i === 0 ? "  ·  requested" : ""));
  });
  return out;
}
function whySentence(e) {
  const ev = e.evidence || {};
  if (ev.held_by) return `${e.agent} asked for ${e.file}, which ${ev.held_by.agent} already holds.`;
  const n = (ev.nearby || [])[0];
  if (!n) return `${e.file} had no traffic within the radius.`;
  const verb = e.verdict === "HOLD" ? "was held" : "was advised";
  const why = e.verdict === "HOLD" ? (n.mode === "interface" ? ", for an interface change" : ", and this request changes an interface") : "";
  return `${e.agent} ${verb} on ${e.file}: ${n.agent} holds ${n.file}, ${n.hops} hop${n.hops > 1 ? "s" : ""} away${why}.`;
}
async function renderInspector() {
  const box = $("#inspector");
  const sel = state.selected;
  if (!sel) { box.replaceChildren(el("div", { class: "insp-empty" }, el("h2", {}, "Inspector"), el("p", {}, "Select a verdict in the feed, or a file on the graph."))); return; }
  if (sel.type === "file") return renderFileInspector(box, sel.path);
  const e = selectedEvent(); if (!e) return;
  const tab = sel.tab || "Why";
  const head = el("div", { class: "insp-head" }, e.verdict ? el("span", { class: `verdict ${e.verdict}` }, e.verdict) : el("span", { class: "verdict" }, eventLabel(e)),
    el("span", { class: "mono" }, e.file || ""), el("span", { class: "muted" }, `${e.agent} · ${hhmmss(e.at)}`));
  const body = el("div");
  const ev = e.evidence || {};
  if (tab === "Why") {
    if (!e.verdict) body.append(el("p", {}, `${e.agent}: ${eventLabel(e)}${e.file ? " " + e.file : ""}.`), ev.intent ? el("p", { class: "muted" }, `"${ev.intent}"`) : null);
    else if (e.verdict === "CLEAR") body.append(el("p", { class: "why-text" }, `No other agent held ${e.file} or a file within ${state.snap.settings.radius} hops of it. Claim granted; the agent was told nothing.`));
    else {
      body.append(el("p", { class: "why-text" }, whySentence(e)));
      if (ev.held_by) body.append(el("div", { class: "chain" }, el("div", { class: "chip held", style: { "--c": sessColor(sessionsById().get(ev.held_by.session)?.slot) } }, `${e.file}  ·  held by ${ev.held_by.agent}`)));
      (ev.nearby || []).forEach((n, i) => { if (i < 3) body.append(chainView(n, e.verdict)); });
      if (e.kind === "acknowledged") body.append(el("p", { class: "muted" }, "The agent retried within the advisory window, which acknowledges the advisory; the claim was granted."));
      body.append(el("h2", { style: { marginTop: "12px" } }, "What the agent read"), el("div", { class: `reason ${e.verdict}` }, reasonText(e)));
    }
  } else if (tab === "Who") {
    const sess = sessionsById(), me = sess.get(e.session);
    const other = ev.held_by || (ev.nearby || [])[0];
    const claim = other ? (state.snap.claims || []).find((c) => c.id === other.claim) : null;
    body.append(el("dl", { class: "kv" }, el("dt", {}, "Requested by"), el("dd", {}, `${e.agent} (${me?.branch || "no branch"})`),
      el("dt", {}, "Their intent"), el("dd", {}, me?.intent || "not stated")));
    if (other) {
      body.append(el("dl", { class: "kv" }, el("dt", {}, "Blocked by"), el("dd", {}, `${other.agent} on ${other.file}`),
        el("dt", {}, "Intent"), el("dd", {}, `${other.intent || "not stated"} (${other.mode})`),
        el("dt", {}, "Claim"), el("dd", { class: "mono" }, other.claim),
        el("dt", {}, "Granted"), el("dd", {}, claim ? hhmmss(claim.granted_at) : "?"),
        el("dt", {}, "Status"), el("dd", {}, claim?.active ? `held until ${hhmmss(claim.expires_at)}` : `released ${hhmmss(claim?.released_at)}`)));
      if (claim?.active) body.append(el("button", { onclick: async () => {
        if (!confirm(`Release ${other.agent}'s claim on ${other.file}? The override is logged.`)) return;
        await api("/api/release", { claim: other.claim, actor: "human" }); refresh(); } }, "Override: release this claim"));
    }
  } else if (tab === "Query") {
    if (!state.statement) state.statement = await api("/api/statement?name=check").catch(() => null);
    const params = { path: e.file, session: e.session, mode: ev.mode || "edit" };
    const rows = el("div");
    body.append(el("p", { class: "muted" }, "The verdict is this one statement. The reason is rendered from the rows it returns."),
      el("div", { class: "cypher" }, state.statement?.cypher || "(statement unavailable)"),
      el("h2", { style: { marginTop: "10px" } }, "Parameters"), el("div", { class: "cypher" }, JSON.stringify(params, null, 2)),
      el("div", { class: "row" }, el("button", { onclick: async () => {
        try { const r = await api("/api/cypher", { query: state.statement.cypher, params }); rows.replaceChildren(el("h2", {}, "Rows now (current state, not the moment of the verdict)"), el("div", { class: "cypher" }, JSON.stringify(r.rows, null, 2))); }
        catch (err) { rows.replaceChildren(el("p", { class: "muted" }, String(err.message))); } } }, "Run on the store now"),
        el("button", { class: "ghost", onclick: () => navigator.clipboard?.writeText(state.statement.cypher) }, "Copy")),
      rows,
      el("h2", { style: { marginTop: "10px" } }, "Rows at the moment of the verdict"),
      el("div", { class: "cypher" }, JSON.stringify({ verdict: e.verdict, held_by: ev.held_by || null, nearby: ev.nearby || [] }, null, 2)));
  } else if (tab === "Notes") {
    const r = e.file ? await api(`/api/radius?path=${encodeURIComponent(e.file)}`) : { notes: [] };
    body.append(r.notes.length ? el("ul", { class: "rlist" }, r.notes.map((n) => el("li", {}, el("strong", {}, n.agent + ": "), n.text))) : el("p", { class: "muted" }, "No notes on this file."));
  }
  box.replaceChildren(head, itabs(["Why", "Who", "Query", "Notes"], tab, (n) => { state.selected.tab = n; renderInspector(); }), body);
}
function reasonText(e) {
  // Re-rendered from the stored rows with the same rules the engine uses for the agent's text.
  const ev = e.evidence || {}, lines = [`${e.verdict} ${e.file}`];
  if (ev.held_by) lines.push(`${ev.held_by.agent} holds ${e.file} itself.`, `Their intent: ${ev.held_by.intent || "not stated"}.`);
  else (ev.nearby || []).slice(0, 3).forEach((n, i) => {
    lines.push(`${n.agent} holds ${n.file} (${n.hops} hop${n.hops > 1 ? "s" : ""}: ${(n.edges || []).map(hopText).join("; ")})`);
    if (i === 0) lines.push(`Their intent${n.mode === "interface" ? " (interface change)" : ""}: ${n.intent || "not stated"}.`);
  });
  lines.push(e.verdict === "HOLD" ? "Options: work on another file (call traffic), or stop and tell the user you are waiting. Do not retry in a loop: the claim lasts until they finish." : "Proceed with care: re-read the coupled file first. Retry the same edit to acknowledge and continue.");
  return lines.join("\n");
}
async function renderFileInspector(box, path) {
  let r;
  try { r = await api(`/api/radius?path=${encodeURIComponent(path)}&hops=2`); } catch { r = { radius: [], notes: [] }; }
  const keys = new Set();
  r.radius.forEach((row) => row.path.forEach((p, i) => { if (i) keys.add(edgeKey(row.path[i - 1], p)); }));
  state.radius = { path, rows: r.radius, edgeKeys: keys };
  renderGraph();
  const c = claimsNow().find((x) => x.file === path);
  box.replaceChildren(
    el("div", { class: "insp-head" }, el("span", { class: "verdict" }, "RADIUS"), el("span", { class: "mono" }, path)),
    c ? el("p", {}, `Held by ${c.agent} (${c.mode}): ${c.intent || "no intent stated"}`) : el("p", { class: "muted" }, "Not held by any agent."),
    el("h2", {}, `Coupled within 2 hops (${r.radius.length})`),
    r.radius.length ? el("ul", { class: "rlist" }, r.radius.map((row) => el("li", {},
      el("span", { class: "hops" }, `${row.hops} hop${row.hops > 1 ? "s" : ""}`), el("span", { class: "mono" }, row.file),
      row.held_by ? el("strong", {}, `  held by ${row.held_by}`) : null,
      el("div", { class: "muted", style: { paddingLeft: "44px", fontSize: "12px" } }, row.edges.map(hopText).join("; "))))) :
      el("p", { class: "muted" }, "Nothing is coupled to this file by imports or shared history."),
    r.notes.length ? el("h2", { style: { marginTop: "12px" } }, "Notes") : null,
    r.notes.length ? el("ul", { class: "rlist" }, r.notes.map((n) => el("li", {}, el("strong", {}, n.agent + ": "), n.text))) : null);
}

// ------------------------------------------------------------------ interaction
function selectEvent(gseq) { state.selected = { type: "event", gseq, tab: "Why" }; state.radius = null; renderGraph(); renderFeed(); renderInspector(); }
function selectFile(path) { state.selected = { type: "file", path }; renderFeed(); renderInspector(); }
function focusSession(id) {
  const ev = eventsSorted().filter((e) => e.session === id && e.verdict && e.verdict !== "CLEAR").pop();
  if (ev) selectEvent(ev.gseq);
  else { const c = claimsNow().find((x) => x.session === id); if (c) selectFile(c.file); }
}
$("#feed-filter").addEventListener("change", (e) => { state.feedFilter = e.target.value; renderFeed(); });
$("#whole-repo").addEventListener("change", () => { state.fitted = false; renderGraph(); });
$("#theme").addEventListener("click", () => { document.documentElement.classList.toggle("light"); localStorage.setItem("clearance-theme", document.documentElement.classList.contains("light") ? "light" : "dark"); });
if (localStorage.getItem("clearance-theme") === "light") document.documentElement.classList.add("light");
if (CFG.demo) document.body.classList.add("demo");
$("#scrub").addEventListener("input", (e) => {
  stopPlay(); const n = eventsSorted().length; const v = Number(e.target.value);
  state.scrub = v >= n - 1 ? null : v; autoSelectAtCut(); renderAll();
});
$("#live").addEventListener("click", () => { stopPlay(); state.scrub = null; renderAll(); });
$("#play").addEventListener("click", () => {
  if (state.playing) return stopPlay();
  state.scrub = 0; $("#play").textContent = "Pause"; renderAll();
  state.playing = setInterval(() => {
    const n = eventsSorted().length;
    if (state.scrub === null || state.scrub >= n - 1) { stopPlay(); state.scrub = null; renderAll(); return; }
    state.scrub++; autoSelectAtCut(); renderAll();
  }, 900);
});
function stopPlay() { if (state.playing) clearInterval(state.playing); state.playing = null; $("#play").textContent = "Replay"; }
function autoSelectAtCut() {
  const cut = cutoff();
  if (cut && cut.verdict && cut.verdict !== "CLEAR") { state.selected = { type: "event", gseq: cut.gseq, tab: "Why" }; state.radius = null; renderInspector(); }
}
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".tabs button").forEach((x) => x.setAttribute("aria-selected", String(x === b)));
  for (const v of ["tower", "console", "evidence"]) $(`#view-${v}`).hidden = v !== b.dataset.view;
  if (b.dataset.view === "evidence") loadEvidence();
  if (b.dataset.view === "tower") { state.fitted = false; renderGraph(); }
}));

// ------------------------------------------------------------------ console
async function initConsole() {
  const ex = await api("/api/examples").catch(() => []);
  const sel = $("#examples");
  sel.replaceChildren(...ex.map((x, i) => el("option", { value: i }, x.title)));
  sel.addEventListener("change", () => { $("#query").value = ex[sel.value].query; });
  if (ex.length) $("#query").value = ex[0].query;
  $("#run").addEventListener("click", runQuery);
  $("#query").addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") runQuery(); });
}
async function runQuery() {
  const st = $("#query-status"); st.textContent = "running…";
  const t0 = performance.now();
  try {
    const r = await api("/api/cypher", { query: $("#query").value });
    st.textContent = `${r.count} row(s) in ${Math.round(performance.now() - t0)} ms`;
    const cols = r.rows.length ? Object.keys(r.rows[0]) : [];
    $("#results").replaceChildren(el("thead", {}, el("tr", {}, cols.map((c) => el("th", {}, c)))),
      el("tbody", {}, r.rows.map((row) => el("tr", {}, cols.map((c) => el("td", {}, typeof row[c] === "object" && row[c] !== null ? JSON.stringify(row[c]) : String(row[c] ?? "")))))));
  } catch (err) { st.textContent = err.message; $("#results").replaceChildren(); }
}

// ------------------------------------------------------------------ evidence
async function loadEvidence() {
  const box = $("#evidence");
  const data = await api("/api/evidence").catch(() => ({ experiments: [] }));
  if (!data.experiments?.length) { box.replaceChildren(el("p", { class: "muted" }, "No experiment results yet. Run: clearance eval e1 --write src/clearance/web/evidence.json")); return; }
  box.replaceChildren(...data.experiments.map((x) => el("section", {},
    el("h3", {}, x.title), el("p", { class: "method" }, x.method),
    el("table", {}, el("thead", {}, el("tr", {}, x.columns.map((c) => el("th", {}, c)))),
      el("tbody", {}, x.rows.map((r) => el("tr", {}, r.map((v) => el("td", {}, String(v))))))),
    el("p", { class: "muted" }, "Reproduce: ", el("code", {}, x.command)),
    x.limits ? el("p", { class: "method" }, "Limits: " + x.limits) : null)));
}

// ------------------------------------------------------------------ data
let refreshTimer = null;
async function refresh() {
  try {
    state.snap = await api("/api/snapshot");
    state.stale = false;
  } catch { state.stale = true; }
  renderAll();
  if (state.selected?.type === "event") renderInspector();
}
function scheduleRefresh() { clearTimeout(refreshTimer); refreshTimer = setTimeout(refresh, 80); }
function connect() {
  const es = new EventSource("/api/stream");
  es.onmessage = (m) => {
    let msg; try { msg = JSON.parse(m.data); } catch { return; }
    scheduleRefresh();
    if (msg.type === "verdict" && msg.verdict !== "CLEAR" && state.scrub === null) {
      setTimeout(() => { if (!state.playing) selectEvent(msg.gseq); }, 140);
      announce(`${msg.verdict}: ${msg.agent} on ${msg.path}`);
    }
  };
  es.onerror = () => { state.stale = true; renderStatus(); };
  es.onopen = () => { if (state.stale) refresh(); };
}
window.addEventListener("resize", () => { state.fitted = false; renderGraph(); });
refresh().then(() => { connect(); initConsole(); });
