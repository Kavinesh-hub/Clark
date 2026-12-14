/* The Clark ball on the page: a sphere of hexagon tiles with two round hexagon eyes. It stays in one place. */
(function () {
  const canvas = document.getElementById("ball");
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext("2d");
  const CELL = 0.118, S3 = Math.sqrt(3);
  const LIGHT = [-0.42, -0.5, 0.76], LN = Math.hypot(...LIGHT);
  let size = 0, sprite = null, body = [47, 139, 255];

  function project(x, y, radius) {
    const r = Math.hypot(x, y);
    if (r < 1e-9) return [radius, radius, 0, 0, 1];
    const dx = x / r, dy = y / r, c = Math.min(r, 1);
    const rho = c * Math.SQRT2 * Math.sqrt(1 - c * c / 2);
    return [radius + radius * rho * dx * 0.995, radius + radius * rho * dy * 0.995, dx * rho, dy * rho, 1 - c * c];
  }
  function polygon(cx, cy, radius) {
    const pts = [];
    for (let k = 0; k < 6; k++) {
      const a = Math.PI / 3 * k;
      const p = project(cx + CELL * Math.cos(a), cy + CELL * Math.sin(a), radius);
      pts.push([p[0], p[1]]);
    }
    return pts;
  }
  function lattice(cell) {
    const out = [], span = Math.floor(1.3 / (cell * 1.5)) + 2;
    for (let q = -span; q <= span; q++) for (let row = -span * 2; row <= span * 2; row++) {
      const cx = 1.5 * cell * q, cy = S3 * cell * (row + q / 2);
      if (Math.hypot(cx, cy) <= 1 + cell) out.push([cx, cy]);
    }
    return out;
  }
  const TILES = lattice(CELL);
  const EYE_TILES = TILES.filter((c) => Math.hypot(c[0] + 6 * CELL, c[1]) <= 1 + CELL);
  const STEP = S3 * CELL;
  const OFFSETS = [[0, 0], [0, STEP], [0, -STEP], [1.5 * CELL, STEP / 2], [1.5 * CELL, -STEP / 2],
                   [-1.5 * CELL, STEP / 2], [-1.5 * CELL, -STEP / 2]];

  function hsl(h, s, l) { return `hsl(${h % 360} ${s}% ${l}%)`; }
  function drawBody() {
    const radius = size / 2;
    sprite = document.createElement("canvas");
    sprite.width = sprite.height = size;
    const g = sprite.getContext("2d");
    g.fillStyle = "#0b1230"; g.beginPath(); g.arc(radius, radius, radius, 0, 7); g.fill();
    g.save(); g.beginPath(); g.arc(radius, radius, radius - 0.5, 0, 7); g.clip();
    for (const [cx, cy] of TILES) {
      const n = project(cx, cy, radius);
      const shade = Math.max(0, (n[2] * LIGHT[0] + n[3] * LIGHT[1] + n[4] * LIGHT[2]) / LN);
      const drift = Math.max(0, Math.min(1, (cx - cy + 1.4) / 2.8));
      const hue = 214 + 85 * drift - 35;
      g.fillStyle = hsl(hue, 40 + 45 * 0.8, 30 + 40 * shade + 6 * (1 - Math.hypot(cx, cy)));
      g.strokeStyle = "#080c1e"; g.lineWidth = Math.max(1, size / 150);
      const pts = polygon(cx, cy, radius);
      g.beginPath(); pts.forEach((p, i) => (i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]))); g.closePath();
      g.fill(); g.stroke();
    }
    const shine = g.createRadialGradient(radius * 0.7, radius * 0.5, 0, radius * 0.7, radius * 0.5, radius * 0.6);
    shine.addColorStop(0, "rgba(255,255,255,.32)"); shine.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = shine; g.fillRect(0, 0, size, size);
    const rim = g.createRadialGradient(radius, radius, radius * 0.7, radius, radius, radius);
    rim.addColorStop(0, "rgba(0,0,20,0)"); rim.addColorStop(1, "rgba(0,0,20,.45)");
    g.fillStyle = rim; g.fillRect(0, 0, size, size);
    g.restore();
  }
  function resize() {
    const box = canvas.getBoundingClientRect();
    const ratio = window.devicePixelRatio || 1;
    const next = Math.max(60, Math.round(box.width * ratio));
    if (next === size) return;
    size = next; canvas.width = canvas.height = size; drawBody();
  }

  function eyeBase(gx, gy) {
    const tx = -3 * CELL + gx * 0.15, ty = -0.12 + gy * 0.2;
    let best = EYE_TILES[0], bd = 9;
    for (const c of EYE_TILES) { const d = Math.hypot(c[0] - tx, c[1] - ty); if (d < bd) { bd = d; best = c; } }
    return best;
  }
  const eye = { x: 0, y: 0, open: 1, init: false };
  const gaze = { x: 0, y: 0, tx: 0, ty: 0, nextWander: 0, nextBlink: 2, blinkUntil: 0, last: null, lastMove: -99 };
  let pointer = null, last = performance.now() / 1000;
  window.addEventListener("pointermove", (e) => { pointer = [e.clientX, e.clientY]; }, { passive: true });

  function frame() {
    const now = performance.now() / 1000, dt = Math.min(0.1, now - last); last = now;
    const box = canvas.getBoundingClientRect();
    if (pointer && (!gaze.last || pointer[0] !== gaze.last[0] || pointer[1] !== gaze.last[1])) { gaze.last = pointer; gaze.lastMove = now; }
    if (pointer && now - gaze.lastMove < 2.5) {
      gaze.tx = Math.max(-1, Math.min(1, (pointer[0] - (box.left + box.width / 2)) / 300));
      gaze.ty = Math.max(-1, Math.min(1, (pointer[1] - (box.top + box.height / 2)) / 300));
    } else if (now >= gaze.nextWander) {
      gaze.tx = Math.random() * 2 - 1; gaze.ty = Math.random() * 1.4 - 0.7; gaze.nextWander = now + 0.7 + Math.random() * 1.3;
    }
    gaze.x += (gaze.tx - gaze.x) * 0.2; gaze.y += (gaze.ty - gaze.y) * 0.2;
    if (now >= gaze.nextBlink) { gaze.blinkUntil = now + 0.12; gaze.nextBlink = now + 2.5 + Math.random() * 3.5; }
    const target = eyeBase(gaze.x, gaze.y);
    if (!eye.init) { eye.x = target[0]; eye.y = target[1]; eye.init = true; }
    const mix = 1 - Math.exp(-30 * dt);
    eye.x += (target[0] - eye.x) * mix; eye.y += (target[1] - eye.y) * mix;
    eye.open += ((now < gaze.blinkUntil ? 0.08 : 1) - eye.open) * (1 - Math.exp(-30 * dt));
    const state = document.getElementById("state")?.dataset.state;
    const grow = state === "speaking" ? 1.12 : state === "listening" ? 1.06 : 1;

    resize();
    const radius = size / 2;
    ctx.clearRect(0, 0, size, size);
    if (sprite) ctx.drawImage(sprite, 0, 0);
    const colour = "#f4fcff";
    ctx.fillStyle = colour; ctx.strokeStyle = "#02081c"; ctx.lineWidth = Math.max(1.5, size / 120);
    ctx.shadowColor = colour; ctx.shadowBlur = size / 40;
    for (const bx of [eye.x, eye.x + 6 * CELL]) {
      const shapes = OFFSETS.map(([ox, oy]) => polygon(bx + ox, eye.y + oy, radius));
      const all = shapes.flat();
      const mx = all.reduce((a, p) => a + p[0], 0) / all.length, my = all.reduce((a, p) => a + p[1], 0) / all.length;
      for (const pts of shapes) {
        ctx.beginPath();
        pts.forEach((p, i) => {
          const x = mx + (p[0] - mx) * grow, y = my + (p[1] - my) * grow * Math.max(0.06, eye.open);
          i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
        });
        ctx.closePath(); ctx.fill(); ctx.stroke();
      }
    }
    ctx.shadowBlur = 0;
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
})();
