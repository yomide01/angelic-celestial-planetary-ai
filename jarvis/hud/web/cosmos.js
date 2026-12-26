// Junior as a living galaxy: a few thousand points of light that ARE him, on the home screen and in the panel.
//   resting: a spiral galaxy, turning; listening: the stars gather into a globe that breathes with your voice; working: they run along three
//   crossing orbits; speaking: the globe sends his voice out in waves; a question: amber; trouble: red and slow.
// The three rings round him are the laptop's real readings (processor, memory, battery): the lit part of a ring is the reading.
// All of it is computed on the graphics chip from one fixed buffer, 30 pictures a second at most, and none while it can't be seen.
'use strict';
const HUES = {            // his light, the second light, how fast he turns
  idle: [[0.42, 0.80, 1.00], [1.00, 0.78, 0.48], 0.55], listening: [[0.36, 0.90, 1.00], [0.80, 0.97, 1.00], 0.8], thinking: [[1.00, 0.80, 0.45], [0.55, 0.85, 1.00], 2.1],
  speaking: [[0.40, 1.00, 0.84], [0.95, 0.93, 0.75], 0.9], asking: [[1.00, 0.70, 0.25], [1.00, 0.88, 0.62], 0.5], error: [[1.00, 0.36, 0.30], [1.00, 0.62, 0.45], 0.2],
};
const SHAPE = { idle: [1, 0, 0], listening: [0, 1, 0], thinking: [0, 0, 1], speaking: [0, 1, 0], asking: [0.35, 0.65, 0], error: [1, 0, 0] };

