// The code editor. A real text box (so typing, selecting, undo and the clipboard are the browser's own) with see-through
// text, over a layer that draws the same lines in colour. Only the lines on screen are drawn, so big files stay quick.
'use strict';
const LH = 19, PAD = 6;            // line height and the space above the first line, as in code.css
let charWidth = 0;
function charW() {
  if (!charWidth) {
    const s = el('span.ed-measure', null, '0'.repeat(100));
    document.body.append(s); charWidth = s.getBoundingClientRect().width / 100 || 7.2; s.remove();
  }
  return charWidth;
}

class Editor {
  constructor(text, lang, on = {}) {
    this.lang = lang; this.on = on; this.problems = []; this.find = null; this.version = 0; this.drawn = ''; this.brackets = [];
    this.ta = el('textarea.ed-ta', { spellcheck: 'false', autocapitalize: 'off', autocomplete: 'off', wrap: 'off', 'aria-label': 'Code' });
    this.view = el('div.ed-view', { 'aria-hidden': 'true' });
    this.gutter = el('div.ed-gut', { 'aria-hidden': 'true' });
    this.nums = el('div.ed-nums'); this.gutter.append(this.nums);
    this.body = el('div.ed-body', null, this.view, this.ta);
    this.inner = el('div.ed-in', null, this.gutter, this.body);
    this.scroll = el('div.ed', null, this.inner);
    this.findBox = null;
    this.root = el('div.ed-wrap', null, this.scroll);
    this.setText(text);
    this.ta.addEventListener('input', () => this.changed());
    this.ta.addEventListener('keydown', (e) => this.key(e));
    this.ta.addEventListener('focus', () => this.moved());
    this.scroll.addEventListener('scroll', () => this.draw());
    this.resizer = new ResizeObserver(() => this.draw(true)); this.resizer.observe(this.scroll);
    this.gutter.addEventListener('mousedown', (e) => {           // a click on a line number selects the line
      const line = Math.floor((e.clientY - this.inner.getBoundingClientRect().top - PAD) / LH);
      e.preventDefault(); this.ta.focus({ preventScroll: true });
      if (line < this.lines.length) this.ta.setSelectionRange(this.offset(line), this.offset(line) + this.lines[line].length);
      this.moved();
    });
  }

