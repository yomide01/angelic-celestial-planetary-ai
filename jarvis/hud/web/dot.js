// Junior's face: a see-through, Siri-like orb of liquid light with a voice waveform and HUD rings.
// The window is small (a faint dot) when idle and grows into the full face while Junior listens,
// thinks or speaks. Everything outside the orb is transparent.
const PALETTES = {
  idle:      [[76, 180, 200], [70, 120, 190], [60, 200, 170]],
  listening: [[64, 156, 235], [40, 205, 225], [90, 125, 230]],
  thinking:  [[170, 120, 255], [105, 130, 255], [220, 150, 240]],
  speaking:  [[50, 215, 185], [60, 165, 230], [130, 225, 170]],
  asking:    [[255, 184, 77], [255, 122, 84], [255, 222, 128]],
  error:     [[255, 99, 88], [255, 60, 128], [255, 150, 90]],
};
const cv = document.getElementById('c');
const ctx = cv.getContext('2d');
const api = () => (window.pywebview && window.pywebview.api) || null;
let W = 0, H = 0, S = 0;
let state = 'idle', level = 0, lvl = 0, hover = false, panelOpen = false;
let pal = PALETTES.idle.map((c) => [...c]);
let glow = 0.5, vis = 0, spin = 0, spin2 = 0, rpx = 0, last = performance.now();
const bars = Array.from({ length: 72 }, (_, i) => ({ p: Math.random() * 6.28, f: 1.5 + Math.random() * 3, v: 0 }));
const motes = Array.from({ length: 9 }, (_, i) => ({ a: (i / 9) * 6.28, s: 0.7 + Math.random() * 0.8, d: 1.3 + Math.random() * 0.35 }));

function size() {
  const dpr = window.devicePixelRatio || 1;
  W = cv.clientWidth; H = cv.clientHeight; S = Math.min(W, H);
  cv.width = W * dpr; cv.height = H * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (!rpx) rpx = S * 0.26;
}
window.addEventListener('resize', () => { size(); wake(); });
size();

window.junior = {
  onEvent(e) {
    if (e.type === 'state') {
      state = e.state;
      cv.title = { listening: 'Junior is listening', thinking: 'Junior is working (click to open)',
                   speaking: 'Junior is speaking (click to open)', asking: 'Junior needs you' }[state]
                 || 'Junior: click to type';
    } else if (e.type === 'level') {
      level = e.v;
    } else if (e.type === 'config') {
      document.body.classList.toggle('opaque', e.transparent === false);
    } else if (e.type === 'panel') {
      panelOpen = e.open;
    } else if (e.type === 'appear') {
      vis = 0;  // fade in gently instead of popping up
    }
    wake();
  },
};

cv.addEventListener('mouseenter', () => { hover = true; wake(); });
cv.addEventListener('mouseleave', () => { hover = false; wake(); });
let downAt = null;
cv.addEventListener('mousedown', (e) => { downAt = [e.screenX, e.screenY]; });
cv.addEventListener('click', (e) => {
  if (downAt && Math.hypot(e.screenX - downAt[0], e.screenY - downAt[1]) > 4) return; // that was a drag
  const a = api(); if (a) a.toggle_panel();
});
document.addEventListener('contextmenu', (e) => e.preventDefault());