const STAR_V = `
attribute vec4 a; attribute float i;
uniform vec2 res, at, eye; uniform vec3 shape, c1, c2; uniform float R, t, spin, level, wave, px, born, mode, dim;
varying vec4 col;
mat3 rx(float v){ float s=sin(v),c=cos(v); return mat3(1.,0.,0., 0.,c,s, 0.,-s,c); }
mat3 ry(float v){ float s=sin(v),c=cos(v); return mat3(c,0.,-s, 0.,1.,0., s,0.,c); }
mat3 rz(float v){ float s=sin(v),c=cos(v); return mat3(c,s,0., -s,c,0., 0.,0.,1.); }
void main(){
  float tw = .72 + .28*sin(t*(.6+a.w*2.4) + a.x*40.);
  if (mode > .5) {                                             // the far stars: they only drift, and lean a little with the mouse
    float deep = .25 + a.z*.75; vec2 p = fract(a.xy + vec2(t*.0011*deep, 0.))*2.-1.;
    gl_Position = vec4(p*1.04 + eye*.035*deep, 0., 1.);
    gl_PointSize = px*(.7 + 1.9*pow(a.w, 7.)); float l = (.16 + .84*pow(a.w, 6.))*tw*dim;
    col = vec4(mix(vec3(.78,.89,1.), c2, step(.86, a.x)*.8)*l, 0.); return;
  }
  // a galaxy with three arms and a bright heart
  float r = pow(a.x, .60)*1.26 + .04, arm = floor(a.y*3.)*2.0944, off = (a.z + fract(a.w*13.7) + fract(a.y*3.) + fract(a.x*17.3) - 2.)*.62;
  if (fract(a.w*29.) < .30) off *= 5.;                                                    // dust between the arms
  float g = arm - r*(4.4 + .35*sin(t*.07)) + off*(.8 + .25/(r+.2)) + spin*.42;            // (the whole disc turns together: arms that lag would wind up into nothing)
  vec3 G = vec3(cos(g)*r, (fract(a.w*7.)-.5)*.20*max(.0, 1.25-r), sin(g)*r);
  if (a.w < .2) { float u = a.y*6.2832 + spin*2., v = acos(2.*a.z-1.), q = .30*pow(a.x, .5); G = q*vec3(sin(v)*cos(u), cos(v)*.75, sin(v)*sin(u)); }
  // a globe: every star at its own place on it, and the voice running over it
  float y = 1.-2.*i, k = sqrt(max(0., 1.-y*y)), f = i*9000.*2.399963;
  float swell = 1. + level*(.10 + .16*sin(y*7. - t*7.*wave + a.x*2.)) + .022*sin(t*1.4 + y*4.);
  vec3 S = vec3(cos(f)*k, y, sin(f)*k)*.80*swell; if (a.w < .16) S *= .30 + a.x*.35;
  S = ry(spin*.6)*S;
  // three orbits that cross, with a knot of light in the middle
  float o = floor(a.x*3.), w = a.y*6.2832 + spin*(1.1 + o*.35)*(mod(o, 2.) < .5 ? 1. : -1.);
  vec3 T = vec3(cos(w), 0., sin(w))*(.70 + o*.13) + (vec3(a.z, a.w, fract(a.z*9.))-.5)*.085;
  T = rx(1.05*o + .45)*rz(.9*o)*T; if (a.w < .22) { float u = a.y*6.2832 - spin*3., v = acos(2.*a.z-1.); T = .25*pow(a.x,.4)*vec3(sin(v)*cos(u), cos(v), sin(v)*sin(u)); }
  vec3 p = G*shape.x + S*shape.y + T*shape.z;
  p = mix((vec3(a.x, a.y, a.z)-.5)*7., p, smoothstep(0., 1., clamp(born*1.7 - a.w*.7, 0., 1.)));       // when he appears, the stars come from everywhere
  p = rx(-.95*shape.x - .18 + eye.y*.16)*ry(eye.x*.22)*p;
  float z = 1./(1. + p.z*.28);
  gl_Position = vec4((at + p.xy*vec2(1.,-1.)*R*z)/res*vec2(2.,-2.) + vec2(-1.,1.), 0., 1.);
  gl_PointSize = px*(.85 + 2.3*pow(a.w, 7.))*z*(1. + level*.3);
  float heart = 1.-smoothstep(.0, .85, length(G))*shape.x;
  col = vec4(mix(c1, c2, clamp(heart*.85*shape.x + step(.84, a.y)*.75*(1.-shape.x), 0., 1.))*(.58 + .52*pow(a.w, 2.))*tw*z*z*dim, 0.);
}`;
const STAR_F = `precision mediump float; varying vec4 col; void main(){ vec2 d = gl_PointCoord*2.-1.; float l = max(0., 1.-dot(d,d)); gl_FragColor = col*l*l; }`;
const RING_V = `
attribute vec2 a; uniform vec2 res, at, eye; uniform vec3 lean; uniform float R, turn; varying float u; varying float deep;
void main(){
  float w = a.x*6.2832 - 1.5708 + turn, r = R*(1. + a.y); vec3 p = vec3(cos(w)*r, sin(w)*r, 0.);
  float x = lean.x + eye.y*.16, y = lean.y + eye.x*.22, s, c;
  s=sin(x); c=cos(x); p = vec3(p.x, p.y*c - p.z*s, p.y*s + p.z*c); s=sin(y); c=cos(y); p = vec3(p.x*c + p.z*s, p.y, -p.x*s + p.z*c); s=sin(lean.z); c=cos(lean.z); p = vec3(p.x*c - p.y*s, p.x*s + p.y*c, p.z);
  float z = 1./(1. + p.z/R*.20); u = a.x; deep = .55 + .45*clamp(-p.z/R, -1., 1.);
  gl_Position = vec4((at + p.xy*z)/res*vec2(2.,-2.) + vec2(-1.,1.), 0., 1.);
}`;
const RING_F = `precision mediump float; varying float u; varying float deep; uniform float part, glow; uniform vec3 c; void main(){ float on = step(u, part), tip = smoothstep(part-.05, part, u)*on; gl_FragColor = vec4(c*(.13 + on*.55 + tip*.6)*deep*glow, 0.); }`;
const QUAD_V = `attribute vec2 a; varying vec2 v; void main(){ v = a*.5+.5; gl_Position = vec4(a, 0., 1.); }`;
// the clouds behind the stars: worked out small and slowly, then stretched over the screen
const CLOUD_F = `
precision highp float; varying vec2 v; uniform float t, wide; uniform vec3 c1;
float m(float x){ return mod(x, 289.); }
float h(vec2 p){ return m((34.*m((34.*m(p.x)+1.)*m(p.x) + p.y)+1.)*m(m((34.*m(p.x)+1.)*m(p.x)) + p.y))/289.; }      // whole numbers only: no seams on any graphics chip
float n(vec2 p){ vec2 i = floor(p + .0001), f = clamp(p - i, 0., 1.); f = f*f*f*(f*(f*6.-15.)+10.); return mix(mix(h(i), h(i+vec2(1.,0.)), f.x), mix(h(i+vec2(0.,1.)), h(i+vec2(1.,1.)), f.x), f.y); }
float fbm(vec2 p){ float s = 0., a = .5; for (int k = 0; k < 5; k++) { s += a*n(p); p = mat2(1.6,1.2,-1.2,1.6)*p; a *= .5; } return s; }
void main(){
  vec2 p = vec2(v.x*wide, v.y)*2.3 + 7.; float q = fbm(p + t*.012), r = fbm(p*1.3 + q*2.2 - t*.009), d = fbm(p*2.1 + r*1.6);
  float band = exp(-pow((v.y - .5 + (v.x-.5)*.42)*2.4 + (q-.5)*1.1, 2.));                                    // a milky way, from corner to corner
  vec3 c = vec3(.007,.014,.028) + vec3(.018,.050,.092)*r*r*1.8 + vec3(.022,.078,.112)*band*r*r*2.1 + vec3(.130,.078,.052)*band*band*pow(d, 4.)*2.4 + c1*.035*band*q;
  gl_FragColor = vec4(c*(1. - .35*smoothstep(.25,.85, distance(v, vec2(.5)))), 1.);
}`;
// everything behind him: clouds, his own light, and the wave that goes out when he does something
const BACK_F = `
precision highp float; varying vec2 v; uniform sampler2D sky; uniform vec2 res, at; uniform float R, shine, wave, back, tick; uniform vec3 c1, c2;
float h(vec2 p){ return fract(sin(dot(p, vec2(12.9898,78.233)) + tick)*43758.5453); }
void main(){
  vec2 p = vec2(v.x, 1.-v.y)*res; float d = distance(p, at)/R;
  vec3 g = c1*(.20*exp(-d*d*1.5) + .055*exp(-d*.95))*shine + c2*.16*exp(-d*d*9.)*shine;
  float o = wave*3.4; g += c1*.30*exp(-pow((d - .7 - o)*7., 2.))*(1.-wave)*step(.001, wave);
  vec3 c = texture2D(sky, v).rgb*back + g + (h(p)-.5)/170.;
  gl_FragColor = vec4(c, back > 0. ? 1. : max(max(g.r, g.g), g.b));
}`;