  // ── text ──
  get text() { return this.ta.value; }
  setText(text) {
    const top = this.scroll ? this.scroll.scrollTop : 0;
    this.ta.value = text;
    this.lines = this.ta.value.split('\n'); this.states = ['']; this.offsets = null; this.version++;
    this.long = this.lines.some((l) => l.length > 3000);
    this.size(); this.scroll.scrollTop = top; this.draw(true);
  }
  changed() {
    const now = this.ta.value.split('\n'), was = this.lines;
    let a = 0; const most = Math.min(now.length, was.length);
    while (a < most && now[a] === was[a]) a++;
    this.lines = now; this.offsets = null; this.version++;
    if (this.states.length > a + 1) this.states.length = a + 1;    // everything below is read again when it's drawn
    this.size(); if (this.find) this.search(false);
    this.moved(); this.draw(true);
    if (this.on.change) this.on.change();
  }
  size() {
    let widest = 0;
    for (const l of this.lines) if (l.length > widest) widest = l.length;
    let tabs = 0, wide = 0;                                         // tabs and wide letters take more room
    for (const l of this.lines) if (l.length > widest * 0.5 || l.charCodeAt(0) === 9) { const t = (l.match(/\t/g) || []).length; if (t > tabs) tabs = t; }
    if (widest < 3000) for (const l of this.lines) if (l.length > 20 && /[\u1100-\uFFFF]/.test(l)) wide = Math.max(wide, l.length);
    const digits = Math.max(3, String(this.lines.length).length);
    this.gw = Math.ceil(digits * charW()) + 30;
    this.gutter.style.width = `${this.gw}px`; this.scroll.style.scrollPaddingLeft = `${this.gw + 20}px`;
    this.inner.style.height = `calc(${this.lines.length * LH + PAD}px + max(40px, 40%))`;
    this.body.style.minWidth = `${Math.ceil((widest + tabs * 3 + wide) * charW()) + 60}px`;
  }
  offset(line) {
    if (!this.offsets) { let at = 0; this.offsets = this.lines.map((l) => { const o = at; at += l.length + 1; return o; }); }
    return this.offsets[Math.max(0, Math.min(line, this.lines.length - 1))];
  }
  place(pos) {                                                      // a position in the text -> [line, column], from 0
    this.offset(0);
    let lo = 0, hi = this.offsets.length - 1;
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (this.offsets[mid] <= pos) lo = mid; else hi = mid - 1; }
    return [lo, pos - this.offsets[lo]];
  }
  state(line) {
    for (let i = this.states.length; i <= line; i++) this.states[i] = this.long ? '' : Highlight.tokens(this.lines[i - 1], this.states[i - 1], this.lang).state;
    return this.states[line];
  }

  // ── drawing ──
  draw(again = false) {
    if (again) this.drawn = '';
    if (this.frame) return;
    this.frame = requestAnimationFrame(() => { this.frame = 0; this.paint(); });
  }
  paint() {
    const h = this.scroll.clientHeight; if (!h) return;
    const first = Math.max(0, Math.floor((this.scroll.scrollTop - PAD) / LH) - 8), last = Math.min(this.lines.length, first + Math.ceil(h / LH) + 16);
    const key = `${first}:${last}:${this.version}:${this.row}`;
    if (key === this.drawn) return;
    this.drawn = key;
    const code = document.createDocumentFragment(), nums = document.createDocumentFragment();
    let st = this.state(first);
    const bad = new Map();
    for (const p of this.problems) if (!bad.has(p.line - 1) || p.severity === 'error') bad.set(p.line - 1, p);
    for (let i = first; i < last; i++) {
      const line = this.lines[i], div = el(`div.ln${i === this.row ? '.now' : ''}`);
      let list;
      if (this.long || line.length > 3000) list = [['', line]];
      else { const r = Highlight.tokens(line, st, this.lang); list = r.list; st = r.state; if (this.states.length === i + 1) this.states.push(st); }
      const marks = this.marks(i, bad.get(i));
      if (marks.length) list = cut(list, marks);
      for (const [c, t, extra] of list) div.append(c || extra ? el('span', { class: `${c ? 'h' + c : ''}${extra ? ' ' + extra : ''}`.trim() }, t) : t);
      if (!line) div.append('\u200B');
      code.append(div);
      const p = bad.get(i);
      nums.append(el(`div.no${i === this.row ? '.now' : ''}${p ? '.' + p.severity : ''}`, p ? { title: p.message } : null, String(i + 1)));
    }
    const y = `translateY(${first * LH}px)`;
    this.view.style.transform = y; this.nums.style.transform = y;
    this.view.replaceChildren(code); this.nums.replaceChildren(nums);
  }
  marks(i, problem) {
    const out = [];
    if (this.find && this.find.byLine.has(i)) for (const n of this.find.byLine.get(i)) { const at = this.find.hits[n] - this.offset(i); out.push([at, at + this.find.len, n === this.find.at ? 'hit cur' : 'hit']); }
    if (problem) {
      const l = this.lines[i], a = Math.min(Math.max(0, problem.col - 1), Math.max(0, l.length - 1));
      const w = /^[\w$]+/.exec(l.slice(a));
      out.push([a, Math.max(a + 1, problem.end ? problem.end - 1 : a + (w ? w[0].length : 1)), problem.severity === 'error' ? 'err' : 'wrn']);
    }
    for (const b of this.brackets) if (b[0] === i) out.push([b[1], b[1] + 1, 'br']);
    return out.filter((m) => m[1] > m[0]).sort((a, b) => a[0] - b[0]);
  }
  setProblems(list) { this.problems = list; this.draw(true); }

  // ── the caret ──
  moved() {
    const pos = this.ta.selectionDirection === 'backward' ? this.ta.selectionStart : this.ta.selectionEnd, [line, col] = this.place(pos);
    const had = this.brackets.length;
    this.brackets = this.ta.selectionStart === this.ta.selectionEnd ? this.pair(pos) : [];
    if (line !== this.row || had || this.brackets.length) { this.row = line; this.draw(true); }
    if (this.on.caret) this.on.caret(line + 1, col + 1, Math.abs(this.ta.selectionEnd - this.ta.selectionStart));
  }
  pair(pos) {
    const t = this.ta.value, OPEN = '([{', CLOSE = ')]}';
    for (const at of [pos, pos - 1]) {
      const c = t[at]; let dir = 0, other;
      if (c && OPEN.includes(c)) { dir = 1; other = CLOSE[OPEN.indexOf(c)]; } else if (c && CLOSE.includes(c)) { dir = -1; other = OPEN[CLOSE.indexOf(c)]; }
      if (!dir) continue;
      for (let i = at, deep = 0, n = 0; i >= 0 && i < t.length && n < 20000; i += dir, n++) {
        if (t[i] === c) deep++; else if (t[i] === other && --deep === 0) return [this.place(at), this.place(i)];
      }
    }
    return [];
  }
  goTo(line, col = 1, len = 0, focus = true) {
    line = Math.max(1, Math.min(line, this.lines.length));
    const at = this.offset(line - 1) + Math.min(col - 1, this.lines[line - 1].length);
    if (focus) this.ta.focus({ preventScroll: true });
    this.ta.setSelectionRange(at, at + len);
    this.reveal(line, col); this.moved();
  }
  reveal(line, col = 1) {
    const go = () => {
      const s = this.scroll, y = (line - 1) * LH, x = col * charW();
      if (y < s.scrollTop + LH || y > s.scrollTop + s.clientHeight - 3 * LH) s.scrollTop = Math.max(0, y - s.clientHeight / 2.5);
      if (x < s.scrollLeft || x > s.scrollLeft + s.clientWidth - this.gw - 40) s.scrollLeft = Math.max(0, x - s.clientWidth / 2);
    };
    if (this.scroll.clientHeight) go(); else requestAnimationFrame(go);
  }

  // ── keys ──
  insert(text) { document.execCommand('insertText', false, text); }     // goes through the text box, so Ctrl+Z undoes it
  unit() {
    for (const l of this.lines.slice(0, 400)) { if (l[0] === '\t') return '\t'; const m = /^( {2,8})\S/.exec(l); if (m) return m[1].length % 4 === 0 ? '    ' : '  '; }
    return this.lang === 'python' || this.lang === 'mql' ? '    ' : '  ';
  }
  rows(change) {                                                       // change whole lines, keeping them selected
    const [a] = this.place(this.ta.selectionStart); let [b, col] = this.place(this.ta.selectionEnd);
    if (b > a && col === 0) b--;
    const from = this.offset(a), to = this.offset(b) + this.lines[b].length, now = change(this.lines.slice(a, b + 1)).join('\n');
    const single = this.ta.selectionStart === this.ta.selectionEnd, back = this.lines[a].length - (this.ta.selectionStart - from);
    if (now === this.ta.value.slice(from, to)) return;
    this.ta.setSelectionRange(from, to); this.insert(now);
    if (single) { const at = Math.max(from, from + now.length - back); this.ta.setSelectionRange(at, at); } else this.ta.setSelectionRange(from, from + now.length);
    this.moved();
  }
  comment() {
    const info = Highlight.info(this.lang), mark = info.line, pair = info.block;
    if (!mark && !pair) return;
    this.rows((ls) => {
      const full = ls.filter((l) => l.trim());
      if (mark) {
        const on = full.length && full.every((l) => l.trimStart().startsWith(mark)), pad = Math.min(...full.map((l) => /^\s*/.exec(l)[0].length));
        return ls.map((l) => (!l.trim() ? l : on ? l.replace(new RegExp(`^(\\s*)${mark.replace(/[/#-]/g, '\\$&')} ?`), '$1') : `${l.slice(0, pad)}${mark} ${l.slice(pad)}`));
      }
      const [x, y] = pair.map((s) => s.trim()), one = ls.join('\n').trim();
      if (one.startsWith(x) && one.endsWith(y)) return ls.join('\n').replace(x, '').replace(/^(\s*) /, '$1').replace(new RegExp(` ?${y.replace(/[*/]/g, '\\$&')}(\\s*)$`), '$1').split('\n');
      return `${/^\s*/.exec(ls[0])[0]}${pair[0]}${ls.join('\n').trimStart()}${pair[1]}`.split('\n');
    });
  }
  moveLines(by) {
    const [a] = this.place(this.ta.selectionStart); let [b, c] = this.place(this.ta.selectionEnd); if (b > a && c === 0) b--;
    if (a + by < 0 || b + by >= this.lines.length) return;
    const part = this.lines.slice(a, b + 1), from = by < 0 ? a - 1 : a, to = by < 0 ? b : b + 1;
    const all = by < 0 ? [...part, this.lines[a - 1]] : [this.lines[b + 1], ...part];
    const s = this.ta.selectionStart - this.offset(a), e = this.ta.selectionEnd - this.offset(a);
    this.ta.setSelectionRange(this.offset(from), this.offset(to) + this.lines[to].length); this.insert(all.join('\n'));
    const at = this.offset(a + by); this.ta.setSelectionRange(at + s, at + e); this.moved(); this.reveal(a + by + 1);
  }
  key(e) {
    const ta = this.ta, s = ta.selectionStart, t = ta.selectionEnd, v = ta.value, ctrl = e.ctrlKey && !e.altKey;
    const PAIRS = { '(': ')', '[': ']', '{': '}', '"': '"', "'": "'", '`': '`' };
    const done = () => { e.preventDefault(); e.stopPropagation(); };
    if (e.isComposing) return;
    if (e.key === 'Tab' && !e.ctrlKey && !e.altKey) {
      done(); const u = this.unit();
      if (e.shiftKey) this.rows((ls) => ls.map((l) => l.replace(new RegExp(`^(?:\t| {1,${u === '\t' ? 4 : u.length}})`), '')));
      else if (v.slice(s, t).includes('\n')) this.rows((ls) => ls.map((l) => (l ? u + l : l)));
      else this.insert(u === '\t' ? u : ' '.repeat(u.length - ((s - this.offset(this.place(s)[0])) % u.length)));
    } else if (e.key === 'Enter' && !e.ctrlKey && !e.altKey && !e.shiftKey) {
      done();
      const [l] = this.place(s), before = v.slice(this.offset(l), s), pad = /^[ \t]*/.exec(before)[0], opens = /[{([]\s*$/.test(before) || (this.lang === 'python' && /:\s*(#.*)?$/.test(before));
      const closes = opens && /^\s*[})\]]/.test(v.slice(t, t + 1));
      this.insert('\n' + pad + (opens ? this.unit() : '') + (closes ? '\n' + pad : ''));
      if (closes) ta.setSelectionRange(ta.selectionStart - pad.length - 1, ta.selectionStart - pad.length - 1);
      this.reveal(this.place(ta.selectionStart)[0] + 1);
    } else if (ctrl && e.key === '/') { done(); this.comment(); }
    else if (e.altKey && !e.ctrlKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) { done(); this.moveLines(e.key === 'ArrowUp' ? -1 : 1); }
    else if (ctrl && e.shiftKey && e.key.toLowerCase() === 'k') { done(); this.rowsGone(); }
    else if (ctrl && !e.shiftKey && e.key.toLowerCase() === 'f') { done(); this.openFind(false); }
    else if (ctrl && e.key.toLowerCase() === 'h') { done(); this.openFind(true); }
    else if (e.key === 'F3') { done(); if (this.find) this.step(e.shiftKey ? -1 : 1); else this.openFind(false); }
    else if (e.key === 'Escape' && this.findBox) { done(); this.closeFind(); }
    else if (!e.ctrlKey && !e.altKey && !e.metaKey && this.lang !== 'text' && this.lang !== 'markdown') {
      const next = v[t] || '', prev = v[s - 1] || '';
      if (PAIRS[e.key] && s !== t && !v.slice(s, t).includes('\n')) { done(); const inside = v.slice(s, t); this.insert(e.key + inside + PAIRS[e.key]); ta.setSelectionRange(s + 1, s + 1 + inside.length); }
      else if (s === t && ')]}"\'`'.includes(e.key) && next === e.key) { done(); ta.setSelectionRange(s + 1, s + 1); this.moved(); }
      else if (s === t && PAIRS[e.key] && (!next || /[\s)\]},;:]/.test(next)) && !(/["'`]/.test(e.key) && /[\w"'`\\]/.test(prev))) { done(); this.insert(e.key + PAIRS[e.key]); ta.setSelectionRange(s + 1, s + 1); this.moved(); }
      else if (e.key === 'Backspace' && s === t && s && PAIRS[prev] === next && next) { done(); ta.setSelectionRange(s - 1, s + 1); document.execCommand('delete'); }
    }
  }
  rowsGone() {
    const [a] = this.place(this.ta.selectionStart), [b] = this.place(this.ta.selectionEnd), last = b === this.lines.length - 1;
    this.ta.setSelectionRange(last && a ? this.offset(a) - 1 : this.offset(a), this.offset(b) + this.lines[b].length + (last ? 0 : 1));
    document.execCommand('delete'); this.moved();
  }

  // ── find and replace ──
  openFind(replace) {
    const picked = this.ta.value.slice(this.ta.selectionStart, this.ta.selectionEnd);
    if (!this.findBox) {
      this.fi = el('input', { type: 'text', placeholder: 'Find', 'aria-label': 'Find', spellcheck: 'false', oninput: () => this.search(true) });
      this.ri = el('input', { type: 'text', placeholder: 'Replace', 'aria-label': 'Replace with', spellcheck: 'false' });
      this.count = el('span.fcount', { 'aria-live': 'polite' });
      this.case = el('button.tg', { type: 'button', title: 'Match case', 'aria-pressed': 'false', onclick: () => { this.case.setAttribute('aria-pressed', String(this.case.getAttribute('aria-pressed') !== 'true')); this.search(true); this.fi.focus(); } }, 'Aa');
      this.rrow = el('div.frow', null, this.ri, el('button.btn.small', { type: 'button', onclick: () => this.replaceOne() }, 'Replace'), el('button.btn.small', { type: 'button', onclick: () => this.replaceAll() }, 'All'));
      this.findBox = el('div.find', { role: 'search' }, el('div.frow', null, this.fi, this.case, this.count, iconButton('arrowup', 'Previous (Shift+Enter)', () => this.step(-1)), iconButton('arrowdown', 'Next (Enter)', () => this.step(1)), iconButton('close', 'Close (Esc)', () => this.closeFind())), this.rrow);
      this.findBox.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); this.closeFind(); }
        else if (e.key === 'Enter' || e.key === 'F3') { e.preventDefault(); if (e.target === this.ri) this.replaceOne(); else if (e.target === this.fi || e.key === 'F3') this.step(e.shiftKey ? -1 : 1); else e.target.click(); }
      });
      this.root.append(this.findBox);
    }
    this.rrow.hidden = !replace && !this.rrow.dataset.on; if (replace) this.rrow.dataset.on = '1';
    if (picked && !picked.includes('\n') && picked.length < 200) this.fi.value = picked;
    this.fi.focus(); this.fi.select(); this.search(true);
  }
  closeFind() { if (this.findBox) this.findBox.remove(); this.findBox = null; this.find = null; this.version++; this.draw(true); this.ta.focus({ preventScroll: true }); }
  search(jump) {
    if (!this.findBox) return;
    const q = this.fi.value, exact = this.case.getAttribute('aria-pressed') === 'true', hay = exact ? this.ta.value : this.ta.value.toLowerCase(), n = exact ? q : q.toLowerCase();
    const hits = [], byLine = new Map();
    if (n && hay.length === this.ta.value.length) for (let i = hay.indexOf(n); i !== -1 && hits.length < 20000; i = hay.indexOf(n, i + n.length)) { const l = this.place(i)[0]; if (!byLine.has(l)) byLine.set(l, []); byLine.get(l).push(hits.length); hits.push(i); }
    const near = this.ta.selectionStart; let at = hits.findIndex((h) => h >= near); if (at < 0) at = hits.length ? 0 : -1;
    this.find = { hits, byLine, len: n.length, at: jump || !this.find ? at : Math.min(this.find.at, hits.length - 1) };
    this.showHit(jump);
  }
  showHit(jump) {
    const f = this.find;
    this.count.textContent = !this.fi.value ? '' : f.hits.length ? `${f.at + 1} of ${f.hits.length}` : 'No results';
    this.count.classList.toggle('none', !!this.fi.value && !f.hits.length);
    if (jump && f.at >= 0) { const [l, c] = this.place(f.hits[f.at]); this.ta.setSelectionRange(f.hits[f.at], f.hits[f.at] + f.len); this.row = l; this.reveal(l + 1, c + 1); if (this.on.caret) this.on.caret(l + 1, c + 1, f.len); }
    this.version++; this.draw(true);
  }
  step(by) { const f = this.find; if (!f || !f.hits.length) return; f.at = (f.at + by + f.hits.length) % f.hits.length; this.showHit(true); }
  replaceOne() {
    const f = this.find; if (!f || f.at < 0) return;
    const at = f.hits[f.at];
    this.ta.focus({ preventScroll: true }); this.ta.setSelectionRange(at, at + f.len); this.insert(this.ri.value);
    this.ta.setSelectionRange(at + this.ri.value.length, at + this.ri.value.length); this.search(true); this.ri.focus();
  }
  replaceAll() {
    const f = this.find; if (!f || !f.hits.length) return;
    const v = this.ta.value; let out = '', at = 0;
    for (const h of f.hits) { out += v.slice(at, h) + this.ri.value; at = h + f.len; }
    out += v.slice(at);
    const n = f.hits.length;
    this.ta.focus({ preventScroll: true }); this.ta.setSelectionRange(0, v.length); this.insert(out); this.ta.setSelectionRange(0, 0);
    this.search(false); this.count.textContent = `${n} replaced`; this.ri.focus();
  }
  destroy() { if (this.frame) cancelAnimationFrame(this.frame); this.resizer.disconnect(); this.root.remove(); }
}