const rgba = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${Math.max(0, a)})`;

// battery: it moves only while Junior is doing something or you point at it. At rest the last picture simply stays (no work at all).
let running = false, flow = 0;
function wake() { if (!running) { running = true; last = performance.now(); requestAnimationFrame(frame); } }
const near = (a, b, by) => Math.abs(a - b) < by;
const settled = (glowTo, rTo) => state === 'idle' && !hover && vis > 0.99 && near(glow, glowTo, 0.01) && near(rpx, rTo, 0.3) && lvl < 0.01 &&
  pal.every((c, k) => c.every((v, i) => near(v, PALETTES.idle[k][i], 2)));
function frame(now) {
  const dt = Math.min(0.08, (now - last) / 1000); last = now;
  const t = flow += dt;
  const target = PALETTES[state] || PALETTES.idle;
  for (let k = 0; k < 3; k++) for (let i = 0; i < 3; i++) pal[k][i] += (target[k][i] - pal[k][i]) * Math.min(1, dt * 5);
  lvl += (level - lvl) * Math.min(1, dt * 16);
  vis += (1 - vis) * Math.min(1, dt * 4);
  const active = state !== 'idle';
  const big = S > 120;
  const wantGlow = (active || panelOpen ? 1 : 0.5) + (hover ? 0.35 : 0);
  glow += (wantGlow - glow) * Math.min(1, dt * 5);
  spin += dt * (state === 'thinking' ? 2.6 : 0.35);
  spin2 -= dt * (state === 'thinking' ? 1.7 : 0.22);
  const wantR = big ? S * 0.2 : S * 0.26;
  rpx += (wantR - rpx) * Math.min(1, dt * 7);

  ctx.clearRect(0, 0, W, H);
  const cx = W / 2, cy = H / 2;
  const breathe = 0.5 + 0.5 * Math.sin(t * (active ? 2.6 : 1.2));
  let r = rpx * (1 + breathe * 0.05);
  if (state === 'speaking') r *= 1 + lvl * 0.35;
  if (state === 'listening') r *= 1.03 + lvl * 0.3;
  const a = Math.min(1, glow) * vis;

  // aura
  let g = ctx.createRadialGradient(cx, cy, r * 0.6, cx, cy, r * (big ? 2.45 : 1.9));
  g.addColorStop(0, rgba(pal[0], 0.38 * a));
  g.addColorStop(0.45, rgba(pal[1], 0.12 * a));
  g.addColorStop(1, rgba(pal[0], 0));
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.arc(cx, cy, r * (big ? 2.45 : 1.9), 0, 6.283); ctx.fill();

  if (big) {
    // HUD rings: arc segments and ticks turning in opposite directions
    ctx.lineCap = 'round';
    ctx.strokeStyle = rgba(pal[0], 0.55 * a); ctx.lineWidth = 1.6;
    for (let i = 0; i < 3; i++) {
      const s0 = spin + i * 2.094;
      ctx.beginPath(); ctx.arc(cx, cy, r * 1.62, s0, s0 + 1.25); ctx.stroke();
    }
    ctx.strokeStyle = rgba(pal[2], 0.35 * a); ctx.lineWidth = 1;
    for (let i = 0; i < 48; i++) {
      const ang = spin2 + (i / 48) * 6.283, long = i % 6 === 0;
      const r1 = r * 1.8, r2 = r * (long ? 1.9 : 1.85);
      ctx.beginPath(); ctx.moveTo(cx + Math.cos(ang) * r1, cy + Math.sin(ang) * r1);
      ctx.lineTo(cx + Math.cos(ang) * r2, cy + Math.sin(ang) * r2); ctx.stroke();
    }
    ctx.strokeStyle = rgba(pal[1], 0.28 * a); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(cx, cy, r * 2.02, -spin * 0.6, -spin * 0.6 + 4.4); ctx.stroke();

    // voice waveform around the orb
    const amp = state === 'speaking' || state === 'listening' ? 0.12 + lvl * 1.1 : state === 'thinking' ? 0.1 : 0.04;
    for (let i = 0; i < bars.length; i++) {
      const b = bars[i];
      const want = amp * (0.35 + 0.65 * Math.abs(Math.sin(t * b.f + b.p)));
      b.v += (want - b.v) * Math.min(1, dt * 14);
      const ang = (i / bars.length) * 6.283 - 1.571;
      const r1 = r * 1.18, r2 = r * (1.2 + b.v * 0.55);
      ctx.strokeStyle = rgba(pal[i % 3], (0.35 + b.v) * a);
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.moveTo(cx + Math.cos(ang) * r1, cy + Math.sin(ang) * r1);
      ctx.lineTo(cx + Math.cos(ang) * r2, cy + Math.sin(ang) * r2); ctx.stroke();
    }

    // thinking: motes orbiting
    if (state === 'thinking' || state === 'asking') {
      for (const m of motes) {
        m.a += dt * m.s * 2.2;
        const x = cx + Math.cos(m.a) * r * m.d, y = cy + Math.sin(m.a) * r * m.d;
        ctx.fillStyle = rgba(pal[2], 0.85 * a);
        ctx.beginPath(); ctx.arc(x, y, 1.8, 0, 6.283); ctx.fill();
      }
    }
  }

  // the orb: three colour currents swirling inside a glass sphere
  ctx.save();
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, 6.283); ctx.clip();
  ctx.fillStyle = `rgba(6,10,28,${0.55 * a})`;
  ctx.fillRect(cx - r, cy - r, r * 2, r * 2);
  ctx.globalCompositeOperation = 'lighter';
  const speed = state === 'thinking' ? 1.9 : active ? 1.25 : 0.55;
  for (let k = 0; k < 3; k++) {
    const ph = t * speed * (0.8 + k * 0.27) + k * 2.1;
    const wob = 0.42 + (state === 'speaking' || state === 'listening' ? lvl * 0.35 : 0);
    const bx = cx + Math.cos(ph) * r * wob, by = cy + Math.sin(ph * 1.31) * r * wob;
    g = ctx.createRadialGradient(bx, by, 0, bx, by, r * 1.05);
    g.addColorStop(0, rgba(pal[k], 0.95 * a));
    g.addColorStop(0.55, rgba(pal[k], 0.35 * a));
    g.addColorStop(1, rgba(pal[k], 0));
    ctx.fillStyle = g;
    ctx.fillRect(cx - r, cy - r, r * 2, r * 2);
  }
  ctx.globalCompositeOperation = 'source-over';
  // glass highlight
  g = ctx.createRadialGradient(cx - r * 0.35, cy - r * 0.45, 0, cx - r * 0.35, cy - r * 0.45, r * 0.75);
  g.addColorStop(0, `rgba(255,255,255,${0.55 * a})`);
  g.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = g;
  ctx.fillRect(cx - r, cy - r, r * 2, r * 2);
  ctx.restore();
  ctx.strokeStyle = `rgba(255,255,255,${0.3 * a})`;
  ctx.lineWidth = 1;
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, 6.283); ctx.stroke();

  if (settled(wantGlow, wantR)) running = false; else requestAnimationFrame(frame);
}
wake();

window.addEventListener('pywebviewready', async () => {
  const info = await api().ready();
  document.body.classList.toggle('opaque', info.transparent === false);
});
