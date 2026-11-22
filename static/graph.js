
// JARVIS brain graph: a force-directed map of the second brain, drawn on a canvas.
// No libraries. 2D or 3D-orbit layout, zoom/pan/drag, focus + neighbours,
// shift-click path tracing, search highlight, type filters, time travel, and
// "pulses" that show which nodes JARVIS is touching right now.
window.BrainGraph = (() => {
  const TYPES = {
    core:    { color: "#e9fbff", r: 18, name: "JARVIS" },
    you:     { color: "#ffffff", r: 11, name: "You" },
    folder:  { color: "#f5c542", r: 12, name: "Folders" },
    project: { color: "#f5c542", r: 8,  name: "Projects" },
    skill:   { color: "#4f8dff", r: 11, name: "Skills" },
    topic:   { color: "#ff9f43", r: 6,  name: "Topics" },
    note:    { color: "#2ee59d", r: 7,  name: "Notes" },
    memory:  { color: "#b78cff", r: 7,  name: "Memories" },
    task:    { color: "#ff5fa2", r: 7,  name: "Tasks" },
    agent:   { color: "#3fd8ff", r: 8,  name: "Agents" },
    account: { color: "#c9d6e3", r: 7,  name: "Accounts" },
    file:    { color: "#6f86a6", r: 3,  name: "Files" },
  };

  let cv, ctx, W = 0, H = 0, dpr = 1;
  let nodes = [], links = [], byId = new Map(), adj = new Map();
  let cam = { x: 0, y: 0, k: 0.8, rot: 0.6, tilt: 0.28 };
  const P = { repel: 1, linkLen: 1, mode: "2d", labels: true, clusters: true, smooth: true };
  let alpha = 1, hidden = new Set(), cutoff = null;
  let focusId = null, pathIds = null, searchSet = null, hoverId = null;
  let pulses = [];
  let onSelect = () => {}, onHover = () => {};
  const sprites = {};

  // ------------------------------------------------------------ data
  function setData(g) {
    const old = new Map(nodes.map((n) => [n.id, n]));
    nodes = g.nodes.map((n) => {
      const o = old.get(n.id);
      const a = Math.random() * Math.PI * 2, d = 200 + Math.random() * 400;
      return Object.assign(n, o ? { x: o.x, y: o.y, z: o.z, vx: 0, vy: 0, vz: 0 } :
        { x: Math.cos(a) * d, y: Math.sin(a) * d, z: (Math.random() - 0.5) * 400, vx: 0, vy: 0, vz: 0 });
    });
    byId = new Map(nodes.map((n) => [n.id, n]));
    const core = byId.get("core");
    if (core) { core.x = core.y = core.z = 0; }
    links = g.links.map((l) => ({ s: byId.get(l.source), t: byId.get(l.target) })).filter((l) => l.s && l.t);
    adj = new Map(nodes.map((n) => [n.id, []]));
    for (const l of links) { adj.get(l.s.id).push(l.t); adj.get(l.t.id).push(l.s); }
    for (const n of nodes) {
      const t = TYPES[n.type] || TYPES.file;
      n.r = t.r + (n.type === "file" ? 0 : Math.min(22, Math.sqrt(n.degree || 0) * 2.3));
      n.color = t.color;
      n.time = n.mtime ? (typeof n.mtime === "number" ? n.mtime * 1000 : Date.parse(n.mtime)) : null;
    }
    if (focusId && !byId.has(focusId)) focusId = null;
    alpha = old.size ? 0.5 : 1;
    if (!old.size) { for (let i = 0; i < 180; i++) tick(); alpha = 0.25; }  // settle before the first frame
  }

  const visible = (n) => !hidden.has(n.type) && !(cutoff && n.time && n.time > cutoff);

  // ------------------------------------------------------------ physics
  function tick() {
    if (alpha < 0.02 && !P.smooth) return;
    const is3d = P.mode === "3d";
    const rep = 5200 * P.repel, cell = 260;
    const grid = new Map();
    for (const n of nodes) {
      if (!visible(n)) continue;
      const key = `${Math.floor(n.x / cell)},${Math.floor(n.y / cell)}`;
      (grid.get(key) || grid.set(key, []).get(key)).push(n);
    }
    // repulsion between nearby nodes (grid keeps it fast)
    for (const n of nodes) {
      if (!visible(n)) continue;
      const cx = Math.floor(n.x / cell), cy = Math.floor(n.y / cell);
      for (let i = -1; i <= 1; i++) for (let j = -1; j <= 1; j++) {
        const g = grid.get(`${cx + i},${cy + j}`);
        if (!g) continue;
        for (const m of g) {
          if (m === n) continue;
          const dx = n.x - m.x, dy = n.y - m.y, dz = is3d ? n.z - m.z : 0;
          const d2 = dx * dx + dy * dy + dz * dz + 25;
          if (d2 > cell * cell * 2) continue;
          // big hubs push each other apart much harder, so each project forms its own cluster
          const f = Math.min(0.5, (rep * (m.r + 4) * (n.r + 4) / 9) / d2 / Math.sqrt(d2) * alpha);
          n.vx += dx * f; n.vy += dy * f; if (is3d) n.vz += dz * f;
        }
      }
      // gentle pull to the middle; hubs sit closer in
      const pull = (n.type === "file" ? 0.00025 : 0.0006) * alpha;
      n.vx -= n.x * pull; n.vy -= n.y * pull; n.vz -= n.z * pull * (is3d ? 1 : 4);
    }
    // long-range push between hubs, so clusters spread out instead of forming one ball
    const hubs = nodes.filter((n) => n.type !== "file" && visible(n));
    for (let i = 0; i < hubs.length; i++) for (let j = i + 1; j < hubs.length; j++) {
      const a = hubs[i], b = hubs[j];
      const dx = a.x - b.x, dy = a.y - b.y, dz = is3d ? a.z - b.z : 0;
      const d2 = Math.max(dx * dx + dy * dy + dz * dz, 400);
      const f = Math.min(0.5, (900 * P.repel * (a.r + 3) * (b.r + 3)) / d2 / Math.sqrt(d2) * alpha * 40);
      a.vx += dx * f; a.vy += dy * f; b.vx -= dx * f; b.vy -= dy * f;
      if (is3d) { a.vz += dz * f; b.vz -= dz * f; }
    }
    // springs
    for (const l of links) {
      if (!visible(l.s) || !visible(l.t)) continue;
      const want = (l.s.type === "file" || l.t.type === "file" ? 62 : 190) * P.linkLen + l.s.r + l.t.r;
      const dx = l.t.x - l.s.x, dy = l.t.y - l.s.y, dz = is3d ? l.t.z - l.s.z : 0;
      const d = Math.sqrt(dx * dx + dy * dy + dz * dz) || 1;
      const f = ((d - want) / d) * 0.035 * alpha;
      const ws = l.t.degree / (l.s.degree + l.t.degree + 1e-6);
      l.s.vx += dx * f * ws; l.s.vy += dy * f * ws; l.s.vz += dz * f * ws;
      l.t.vx -= dx * f * (1 - ws); l.t.vy -= dy * f * (1 - ws); l.t.vz -= dz * f * (1 - ws);
    }
    const VMAX = 30;  // speed limit: big forces between close hubs must not blow the layout up
    for (const n of nodes) {
      if (n.id === "core" || n.drag) { n.vx = n.vy = n.vz = 0; continue; }
      if (!Number.isFinite(n.vx + n.vy + n.vz + n.x + n.y + n.z)) {  // recover from any bad step
        n.x = (Math.random() - 0.5) * 600; n.y = (Math.random() - 0.5) * 600; n.z = 0; n.vx = n.vy = n.vz = 0;
      }
      n.vx = Math.max(-VMAX, Math.min(VMAX, n.vx * 0.82));
      n.vy = Math.max(-VMAX, Math.min(VMAX, n.vy * 0.82));
      n.vz = Math.max(-VMAX, Math.min(VMAX, n.vz * 0.82));
      n.x += n.vx; n.y += n.vy; n.z = is3d ? n.z + n.vz : n.z * 0.9;
    }
    alpha = Math.max(P.smooth ? 0.035 : 0, alpha * 0.985);
  }

  // ------------------------------------------------------------ camera
  function project(n) {
    let x = n.x, y = n.y, z = n.z || 0, s = 1;
    if (P.mode === "3d") {
      const c = Math.cos(cam.rot), sn = Math.sin(cam.rot);
      const x1 = x * c - z * sn, z1 = x * sn + z * c;
      const ct = Math.cos(cam.tilt), st = Math.sin(cam.tilt);
      const y1 = y * ct - z1 * st, z2 = y * st + z1 * ct;
      s = 900 / (900 + z2);
      x = x1 * s; y = y1 * s; z = z2;
    }
    return { x: W / 2 + (x + cam.x) * cam.k, y: H / 2 + (y + cam.y) * cam.k, s, z };
  }

  function sprite(color) {
    if (sprites[color]) return sprites[color];
    const c = document.createElement("canvas"), S = 64;
    c.width = c.height = S;
    const g = c.getContext("2d"), gr = g.createRadialGradient(S / 2, S / 2, 0, S / 2, S / 2, S / 2);
    gr.addColorStop(0, color + "cc"); gr.addColorStop(0.35, color + "44"); gr.addColorStop(1, color + "00");
    g.fillStyle = gr; g.fillRect(0, 0, S, S);
    return (sprites[color] = c);
  }

  // ------------------------------------------------------------ drawing
  function draw(now) {
    if (!cv) return;
    const r = cv.getBoundingClientRect();
    if (r.width && (Math.round(r.width * dpr) !== cv.width || Math.round(r.height * dpr) !== cv.height)) {
      dpr = devicePixelRatio || 1;
      cv.width = Math.round(r.width * dpr); cv.height = Math.round(r.height * dpr);
    }
    W = r.width; H = r.height;
    if (!W || !cv.offsetParent) return;
    if (P.mode === "3d" && !dragging) cam.rot += 0.0016;
    tick();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);

    const lit = litSet();
    const proj = new Map();
    for (const n of nodes) if (visible(n)) proj.set(n, project(n));

    // cluster halos behind hubs
    if (P.clusters) {
      for (const n of nodes) {
        if (!proj.has(n) || !["folder", "project", "skill", "core"].includes(n.type) || (n.degree || 0) < 6) continue;
        const p = proj.get(n), rad = (40 + Math.sqrt(n.degree) * 14) * cam.k * p.s;
        ctx.globalAlpha = lit && !lit.has(n.id) ? 0.03 : 0.11;
        ctx.drawImage(sprite(n.color), p.x - rad, p.y - rad, rad * 2, rad * 2);
      }
      ctx.globalAlpha = 1;
    }

    // links
    ctx.lineWidth = 0.8;
    for (const l of links) {
      const a = proj.get(l.s), b = proj.get(l.t);
      if (!a || !b) continue;
      const on = lit && lit.has(l.s.id) && lit.has(l.t.id);
      const inPath = pathIds && pathIds.has(l.s.id) && pathIds.has(l.t.id);
      ctx.strokeStyle = inPath ? "rgba(255,230,120,0.95)" : on ? hexA(l.s.color, 0.75) : hexA(l.s.color, lit ? 0.04 : 0.16);
      ctx.lineWidth = inPath ? 2.2 : on ? 1.2 : 0.7;
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    }

    // pulses: a beam from the core plus an expanding ring on the node
    const core = byId.get("core"), cp = core && proj.get(core);
    pulses = pulses.filter((p) => now - p.t0 < 2600);
    for (const p of pulses) {
      const n = byId.get(p.id), np = n && proj.get(n);
      const age = (now - p.t0) / 2600;
      if (!np || age < 0) continue;  // staggered pulses start a little later
      if (cp) {
        const k = Math.max(0.02, Math.min(0.98, age * 2.2));
        const g = ctx.createLinearGradient(cp.x, cp.y, np.x, np.y);
        g.addColorStop(0, "rgba(63,216,255,0)"); g.addColorStop(Math.max(0, k - 0.25), "rgba(63,216,255,0)");
        g.addColorStop(k, `rgba(160,240,255,${0.9 * (1 - age)})`); g.addColorStop(Math.min(1, k + 0.01), "rgba(63,216,255,0)");
        ctx.strokeStyle = g; ctx.lineWidth = 2.4;
        ctx.beginPath(); ctx.moveTo(cp.x, cp.y); ctx.lineTo(np.x, np.y); ctx.stroke();
      }
      ctx.strokeStyle = `rgba(160,240,255,${1 - age})`; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(np.x, np.y, (n.r + 4 + age * 40) * cam.k * np.s, 0, Math.PI * 2); ctx.stroke();
    }

    // nodes (far ones first in 3D)
    const order = [...proj.entries()].sort((a, b) => b[1].z - a[1].z);
    for (const [n, p] of order) {
      const dim = (lit && !lit.has(n.id)) || (searchSet && !searchSet.has(n.id));
      const rad = Math.max(1.4, n.r * cam.k * p.s);
      const glow = n.type !== "file" || n.id === hoverId || n.id === focusId;
      ctx.globalAlpha = dim ? 0.12 : 1;
      if (glow) { const g = rad * 3.2; ctx.drawImage(sprite(n.color), p.x - g, p.y - g, g * 2, g * 2); }
      const gr = ctx.createRadialGradient(p.x - rad * 0.35, p.y - rad * 0.35, rad * 0.1, p.x, p.y, rad);
      gr.addColorStop(0, "#ffffff"); gr.addColorStop(0.25, n.color); gr.addColorStop(1, hexA(n.color, 0.75));
      ctx.fillStyle = gr;
      ctx.beginPath(); ctx.arc(p.x, p.y, rad, 0, Math.PI * 2); ctx.fill();
      if (n.id === focusId || (pathIds && pathIds.has(n.id))) {
        ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.6;
        ctx.beginPath(); ctx.arc(p.x, p.y, rad + 4, 0, Math.PI * 2); ctx.stroke();
      }
      if (n.type === "core") drawCoreRings(p, rad, now);
    }
    ctx.globalAlpha = 1;

    // labels: most important first, skipping any that would overlap one already drawn
    if (P.labels) {
      ctx.textAlign = "center"; ctx.textBaseline = "top";
      const rank = (n) => (n.id === focusId || n.id === hoverId ? 1e6 : 0) + (n.type === "core" ? 1e5 : 0) +
        (n.type === "file" ? 0 : 1000) + (n.degree || 0);
      const placed = [];
      for (const [n, p] of [...order].sort((a, b) => rank(b[0]) - rank(a[0]))) {
        const always = n.id === hoverId || n.id === focusId || (pathIds && pathIds.has(n.id));
        const show = always || (lit ? lit.has(n.id) : n.type !== "file" || cam.k > 1.6);
        if (!show || (searchSet && !searchSet.has(n.id) && !always)) continue;
        const size = Math.round(Math.max(10, Math.min(19, 9 + Math.sqrt(n.degree || 1) * 1.4)) * Math.min(1.3, Math.max(0.85, cam.k)) * p.s);
        ctx.font = `${n.type === "file" ? 400 : 600} ${size}px "Segoe UI", system-ui, sans-serif`;
        const label = n.label.length > 30 ? n.label.slice(0, 28) + "…" : n.label;
        const w = ctx.measureText(label).width, y = p.y + n.r * cam.k * p.s + 4;
        const box = [p.x - w / 2 - 3, y - 1, p.x + w / 2 + 3, y + size + 1];
        if (!always && placed.some((b) => box[0] < b[2] && box[2] > b[0] && box[1] < b[3] && box[3] > b[1])) continue;
        placed.push(box);
        ctx.globalAlpha = (lit && !lit.has(n.id) && !always) ? 0.3 : 1;
        ctx.fillStyle = "rgba(0,0,0,0.65)";
        ctx.fillText(label, p.x + 1, y + 1);
        ctx.fillStyle = n.type === "file" ? "#b9c9dc" : "#eef8ff";
        ctx.fillText(label, p.x, y);
      }
      ctx.globalAlpha = 1;
    }
  }

  function drawCoreRings(p, rad, now) {
    const t = now / 1000;
    ctx.strokeStyle = "rgba(63,216,255,0.6)"; ctx.lineWidth = 1.2;
    for (let i = 0; i < 3; i++) {
      const a = t * (0.6 + i * 0.3) * (i % 2 ? -1 : 1);
      ctx.beginPath(); ctx.arc(p.x, p.y, rad + 6 + i * 5, a, a + Math.PI * 1.2); ctx.stroke();
    }
  }

  function hexA(hex, a) {
    const v = parseInt(hex.slice(1), 16);
    return `rgba(${(v >> 16) & 255},${(v >> 8) & 255},${v & 255},${a})`;
  }

  function litSet() {
    if (pathIds) return pathIds;
    if (!focusId) return null;
    const s = new Set([focusId]);
    for (const m of adj.get(focusId) || []) s.add(m.id);
    return s;
  }

  // ------------------------------------------------------------ interaction
  let dragging = null, downAt = null, moved = false;

  function hit(mx, my) {
    let best = null, bd = 1e9;
    for (const n of nodes) {
      if (!visible(n)) continue;
      const p = project(n), r = Math.max(6, n.r * cam.k * p.s + 3);
      const d = (p.x - mx) ** 2 + (p.y - my) ** 2;
      if (d < r * r && d < bd) { bd = d; best = n; }
    }
    return best;
  }

  function bind() {
    cv.addEventListener("wheel", (e) => {
      e.preventDefault();
      const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      const k0 = cam.k, k1 = Math.min(5, Math.max(0.15, k0 * Math.exp(-e.deltaY * 0.0012)));
      cam.x += (mx - W / 2) / k1 - (mx - W / 2) / k0;
      cam.y += (my - H / 2) / k1 - (my - H / 2) / k0;
      cam.k = k1;
    }, { passive: false });
    cv.addEventListener("mousedown", (e) => {
      const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      const n = hit(mx, my);
      downAt = { mx, my, cx: cam.x, cy: cam.y, rot: cam.rot, tilt: cam.tilt, node: n };
      moved = false;
      if (n && P.mode === "2d") { dragging = n; n.drag = true; }
      else dragging = "bg";
    });
    addEventListener("mousemove", (e) => {
      const r = cv.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      if (downAt) {
        if (Math.abs(mx - downAt.mx) + Math.abs(my - downAt.my) > 4) moved = true;
        if (dragging && dragging !== "bg") {
          dragging.x = (mx - W / 2) / cam.k - cam.x; dragging.y = (my - H / 2) / cam.k - cam.y;
          alpha = Math.max(alpha, 0.3);
        } else if (P.mode === "3d" && !e.shiftKey) {
          cam.rot = downAt.rot + (mx - downAt.mx) * 0.006;
          cam.tilt = Math.max(-1.2, Math.min(1.2, downAt.tilt + (my - downAt.my) * 0.004));
        } else {
          cam.x = downAt.cx + (mx - downAt.mx) / cam.k; cam.y = downAt.cy + (my - downAt.my) / cam.k;
        }
        return;
      }
      if (mx < 0 || my < 0 || mx > W || my > H) return;
      const n = hit(mx, my);
      const id = n ? n.id : null;
      if (id !== hoverId) { hoverId = id; cv.style.cursor = n ? "pointer" : "grab"; onHover(n); }
    });
    addEventListener("mouseup", (e) => {
      if (!downAt) return;
      const n = downAt.node;
      if (dragging && dragging !== "bg") dragging.drag = false;
      if (!moved) {
        if (n && e.shiftKey && focusId && focusId !== n.id) tracePath(focusId, n.id);
        else select(n ? n.id : null);
      }
      dragging = null; downAt = null;
    });
    cv.addEventListener("dblclick", (e) => {
      const r = cv.getBoundingClientRect(), n = hit(e.clientX - r.left, e.clientY - r.top);
      if (n) centerOn(n);
    });
  }

  function select(id) {
    focusId = id; pathIds = null;
    onSelect(id ? byId.get(id) : null, id ? (adj.get(id) || []) : []);
  }

  function tracePath(from, to) {
    const prev = new Map([[from, null]]), q = [from];
    while (q.length) {
      const id = q.shift();
      if (id === to) break;
      for (const m of adj.get(id) || []) if (!prev.has(m.id) && visible(m)) { prev.set(m.id, id); q.push(m.id); }
    }
    if (!prev.has(to)) return;
    pathIds = new Set();
    for (let id = to; id; id = prev.get(id)) pathIds.add(id);
    onSelect(byId.get(to), adj.get(to) || [], [...pathIds].reverse().map((id) => byId.get(id)));
  }

  function centerOn(n) {
    const p = P.mode === "3d" ? null : n;
    if (p) { cam.x = -n.x; cam.y = -n.y; cam.k = Math.max(cam.k, 1.3); }
  }

  // the space not covered by the side panels / message box (set by the page)
  let pad = { left: 0, right: 0, top: 0, bottom: 0 };

  function fit(only) {
    const vis = only ? only.filter(visible) : nodes.filter(visible);
    if (!vis.length || !W) return;
    let x0 = 1e9, x1 = -1e9, y0 = 1e9, y1 = -1e9;
    for (const n of vis) { x0 = Math.min(x0, n.x); x1 = Math.max(x1, n.x); y0 = Math.min(y0, n.y); y1 = Math.max(y1, n.y); }
    const aw = Math.max(200, W - pad.left - pad.right), ah = Math.max(160, H - pad.top - pad.bottom);
    cam.k = Math.min(only ? 1.6 : 2, 0.92 * Math.min(aw / (x1 - x0 + 60), ah / (y1 - y0 + 60)));
    // centre the graph in the free area rather than the whole canvas
    cam.x = -(x0 + x1) / 2 + (pad.left - pad.right) / 2 / cam.k;
    cam.y = -(y0 + y1) / 2 + (pad.top - pad.bottom) / 2 / cam.k;
  }

  // ------------------------------------------------------------ public
  function pulse(refs) {
    const now = performance.now();
    for (const ref of refs || []) {
      if (!ref) continue;
      let n = byId.get("f:" + ref) || nodes.find((m) => m.path === ref);
      if (!n && ref.startsWith("note:")) {
        const t = ref.slice(5).toLowerCase();
        n = nodes.find((m) => m.type === "note" && m.label.toLowerCase() === t);
      }
      if (!n) {  // not drawn: light up the folder/project it lives in
        let best = null;
        for (const m of nodes) if (m.path && ref.startsWith(m.path) && (!best || m.path.length > best.path.length)) best = m;
        n = best;
      }
      if (n) pulses.push({ id: n.id, t0: now + pulses.length * 120 });
    }
  }

  function search(q) {
    q = (q || "").trim().toLowerCase();
    if (!q) { searchSet = null; return []; }
    const hits = nodes.filter((n) => n.label.toLowerCase().includes(q) || (n.path || "").toLowerCase().includes(q));
    searchSet = new Set(hits.map((n) => n.id));
    for (const n of hits) for (const m of adj.get(n.id) || []) if (m.type !== "file") searchSet.add(m.id);
    return hits.sort((a, b) => (b.degree || 0) - (a.degree || 0));
  }

  function counts() {
    const c = {};
    for (const n of nodes) if (!(cutoff && n.time && n.time > cutoff)) c[n.type] = (c[n.type] || 0) + 1;
    return c;
  }

  function loop(now) {
    try { draw(now); } catch (err) { console.error("[graph]", err); }  // one bad frame must not stop the animation
    requestAnimationFrame(loop);
  }

  return {
    TYPES,
    init(canvas, handlers = {}) {
      cv = canvas; ctx = cv.getContext("2d");
      onSelect = handlers.onSelect || onSelect; onHover = handlers.onHover || onHover;
      bind(); requestAnimationFrame(loop);
    },
    setData, fit, pulse, search, counts, select, tracePath,
    setPadding(p) { pad = { ...pad, ...p }; },
    // select a node and frame it together with everything it connects to
    focus(id) {
      const n = byId.get(id);
      if (!n) return;
      select(id);
      if (P.mode === "2d") fit([n, ...(adj.get(id) || [])]);
    },
    set(key, val) { P[key] = val; alpha = Math.max(alpha, 0.6); if (key === "mode" && val === "2d") cam.tilt = 0.28; },
    get: (key) => P[key],
    toggleType(t) { hidden.has(t) ? hidden.delete(t) : hidden.add(t); alpha = Math.max(alpha, 0.4); return !hidden.has(t); },
    isHidden: (t) => hidden.has(t),
    setCutoff(ms) { cutoff = ms; alpha = Math.max(alpha, 0.3); },
    timeRange() {
      const ts = nodes.map((n) => n.time).filter(Boolean);
      return ts.length ? [Math.min(...ts), Math.max(...ts)] : null;
    },
    topHubs(n = 8) { return nodes.filter((m) => !["file", "core"].includes(m.type)).sort((a, b) => b.degree - a.degree).slice(0, n); },
    node: (id) => byId.get(id),
    neighbors: (id) => adj.get(id) || [],
    stats: () => ({ nodes: nodes.length, links: links.length }),
  };
})();
