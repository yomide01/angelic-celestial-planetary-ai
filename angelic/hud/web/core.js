// The holographic core of the setup: a wireframe planet around a plasma heart, instrument rings, and six modules in orbit
// that light up when something is connected to them. Plain canvas, about 30 pictures a second.
'use strict';
class Core {
  constructor(canvas) {
    this.cv = canvas; this.g = canvas.getContext('2d'); this.x = this.y = this.r = 0; this.to = null;
    this.power = 0; this.want = 0.35; this.level = 0; this.scan = 0; this.kick = 0; this.mx = this.my = 0;
    this.nodes = []; this.lit = {}; this.sparks = []; this.born = performance.now(); this.still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.mesh(); this.stars = Array.from({ length: 220 }, () => [Math.random(), Math.random(), Math.random() * 0.8 + 0.2]);
    addEventListener('resize', () => this.size()); this.size(); this.last = 0;
    const loop = (t) => { if (t - this.last > 30) { this.draw(t); this.last = t; } requestAnimationFrame(loop); }; requestAnimationFrame(loop);
  }
  size() { const d = Math.min(devicePixelRatio || 1, 1.5); this.w = innerWidth; this.h = innerHeight; this.cv.width = this.w * d; this.cv.height = this.h * d; this.g.setTransform(d, 0, 0, d, 0, 0); }
  place(x, y, r, now) { this.to = [x, y, r]; if (now || !this.r) [this.x, this.y, this.r] = this.to; }
  mesh() {      // an icosahedron, each side cut in four twice
    const p = (1 + Math.sqrt(5)) / 2, u = (v) => { const l = Math.hypot(...v); return v.map((c) => c / l); };
    const V = [[-1, p, 0], [1, p, 0], [-1, -p, 0], [1, -p, 0], [0, -1, p], [0, 1, p], [0, -1, -p], [0, 1, -p], [p, 0, -1], [p, 0, 1], [-p, 0, -1], [-p, 0, 1]].map(u);
    let F = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8], [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]];
    for (let k = 0; k < 2; k++) { const seen = {}, mid = (a, b) => { const q = a < b ? `${a},${b}` : `${b},${a}`; if (!(q in seen)) { V.push(u(V[a].map((c, i) => (c + V[b][i]) / 2))); seen[q] = V.length - 1; } return seen[q]; };
      F = F.flatMap(([a, b, c]) => { const x = mid(a, b), y = mid(b, c), z = mid(c, a); return [[a, x, z], [b, y, x], [c, z, y], [x, y, z]]; }); }
    const E = new Set(); for (const [a, b, c] of F) for (const [i, j] of [[a, b], [b, c], [c, a]]) E.add(i < j ? i * 1000 + j : j * 1000 + i);
    this.V = V; this.E = [...E].map((e) => [Math.floor(e / 1000), e % 1000]);
  }
  modules(list) { this.nodes = list; }            // [[id, name]]
  light(id, on = true) { if (on && !this.lit[id]) this.beam = { id, t: performance.now() }; this.lit[id] = on; }
  pulse() { this.kick = 1; this.wave = performance.now(); }
  draw(now) {
    const g = this.g, t = (this.still ? 4 : (now - this.born) / 1000), dt = 0.033;
    if (this.to) { const k = 0.075; this.x += (this.to[0] - this.x) * k; this.y += (this.to[1] - this.y) * k; this.r += (this.to[2] - this.r) * k; }
    this.power += (this.want - this.power) * 0.05; this.kick *= 0.93; this.level *= 0.88;
    const { w, h, x, y, r } = this, up = Math.min(1, t / 2.4), rise = 1 - Math.pow(1 - up, 4), on = this.power + this.kick * 0.5 + this.level * 0.6;
    g.globalCompositeOperation = 'source-over'; g.fillStyle = '#02060b'; g.fillRect(0, 0, w, h);
    const bg = g.createRadialGradient(x, y, 0, x, y, r * 3.4); bg.addColorStop(0, `rgba(10,58,84,${0.5 * rise})`); bg.addColorStop(0.5, `rgba(5,26,42,${0.45 * rise})`); bg.addColorStop(1, 'rgba(2,6,11,0)'); g.fillStyle = bg; g.fillRect(0, 0, w, h);
    g.fillStyle = '#9fdcf2'; for (const [a, b, c] of this.stars) { g.globalAlpha = c * (0.35 + 0.25 * Math.sin(t * c * 2 + a * 40)); const px = ((a * w - t * c * 3) % w + w) % w; g.fillRect(px, b * h * 0.72, 1.2, 1.2); }
    this.floor(g, t, rise);
    g.globalCompositeOperation = 'lighter';
    // the heart
    const beat = 1 + 0.05 * Math.sin(t * 2.2) + on * 0.16, hr = r * 0.52 * beat * rise, heart = g.createRadialGradient(x, y, 0, x, y, hr);
    heart.addColorStop(0, `rgba(255,250,235,${0.75 * rise})`); heart.addColorStop(0.16, `rgba(255,206,120,${0.42 + on * 0.2})`); heart.addColorStop(0.45, `rgba(40,170,215,${0.22 + on * 0.14})`); heart.addColorStop(1, 'rgba(8,60,90,0)');
    g.globalAlpha = 1; g.fillStyle = heart; g.beginPath(); g.arc(x, y, hr, 0, 7); g.fill();
    // the planet
    const ry = t * 0.22 + this.mx * 0.5, rx = 0.38 + this.my * 0.25, cy = Math.cos(ry), sy = Math.sin(ry), cx = Math.cos(rx), sx = Math.sin(rx), R = r * 0.78 * rise;
    const P = this.V.map(([a, b, c], i) => { const s = 1 + (this.level * 0.12 + 0.012) * Math.sin(t * 3 + i * 1.7), X = a * cy + c * sy, Z = -a * sy + c * cy, Y = b * cx - Z * sx, D = b * sx + Z * cx; return [x + X * R * s, y + Y * R * s, D]; });
    for (let k = 0; k < 4; k++) { g.beginPath(); for (const [a, b] of this.E) { const d = (P[a][2] + P[b][2]) / 2; if (Math.min(3, Math.floor((d + 1) * 2)) !== k) continue; g.moveTo(P[a][0], P[a][1]); g.lineTo(P[b][0], P[b][1]); } g.strokeStyle = '#3fc6ee'; g.globalAlpha = [0.05, 0.09, 0.2, 0.4][k] * (0.7 + on * 0.5) * rise; g.lineWidth = 0.8; g.stroke(); }
    g.fillStyle = '#c9f3ff'; for (const [a, b, d] of P) if (d > 0) { g.globalAlpha = d * 0.8 * rise; g.fillRect(a - 0.9, b - 0.9, 1.8, 1.8); }
    if (this.scan) { const s = Math.sin(t * 1.7), yy = y + s * R, half = Math.sqrt(Math.max(0, R * R - (s * R) ** 2)); const lg = g.createLinearGradient(x - r * 1.5, 0, x + r * 1.5, 0); lg.addColorStop(0, 'rgba(255,190,90,0)'); lg.addColorStop(0.5, 'rgba(255,206,120,.95)'); lg.addColorStop(1, 'rgba(255,190,90,0)'); g.globalAlpha = 0.9; g.fillStyle = lg; g.fillRect(x - r * 1.5, yy - 0.8, r * 3, 1.6); g.globalAlpha = 0.14; g.beginPath(); g.ellipse(x, yy, half, half * 0.3, 0, 0, 7); g.fillStyle = '#ffce78'; g.fill(); }
    this.rings(g, t, x, y, r, rise, on);
    if (this.wave) { const q = (now - this.wave) / 1100; if (q < 1) { g.globalAlpha = (1 - q) * 0.6; g.strokeStyle = '#ffce78'; g.lineWidth = 2 * (1 - q) + 0.3; g.beginPath(); g.arc(x, y, r * (0.5 + q * 1.7), 0, 7); g.stroke(); } }
    this.orbit(g, t, x, y, r, rise, now);
    g.globalAlpha = 1; g.globalCompositeOperation = 'source-over';
  }
  floor(g, t, rise) {          // the grid it hovers over
    const { w, h, x } = this, top = h * 0.8, n = 14; g.strokeStyle = '#1d6e8f'; g.lineWidth = 1;
    for (let i = 0; i < 9; i++) { const q = ((i + t * 0.35) % 9) / 9, yy = top + (h - top) * q * q; g.globalAlpha = q * 0.42 * rise; g.beginPath(); g.moveTo(0, yy); g.lineTo(w, yy); g.stroke(); }
    const fade = g.createLinearGradient(0, top, 0, h); fade.addColorStop(0, 'rgba(29,110,143,0)'); fade.addColorStop(1, 'rgba(29,110,143,.4)'); g.strokeStyle = fade; g.globalAlpha = rise;
    g.beginPath(); for (let i = -n; i <= n; i++) { g.moveTo(x + i * w * 0.028, top); g.lineTo(x + i * w * 0.17, h); } g.stroke();
  }
  rings(g, t, x, y, r, rise, on) {
    const arc = (rad, a, b, wd, al, col = '#6fdcff') => { g.beginPath(); g.arc(x, y, rad, a, b); g.lineWidth = wd; g.globalAlpha = al * rise; g.strokeStyle = col; g.stroke(); };
    const z = (k) => r * k * (1.5 - 0.5 * rise);
    arc(z(0.98), 0, 7, 1, 0.22);
    for (let i = 0; i < 3; i++) arc(z(1.03), t * 0.35 + i * 2.094, t * 0.35 + i * 2.094 + 1.1, 3, 0.5);
    for (let i = 0; i < 2; i++) arc(z(1.1), -t * 0.55 + i * 3.14, -t * 0.55 + i * 3.14 + 0.5, 6, 0.32, '#ffc56b');
    g.beginPath(); const R1 = z(1.17); for (let i = 0; i < 120; i++) { const a = i / 120 * 6.283 - t * 0.05, l = i % 10 ? 4 : 10; g.moveTo(x + Math.cos(a) * R1, y + Math.sin(a) * R1); g.lineTo(x + Math.cos(a) * (R1 + l), y + Math.sin(a) * (R1 + l)); } g.lineWidth = 1; g.globalAlpha = 0.34 * rise; g.strokeStyle = '#6fdcff'; g.stroke();
    // how far the setup is: the bright part of this ring
    arc(z(1.27), -1.571, 4.712, 1, 0.16); if (this.done) arc(z(1.27), -1.571, -1.571 + 6.283 * this.done, 3, 0.95, '#ffc56b');
    g.beginPath(); for (let i = 0; i < 72; i++) { const a = i / 72 * 6.283 + t * 0.12, v = (0.5 + 0.5 * Math.sin(i * 1.9 + t * 4)) * (3 + on * 14); g.moveTo(x + Math.cos(a) * z(0.9), y + Math.sin(a) * z(0.9)); g.lineTo(x + Math.cos(a) * (z(0.9) - v), y + Math.sin(a) * (z(0.9) - v)); } g.lineWidth = 1.4; g.globalAlpha = 0.4 * rise; g.strokeStyle = '#8fe8ff'; g.stroke();
  }
  orbit(g, t, x, y, r, rise, now) {
    if (!this.nodes.length) return;
    const n = this.nodes.length, R = r * 1.5; g.textAlign = 'center'; g.font = '600 11px Bahnschrift, "Segoe UI", sans-serif';
    this.nodes.forEach(([id, name], i) => {
      const a = i / n * 6.283 - 1.571 + Math.sin(t * 0.2) * 0.05, nx = x + Math.cos(a) * R, ny = y + Math.sin(a) * R * 0.98, lit = this.lit[id], col = lit ? '#ffc56b' : '#3b8aa8';
      g.globalAlpha = (lit ? 0.55 : 0.18) * rise; g.strokeStyle = col; g.lineWidth = lit ? 1.4 : 1; g.beginPath(); g.moveTo(x + Math.cos(a) * r * 1.27, y + Math.sin(a) * r * 1.27); g.lineTo(nx - Math.cos(a) * 17, ny - Math.sin(a) * 17); g.stroke();
      if (lit) for (let k = 0; k < 2; k++) { const q = (t * 0.6 + k / 2 + i * 0.17) % 1, d = r * 1.27 + (R - 17 - r * 1.27) * (1 - q); g.globalAlpha = 0.9 * rise; g.fillStyle = '#fff0cf'; g.fillRect(x + Math.cos(a) * d - 1.4, y + Math.sin(a) * d - 1.4, 2.8, 2.8); }
      g.beginPath(); for (let k = 0; k < 7; k++) { const b = k * 1.0472 + 0.5236, f = lit ? 15 + Math.sin(t * 3 + i) : 13; g[k ? 'lineTo' : 'moveTo'](nx + Math.cos(b) * f, ny + Math.sin(b) * f); } g.globalAlpha = (lit ? 1 : 0.55) * rise; g.lineWidth = 1.4; g.stroke();
      if (lit) { g.globalAlpha = 0.28; g.fillStyle = col; g.fill(); g.globalAlpha = 1; g.beginPath(); g.arc(nx, ny, 4, 0, 7); g.fill(); }
      g.globalAlpha = (lit ? 1 : 0.75) * rise; g.fillStyle = lit ? '#ffe2ae' : '#8bb9cc'; g.fillText(name, nx, ny + (Math.sin(a) < -0.5 ? -22 : 31));
      if (this.beam && this.beam.id === id) { const q = (now - this.beam.t) / 900; if (q < 1) { g.globalAlpha = 1 - q; g.strokeStyle = '#fff0cf'; g.lineWidth = 5 * (1 - q); g.beginPath(); g.moveTo(nx, ny); g.lineTo(x, y); g.stroke(); g.beginPath(); g.arc(nx, ny, 15 + q * 40, 0, 7); g.stroke(); } }
    });
  }
}