class Cosmos {
  // stars: how many he is made of; far: how many behind him; clouds: a sky of its own (home screen) or see-through (panel)
  constructor(canvas, { stars = 7000, far = 900, clouds = true, dim = 1, most = 30 } = {}) {
    Object.assign(this, { c: canvas, n: stars, far, clouds, dim, most, state: 'idle', on: false, raf: 0, last: 0, t: Math.random() * 90, spin: 0, v: 0, level: 0, born: 0, wave: 0, eye: [0, 0], look: [0, 0], part: [0, 0, 0], want: [0, 0, 0], frame: 0, cloudAt: -9 });
    this.shape = [...SHAPE.idle]; this.c1 = [...HUES.idle[0]]; this.c2 = [...HUES.idle[1]]; this.speed = 0.55; this.x = this.y = this.R = 0; this.to = null; this.talk = 0;
    this.still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); this.ok = false; });
    canvas.addEventListener('webglcontextrestored', () => { this.start(); if (this.on) this.go(); });
    this.start();
  }
  start() {
    const g = this.g = this.c.getContext('webgl', { alpha: !this.clouds, antialias: false, depth: false, premultipliedAlpha: true, powerPreference: 'low-power' });
    this.ok = !!g; if (!g) return;
    const make = (vs, fs) => {
      const p = g.createProgram();
      for (const [kind, src] of [[g.VERTEX_SHADER, (vs.includes('precision') ? '' : 'precision highp float;') + vs], [g.FRAGMENT_SHADER, fs]]) {
        const s = g.createShader(kind); g.shaderSource(s, src); g.compileShader(s);
        if (!g.getShaderParameter(s, g.COMPILE_STATUS)) { console.error(g.getShaderInfoLog(s)); this.ok = false; }
        g.attachShader(p, s);
      }
      g.linkProgram(p); if (!g.getProgramParameter(p, g.LINK_STATUS)) { console.error(g.getProgramInfoLog(p)); this.ok = false; }
      const u = {}; for (let k = 0; k < g.getProgramParameter(p, g.ACTIVE_UNIFORMS); k++) { const n = g.getActiveUniform(p, k).name; u[n] = g.getUniformLocation(p, n); }
      return { p, u, at: (n) => g.getAttribLocation(p, n) };
    };
    const buffer = (data) => { const b = g.createBuffer(); g.bindBuffer(g.ARRAY_BUFFER, b); g.bufferData(g.ARRAY_BUFFER, new Float32Array(data), g.STATIC_DRAW); return b; };
    this.star = make(STAR_V, STAR_F); this.ring = make(RING_V, RING_F); this.cloud = make(QUAD_V, CLOUD_F); this.back = make(QUAD_V, BACK_F);
    const N = Math.max(this.n, this.far), pts = []; for (let k = 0; k < N; k++) pts.push(Math.random(), Math.random(), Math.random(), Math.random(), ((k * 0.61803398875) % 1));
    this.points = buffer(pts); this.quad = buffer([-1, -1, 3, -1, -1, 3]);
    const line = [], ticks = []; for (let k = 0; k <= 180; k++) line.push(k / 180, 0); for (let k = 0; k < 120; k++) ticks.push(k / 120, 0.018, k / 120, k % 10 ? 0.036 : 0.062);
    this.line = buffer(line); this.ticks = buffer(ticks);
    this.tex = g.createTexture(); g.bindTexture(g.TEXTURE_2D, this.tex); this.cw = this.clouds ? 256 : 1; this.ch = this.clouds ? 144 : 1;
    g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, this.cw, this.ch, 0, g.RGBA, g.UNSIGNED_BYTE, null);
    for (const [k, v] of [[g.TEXTURE_MIN_FILTER, g.LINEAR], [g.TEXTURE_MAG_FILTER, g.LINEAR], [g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE]]) g.texParameteri(g.TEXTURE_2D, k, v);
    this.fbo = g.createFramebuffer(); g.bindFramebuffer(g.FRAMEBUFFER, this.fbo); g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, this.tex, 0); g.bindFramebuffer(g.FRAMEBUFFER, null);
    this.cloudAt = -9;
  }
  // where he is, in the page's own pixels; he glides there (now = at once)
  place(x, y, R, now = false) { this.to = [x, y, R]; if (now || !this.R) [this.x, this.y, this.R] = this.to; }
  set(state) { if (HUES[state] && state !== this.state) { this.state = state; if (state === 'thinking' || state === 'listening') this.pulse(); } }
  voice(v) { this.v = Math.max(0, Math.min(1, +v || 0)); }
  readings(cpu, ram, power) { this.want = [cpu, ram, power].map((v) => Math.max(0, Math.min(1, v || 0))); }
  pulse() { this.wave = 0.001; }
  point(x, y) { this.look = [x * 2 - 1, y * 2 - 1]; }
  show(on) { this.on = on; cancelAnimationFrame(this.raf); this.raf = 0; if (on) { this.last = 0; this.go(); } }
  go() { this.raf = requestAnimationFrame((now) => { if (!this.on) return; const gap = now - this.last; if (gap >= 1000 / this.most - 3) { this.step(Math.min(0.1, this.last ? gap / 1000 : 0.033)); this.last = now; } this.go(); }); }
  step(dt) {
    const s = this.state, [a, b, sp] = HUES[s], k = 1 - Math.exp(-dt * 2.6), near = (x, y, q = k) => x + (y - x) * q;
    if (this.still) { dt *= 0.15; }
    this.t += dt; this.born = Math.min(1, this.born + dt / 2.6); this.speed = near(this.speed, sp); this.spin += dt * this.speed;
    for (let i = 0; i < 3; i++) { this.shape[i] = near(this.shape[i], SHAPE[s][i]); this.c1[i] = near(this.c1[i], a[i]); this.c2[i] = near(this.c2[i], b[i]); this.part[i] = near(this.part[i], this.want[i], k * 0.6); }
    for (let i = 0; i < 2; i++) this.eye[i] = near(this.eye[i], this.look[i], k * 0.6);
    const talk = s === 'listening' || s === 'speaking'; this.level = near(this.level, talk ? this.v : 0, 1 - Math.exp(-dt * 14)); this.talk = near(this.talk, s === 'speaking' ? 1 : -0.6);
    if (this.to) { const q = 1 - Math.exp(-dt * 5); this.x = near(this.x, this.to[0], q); this.y = near(this.y, this.to[1], q); this.R = near(this.R, this.to[2], q); }
    if (this.wave) { this.wave += dt / 1.5; if (this.wave >= 1) this.wave = 0; }
    this.draw();
  }
  draw() {
    if (!this.ok) return;
    const g = this.g, r = Math.min(1.5, devicePixelRatio || 1), W = Math.round(this.c.clientWidth * r), H = Math.round(this.c.clientHeight * r); if (!W || !H) return;
    if (this.c.width !== W || this.c.height !== H) { this.c.width = W; this.c.height = H; }
    const quad = (p) => { g.useProgram(p.p); g.bindBuffer(g.ARRAY_BUFFER, this.quad); const a = p.at('a'); g.enableVertexAttribArray(a); g.vertexAttribPointer(a, 2, g.FLOAT, false, 0, 0); };
    g.disable(g.BLEND);
    if (this.clouds && this.t - this.cloudAt > 0.4) {
      this.cloudAt = this.t; g.bindFramebuffer(g.FRAMEBUFFER, this.fbo); g.viewport(0, 0, this.cw, this.ch); quad(this.cloud);
      g.uniform1f(this.cloud.u.t, this.t); g.uniform1f(this.cloud.u.wide, W / H); g.uniform3fv(this.cloud.u.c1, this.c1); g.drawArrays(g.TRIANGLES, 0, 3); g.bindFramebuffer(g.FRAMEBUFFER, null);
    }
    g.viewport(0, 0, W, H); g.clearColor(0, 0, 0, 0); g.clear(g.COLOR_BUFFER_BIT);
    const X = this.x * r, Y = this.y * r, R = this.R * r, open = this.born * this.born * (3 - 2 * this.born), b = this.back.u;
    quad(this.back); g.bindTexture(g.TEXTURE_2D, this.tex); g.uniform1i(b.sky, 0); g.uniform2f(b.res, W, H); g.uniform2f(b.at, X, Y); g.uniform1f(b.R, R); g.uniform1f(b.shine, open * (0.85 + 0.12 * Math.sin(this.t * 1.1) + this.level * 0.9) * this.dim);
    g.uniform1f(b.wave, this.wave); g.uniform1f(b.back, this.clouds ? 1 : 0); g.uniform1f(b.tick, (this.frame++ % 64) * 0.13); g.uniform3fv(b.c1, this.c1); g.uniform3fv(b.c2, this.c2); g.drawArrays(g.TRIANGLES, 0, 3);
    g.enable(g.BLEND); g.blendFunc(g.ONE, g.ONE);
    const s = this.star, u = s.u, a = s.at('a'), i = s.at('i');
    g.useProgram(s.p); g.bindBuffer(g.ARRAY_BUFFER, this.points); g.enableVertexAttribArray(a); g.enableVertexAttribArray(i); g.vertexAttribPointer(a, 4, g.FLOAT, false, 20, 0); g.vertexAttribPointer(i, 1, g.FLOAT, false, 20, 16);
    g.uniform2f(u.res, W, H); g.uniform2f(u.at, X, Y); g.uniform2fv(u.eye, this.eye); g.uniform3fv(u.shape, this.shape); g.uniform3fv(u.c1, this.c1); g.uniform3fv(u.c2, this.c2);
    g.uniform1f(u.R, R); g.uniform1f(u.t, this.t); g.uniform1f(u.spin, this.spin); g.uniform1f(u.level, this.level); g.uniform1f(u.wave, this.talk); g.uniform1f(u.born, this.born);
    g.uniform1f(u.mode, 1); g.uniform1f(u.px, 1.5 * r); g.uniform1f(u.dim, this.clouds ? 1 : 0.55 * this.dim); g.drawArrays(g.POINTS, 0, this.far);
    g.uniform1f(u.mode, 0); g.uniform1f(u.px, Math.max(1.15, R / 115) * (this.clouds ? 1 : 1.15)); g.uniform1f(u.dim, this.dim); g.drawArrays(g.POINTS, 0, Math.round(Math.max(260, Math.min(this.n, this.R * 42))));            // small: fewer of them, or he is one white spot
    if (i !== a) g.disableVertexAttribArray(i);
    // the rings
    const q = this.ring, w = q.u, at = q.at('a'); g.useProgram(q.p); g.enableVertexAttribArray(at); g.uniform2f(w.res, W, H); g.uniform2f(w.at, X, Y); g.uniform2fv(w.eye, this.eye); g.uniform1f(w.glow, open * this.dim);
    [[1.42, 1.18, 0.10, -0.26, 0.05], [1.58, 1.22, -0.16, 0.34, -0.035], [1.76, 1.30, 0.05, -0.05, 0.02]].forEach(([size, x, y, z, v], n) => {
      g.uniform1f(w.R, R * size * (0.7 + 0.3 * open)); g.uniform3f(w.lean, x + 0.05 * Math.sin(this.t * 0.21 + n * 2), y + 0.05 * Math.sin(this.t * 0.17 + n), z); g.uniform1f(w.turn, this.spin * v * 2);
      g.uniform1f(w.part, this.part[n]); g.uniform3fv(w.c, n === 1 ? this.c2 : this.c1);
      g.bindBuffer(g.ARRAY_BUFFER, this.line); g.vertexAttribPointer(at, 2, g.FLOAT, false, 0, 0); g.drawArrays(g.LINE_STRIP, 0, 181);
      if (R > 60) { g.bindBuffer(g.ARRAY_BUFFER, this.ticks); g.vertexAttribPointer(at, 2, g.FLOAT, false, 0, 0); g.drawArrays(g.LINES, 0, 240); }
    });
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
