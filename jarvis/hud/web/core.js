// Junior's core: the ring of fine marks in the panel and on the home screen. Nothing on it is decoration only:
//   resting: each mark is one reading of the processor, the newest at the top; listening and speaking: the voice; working: a sweep; a question: amber.
// It is drawn again only when something changed (resting) or 30 times a second (busy), and not at all while it can't be seen.
'use strict';
class Core {
  constructor(canvas, marks = 72) {
    this.c = canvas; this.g = canvas.getContext('2d'); this.n = marks; this.state = 'idle'; this.on = false;
    this.cpu = new Array(marks).fill(0); this.voice = new Array(marks).fill(0); this.v = 0; this.t = 0; this.timer = 0;
    this.still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.colours();
  }
  colours() { const s = getComputedStyle(document.documentElement), v = (n) => s.getPropertyValue(n).trim(); this.k = { on: v('--accent'), dim: v('--line2'), warn: v('--warn'), bad: v('--bad'), text: v('--text') }; if (this.on) this.draw(); }
  size() {
    const r = devicePixelRatio || 1, w = Math.round(this.c.clientWidth * r);
    if (w && this.c.width !== w) { this.c.width = w; this.c.height = w; }
    return w;
  }
  show(on) { this.on = on; clearTimeout(this.timer); this.timer = 0; if (on) this.go(); }
  set(state) { this.state = state; if (this.on) { clearTimeout(this.timer); this.timer = 0; this.go(); } }
  level(v) { this.v = Math.max(0, Math.min(1, +v || 0)); }
  load(percent) { this.cpu.pop(); this.cpu.unshift(Math.max(0, Math.min(1, percent / 100))); if (this.on && !this.timer) this.draw(); }
  busy() { return !this.still && ['listening', 'thinking', 'speaking', 'asking'].includes(this.state); }
  go() { this.t++; this.draw(); if (this.on && this.busy()) this.timer = setTimeout(() => requestAnimationFrame(() => { this.timer = 0; if (this.on && !this.timer) this.go(); }), 33); }
  draw() {
    const w = this.size(); if (!w) return;
    const g = this.g, m = w / 2, R = m * 0.93, k = this.k, s = this.state, t = this.t, n = this.n;
    const talk = s === 'listening' || s === 'speaking', colour = s === 'asking' ? k.warn : s === 'error' ? k.bad : k.on;
    if (talk) { this.voice.pop(); this.voice.unshift(Math.min(1, this.v * (0.75 + 0.5 * Math.random()))); }
    g.clearRect(0, 0, w, w); g.lineCap = 'butt';
    const inner = R * 0.6, room = R - inner;
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2 - Math.PI / 2; let len = 0.1, on = 0;
      if (talk) { const at = Math.abs(((i + n / 2) % n) - n / 2); len = 0.12 + 0.88 * this.voice[Math.min(n - 1, at)]; on = 0.35 + 0.65 * len; }      // the voice runs down both sides
      else if (s === 'thinking') { const at = ((t * 0.9 - i) % n + n) % n, near = Math.max(0, 1 - at / (n * 0.45)); len = 0.14 + 0.5 * near * near; on = 0.18 + 0.82 * near; }
      else if (s === 'asking') { len = 0.22 + 0.12 * Math.sin(t / 9); on = 0.55 + 0.35 * Math.sin(t / 9); }
      else { const v = this.cpu[i]; len = 0.1 + 0.9 * v; on = v ? 0.45 + 0.55 * (1 - i / n) : 0.2; }
      const x = Math.cos(a), y = Math.sin(a), to = inner + room * len;
      g.beginPath(); g.moveTo(m + x * inner, m + y * inner); g.lineTo(m + x * to, m + y * to);
      g.lineWidth = Math.max(1, w * 0.0125); g.globalAlpha = on; g.strokeStyle = colour; g.stroke();
    }
    g.globalAlpha = 1; g.lineWidth = Math.max(1, w * 0.006); g.strokeStyle = k.dim;
    g.beginPath(); g.arc(m, m, inner * 0.88, 0, 7); g.stroke();
    // three arcs that turn slowly against each other while he works
    g.strokeStyle = colour; g.lineWidth = Math.max(1, w * 0.018);
    for (let i = 0; i < 3; i++) { const a = i * 2.094 + (this.busy() ? t * 0.02 : 0.35); g.globalAlpha = 0.85; g.beginPath(); g.arc(m, m, inner * 0.74, a, a + 1.1); g.stroke(); }
    const beat = talk ? 0.24 + 0.16 * this.v : s === 'thinking' ? 0.26 + 0.03 * Math.sin(t / 6) : 0.26;
    g.globalAlpha = 0.16; g.fillStyle = colour; g.beginPath(); g.arc(m, m, inner * (beat + 0.2), 0, 7); g.fill();
    g.globalAlpha = 1; g.beginPath(); g.arc(m, m, inner * beat, 0, 7); g.fill();
  }
}

// a small line of the last readings
function spark(canvas, values, colour, top = 100) {
  const r = devicePixelRatio || 1, w = Math.round(canvas.clientWidth * r), h = Math.round(canvas.clientHeight * r); if (!w || !h) return;
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  const g = canvas.getContext('2d'), n = values.length, max = Math.max(top, ...values); g.clearRect(0, 0, w, h); if (n < 2) return;
  const x = (i) => (i / (n - 1)) * w, y = (v) => h - 1 - (v / max) * (h - 3);
  g.beginPath(); values.forEach((v, i) => (i ? g.lineTo(x(i), y(v)) : g.moveTo(x(i), y(v))));
  g.strokeStyle = colour; g.lineWidth = Math.max(1, r * 1.25); g.stroke();
  g.lineTo(w, h); g.lineTo(0, h); g.closePath(); g.globalAlpha = 0.12; g.fillStyle = colour; g.fill(); g.globalAlpha = 1;
}
const speedText = (kb) => (kb >= 1000 ? `${(kb / 1000).toFixed(1)} MB/s` : `${Math.round(kb)} KB/s`);