// put marks (found words, errors, brackets) over coloured pieces: [[class, text]] + [[from, to, mark]] -> [[class, text, mark]]
function cut(list, marks) {
  const out = []; let at = 0;
  for (const [c, t] of list) {
    const edges = new Set([0, t.length]);
    for (const [a, b] of marks) { if (a > at && a < at + t.length) edges.add(a - at); if (b > at && b < at + t.length) edges.add(b - at); }
    const e = [...edges].sort((x, y) => x - y);
    for (let i = 0; i + 1 < e.length; i++) out.push([c, t.slice(e[i], e[i + 1]), marks.filter(([a, b]) => a <= at + e[i] && b >= at + e[i + 1]).map((m) => m[2]).join(' ')]);
    at += t.length;
  }
  return out;
}
document.addEventListener('selectionchange', () => { const a = document.activeElement; if (a && a.classList.contains('ed-ta') && typeof Workbench !== 'undefined' && Workbench.current()) Workbench.current().moved(); });

// ── what is different between two texts (Myers' way, on lines) ──
// -> [[kind, oldLine, newLine], ...] with kind ' ', '-' or '+', line numbers from 0
function diffLines(a, b) {
  const ids = new Map(), id = (s) => { let n = ids.get(s); if (n === undefined) { n = ids.size; ids.set(s, n); } return n; };
  const A = a.map(id), B = b.map(id), out = [];
  let s = 0, ea = A.length, eb = B.length;
  while (s < ea && s < eb && A[s] === B[s]) out.push([' ', s, s++]);
  while (ea > s && eb > s && A[ea - 1] === B[eb - 1]) { ea--; eb--; }
  const N = ea - s, M = eb - s, MAX = Math.min(N + M, 1500), trace = [];
  let found = -1;
  if (N && M) {
    const V = new Int32Array(2 * MAX + 3); const O = MAX + 1;
    search: for (let d = 0; d <= MAX; d++) {
      trace.push(V.slice(O - d - 1, O + d + 2));
      for (let k = -d; k <= d; k += 2) {
        let x = k === -d || (k !== d && V[O + k - 1] < V[O + k + 1]) ? V[O + k + 1] : V[O + k - 1] + 1, y = x - k;
        while (x < N && y < M && A[s + x] === B[s + y]) { x++; y++; }
        V[O + k] = x;
        if (x >= N && y >= M) { found = d; break search; }
      }
    }
  }
  if (found < 0) {                                       // nothing in common, or far too different to follow line by line
    for (let i = s; i < ea; i++) out.push(['-', i, -1]);
    for (let i = s; i < eb; i++) out.push(['+', -1, i]);
  } else {
    const mid = []; let x = N, y = M;
    for (let d = found; d > 0; d--) {
      const V = trace[d], at = (k) => V[k + d + 1], k = x - y, up = k === -d || (k !== d && at(k - 1) < at(k + 1)), pk = up ? k + 1 : k - 1, px = at(pk), py = px - pk;
      while (x > px && y > py) { x--; y--; mid.push([' ', s + x, s + y]); }
      if (up) { y--; mid.push(['+', -1, s + y]); } else { x--; mid.push(['-', s + x, -1]); }
    }
    while (x > 0 && y > 0) { x--; y--; mid.push([' ', s + x, s + y]); }
    for (let i = mid.length - 1; i >= 0; i--) out.push(mid[i]);
  }
  for (let i = 0; ea + i < A.length; i++) out.push([' ', ea + i, eb + i]);
  return out;
}
if (typeof module !== 'undefined') module.exports = { diffLines, cut };
