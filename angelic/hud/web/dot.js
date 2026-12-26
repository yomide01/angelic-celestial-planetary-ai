// Angelic's orb: a small celestial instrument. A dark glass globe holds a living galaxy; round it turn fine rings on
// tilted axes, like an armillary sphere, with ticks, arcs and a travelling light or two. Everything else is see-through.
// The window is small (56 px) at rest and grows (210 px) while Angelic listens, thinks or speaks.
//
// What each state does (LOOKS below): idle turns slowly; listening opens the rings towards you and draws your voice in;
// thinking spins the galaxy and links stars into constellations; speaking sends his voice out as a ripple; working fills
// segmented arcs; asking calls like a beacon; error and offline go dim round one broken ring; a song beats.
//
// Light on the laptop: glass and galaxy are small pictures made once (again only when the colour changes); a frame is a few
// drawImage calls and thin lines. 30 frames a second at work, 12 at rest, none after a while of rest or when hidden.
const DAYS = {                                                             // his resting colours on special days (angelic/festive.py)
  christmas: [[80, 220, 140], [225, 70, 70], [255, 205, 100]], newyear: [[255, 205, 100], [90, 170, 235], [255, 130, 200]], love: [[255, 100, 145], [215, 70, 130], [255, 185, 195]],
  easter: [[245, 215, 140], [180, 150, 245], [255, 185, 210]], nigeria: [[60, 205, 110], [30, 140, 75], [235, 255, 240]], eid: [[90, 215, 180], [45, 135, 125], [255, 215, 120]],
  birthday: [[255, 120, 195], [165, 105, 235], [255, 210, 95]], family: [[255, 170, 150], [215, 115, 125], [255, 220, 150]],
};
const PALETTES = {
  idle:      [[76, 180, 200], [70, 120, 190], [60, 200, 170]],
  listening: [[64, 156, 235], [40, 205, 225], [90, 125, 230]],
  thinking:  [[170, 120, 255], [105, 130, 255], [220, 150, 240]],
  working:   [[70, 225, 150], [60, 165, 200], [150, 235, 170]],
  speaking:  [[50, 215, 185], [60, 165, 230], [130, 225, 170]],
  song:      [[255, 120, 200], [170, 110, 245], [255, 190, 150]],
  asking:    [[255, 184, 77], [255, 122, 84], [255, 222, 128]],
  error:     [[255, 99, 88], [255, 60, 128], [255, 150, 90]],
  offline:   [[112, 128, 168], [88, 98, 140], [140, 152, 180]],
};
// open: how far the rings face you; turn, swirl: speed of the rings and of the galaxy; lum: how bright; the rest: how much of
// that state's own thing is there. All glide from one state to the next.
const PLAIN = { open: 0, turn: 0.3, swirl: 0.22, lum: 0.9, link: 0, wave: 0, draw: 0, seg: 0, call: 0, beat: 0, broken: 0 };
const LOOKS = {
  idle:      {},
  listening: { open: 0.94, turn: 0.35, swirl: 0.5, lum: 1, draw: 1 },
  thinking:  { open: 0.1, turn: 0.85, swirl: 2.6, lum: 1, link: 1 },
  working:   { open: 0.3, turn: 0.6, swirl: 1.2, lum: 1, seg: 1 },
  speaking:  { open: 0.5, turn: 0.45, swirl: 0.8, lum: 1, wave: 1 },
  song:      { open: 0.8, turn: 1.0, swirl: 1.3, lum: 1, beat: 1 },
  asking:    { open: 0.2, turn: 0.2, swirl: 0.4, lum: 1, call: 1 },
  error:     { open: 0.1, turn: 0.07, swirl: 0.05, lum: 0.88, broken: 1 },
  offline:   { open: 0.1, turn: 0.07, swirl: 0.05, lum: 0.62, broken: 1 },
};
const TITLES = { listening: 'Angelic is listening', thinking: 'Angelic is working (click to open)', speaking: 'Angelic is speaking (click to open)', asking: 'Angelic needs you' };
const TAU = Math.PI * 2, REST_AFTER = 90;                 // seconds of idling before the picture stands still
const cv = document.getElementById('c');
const ctx = cv.getContext('2d');
const api = () => (window.pywebview && window.pywebview.api) || null;
const smooth = (x) => { x = Math.max(0, Math.min(1, x)); return x * x * (3 - 2 * x); };
const rgba = (c, a) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a > 0 ? a.toFixed(3) : 0})`;
const pale = (c, k) => c.map((v) => v + (255 - v) * k);

let W = 0, H = 0, S = 0, dpr = 1, big = false;
let state = 'idle', level = 0, lvl = 0, hover = false, tool = false, song = false;
let offline = navigator.onLine === false;
let pal = PALETTES.idle.map((c) => [...c]), now = { ...PLAIN };
let vis = 0, unfold = 0, lit = 0, calm = 0;               // fading in, the rings opening out, pointed at, seconds at rest
let spin = 0.6, swirl = 0, flow = 0, last = 0, hit = 0, usual = 0;

function mode() {
  if (state === 'thinking' && tool) return 'working';
  if (state === 'speaking' && song) return 'song';
  if (state === 'idle' && offline) return 'offline';
  return LOOKS[state] ? state : 'idle';
}

function size() {
  dpr = window.devicePixelRatio || 1;
  W = cv.clientWidth; H = cv.clientHeight; S = Math.min(W, H); big = S > 120;
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  made = '';
}

// ── the pictures made once: glass and galaxy ──
let made = '';
const [under, over, disc] = [0, 1, 2].map(() => document.createElement('canvas'));
const pen = (c) => c.getContext('2d', { willReadFrequently: true });   // (kept in plain memory: copying them from the graphics chip would cost more than all the rest)
let shape = null;                                         // of the galaxy: how much light, and which colour, at every point
function galaxy(n) {
  const px = new Float32Array(n * n * 4), seed = (i) => { const x = Math.sin(i * 127.1 + 11.7) * 43758.5453; return x - Math.floor(x); };
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const u = (x + 0.5) / n * 2 - 1, v = (y + 0.5) / n * 2 - 1, r = Math.hypot(u, v), a = Math.atan2(v, u), i = (y * n + x) * 4;
    const wind = a * 2 - 5.4 * Math.log(r + 0.10);        // two arms, wound like a real one
    const arm = Math.pow(0.5 + 0.5 * Math.cos(wind), n > 64 ? 3.2 : 2.2), dust = Math.pow(0.5 + 0.5 * Math.cos(wind + 1.25), 6);
    const edge = smooth((1 - r) / 0.26), core = Math.exp(-r * r / 0.018), bulge = Math.exp(-r * r / 0.075);
    const grain = 0.72 + 0.56 * seed(i);
    let light = (arm * 1.25 * Math.exp(-r * 0.75) + 0.16 * Math.exp(-r * 1.6)) * (1 - 0.6 * dust * (1 - bulge)) * grain * edge;
    if (n > 64 && seed(i + 3) > 0.985 && r > 0.15) light += (0.25 + 0.75 * seed(i + 5)) * edge * (0.3 + arm);
    px[i] = Math.min(1, light + bulge * 0.65 + core);     // alpha
    px[i + 1] = Math.min(1, core * 1.1 + bulge * 0.45 + arm * arm * 0.34 * (1 - r));   // towards white
    px[i + 2] = smooth((r - 0.15) / 0.6);                 // from the first colour to the second
    px[i + 3] = arm > 0.75 && seed((x >> 2) * 31 + (y >> 2) * 57) > 0.8 ? 0.75 : 0;     // knots of the third
  }
  return { n, px };
}
function make(r) {                                        // again when the size or the colour has changed
  const key = [S, dpr, r, ...pal.flat().map((v) => v >> 2)].join();
  if (key === made) return;
  made = key;
  const n = big ? 128 : 56, [p, q, s] = pal;
  if (!shape || shape.n !== n) shape = galaxy(n);
  disc.width = disc.height = n;
  let c = pen(disc);
  const im = c.createImageData(n, n), d = im.data, f = shape.px;
  for (let i = 0; i < d.length; i += 4) {
    const w = f[i + 1], k = f[i + 2], h = f[i + 3];
    for (let j = 0; j < 3; j++) { let v = p[j] + (q[j] - p[j]) * k; v += (s[j] - v) * h; d[i + j] = v + (255 - v) * w; }
    d[i + 3] = f[i] * 255;
  }
  c.putImageData(im, 0, 0);

  const m = Math.ceil(r * 1.75), z = m * 2;
  for (const o of [under, over]) { o.width = o.height = Math.round(z * dpr); }
  c = pen(under); c.setTransform(dpr, 0, 0, dpr, 0, 0);
  let g = c.createRadialGradient(m, m, r * 0.9, m, m, r * 1.7);        // a breath of light round it
  g.addColorStop(0, rgba(p, 0.34)); g.addColorStop(0.3, rgba(p, 0.10)); g.addColorStop(1, rgba(p, 0));
  c.fillStyle = g; c.fillRect(0, 0, z, z);
  g = c.createRadialGradient(m - r * 0.2, m - r * 0.25, 0, m, m, r);    // the dark inside: deep, a little of the colour in it
  g.addColorStop(0, rgba(p.map((v) => 6 + v * 0.10), 0.97)); g.addColorStop(0.7, 'rgba(4,7,18,0.98)'); g.addColorStop(1, 'rgba(1,2,8,0.99)');
  c.fillStyle = g; c.beginPath(); c.arc(m, m, r, 0, TAU); c.fill();

  for (let i = 0; i < (big ? 34 : 9); i++) {                            // far stars behind the galaxy
    const q = i * 2.39996, at = r * 0.93 * Math.sqrt((i + 0.7) / (big ? 34 : 9)), w = i % 5 ? 0.7 : 1.1;
    c.fillStyle = rgba(pale(s, 0.5), 0.25 + 0.5 * ((i * 7) % 10) / 10);
    c.fillRect(m + Math.cos(q) * at, m + Math.sin(q) * at, w, w);
  }

  c = pen(over); c.setTransform(dpr, 0, 0, dpr, 0, 0);
  g = c.createRadialGradient(m, m, r * 0.72, m, m, r);                  // glass: light gathers at its edge
  g.addColorStop(0, rgba(p, 0)); g.addColorStop(0.7, rgba(p, 0.16)); g.addColorStop(1, rgba(p, 0.68));
  c.fillStyle = g; c.beginPath(); c.arc(m, m, r, 0, TAU); c.fill();
  c.lineWidth = 1; c.strokeStyle = rgba(pale(p, 0.35), 0.95);
  c.beginPath(); c.arc(m, m, r - 0.5, 0, TAU); c.stroke();
  c.lineCap = 'round';                                                  // two reflections: a sharp one, a faint one across from it
  for (const [at, half, a, w, in_] of [[-2.35, 0.55, 0.85, big ? 1.6 : 1.1, 0.87], [0.8, 0.4, 0.28, 1, 0.88]]) {
    c.strokeStyle = `rgba(255,255,255,${a})`; c.lineWidth = w;
    c.beginPath(); c.arc(m, m, r * in_, at - half, at + half); c.stroke();
  }
}

// ── rings: circles tilted in space. `k` is how round they look (1 = facing you), `rot` where the tilt points ──
let cx = 0, cy = 0;
function arc(R, k, rot, from, long, front) {              // the part of an arc that is before (or behind) the globe
  const h = front ? 0 : Math.PI, c = Math.cos(rot), s = Math.sin(rot);
  from = ((from % TAU) + TAU) % TAU;
  for (const o of [h - TAU, h, h + TAU]) {
    const a = Math.max(from, o), b = Math.min(from + long, o + Math.PI);
    if (b - a < 0.004) continue;
    const x = Math.cos(a) * R, y = Math.sin(a) * R * k;
    ctx.moveTo(cx + x * c - y * s, cy + x * s + y * c);
    ctx.ellipse(cx, cy, R, R * k, rot, a, b);
  }
}
function ink(colour, a, wide, bare) {                     // a line of light with a dark hairline round it: it reads on white too
  if (!bare) { ctx.lineWidth = wide + 1.4; ctx.strokeStyle = `rgba(10,18,44,${(0.30 * a).toFixed(3)})`; ctx.stroke(); }
  ctx.lineWidth = wide; ctx.strokeStyle = rgba(colour, a); ctx.stroke();
}
function spot(x, y, r, colour, a) {
  ctx.fillStyle = rgba(colour, 0.85 * a); ctx.beginPath(); ctx.arc(x, y, r + (big ? 1.2 : 0.8), 0, TAU); ctx.fill();
  ctx.fillStyle = rgba(pale(colour, 0.72), a); ctx.beginPath(); ctx.arc(x, y, r, 0, TAU); ctx.fill();
}

//               size  tilt   towards  drift  speed  what is on it
const RINGS = [[1.30, 0.30, -0.46, 0.05, 1.00, 'line'], [1.56, 0.36, 0.95, -0.04, -0.55, 'ticks'], [1.84, 0.24, -0.20, 0.03, 0.70, 'arcs']];
function rings(r, a, front) {
  const side = front ? 1 : 0.5, thin = big ? 1.1 : 1, hush = big ? 0.8 : 1;
  for (let i = 0; i < 3; i++) {                           // (behind the small globe no hairlines: nobody would see them)
    const [size, tilt, to, drift, speed, kind] = RINGS[i];
    if (!big && kind === 'ticks' && now.beat < 0.5) continue;               // at 56 px two rings are clear, three are a tangle
    const sway = Math.sin(flow * 0.35 + i * 2) * 0.05 + now.beat * hit * 0.16 * (i - 1);
    const k = tilt + sway + (1 - tilt) * now.open, rot = to + Math.sin(flow * drift * 3) * 0.25;
    const push = 1 + now.draw * lvl * 0.07 * (i + 0.5) + now.beat * hit * 0.05;
    const R = r * (1 + (size - 1) * unfold) * push, at = spin * speed, dim = a * side * (1 - now.broken) * (1 - (i ? hush : 0.45) * now.link) * (1 - (i ? hush * 0.55 : 0) * now.wave);
    if (dim < 0.02) continue;
    if (kind === 'line') {
      const w = now.wave;                                 // when he speaks this ring becomes his voice
      if (w < 0.98) { ctx.beginPath(); arc(R, k, rot, 0, TAU, front); ink(pal[0], 0.9 * dim * (1 - w), thin, !big && !front); }
    } else if (kind === 'ticks') {
      const c = Math.cos(rot), s = Math.sin(rot);
      ctx.beginPath();
      const n = big ? 48 : 24;
      for (let j = 0; j < n; j++) {
        const q = at + j / n * TAU, y = Math.sin(q);
        if (y >= 0 !== front) continue;
        const x = Math.cos(q), one = j % 6 ? 1 : 0.955;
        const two = 1 + (j % 6 ? 0.035 : 0.05) + now.beat * lvl * 0.26 * Math.pow(Math.sin(j * 2.4 + flow * (3 + j % 5)), 2);
        ctx.moveTo(cx + R * one * (x * c - y * k * s), cy + R * one * (x * s + y * k * c));
        ctx.lineTo(cx + R * two * (x * c - y * k * s), cy + R * two * (x * s + y * k * c));
      }
      ink(now.beat > 0.5 ? pal[0] : pal[2], (0.72 + 0.25 * now.beat) * dim * (1 - 0.7 * now.seg), big ? 1 + 0.8 * now.beat : 1);
    } else if (now.broken < 0.5) {
      const gone = 1 - now.seg;
      ctx.beginPath();
      for (let j = 0; j < 3; j++) arc(R, k, rot, at + j * TAU / 3, big ? 1.35 : 1.6, front);
      ink(pal[1], 0.95 * dim * gone, thin + 0.3, !big && !front);
    }
    if (kind !== 'ticks' && now.broken < 0.5) {           // the travelling lights
      const q = (((kind === 'line' ? spin * 1.7 : 2.2 - spin * 1.15) % TAU) + TAU) % TAU, y = Math.sin(q);
      if (y >= 0 === front) {
        const x = Math.cos(q) * R, v = y * R * k, c = Math.cos(rot), s = Math.sin(rot);
        spot(cx + x * c - v * s, cy + x * s + v * c, (big ? 2 : 1.35) * (front ? 1 : 0.8), pal[i], a * side * (1 - now.broken) * (1 - (i ? now.seg : now.wave)) * (1 - 0.8 * now.link));
      }
    }
  }
}
function broken(r, a, front) {                            // one ring that has come apart
  const R = r * (1 + 0.62 * unfold), k = 0.42, side = front ? 1 : 0.5, flick = Math.sin(flow * 1.9) > -0.93 ? 1 : 0.35;
  ctx.beginPath(); arc(R, k, -0.42, 1.75, 4.05, front); ink(pal[0], 0.95 * a * side * now.broken * flick, big ? 1.6 : 1.3);
  if (!front) return;
  const x = r * 0.10, y = r * (0.40 + 0.04 * Math.sin(flow * 0.9)); // the piece that fell out hangs beside its place
  cx += x; cy += y;
  ctx.beginPath(); arc(R, k, -0.16, 0.30, 0.85, true); ink(pal[2], 0.95 * a * now.broken, big ? 1.6 : 1.3);
  cx -= x; cy -= y;
}

// ── thinking: stars on a shell round the globe, and links that grow from one to the next ──
const STARS = Array.from({ length: 13 }, (_, i) => {
  const y = 1 - (i + 0.5) / 13 * 2, a = i * 2.39996 + 0.4, q = Math.sqrt(1 - y * y);
  return [Math.cos(a) * q, y * 0.94, Math.sin(a) * q, 1.42 + 0.34 * ((i * 7) % 5) / 4];
});
const LINKS = [[0, 3], [3, 1], [1, 4], [4, 6], [6, 9], [9, 12], [12, 10], [10, 7], [7, 2], [2, 5], [5, 8], [8, 11], [3, 6], [7, 4], [5, 10]];
const FEW = [[0, 4], [4, 6], [6, 12], [12, 10], [10, 2], [2, 8], [8, 0], [6, 10]];      // (the small orb shows every other star)
function stars(r, a, front) {
  const t = flow * 0.42, c = Math.cos(t), s = Math.sin(t), step = big ? 1 : 2, links = big ? LINKS : FEW, at = [];
  for (let i = 0; i < STARS.length; i++) {
    const [x, y, z, far] = STARS[i], R = r * (1 + (far - 1) * unfold);
    const px = x * c + z * s, pz = z * c - x * s;
    at.push([cx + px * R, cy + (y * 0.95 + pz * 0.3) * R, pz]);
  }
  for (let w = 0; w < 2; w++) {                           // (old links fainter than the one being made)
    ctx.beginPath();
    for (let i = 0; i < links.length; i++) {
      const life = (flow * 0.55 + i * 0.382) % 1, p = at[links[i][0]], q = at[links[i][1]];
      if (life > 0.92 || (life < 0.45 ? 1 : 0) !== w || p[2] + q[2] > 0 !== front) continue;
      const k = smooth(life / 0.3);
      ctx.moveTo(p[0], p[1]); ctx.lineTo(p[0] + (q[0] - p[0]) * k, p[1] + (q[1] - p[1]) * k);
    }
    ink(pal[w ? 2 : 1], (w ? 1 : 0.75) * a * (front ? 1 : 0.6), big ? 1.2 : 1, !big && !front);
  }
  for (let i = 0; i < at.length; i += step) {
    const [x, y, z] = at[i];
    if (z > 0 === front) spot(x, y, (big ? 1.6 : 1) * (1 + 0.3 * z), pal[2], a * (0.75 + 0.25 * z));
  }
}

// ── speaking: his voice runs round the globe and out of it ──
function voice(r, a) {
  const n = big ? 96 : 48, amp = r * (0.015 + 0.30 * lvl);
  for (let w = big ? 1 : 0; w >= 0; w--) {
    const R = r * (1 + (w ? 0.42 : 0.34) * unfold), t = flow * (w ? 5.2 : 6.6);
    ctx.beginPath();
    for (let i = 0; i <= n; i++) {
      const q = i / n * TAU, f = (Math.sin(q * 5 + t) + 0.7 * Math.sin(q * 9 - t * 1.4) + 0.5 * Math.sin(q * 3 - t * 0.6 + w * 2)) / 2.2;
      const m = R + amp * f * (w ? 0.8 : 1) + amp * 0.25;
      i ? ctx.lineTo(cx + Math.cos(q) * m, cy + Math.sin(q) * m) : ctx.moveTo(cx + m, cy);
    }
    ink(w ? pal[1] : pal[0], (w ? 0.55 : 1) * a, w ? 1 : big ? 1.6 : 1.3);
  }
}
function waves(r, a, way, loud) {                         // circles that run in (what he hears) or out (what he says or sings)
  if (loud * a < 0.03) return;
  const n = big ? 3 : 1;
  for (let i = 0; i < n; i++) {
    let k = (flow * (way < 0 ? 0.95 : 0.8) + i / n) % 1;
    const fade = Math.sin(Math.PI * k);
    if (way < 0) k = 1 - k;
    ctx.beginPath(); ctx.arc(cx, cy, r * (1.08 + 0.90 * k), 0, TAU);
    ctx.lineWidth = big ? 1.4 : 1; ctx.strokeStyle = rgba(pal[1], fade * a * Math.min(1, loud * 1.3)); ctx.stroke();
  }
}

// ── working: two gauges that fill, segment by segment ──
function gauges(r, a) {
  for (const [size, n, pace, wide, way, from] of big ? [[1.80, 24, 7, 4, 1, -Math.PI / 2], [1.60, 12, 2.6, 2, -1, Math.PI / 2]] : [[1.72, 12, 5, 2.6, 1, -Math.PI / 2]]) {
    const R = r * (1 + (size - 1) * unfold), one = TAU / n, head = (flow * pace) % (n * 2);
    for (let on = 0; on < 2; on++) {
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        const full = head < n ? i < head : i >= head - n;
        if ((full ? 1 : 0) !== on) continue;
        const q = from + way * i * one, g = one * 0.16, b = way > 0 ? q + g : q - one + g;
        ctx.moveTo(cx + Math.cos(b) * R, cy + Math.sin(b) * R); ctx.arc(cx, cy, R, b, b + one - 2 * g);
      }
      ctx.lineCap = 'butt';
      on ? ink(pal[way > 0 ? 0 : 1], a, wide) : ink(pal[1], 0.28 * a, 1);
      ctx.lineCap = 'round';
    }
  }
}

// ── one frame ──
function frame() {
  timer = 0;
  const t0 = performance.now(), dt = Math.min(0.12, (t0 - last) / 1000), was = mode();
  last = t0;
  flow += dt;
  const want = { ...PLAIN, ...LOOKS[was] }, target = PALETTES[was], ease = 1 - Math.exp(-dt * 5);
  let far = 0;
  for (const k in now) { const d = want[k] - now[k]; far = Math.max(far, Math.abs(d)); now[k] += d * ease; }
  for (let k = 0; k < 3; k++) for (let i = 0; i < 3; i++) { const d = target[k][i] - pal[k][i]; far = Math.max(far, Math.abs(d) / 60); pal[k][i] = Math.abs(d) < 1.5 ? target[k][i] : pal[k][i] + d * ease; }
  lvl += (level - lvl) * (1 - Math.exp(-dt * (level > lvl ? 24 : 9)));
  if (level > usual * 1.3 + 0.05 && hit < 0.35) hit = 1;               // a beat: louder than it has been
  usual += (level - usual) * Math.min(1, dt * 4); hit *= Math.exp(-dt * 5);
  vis += (1 - vis) * (1 - Math.exp(-dt * 6)); unfold += (1 - unfold) * (1 - Math.exp(-dt * 4.5)); lit += ((hover ? 1 : 0) - lit) * (1 - Math.exp(-dt * 8));
  const quiet = (was === 'idle' || was === 'offline' || was === 'error') && !hover && far < 0.03 && unfold > 0.98 && lvl < 0.02;
  calm = quiet && was !== 'error' ? calm + dt : 0;
  const slow = 1 - smooth((calm - REST_AFTER) / 4);                     // left alone long enough, it comes to rest
  spin += dt * now.turn * (1 + lit * 0.8) * slow; swirl += dt * now.swirl * (1 + lvl * 0.8) * slow;

  ctx.clearRect(0, 0, W, H);
  cx = W / 2; cy = H / 2;
  const r = Math.round(S * (big ? 0.225 : 0.25) * 2) / 2, a = Math.min(1, vis * (now.lum + lit * 0.12)), m = Math.ceil(r * 1.75);
  make(r);
  ctx.lineCap = 'round';
  if (now.broken > 0.02) broken(r, a, false);
  rings(r, a, false);
  if (now.link > 0.02) stars(r, a * now.link, false);

  ctx.globalAlpha = Math.min(1, vis * 1.05);
  ctx.drawImage(under, cx - m, cy - m, m * 2, m * 2);
  // the galaxy lies tilted in the glass; its heart turns faster than its arms
  const lean = -0.42 + 0.08 * Math.sin(flow * 0.21), flat = 0.70 + 0.07 * Math.sin(flow * 0.17), flare = now.wave * lvl + now.draw * lvl * 0.7 + now.beat * Math.max(hit, lvl * 0.6);
  ctx.globalAlpha = a * (1 - 0.45 * now.broken);
  for (const [size, pace] of big || flare > 0.04 ? [[0.95, -1], [0.50 + 0.20 * flare, -1.9]] : [[0.95, -1]]) {
    ctx.save();
    ctx.translate(cx, cy); ctx.rotate(lean); ctx.scale(1, flat); ctx.rotate(swirl * pace);
    ctx.drawImage(disc, -r * size, -r * size, r * size * 2, r * size * 2);
    ctx.restore();
  }
  ctx.globalAlpha = a;
  ctx.drawImage(over, cx - m, cy - m, m * 2, m * 2);
  ctx.globalAlpha = 1;

  if (now.draw > 0.02) waves(r, a * now.draw, -1, lvl);
  if (now.wave > 0.02) { voice(r, a * now.wave); waves(r, a * now.wave * 0.6, 1, lvl); }
  if (now.beat > 0.02) waves(r, a * now.beat, 1, Math.max(hit, lvl * 0.5));
  if (now.seg > 0.02) gauges(r, a * now.seg);
  if (now.call > 0.02) {                                                // a beacon: it goes out, and again
    const k = (flow * 0.62) % 1;
    ctx.beginPath(); ctx.arc(cx, cy, r * (1.05 + 0.92 * smooth(k)), 0, TAU); ink(pal[0], Math.min(1, 1.5 * (1 - k)) * a * now.call, big ? 2.2 : 1.6);
  }
  rings(r, a, true);
  if (now.link > 0.02) stars(r, a * now.link, true);
  if (now.broken > 0.02) broken(r, a, true);

  if (slow <= 0) running = false;
  else if (running) next(quiet ? 83 : 33, t0);
}

// ── when to draw ──
const PLAINLY = PALETTES.idle;
let running = false, timer = 0, asked = 0, gone = false;   // gone: the window is hidden, whatever the page thinks
function next(gap, from) {
  const wait = gap - (performance.now() - from) - 9;                    // (the browser's own step is up to 16 ms)
  if (wait > 2) timer = setTimeout(() => { timer = 0; asked = requestAnimationFrame(frame); }, wait); else asked = requestAnimationFrame(frame);
}
function wake() {
  calm = 0;
  if (document.hidden || gone) return;
  if (!running) { running = true; last = performance.now() - 33; asked = requestAnimationFrame(frame); } else if (timer) { clearTimeout(timer); timer = 0; asked = requestAnimationFrame(frame); }
}
function halt() { running = false; clearTimeout(timer); cancelAnimationFrame(asked); timer = 0; }
document.addEventListener('visibilitychange', () => (document.hidden ? halt() : wake()));

window.angelic = {
  onEvent(e) {
    if (e.type === 'level') {                             // (these come often: the next frame sees it, no need to hurry one)
      level = Math.max(0, Math.min(1, +e.v || 0)); calm = 0;
      if (!running) wake();
      return;
    }
    if (e.type === 'state') {
      state = e.state; tool = false;
      if (state !== 'speaking') song = false;
      if (state !== 'speaking' && state !== 'listening') level = 0;
      cv.title = TITLES[state] || 'Angelic: click to type';
    } else if (e.type === 'config') { if (e.short) { for (const k in TITLES) TITLES[k] = TITLES[k].replace(/^\S+(?= (?:is|needs))/, e.short); cv.title = `${e.short}: click to type`; } document.body.classList.toggle('opaque', e.transparent === false); if ('festive' in e) PALETTES.idle = (e.festive && DAYS[e.festive.look]) || PLAINLY; }
    else if (e.type === 'appear') { vis = unfold = 0; gone = false; }   // fade in gently, and the rings open out
    else if (e.type === 'tool') tool = true;              // (these are not sent yet; the orb is ready for them)
    else if (e.type === 'tool_done') tool = false;
    else if (e.type === 'song') song = e.on !== false;
    else if (e.type === 'vanish') { gone = true; return halt(); }
    wake();
  },
};
window.addEventListener('online', () => { offline = false; wake(); });
window.addEventListener('offline', () => { offline = true; wake(); });
window.addEventListener('resize', () => { size(); wake(); });

cv.addEventListener('mouseenter', () => { hover = true; wake(); });
cv.addEventListener('mouseleave', () => { hover = false; wake(); });
let downAt = null;
cv.addEventListener('mousedown', (e) => { downAt = [e.screenX, e.screenY]; });
cv.addEventListener('click', (e) => {
  if (downAt && Math.hypot(e.screenX - downAt[0], e.screenY - downAt[1]) > 4) return; // that was a drag
  const a = api(); if (a) a.toggle_panel();
});
document.addEventListener('contextmenu', (e) => e.preventDefault());

size();
wake();

window.addEventListener('pywebviewready', async () => {
  const info = await api().ready();
  window.angelic.onEvent(Object.assign({ type: 'config' }, info));
});
