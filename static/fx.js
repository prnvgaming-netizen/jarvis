// JARVIS FX layer - visual effects only; never touches app logic.
(() => {
  const body = document.body;
  const add = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return body.appendChild(t.content.firstChild); };

  // ---------- overlays ----------
  const cv = add('<canvas id="fxStars"></canvas>');
  body.insertBefore(cv, body.firstChild);
  ["fx-vig", "fx-scan", "fx-sweep"].forEach((c) => add(`<div class="${c}"></div>`));
  ["tl", "tr", "bl", "br"].forEach((c) => add(`<div class="fx-c ${c}"></div>`));

  // ---------- state-reactive colour (follows the orb state text) ----------
  const stateEl = document.getElementById("gOrbState");
  const map = { LISTENING: "listening", THINKING: "thinking", SPEAKING: "speaking" };
  const syncState = () => { body.dataset.jstate = map[(stateEl?.textContent || "").trim()] || "idle"; };
  if (stateEl) new MutationObserver(syncState).observe(stateEl, { childList: true, characterData: true, subtree: true });
  syncState();
  const accent = () => getComputedStyle(body).getPropertyValue("--fx-rgb").trim() || "63, 216, 255";

  // ---------- particle network background ----------
  const ctx = cv.getContext("2d");
  let W, H, pts = [], mouse = { x: -999, y: -999 };
  const resize = () => {
    const d = Math.min(devicePixelRatio || 1, 2);
    W = innerWidth; H = innerHeight; cv.width = W * d; cv.height = H * d; ctx.setTransform(d, 0, 0, d, 0, 0);
    const n = Math.round(Math.min(110, (W * H) / 16000));
    pts = Array.from({ length: n }, () => ({ x: Math.random() * W, y: Math.random() * H, vx: (Math.random() - .5) * .25, vy: (Math.random() - .5) * .25, r: Math.random() * 1.6 + .4 }));
  };
  resize(); addEventListener("resize", resize);
  addEventListener("mousemove", (e) => { mouse.x = e.clientX; mouse.y = e.clientY; }, { passive: true });
  let rgb = accent(), tick = 0;
  const draw = () => {
    if (!document.hidden) {
      if (++tick % 30 === 0) rgb = accent();
      const speed = body.dataset.jstate === "thinking" ? 3 : body.dataset.jstate === "idle" ? 1 : 1.8;
      ctx.clearRect(0, 0, W, H);
      for (const p of pts) {
        p.x += p.vx * speed; p.y += p.vy * speed;
        if (p.x < 0 || p.x > W) p.vx *= -1;
        if (p.y < 0 || p.y > H) p.vy *= -1;
        const dx = p.x - mouse.x, dy = p.y - mouse.y, dm = dx * dx + dy * dy;
        if (dm < 14000) { p.x += dx * .012; p.y += dy * .012; }
        ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, 7); ctx.fillStyle = `rgba(${rgb}, .7)`; ctx.fill();
      }
      for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) {
        const a = pts[i], b = pts[j], d = (a.x - b.x) ** 2 + (a.y - b.y) ** 2;
        if (d < 13000) { ctx.strokeStyle = `rgba(${rgb}, ${0.16 * (1 - d / 13000)})`; ctx.lineWidth = .6; ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke(); }
      }
    }
    requestAnimationFrame(draw);
  };
  requestAnimationFrame(draw);

  // ---------- mouse spotlight inside panels ----------
  document.addEventListener("pointermove", (e) => {
    const p = e.target.closest?.(".panel"); if (!p) return;
    const r = p.getBoundingClientRect();
    p.style.setProperty("--mx", `${e.clientX - r.left}px`); p.style.setProperty("--my", `${e.clientY - r.top}px`);
  }, { passive: true });
  document.addEventListener("pointerdown", (e) => {
    const r = add('<div class="fx-ripple"></div>'); r.style.left = e.clientX + "px"; r.style.top = e.clientY + "px";
    setTimeout(() => r.remove(), 650);
  });

  // ---------- clock glitch every few seconds ----------
  const clock = document.getElementById("time");
  if (clock) setInterval(() => { if (Math.random() < .35) { clock.classList.remove("fx-glitch"); void clock.offsetWidth; clock.classList.add("fx-glitch"); } }, 4000);

  // ---------- staggered power-on ----------
  document.querySelectorAll(".panel, .top > *, .bottom > *").forEach((el, i) => el.style.setProperty("--i", i));
  const powerOn = () => { body.classList.remove("fx-on"); void body.offsetWidth; body.classList.add("fx-on"); };

  // ---------- cinematic boot screen ----------
  const boot = document.getElementById("boot");
  if (boot) {
    boot.insertAdjacentHTML("afterbegin", `<div class="fx-hex"></div>
      <div class="fx-reactor"><svg viewBox="0 0 200 200">
        <defs><radialGradient id="fxg"><stop offset="0" stop-color="#fff"/><stop offset=".35" stop-color="#7fe8ff"/><stop offset="1" stop-color="#3fd8ff" stop-opacity="0"/></radialGradient></defs>
        <g class="r1" fill="none" stroke="#3fd8ff" stroke-opacity=".35"><circle cx="100" cy="100" r="96" stroke-dasharray="2 6"/><circle cx="100" cy="100" r="88" stroke-width="1.5" stroke-dasharray="60 20 10 20"/></g>
        <g class="r2" fill="none" stroke="#3fd8ff" stroke-width="5" stroke-opacity=".8">${Array.from({ length: 10 }, (_, i) => `<path d="M100 28 A72 72 0 0 1 ${(100 + 72 * Math.sin(Math.PI / 6.5)).toFixed(1)} ${(100 - 72 * Math.cos(Math.PI / 6.5)).toFixed(1)}" transform="rotate(${i * 36} 100 100)"/>`).join("")}</g>
        <g class="r3" fill="none" stroke="#bff4ff" stroke-width="2"><circle cx="100" cy="100" r="52" stroke-dasharray="40 30"/></g>
        <g class="core"><circle cx="100" cy="100" r="40" fill="url(#fxg)"/><circle cx="100" cy="100" r="22" fill="none" stroke="#fff" stroke-width="3"/></g>
      </svg></div>`);
    const logEl = document.createElement("div"); logEl.className = "fx-bootlog";
    boot.querySelector("p")?.before(logEl);
    const lines = ["Neural core", "Second brain index", "Voice synthesis", "Memory banks", "Agent network", "Secure link"];
    lines.forEach((l, i) => setTimeout(() => { const d = document.createElement("div"); d.innerHTML = `${l} <span class="ok">ONLINE</span>`; logEl.appendChild(d); }, 350 + i * 320));
    // When the app hides #boot, play the power-up flash instead and reveal panels.
    let played = false;
    new MutationObserver(() => {
      if (boot.style.display === "none" && !played) {
        played = true; boot.classList.add("fx-out"); powerOn();
        setTimeout(() => { boot.classList.remove("fx-out"); boot.style.display = "none"; }, 950);
      }
    }).observe(boot, { attributes: true, attributeFilter: ["style"] });
  } else powerOn();
})();
