"""Angelic's own browser: a real Microsoft Edge (WebView2) window with its own profile, driven directly.

Not your own browser: a dedicated window titled "Angelic's Browser" with back / forward /
reload / address bar, its own sign-ins and cookies (data/browser), and downloads saved to
Downloads\\Angelic. Angelic controls it through the Chrome DevTools Protocol built into WebView2, so its clicks
and typing are real mouse and keyboard events inside the page - the same way the big AI browsers work.
Those calls stay inside this program: no debugging port is opened, so no other program can steer it through one.

The window runs on its own UI thread; every call from Angelic is marshalled onto that thread.
"""
from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import re
import threading
import time
from pathlib import Path

from .config import DATA

log = logging.getLogger("angelic.browser")
PROFILE = DATA / "browser"
DOWNLOADS = Path(os.path.expanduser("~")) / "Downloads" / "Angelic"
HOME = "https://www.google.com/"
# a page behind another window normally stops painting; Angelic must be able to work there while you use something else
AWAKE = ("--disable-features=CalculateNativeWinOcclusion --disable-backgrounding-occluded-windows "
         "--disable-renderer-backgrounding --disable-background-timer-throttling")
PLAYER = DATA / "song_player"        # the profile of the hidden one that plays his songs (signed in nowhere)
SLEEP_AFTER = 180                    # seconds hidden and unused before the browser's page sleeps


def _rt_sleep(seconds: float):
    """A pause that ends early when the user stops the task (plain sleep outside a tool call)."""
    from .core import runtime
    runtime.sleep(seconds)


MARK_JS = r"""
((prefix, limit) => {
  prefix = prefix || ''; limit = limit || 160;
  document.querySelectorAll('[data-angelic-id]').forEach(e => e.removeAttribute('data-angelic-id'));
  const els = document.querySelectorAll('a,button,input,textarea,select,summary,[role=button],[role=link],' +
    '[role=tab],[role=menuitem],[role=option],[role=checkbox],[role=combobox],[role=searchbox],[onclick],' +
    '[contenteditable=true],[tabindex]:not([tabindex="-1"])');
  const out = []; let n = 0;
  for (const el of els) {
    const r = el.getBoundingClientRect();
    if (r.width < 3 || r.height < 3 || r.bottom < -innerHeight || r.top > innerHeight * 2.5) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || st.opacity === '0') continue;
    n += 1; el.setAttribute('data-angelic-id', prefix + n);
    let label = (el.getAttribute('aria-label') || el.innerText || el.value || el.getAttribute('placeholder') ||
                 el.getAttribute('title') || el.getAttribute('alt') || el.getAttribute('name') || '')
                 .trim().replace(/\s+/g, ' ').slice(0, 70);
    if (el.tagName === 'SELECT') {
      const o = el.selectedOptions && el.selectedOptions[0], named = el.getAttribute('aria-label') || (el.labels && el.labels[0] && el.labels[0].innerText) || el.name || '';
      label = (named.trim().replace(/\s+/g, ' ').slice(0, 50) + ' = ' + (o ? o.text.trim().slice(0, 50) : '(nothing chosen)')).trim();
    }
    if (!label && el.tagName === 'A') label = (el.getAttribute('href') || '').slice(0, 70);
    const type = el.getAttribute('type');
    const where = r.top > innerHeight ? ' (below)' : r.bottom < 0 ? ' (above)' : '';
    out.push(`[${prefix}${n}] ${el.tagName.toLowerCase()}${type ? '(' + type + ')' : ''} ${label}${where}`);
    if (n >= limit) break;
  }
  // how "visual" the page is: big canvases/videos/images and little text mean Angelic should look, not read
  let visual = 0;
  for (const m of document.querySelectorAll('canvas,video,img,svg,iframe')) {
    const r = m.getBoundingClientRect();
    const w = Math.max(0, Math.min(r.right, innerWidth) - Math.max(r.left, 0));
    const h = Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
    if (m.tagName !== 'IMG' || w * h > 40000) visual += w * h;
  }
  return {title: document.title, url: location.href, items: out,
          visual: Math.min(1, visual / (innerWidth * innerHeight || 1)),
          text: (document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n')};
})
"""

FIND_JS = r"""
((target, noscroll) => {
  let el = null;
  if (/^(f\d+-)?\d+$/.test(target)) el = document.querySelector(`[data-angelic-id="${target}"]`);
  if (!el) {
    const want = target.toLowerCase();
    const all = [...document.querySelectorAll('a,button,input,textarea,select,summary,label,[role],[onclick],' +
                                               '[contenteditable=true],h1,h2,h3,span,div,li,td')];
    const one = (t) => {
      t = (t || '').trim().toLowerCase().replace(/\s+/g, ' ');
      if (!t) return 0;
      if (t === want) return 3;
      if (t.startsWith(want)) return 2;
      return t.includes(want) && t.length < want.length * 4 ? 1 : 0;
    };
    const score = (e) => {
      // a box keeps its name (label / placeholder) even after text is typed into it
      const lab = e.labels && e.labels[0] ? e.labels[0].innerText : '';
      return Math.max(one(e.getAttribute('aria-label')), one(e.getAttribute('placeholder')),
                      one(e.getAttribute('title')), one(lab), one(e.innerText), one(e.value),
                      one(e.getAttribute('alt')));
    };
    let best = 0;
    for (const e of all) {
      const r = e.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue;
      const s = score(e); if (s > best) { best = s; el = e; }
    }
  }
  if (!el) return null;
  if (!noscroll) el.scrollIntoView({block: 'center', inline: 'center'});
  const r = el.getBoundingClientRect();
  const tag = el.tagName.toLowerCase();
  if (tag === 'input' || tag === 'textarea' || el.isContentEditable) { el.focus(); if (el.select) el.select(); }
  window.__angelicLast = el;
  return {x: r.left + r.width / 2, y: r.top + r.height / 2, tag, href: location.href,
          vw: innerWidth, vh: innerHeight,
          editable: tag === 'input' || tag === 'textarea' || el.isContentEditable,
          select: tag === 'select'};
})
"""

# What has the keyboard focus, or lies under a point, and what sending from there would mean: the box or button, its form,
# what is written in it. {frame, left, top} when it is inside an embedded frame.
WHO_JS = r"""
((how, x, y) => {
  let el = how === 'at' ? document.elementFromPoint(x, y) : document.activeElement;
  for (let i = 0; el && el.shadowRoot && i < 9; i++) {
    const inner = how === 'at' ? el.shadowRoot.elementFromPoint(x, y) : el.shadowRoot.activeElement;
    if (!inner || inner === el) break;
    el = inner;
  }
  if (!el || el === document.body || el === document.documentElement) return null;
  if (/^I?FRAME$/.test(el.tagName)) {
    const r = el.getBoundingClientRect();
    return {frame: el.src || '', left: r.left + el.clientLeft, top: r.top + el.clientTop};
  }
  const isBox = e => e.isContentEditable || e.tagName === 'TEXTAREA' ||
    (e.tagName === 'INPUT' && !/^(button|submit|checkbox|radio|file|image|reset|range|color|hidden)$/.test(e.type));
  const says = e => !e ? '' : (e.getAttribute('aria-label') || e.innerText || (/^(submit|button|image)$/.test(e.type) ? e.value || e.alt : '') ||
    e.title || e.getAttribute('data-tooltip') || '').trim().replace(/\s+/g, ' ').slice(0, 90);
  const name = e => [e.placeholder, e.getAttribute('aria-placeholder'), e.getAttribute('data-placeholder'), e.getAttribute('aria-label'),
    e.labels && e.labels[0] && e.labels[0].innerText, e.name, e.id].filter(Boolean).join(' | ').slice(0, 240);
  const typed = isBox(el);
  if (typed) while (el.isContentEditable && el.parentElement && el.parentElement.isContentEditable) el = el.parentElement;
  else el = el.closest('button,a,[role=button],[role=menuitem],[role=link],input,summary,label') || el;
  const f = el.form || el.closest('form,[role=form],[role=search],[role=dialog],dialog');
  const shown = e => { const r = e.getBoundingClientRect(); return r.width > 2 && r.height > 2; };
  const all = [...(f || document).querySelectorAll('input,textarea,[contenteditable=true],[contenteditable=""]')].filter(shown);
  const boxes = all.filter(isBox), texts = boxes.filter(e => e.tagName !== 'INPUT');
  const val = e => ((e.value === undefined ? e.innerText : e.value) || '').trim();
  const send = f && [...f.querySelectorAll('button,input[type=submit],input[type=image]')].find(b => b.type === 'submit' && shown(b));
  const about = f ? [f.getAttribute('role'), f.id, f.getAttribute('name'), f.getAttribute('action'), f.getAttribute('aria-label')].filter(Boolean).join(' ') : '';
  let text = typed ? '' : says(el);
  if (!typed && text.length < 3) {
    const icon = [el, ...el.querySelectorAll('*')].slice(0, 6).map(e => [e.getAttribute('class'), e.id, e.getAttribute('data-testid'),
      e.getAttribute('data-icon'), e.getAttribute('name')].filter(Boolean).join(' ')).join(' ');
    if (/(^|[\s_-])send([\s_-]|$)/i.test(icon)) text = 'Send';
  }
  const href = el.tagName === 'A' ? el.getAttribute('href') || '' : '';
  return {typed, text, link: !!href && !/^(#|javascript:)/i.test(href), label: typed ? name(el) : '', kind: (el.type || el.getAttribute('role') || '') + '',
    multi: typed && el.tagName !== 'INPUT', area: el.tagName === 'TEXTAREA', written: (typed && val(el) || (f ? boxes.filter(e => e.type !== 'password') : texts).map(val).find(Boolean) || '').slice(0, 200),
    form: f ? {dialog: /dialog/i.test(f.tagName + f.getAttribute('role')), get: f.tagName === 'FORM' && f.method === 'get', about: about.slice(0, 200),
      search: f.getAttribute('role') === 'search' || boxes.some(e => e.type === 'search' || e.getAttribute('role') === 'searchbox'),
      secret: boxes.some(e => e.type === 'password'), boxes: boxes.length, texts: texts.length,
      files: [...f.querySelectorAll('input[type=file]')].some(e => e.files.length), button: says(send)} : null,
    host: location.host, title: document.title.slice(0, 60)};
})
"""

# a box Angelic never types in: passwords, cards, codes
SECRET_JS = """((el) => { if (!el) return false; const t = (el.type || '').toLowerCase();
  const a = [el.autocomplete, el.name, el.id, el.placeholder, el.getAttribute && el.getAttribute('aria-label')].join(' ');
  return t === 'password' || /cc-number|cc-csc|cc-exp|one-time-code|cvv|cvc|\\botp\\b|card.?number|security.?code/i.test(a); })"""

# One document (the page or a frame): its size, the frames in it, and what is drawn on it (canvas, video) instead of written.
FRAME_JS = r"""
(() => { const box = f => { const r = f.getBoundingClientRect(), k = f.offsetWidth ? r.width / f.offsetWidth : 1;
    return {x: r.left, y: r.top, w: r.width, h: r.height, k, left: f.clientLeft || 0, top: f.clientTop || 0, iw: f.clientWidth, ih: f.clientHeight}; };
  const seen = f => { const s = getComputedStyle(f); return s.display !== 'none' && s.visibility !== 'hidden' && +s.opacity > 0.05; };
  return {href: location.href, vw: innerWidth, vh: innerHeight,
    kids: [...document.querySelectorAll('iframe,frame')].map(f => ({src: f.src || '', ...box(f), shown: seen(f)})),
    drawn: [...document.querySelectorAll('canvas,video,object,embed')].filter(seen).map(f => ({tag: f.tagName.toLowerCase(), ...box(f)}))}; })()
"""
# frames that only hold adverts, trackers or invisible helpers: nothing in them is ever read, numbered or pressed
AD_FRAME = re.compile(r"doubleclick|googlesyndication|adservice|googleads|imasdk|amazon-adsystem|adnxs|criteo|taboola|outbrain|pubmatic|rubiconproject|"
                      r"/ads?[/?.]|safeframe|recaptcha/api2/aframe|google\.com/pagead|cookie-?sync|user-?sync", re.I)

# A board whose squares are only painted and whose pieces are elements lying on it (chess.com, lichess): the pieces give the exact grid away
PIECES_JS = r"""((n) => {
  let best = null;
  for (const e of [...document.querySelectorAll('*')].slice(0, 9000)) {
    if (e.children.length < 6 && !(e.shadowRoot && e.shadowRoot.children.length > 5)) continue;
    const r = e.getBoundingClientRect(); if (r.width < 140 || Math.abs(r.width - r.height) > r.width * 0.03) continue;
    const s = r.width / n, spots = new Set(); let off = 0;
    for (const p of [...e.children, ...(e.shadowRoot ? e.shadowRoot.children : [])]) {
      const q = p.getBoundingClientRect(); if (Math.abs(q.width - s) > s * 0.08 || Math.abs(q.height - s) > s * 0.08) continue;
      const c = (q.left + q.width / 2 - r.left) / s - 0.5, d = (q.top + q.height / 2 - r.top) / s - 0.5;
      if (Math.abs(c - Math.round(c)) < 0.1 && Math.abs(d - Math.round(d)) < 0.1 && c > -0.5 && d > -0.5 && c < n - 0.5 && d < n - 0.5) spots.add(Math.round(d) * n + Math.round(c)); else off++;
    }
    if (spots.size >= 4 && off < 3 && (!best || spots.size > best.n)) best = {n: spots.size, e};
  }
  if (!best) return null;
  let r = best.e.getBoundingClientRect();
  if (r.top < 0 || r.left < 0 || r.bottom > innerHeight || r.right > innerWidth) { best.e.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'}); r = best.e.getBoundingClientRect(); }
  const bar = y => { let e = document.elementFromPoint(r.left + r.width / 2, y); if (!e || best.e.contains(e) || e.contains(best.e)) return null;       // a bar of the page over the first or last row
    for (; e && e !== document.body; e = e.parentElement) if (/fixed|sticky/.test(getComputedStyle(e).position)) { const q = e.getBoundingClientRect(); return q.height < innerHeight * 0.45 ? q : null; } return null; };
  const low = bar(r.bottom - r.height / n / 2), high = bar(r.top + r.height / n / 2);
  if (low && !high) scrollBy({top: Math.min(r.top - 2, r.bottom - low.top + 4), behavior: 'instant'}); else if (high && !low) scrollBy({top: r.top - high.bottom - 4, behavior: 'instant'});
  if (low || high) r = best.e.getBoundingClientRect();
  window.__angelicCell = best.e;
  const w = r.width / n, h = r.height / n, cells = [];
  for (let i = 0; i < n * n; i++) cells.push({x: r.left + (i % n + 0.5) * w, y: r.top + (Math.floor(i / n) + 0.5) * h, text: '', names: [], raw: ''});
  return {rows: n, cols: n, w, h, cells, vw: innerWidth, vh: innerHeight};
})"""

# Boards: elements of one size lying in rows and columns, whatever they are made of (buttons, divs, table cells, SVG squares,
# shadow roots), and what lies in each cell. A board drawn as one picture is found by `_board_in_picture` instead.
BOARD_JS = r"""
((want) => {
  const all = [];
  const walk = root => { for (const e of root.querySelectorAll('*')) {
    if (all.length > 15000) return; all.push(e); if (e.shadowRoot) walk(e.shadowRoot); } };
  walk(document);
  const shown = e => !e.checkVisibility || e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true});
  const boxes = new Map(), kinds = new Map();
  for (const e of all) {
    if (/^__angelic/.test(e.id) || /^(SCRIPT|STYLE|HEAD|META|LINK|BR|OPTION)$/.test(e.tagName)) continue;
    const r = e.getBoundingClientRect(); if (r.width < 1 && r.height < 1) continue;
    boxes.set(e, r);
    if (r.width < 13 || r.height < 13 || r.width > r.height * 1.9 || r.height > r.width * 1.9) continue;
    const list = kinds.get(e.tagName) || kinds.set(e.tagName, []).get(e.tagName);
    let c = list.find(c => Math.abs(c.w - r.width) <= Math.max(3, c.w * 0.1) && Math.abs(c.h - r.height) <= Math.max(3, c.h * 0.1));
    if (!c) list.push(c = {w: r.width, h: r.height, els: []});
    if (c.els.length < 1500) c.els.push(e);
  }
  const lanes = (vals, gap) => { const s = [...vals].sort((a, b) => a - b), out = [];
    for (const v of s) if (!out.length || v - out[out.length - 1] > gap) out.push(v); return out; };
  const even = xs => { let lo = 1e9, hi = 0;
    for (let i = 1; i < xs.length; i++) { const d = xs[i] - xs[i - 1]; lo = Math.min(lo, d); hi = Math.max(hi, d); }
    return hi <= lo * 1.4 + 2; };
  let grids = [];
  for (const list of kinds.values()) for (const c of list) {
    if (c.els.length < 9) continue;
    const set = new Set(c.els);
    const mid = c.els.filter(e => { for (let p = e.parentElement; p; p = p.parentElement) if (set.has(p)) return false; return true; })
      .map(e => { const r = boxes.get(e); return {e, x: r.left + r.width / 2, y: r.top + r.height / 2, g: 0}; });
    // neighbours belong together: two boards on a page are two boards
    let n = 0;
    for (const m of mid) { if (m.g) continue; n++; const todo = [m]; m.g = n;
      while (todo.length) { const a = todo.pop();
        for (const b of mid) if (!b.g && ((Math.abs(a.x - b.x) < c.w * 1.6 && Math.abs(a.y - b.y) < c.h * 0.35) ||
          (Math.abs(a.y - b.y) < c.h * 1.6 && Math.abs(a.x - b.x) < c.w * 0.35))) { b.g = n; todo.push(b); } } }
    for (let g = 1; g <= n; g++) {
      const m = mid.filter(a => a.g === g); if (m.length < 9) continue;
      const xs = lanes(m.map(a => a.x), c.w * 0.5), ys = lanes(m.map(a => a.y), c.h * 0.5), R = ys.length, C = xs.length;
      if (R < 3 || C < 3 || (want.rows && (R !== want.rows || C !== want.cols)) || !even(xs) || !even(ys)) continue;
      const at = new Array(R * C).fill(null); let holes = R * C;
      for (const a of m) { const i = ys.findLastIndex(y => a.y >= y - 1) * C + xs.findLastIndex(x => a.x >= x - 1);
        if (!at[i]) { at[i] = a; holes--; } }
      if (holes) continue;
      let live = 0;
      for (const a of at) if (/^(BUTTON|TD|INPUT)$/.test(a.e.tagName) || a.e.onclick || a.e.tabIndex >= 0 || getComputedStyle(a.e).cursor === 'pointer') live++;
      grids.push({R, C, at, w: c.w, h: c.h, live: live / at.length});
    }
  }
  // the same board seen twice (a cell and the box inside it): keep the outer one
  grids.sort((a, b) => b.w * b.h - a.w * a.h);
  grids = grids.filter((g, i) => !grids.slice(0, i).some(o => o.R === g.R && o.C === g.C &&
    Math.abs(o.at[0].x - g.at[0].x) < o.w * 0.4 && Math.abs(o.at[0].y - g.at[0].y) < o.h * 0.4));
  grids.sort((a, b) => (b.live > 0.5) - (a.live > 0.5) || b.w * b.h * b.R * b.C - a.w * a.h * a.R * a.C);
  const drawn = [...boxes].filter(([e, r]) => /^(CANVAS|svg|IMG|IFRAME)$/.test(e.tagName) && r.width > 100 && r.height > 100 && shown(e))
    .map(([e, r]) => ({tag: e.tagName, x: r.left, y: r.top, w: r.width, h: r.height}));
  const g = grids[0]; if (!g) return {drawn, vw: innerWidth, vh: innerHeight, href: location.href};
  window.__angelicCell = g.at[Math.floor(g.at.length / 2)].e;
  const x0 = g.at[0].x, y0 = g.at[0].y, dx = (g.at[g.C - 1].x - x0) / (g.C - 1), dy = (g.at[(g.R - 1) * g.C].y - y0) / (g.R - 1);
  const cells = g.at.map(a => ({x: a.x, y: a.y, text: '', names: new Set(), raw: '', disabled: !!a.e.disabled}));
  const own = new Map(g.at.map((a, i) => [a.e, i]));
  const split = s => String(s || '').replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase();
  const file = s => { s = String(s || '').slice(0, 300).replace(/[?#].*/, ''); return /^data:/.test(s) ? '' : s.split('/').pop().slice(0, 60); };
  for (const [e, r] of boxes) {
    let i = own.get(e);
    if (i === undefined) {
      if (r.width > dx * 1.4 || r.height > dy * 1.4) continue;
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2, c = Math.round((cx - x0) / dx), l = Math.round((cy - y0) / dy);
      if (c < 0 || l < 0 || c >= g.C || l >= g.R || Math.abs(cx - x0 - c * dx) > dx * 0.45 || Math.abs(cy - y0 - l * dy) > dy * 0.45) continue;
      i = l * g.C + c;
      if (!shown(e)) continue;
    }
    const cell = cells[i];
    let t = ''; for (const n of e.childNodes) if (n.nodeType === 3) t += n.textContent;
    if (e.tagName === 'INPUT' || e.tagName === 'TEXTAREA') t += e.value;
    t = t.trim(); if (t && shown(e)) cell.text = (cell.text + ' ' + t).trim().slice(0, 40);
    const cls = e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className;
    let bg = ''; if (r.width > 8) { const b = getComputedStyle(e).backgroundImage; if (b.startsWith('url')) bg = file(b.slice(4).replace(/^["']|["']?\)$/g, '')); }
    const says = [cls, e.getAttribute('aria-label'), e.getAttribute('alt'), e.getAttribute('title'), bg,
      file(e.getAttribute('src') || e.getAttribute('href') || e.getAttribute('xlink:href')),
      ...Object.entries(e.dataset || {}).filter(([k, v]) => k !== 'angelicId' && v.length < 25).map(([, v]) => v)].filter(Boolean).join(' ');
    if (cell.raw.length < 400) cell.raw += ' ' + says;
    for (const w of split(says).split(/[^a-z0-9\u2500-\u2bff]+/)) if (w && cell.names.size < 60) cell.names.add(w);
    for (const w of says.toLowerCase().split(/\s+/)) { const j = w.replace(/[-_]/g, ''); if (j && j.length < 14 && cell.names.size < 60) cell.names.add(j); }
  }
  return {rows: g.R, cols: g.C, w: dx, h: dy, live: g.live, vw: innerWidth, vh: innerHeight, href: location.href, drawn,
    cells: cells.map(c => ({...c, names: [...c.names]}))};
})
"""


# Runs inside every page and frame Angelic's browser opens: deals with the small interruptions a person would
# click away without thinking - cookie banners (privacy-friendly choice first), YouTube's "Skip ad" button
# (as soon as it's offered; unskippable ads play, muted, then the sound comes back), "still watching?" prompts.
AUTOPILOT_JS = r"""
(() => {
  if (window.__angelicPilot) return; window.__angelicPilot = true;
  const MODE = '%COOKIES%';  // reject | accept
  const REJECT = /^(reject all|reject|reject cookies|reject all cookies|decline|decline all|decline cookies|refuse|refuse all|deny|deny all|only necessary|necessary only|only necessary cookies|use necessary cookies only|allow necessary cookies only|only essential|essential only|essential cookies only|use essential cookies only|continue without accepting|no thanks|i do not accept)$/i;
  const ACCEPT = /^(accept all|accept|accept all cookies|accept cookies|allow all|allow all cookies|allow cookies|i agree|agree|agree and continue|i accept|got it|ok|okay|consent|yes, i agree|accept & continue|accept and continue)$/i;
  const BANNER = /cookie|consent|gdpr|privacy|cmp|onetrust|didomi|qc-cmp|truste|sp_message|cookiebot|usercentrics|osano|fc-consent|cc-window|eu-cookie/i;
  const label = el => (el.innerText || el.value || el.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ');
  const shown = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const inBanner = el => {
    if (/^consent\./.test(location.host) || /consent|privacy-?manager|cmp/i.test(location.pathname)) return true;
    for (let n = el, i = 0; n && i < 10; n = n.parentElement, i++) {
      const s = (n.id || '') + ' ' + (typeof n.className === 'string' ? n.className : '') + ' ' +
                ((n.getAttribute && (n.getAttribute('aria-label') || n.getAttribute('role'))) || '');
      if (BANNER.test(s)) return true;
      if (n.getAttribute && n.getAttribute('role') === 'dialog' && /cookie|consent/i.test(n.innerText || '')) return true;
    }
    return false;
  };
  let cookieDone = 0;
  function cookies() {
    if (cookieDone > 2) return;
    const btns = [...document.querySelectorAll('button,[role=button],input[type=button],input[type=submit],a')]
      .filter(b => shown(b) && label(b).length < 50 && inBanner(b));
    if (!btns.length) return;
    const pick = re => btns.find(b => re.test(label(b)));
    const b = MODE === 'accept' ? (pick(ACCEPT) || pick(REJECT)) : (pick(REJECT) || pick(ACCEPT));
    if (b) { b.click(); cookieDone++; console.log('[angelic] cookie banner: ' + label(b)); }
  }
  let mutedForAd = false;
  function youtube() {
    if (!/youtube\.com$/.test(location.host.replace(/^www\.|^m\./, ''))) return;
    const skip = document.querySelector('.ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern, ' +
                                        '.ytp-ad-skip-button-container button, button[id^="skip-button"]');
    if (skip && shown(skip)) skip.click();
    const v = document.querySelector('video');
    const ad = document.querySelector('.html5-video-player.ad-showing, .ad-showing');
    if (v && ad && !v.muted) { v.muted = true; mutedForAd = true; }
    if (v && !ad && mutedForAd) { v.muted = false; mutedForAd = false; }
    const still = [...document.querySelectorAll('yt-confirm-dialog-renderer button, tp-yt-paper-dialog button')]
      .find(b => shown(b) && /^(yes|continue watching)$/i.test(label(b)));
    if (still) still.click();
    const close = document.querySelector('.ytp-ad-overlay-close-button');
    if (close && shown(close)) close.click();
  }
  setInterval(() => { try { cookies(); youtube(); } catch (e) {} }, 700);
})();
"""


# Angelic's own mouse pointer: a glowing arrow drawn over the page that follows Angelic's (real) mouse moves,
# pulses on clicks and stays pressed while dragging, so you can watch exactly what Angelic is doing.
CURSOR_JS = r"""
(() => {
  if (window.top !== window || window.__angelicCursor) return; window.__angelicCursor = true;
  const make = () => {
    if (document.getElementById('__angelic_cursor')) return;
    const host = document.createElement('div'); host.id = '__angelic_cursor';
    host.style.cssText = 'position:fixed;left:0;top:0;width:0;height:0;z-index:2147483647;pointer-events:none';
    const root = host.attachShadow({mode: 'closed'});
    root.innerHTML = `<style>
      .c{position:fixed;left:0;top:0;transform:translate(-3px,-2px);transition:opacity .4s;opacity:0;
         filter:drop-shadow(0 0 4px rgba(76,201,255,.95)) drop-shadow(0 1px 2px rgba(0,0,0,.6))}
      .c.on{opacity:1} .c.down svg{transform:scale(.86)} svg{transition:transform .08s;transform-origin:3px 2px}
      .tag{position:absolute;left:18px;top:18px;font:600 10px/14px Segoe UI,Arial;color:#001018;background:#4cc9ff;
           padding:0 5px;border-radius:7px;white-space:nowrap}
      .ring{position:fixed;width:34px;height:34px;margin:-17px 0 0 -17px;border:2px solid #4cc9ff;border-radius:50%;
            animation:r .45s ease-out forwards}
      @keyframes r{from{transform:scale(.3);opacity:1}to{transform:scale(1.4);opacity:0}}</style>
      <div class="c"><svg width="22" height="26" viewBox="0 0 22 26"><path d="M3 2 L3 21 L8 16.5 L11.5 24 L15 22.4 L11.6 15.2 L18 15.2 Z"
        fill="#4cc9ff" stroke="#00121c" stroke-width="1.4" stroke-linejoin="round"/></svg><span class="tag">Angelic</span></div>`;
    (document.body || document.documentElement).appendChild(host);
    window.__jc = {root, c: root.querySelector('.c')};
  };
  // Only Angelic moves this arrow (Python calls __angelicPointer for each of its own moves); your mouse is ignored.
  let idle = null;
  window.__angelicPointer = (x, y, ms, state) => {
    make(); const j = window.__jc; if (!j) return;
    const first = !j.c.classList.contains('on');
    j.c.style.transition = first ? 'opacity .4s' : `opacity .4s, left ${ms || 0}ms ease-in-out, top ${ms || 0}ms ease-in-out`;
    j.c.style.left = x + 'px'; j.c.style.top = y + 'px'; j.c.classList.add('on');
    if (state === 'down') {
      j.c.classList.add('down');
      const r = document.createElement('div'); r.className = 'ring'; r.style.left = x + 'px'; r.style.top = y + 'px';
      j.root.appendChild(r); setTimeout(() => r.remove(), 500);
    } else if (state === 'up') j.c.classList.remove('down');
    clearTimeout(idle); idle = setTimeout(() => j.c.classList.remove('on'), 4000 + (ms || 0));
  };
})();
"""

# YouTube ignores script clicks on "Skip" (it checks the click is real), so Angelic finds the button with this and
# clicks it with a real mouse click inside its browser.
SKIP_PROBE_JS = r"""
(() => {
  if (!/(^|\.)youtube\.com$/.test(location.host)) return null;
  const s = document.querySelector('.ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern, ' +
                                   '.ytp-ad-skip-button-container button, button[id^="skip-button"]');
  if (!s) return null;
  const r = s.getBoundingClientRect(), st = getComputedStyle(s);
  if (r.width < 2 || r.height < 2 || st.visibility === 'hidden' || st.display === 'none' || +st.opacity === 0) return null;
  if (r.bottom < 0 || r.top > innerHeight) return null;
  return {x: r.left + r.width / 2, y: r.top + r.height / 2};
})()
"""


# shows or hides Angelic's own arrow and tells the size of the page
_POINTER_JS = ("(() => { const c = document.getElementById('__angelic_cursor'); if (c) c.style.display = %s; const v = window.visualViewport; "
               "return [innerWidth, innerHeight, v ? v.pageLeft : scrollX, v ? v.pageTop : scrollY]; })()")


class BrowserError(RuntimeError):
    pass


def _lattice(img, rows: int, cols: int, on_lines: bool = False) -> tuple[float, float, float, float] | None:
    """(middle of the first cell x, y, step across, step down) of a board with rows x cols cells in this picture; None: no board.
    First by its lines (ruled or chequered), then by equal shapes in rows and columns (holes, tiles)."""
    import numpy as np
    h, w = img.shape[:2]

    def lines(axis):
        """Where long straight lines or edges run across this direction."""
        share = (np.abs(np.diff(img, axis=axis)).max(axis=2) > 24).mean(axis=1 - axis)
        hot = np.nonzero(share > 0.3)[0]
        out: list = []
        for i in hot:                                    # both edges of a thick line are one line
            if out and i - out[-1][-1] <= 14:
                out[-1].append(int(i))
            else:
                out.append([int(i)])
        return [(a[0] + a[-1]) / 2 + 0.5 for a in out]

    def ruler(at, cells, size):
        """(first cell's middle, step) from the lines across one direction."""
        for n, first in ((cells, 0.0),) if on_lines else ((cells + 1, 0.5), (cells - 1, -0.5)):
            best = None
            for i, a in enumerate(at):
                for z in at[i + 1:]:
                    step = (z - a) / (n - 1)
                    if step < 12 or max(min(abs(a + step * j - p) for p in at) for j in range(n)) > max(2.5, step * 0.05):
                        continue
                    start = a + first * step
                    if start >= 0 and start + step * (cells - 1) <= size and (best is None or step > best[1]):
                        best = (start, step)
            if best:
                return best
        return None
    across, down = lines(1), lines(0)
    if len(across) <= 60 and len(down) <= 60:
        x, y = ruler(across, cols, w), ruler(down, rows, h)
        if x and y and 0.6 < x[1] / y[1] < 1.7:
            return x[0], y[0], x[1], y[1]
    if on_lines:
        return None
    try:
        import cv2
    except ImportError:
        return None
    edges = cv2.Canny(img.astype(np.uint8), 40, 110)
    shapes, _ = cv2.findContours(cv2.dilate(edges, np.ones((2, 2), np.uint8)), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes = [cv2.boundingRect(c) for c in shapes]
    boxes = [(x + bw / 2, y + bh / 2, bw, bh) for x, y, bw, bh in boxes if bw > 12 and bh > 12 and 0.6 < bw / bh < 1.7]
    for _, _, bw, bh in sorted(boxes, key=lambda q: -q[2] * q[3])[:400]:
        same = [q for q in boxes if abs(q[2] - bw) <= max(3, bw * 0.12) and abs(q[3] - bh) <= max(3, bh * 0.12)]
        if len(same) < rows * cols:
            continue
        got = []
        for axis, n, size in ((0, cols, bw), (1, rows, bh)):
            lanes: list = []
            for v in sorted(q[axis] for q in same):
                if not lanes or v - lanes[-1][-1] > size * 0.4:
                    lanes.append([v])
                else:
                    lanes[-1].append(v)
            mids = [float(np.mean(a)) for a in lanes if len(a) >= max(3, (rows if axis == 0 else cols) - 1)]
            steps = np.diff(mids)
            if len(mids) != n or steps.max() > steps.min() * 1.2 + 2:
                break
            got.append((mids[0], float(steps.mean())))
        if len(got) == 2:
            return got[0][0], got[1][0], got[0][1], got[1][1]
    return None


def _taskbar_button(hwnd: int, on: bool):
    """Give the window a taskbar button (its own window) or not (part of Angelic's panel). Windows only
    re-reads this while the window is hidden, so a visible window blinks off and on."""
    u = ctypes.windll.user32
    ex = u.GetWindowLongPtrW(ctypes.c_void_p(hwnd), -20)
    want = (ex | 0x40000) & ~0x80 if on else (ex & ~0x40000) | 0x80   # WS_EX_APPWINDOW / WS_EX_TOOLWINDOW
    if want == ex:
        return
    shown = u.IsWindowVisible(hwnd)
    if shown:
        u.ShowWindow(hwnd, 0)
    u.SetWindowLongPtrW(ctypes.c_void_p(hwnd), -20, ctypes.c_void_p(want))
    if shown:
        u.ShowWindow(hwnd, 4)


def _stop_flashing(hwnd: int):
    class FLASHWINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("hwnd", ctypes.c_void_p), ("dwFlags", ctypes.c_uint),
                    ("uCount", ctypes.c_uint), ("dwTimeout", ctypes.c_uint)]
    fi = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, 0, 0, 0)   # FLASHW_STOP
    ctypes.windll.user32.FlashWindowEx(ctypes.byref(fi))


class _Alive:
    """Stands in for the browser's own thread when it lives on the chat panel's UI thread."""

    def __init__(self, browser):
        self._b = browser

    def is_alive(self) -> bool:
        f = self._b.form
        try:
            return f is None or not f.IsDisposed
        except Exception:
            return False


class AngelicBrowser:
    """Thread-safe handle to Angelic's browser window. Created on first use."""

    def __init__(self, player: bool = False, signed_in: bool = False):
        self.player = player              # never shown: it only plays a page's sound (acemusic.py), then `close`
        self.signed_in = signed_in        # ... with the sign-ins of Angelic's own browser (a second window of the same one)
        self._ready = threading.Event()
        self._error: str | None = None
        self.form = self.view = self.core = None
        self.downloads: list[dict] = []
        self.docked = False               # inside Angelic's chat panel (see dock_to)
        self._cur: tuple[float, float] | None = None   # where Angelic's mouse is on the page
        self.frames: list = []            # live embedded frames (CoreWebView2Frame)
        self._frame_ids: dict[int, object] = {}
        self.last_visual, self.last_text_len = 0.0, 0
        self.last_board: tuple[int, int] | None = None   # rows and columns of the board on the page (cells are targets: r2c3)
        self._zoomed = False                             # the page was made smaller to show a whole board
        self.used, self.asleep = time.time(), False      # hidden and unused for a while: the page sleeps, its memory is freed
        try:
            from .config import load_config
            bcfg = load_config().get("browser", {}) or {}
        except Exception:
            bcfg = {}
        self.cookie_choice = str(bcfg.get("cookies", "reject")).lower()
        self.keystroke_limit = int(bcfg.get("type_keys_up_to", 400))  # longer text is pasted (faster)
        self._acted = 0.0                 # when Angelic last did something to the page himself
        self._dialogs: list[str] = []     # pop-up questions of pages that were answered for him, until he is told
        self._dialog_open = False
        host = HOST if HOST is not None and getattr(HOST, "ui_invoke", None) else None
        if host is not None:
            # Inside Angelic: the browser shares the chat panel's UI thread. Two windows glued together must
            # live on one thread - on separate threads they can wait on each other forever (a freeze).
            self._thread = _Alive(self)
            host.ui_invoke(lambda: self._ui_thread(hosted=True))
        else:
            self._thread = threading.Thread(target=self._ui_thread, name="angelic-browser", daemon=True)
            self._thread.start()
        if not self._ready.wait(40):
            raise BrowserError("the browser window didn't start in time")
        if self._error:
            raise BrowserError(self._error)
        threading.Thread(target=self._pilot, name="browser-pilot", daemon=True).start()

    def _pilot(self):
        """Background helper: skips YouTube ads the moment 'Skip' is offered (with a real click)."""
        last = 0.0
        while self._thread.is_alive():
            _rt_sleep(1.0)
            try:
                if not self.visible():
                    if not self.asleep and time.time() - self.used > SLEEP_AFTER:
                        self._sleep()
                    continue
                if self.asleep:
                    self._wake()
                self.used = time.time()
                hit = self.js(SKIP_PROBE_JS, 5)
                if hit and time.time() - last > 1.5:
                    self._mouse(hit["x"], hit["y"])
                    last = time.time()
                    log.info("skipped a YouTube ad")
            except Exception as e:
                log.debug("pilot: %s", e)

    def _sleep(self):
        """Nobody sees or uses the browser: let the page sleep and give its memory back. Sound and downloads keep it awake."""
        if any(d.get("state") == "downloading" for d in self.downloads):
            return

        def go():
            if self.core.IsDocumentPlayingAudio:
                return None
            from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel as Level
            self.view.Visible = False                    # (only a page that isn't shown may sleep)
            self.core.MemoryUsageTargetLevel = Level.Low
            return self.core.TrySuspendAsync()
        task = self._ui(go)
        if task is None:
            self.used = time.time()
            return
        self.asleep = True
        if not self._wait(task, 15):
            self._wake()
            self.used = time.time()
            return
        log.info("browser asleep (memory given back)")

    def _wake(self):
        if not self.asleep:
            return
        self.asleep = False

        def go():
            from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel as Level
            if self.core.IsSuspended:
                self.core.Resume()
            self.core.MemoryUsageTargetLevel = Level.Normal
            self.view.Visible = True
        self._ui(go)
        log.info("browser awake")

    # ── the window (runs on its own UI thread) ──
    def _ui_thread(self, hosted: bool = False):
        if not hosted:
            ctypes.windll.ole32.OleInitialize(None)  # WebView2 and WinForms need a single-threaded apartment
        try:
            import clr  # pythonnet: the same .NET runtime pywebview uses
            import webview
            lib = Path(webview.__file__).parent / "lib"
            clr.AddReference("System.Windows.Forms")
            clr.AddReference("System.Drawing")
            clr.AddReference(str(lib / "Microsoft.Web.WebView2.Core.dll"))
            clr.AddReference(str(lib / "Microsoft.Web.WebView2.WinForms.dll"))
            os.environ["PATH"] = str(lib / "runtimes" / "win-x64" / "native") + os.pathsep + os.environ["PATH"]
            from System import Uri
            from System.Drawing import Color, Font, FontStyle, Size
            from System.Threading import ApartmentState, Thread  # noqa: F401
            from System.Windows.Forms import (Application, BorderStyle, Button, DockStyle, FlatStyle, Form,
                                              FormStartPosition, FormWindowState, Keys, Label, Panel, TextBox)
            self._FWS = FormWindowState
            from System.Windows.Forms import FormBorderStyle
            self._FBS = FormBorderStyle
            from Microsoft.Web.WebView2.WinForms import CoreWebView2CreationProperties, WebView2

            shares = not self.player or self.signed_in
            profile = PROFILE if shares else PLAYER
            profile.mkdir(parents=True, exist_ok=True)
            DOWNLOADS.mkdir(parents=True, exist_ok=True)
            f = Form()
            f.Text = "Angelic's Browser"
            f.Size = Size(1180, 760)
            f.StartPosition = FormStartPosition.CenterScreen
            f.BackColor = Color.FromArgb(10, 14, 28)
            ico = Path(__file__).parent / "hud" / "web" / "angelic.ico"
            if ico.exists():
                from System.Drawing import Icon
                f.Icon = Icon(str(ico))

            bar = Panel()
            bar.Dock = DockStyle.Top
            bar.Height = 38
            bar.BackColor = Color.FromArgb(14, 20, 40)

            def button(text, x, handler, w=34):
                b = Button()
                b.Text = text
                b.FlatStyle = FlatStyle.Flat
                b.FlatAppearance.BorderSize = 0
                b.ForeColor = Color.FromArgb(150, 220, 255)
                b.BackColor = Color.FromArgb(22, 32, 60)
                b.Font = Font("Segoe UI Symbol", 11.0)
                b.SetBounds(x, 5, w, 28)
                b.Click += lambda s, e: handler()
                bar.Controls.Add(b)
                return b

            view = WebView2()
            view.Dock = DockStyle.Fill
            props = CoreWebView2CreationProperties()
            props.UserDataFolder = str(profile)
            if not shares:
                props.AdditionalBrowserArguments = "--autoplay-policy=no-user-gesture-required " + AWAKE
            else:                         # (the same for every window of this profile, or the second one can't start)
                props.AdditionalBrowserArguments = AWAKE
            view.CreationProperties = props
            view.DefaultBackgroundColor = Color.FromArgb(10, 14, 28)

            addr = TextBox()
            addr.Font = Font("Segoe UI", 10.5)
            addr.BackColor = Color.FromArgb(22, 32, 60)
            addr.ForeColor = Color.FromArgb(225, 238, 255)
            addr.BorderStyle = getattr(BorderStyle, "None")
            badge = Label()
            badge.Text = "\u25cf Angelic"
            badge.ForeColor = Color.FromArgb(76, 201, 255)
            badge.Font = Font("Segoe UI", 9.5, FontStyle.Bold)
            badge.AutoSize = True

            def nav(text):
                try:
                    self._navigate_now(text)
                except Exception as e:
                    log.warning("navigate failed: %s", e)

            button("\u2190", 6, lambda: view.CoreWebView2 and view.CoreWebView2.CanGoBack and view.CoreWebView2.GoBack())
            button("\u2192", 42, lambda: view.CoreWebView2 and view.CoreWebView2.CanGoForward and view.CoreWebView2.GoForward())
            button("\u21bb", 78, lambda: view.CoreWebView2 and view.CoreWebView2.Reload())
            button("\u2302", 114, lambda: nav(HOME))
            addr.SetBounds(156, 10, 900, 22)

            def on_key(s, e):
                if e.KeyCode == Keys.Enter:
                    e.SuppressKeyPress = True
                    nav(addr.Text)
            addr.KeyDown += on_key
            bar.Controls.Add(addr)
            bar.Controls.Add(badge)

            def dock_toggle():  # put it back inside the chat panel / pop it out into its own window
                def later():
                    try:
                        if HOST is None:
                            return
                        if self.docked:
                            HOST.undock("float")
                        else:
                            HOST.redock()
                    except Exception:
                        log.exception("dock toggle failed")
                threading.Thread(target=later, daemon=True).start()
            dock_btn = button("\u29c9", 0, dock_toggle)

            def layout(*_):
                w = bar.ClientSize.Width
                badge.Location = __import__("System.Drawing", fromlist=["Point"]).Point(w - 74, 11)
                dock_btn.Location = __import__("System.Drawing", fromlist=["Point"]).Point(w - 114, 4)
                addr.Width = max(120, w - 156 - 126)
            bar.Resize += layout
            f.Controls.Add(view)
            f.Controls.Add(bar)

            def closing(s, e):  # closing just hides it; Angelic keeps its tabs and sign-ins
                e.Cancel = True
                f.Hide()
            f.FormClosing += closing

            def on_init(s, e):
                if not e.IsSuccess:
                    self._error = f"WebView2 failed to start: {e.InitializationException}"
                    self._ready.set()
                    return
                core = view.CoreWebView2
                self.core = core
                try:
                    core.Profile.DefaultDownloadFolderPath = str(DOWNLOADS)
                except Exception:
                    pass
                core.Settings.IsStatusBarEnabled = True
                try:  # the autopilot runs in every page and frame from now on
                    core.AddScriptToExecuteOnDocumentCreatedAsync(
                        AUTOPILOT_JS.replace("%COOKIES%", self.cookie_choice))
                    core.AddScriptToExecuteOnDocumentCreatedAsync(CURSOR_JS)
                except Exception:
                    log.exception("browser autopilot unavailable")
                try:  # embedded frames (payment forms, players, chat widgets...): tracked so Angelic can see inside
                    def frame_created(s2, e2):
                        fr = e2.Frame
                        self.frames.append(fr)

                        def destroyed(s3, e3):
                            if fr in self.frames:
                                self.frames.remove(fr)
                        fr.Destroyed += destroyed
                        try:
                            fr.FrameCreated += frame_created   # frames inside frames
                        except Exception:
                            pass
                    core.FrameCreated += frame_created
                except Exception:
                    log.exception("frame tracking unavailable")
                core.SourceChanged += lambda s2, e2: setattr(addr, "Text", core.Source)
                core.DocumentTitleChanged += lambda s2, e2: setattr(f, "Text", f"{core.DocumentTitle} - Angelic's Browser")

                def new_window(s2, e2):  # open pop-ups / target=_blank in this same window
                    e2.Handled = True
                    core.Navigate(e2.Uri)
                core.NewWindowRequested += new_window

                def download(s2, e2):
                    op = e2.DownloadOperation
                    e2.Handled = True  # no download pop-up
                    item = {"url": str(op.Uri), "path": str(e2.ResultFilePath), "state": "downloading",
                            "started": time.time()}
                    self.downloads.append(item)

                    def changed(s3, e3):
                        item["state"] = str(op.State).lower()
                        item["path"] = str(op.ResultFilePath)
                    op.StateChanged += changed
                core.DownloadStarting += download
                try:  # alert / confirm / "leave this page?" boxes stop the whole page until they are answered
                    self._dialog_events = [core.GetDevToolsProtocolEventReceiver(f"Page.javascriptDialog{x}") for x in ("Opening", "Closed")]
                    self._dialog_events[0].DevToolsProtocolEventReceived += lambda s2, e2: self._dialog(json.loads(str(e2.ParameterObjectAsJson)))
                    self._dialog_events[1].DevToolsProtocolEventReceived += lambda s2, e2: setattr(self, "_dialog_open", False)
                    core.CallDevToolsProtocolMethodAsync("Page.enable", "{}")
                except Exception:
                    log.exception("pop-up questions of pages can't be answered")
                self._ready.set()

            view.CoreWebView2InitializationCompleted += on_init
            self.form, self.view, self.addr = f, view, addr
            self._Uri = Uri
            if self.player:
                # Edge loads no sound for a page that was never shown, so the player's window is "shown" beyond the edge of the screens:
                # nobody sees it, it has no taskbar button and it never takes the keyboard
                from System.Windows.Forms import SystemInformation
                f.ShowInTaskbar = False
                f.StartPosition = FormStartPosition.Manual
                f.FormBorderStyle = getattr(FormBorderStyle, "None")
                all_ = SystemInformation.VirtualScreen
                f.SetBounds(all_.Right + 3000, all_.Bottom + 3000, 900, 640)
                u, hwnd = ctypes.windll.user32, int(f.Handle.ToInt64())
                u.SetWindowLongW(ctypes.c_void_p(hwnd), -20, u.GetWindowLongW(ctypes.c_void_p(hwnd), -20) | 0x08000000 | 0x80)   # no focus, not in Alt+Tab
                u.ShowWindow(ctypes.c_void_p(hwnd), 4)
            if hosted:
                # living on the chat panel's own UI thread: create the window now, hidden until it's placed
                _ = f.Handle, view.Handle
                view.EnsureCoreWebView2Async(None)
                return
            if self.player:
                _ = f.Handle, view.Handle
                view.EnsureCoreWebView2Async(None)
                Application.Run()
                return
            f.Load += lambda s, e: view.EnsureCoreWebView2Async(None)
            Application.Run(f)
        except Exception as e:  # pragma: no cover - reported to the caller
            log.exception("browser thread failed")
            self._error = f"{type(e).__name__}: {e}"
            self._ready.set()

    def close(self):
        """The hidden player goes away, with its memory. (Angelic's own browser only hides.)"""
        if not self.player:
            return

        def go():
            self.view.Dispose()
            self.form.Dispose()
            if not isinstance(self._thread, _Alive):
                from System.Windows.Forms import Application
                Application.ExitThread()
        self._ui(go)

    # ── marshalling helpers ──
    def _ui(self, fn):
        """Run fn on the browser's UI thread and return its result."""
        from System import Action
        box: dict = {}

        def run():
            try:
                box["v"] = fn()
            except Exception as e:
                box["e"] = e
        if self.form.InvokeRequired:
            self.form.Invoke(Action(run))
        else:
            run()
        if "e" in box:
            raise box["e"]
        return box.get("v")

    @staticmethod
    def _wait(task, timeout: float = 30.0):
        from .core import runtime
        end = time.time() + timeout
        n = 0
        while not task.IsCompleted:
            if time.time() > end:
                raise BrowserError("the page took too long to respond")
            n += 1
            if n % 25 == 0:
                runtime.check()   # "stop" ends a long page wait at once
            time.sleep(0.004)
        if task.IsFaulted:
            raise BrowserError(str(task.Exception.InnerException.Message if task.Exception else "failed"))
        return task.Result if hasattr(task, "Result") else None

    def js(self, script: str, timeout: float = 30.0):
        self.used = time.time()
        self._wake()
        task = self._ui(lambda: self.core.ExecuteScriptAsync(script))
        raw = self._wait(task, timeout)
        return json.loads(str(raw)) if raw is not None else None

    def cdp(self, method: str, params: dict | None = None, timeout: float = 30.0, session: str = ""):
        """A DevTools call, made inside this program. session: a frame that lives in a process of its own (env/web_refs.py)."""
        self.used = time.time()
        if method.startswith("Input."):
            self._acted = self.used
        self._wake()
        asked = json.dumps(params or {})
        task = self._ui(lambda: self.core.CallDevToolsProtocolMethodForSessionAsync(session, method, asked) if session else
                        self.core.CallDevToolsProtocolMethodAsync(method, asked))
        raw = self._wait(task, timeout)
        return json.loads(str(raw)) if raw else {}

    def _dialog(self, d: dict):
        """A page put up an alert / confirm / prompt box (on the UI thread). What Angelic's own click or visit brought up is answered at
        once: OK to an alert and to leaving the page, Cancel to every question. Yours, when you use the browser by hand, stay for you."""
        self._dialog_open = True
        if time.time() - self._acted < 15:
            self._answer_dialog(d)
        else:
            self._dialog_waits = d

    def _answer_dialog(self, d: dict):
        yes = d.get("type") in ("alert", "beforeunload")
        self._dialog_open = False
        self._dialogs.append(f"[The page put up a box ({d.get('type')}): \"{str(d.get('message'))[:300]}\". I answered {'OK' if yes else 'Cancel'}.]")
        self.core.CallDevToolsProtocolMethodAsync("Page.handleJavaScriptDialog", json.dumps({"accept": yes}))

    def close_dialog(self):
        """A box that is still open from before would hold up everything Angelic is about to do."""
        if self._dialog_open:
            self._ui(lambda: self._dialog_open and self._answer_dialog(self._dialog_waits))

    def dialogs(self) -> str:
        """What pages asked in boxes since the last time, and what was answered ("" = nothing)."""
        said, self._dialogs = self._dialogs, []
        return "".join(x + "\n" for x in said[-5:])

    # ── window ──
    @property
    def hwnd(self) -> int:
        return int(self._ui(lambda: self.form.Handle.ToInt64()))

    def visible(self) -> bool:
        return bool(ctypes.windll.user32.IsWindowVisible(self.hwnd))

    def show(self, activate: bool = False):
        self.used = time.time()
        self._wake()
        # Normally the browser lives inside Angelic's chat panel (docked); the HUD places it there.
        if HOST is not None and HOST.dock_wanted():
            HOST.dock_browser(focus=activate)
            return
        if self.docked:
            self.float_window(show=False)

        def go():
            if not self.form.Visible:
                self.form.Show()
            if self.form.WindowState == self._FWS.Minimized:
                self.form.WindowState = self._FWS.Normal
            # Windows won't let a background program pull its window to the front, so it would open hidden
            # behind whatever you're using. Briefly making it "always on top" lifts it above everything.
            self.form.TopMost = True
            self.form.TopMost = False
            self.form.BringToFront()
            # (no form.Activate(): when Windows refuses, it just flashes the taskbar button orange)
        self._ui(go)
        if activate:
            self._force_foreground()

    def _force_foreground(self):
        """Give the browser the keyboard focus too (the usual Windows trick: join the foreground thread)."""
        try:
            u = ctypes.windll.user32
            hwnd = int(self._ui(lambda: self.form.Handle.ToInt64()))
            fg = u.GetForegroundWindow()
            cur = u.GetWindowThreadProcessId(fg, None)
            mine = ctypes.windll.kernel32.GetCurrentThreadId()
            u.AttachThreadInput(mine, cur, True)
            u.SetForegroundWindow(hwnd)
            u.AttachThreadInput(mine, cur, False)
            _stop_flashing(hwnd)
        except Exception as e:
            log.debug("couldn't focus the browser: %s", e)

    def hide(self):
        if self.docked and HOST is not None:
            HOST.undock("close")   # the chat panel shrinks back; the browser keeps its pages
            return
        self._ui(lambda: self.form.Hide())

    def dock_to(self, owner: int, x: int, y: int, w: int, h: int):
        """Sit inside Angelic's chat panel: no frame, no taskbar button, glued over the panel's browser area."""
        u = ctypes.windll.user32

        def go():
            hwnd = int(self.form.Handle.ToInt64())
            if not self.docked:
                self.form.FormBorderStyle = getattr(self._FBS, "None")
                # owned by the panel: stays above it and never hides behind it
                u.SetWindowLongPtrW(ctypes.c_void_p(hwnd), -8, ctypes.c_void_p(owner))
                _taskbar_button(hwnd, False)   # part of the panel now: no taskbar button of its own
                self.docked = True
            if self.form.WindowState != self._FWS.Normal:
                self.form.WindowState = self._FWS.Normal
            self.form.TopMost = True
            self.form.SetBounds(x, y, max(200, w), max(150, h))
            if not u.IsWindowVisible(hwnd):
                u.ShowWindow(hwnd, 4)   # show without taking the keyboard from the chat box
        self._ui(go)

    def hide_docked(self):
        if self.docked:
            ctypes.windll.user32.ShowWindow(self.hwnd, 0)

    def float_window(self, show: bool = True):
        """Pop out into its own normal window (resizable, own taskbar button)."""
        def go():
            hwnd = int(self.form.Handle.ToInt64())
            if self.docked:
                ctypes.windll.user32.SetWindowLongPtrW(ctypes.c_void_p(hwnd), -8, ctypes.c_void_p(0))
                _taskbar_button(hwnd, True)    # its own window again: its own taskbar button
                self.form.FormBorderStyle = self._FBS.Sizable
                self.form.TopMost = False
                self.docked = False
                from System.Windows.Forms import Screen
                wa = Screen.PrimaryScreen.WorkingArea
                w, h = min(1180, wa.Width - 40), min(760, wa.Height - 20)
                self.form.SetBounds(wa.X + (wa.Width - w) // 2, wa.Y + (wa.Height - h) // 2, w, h)
            if show:
                self.form.Show()
                self.form.TopMost = True
                self.form.TopMost = False
            else:
                ctypes.windll.user32.ShowWindow(hwnd, 0)
        self._ui(go)
        if show:
            self._force_foreground()

    # ── navigation ──
    @staticmethod
    def to_url(text: str) -> str:
        from urllib.parse import quote_plus
        t = (text or "").strip()
        if t.lower().startswith(("http://", "https://", "file:", "about:", "edge:")):
            return t
        if re.match(r"(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(/|$)", t, re.I):      # a site running on this laptop
            return "http://" + t
        if re.match(r"[A-Za-z]:[\\/]", t):
            return Path(t).as_uri()
        if "." in t and " " not in t:
            return "https://" + t
        return "https://www.google.com/search?q=" + quote_plus(t)

    def _navigate_now(self, text: str):
        self.core.Navigate(self.to_url(text))

    def wait_loaded(self, timeout: float = 25.0):
        end = time.time() + timeout
        _rt_sleep(0.4)
        while time.time() < end:
            try:
                if self.js("document.readyState", 5) == "complete":
                    break
            except BrowserError:
                pass
            _rt_sleep(0.3)
        _rt_sleep(0.6)  # let scripts draw the page

    def open(self, text: str):
        self.used = self._acted = time.time()
        self._wake()
        if not self.player:
            self.show()
        self._ui(lambda: self._navigate_now(text))
        self.wait_loaded()

    def back(self):
        self._acted = time.time()
        self._ui(lambda: self.core.CanGoBack and self.core.GoBack())
        self.wait_loaded()

    def forward(self):
        self._acted = time.time()
        self._ui(lambda: self.core.CanGoForward and self.core.GoForward())
        self.wait_loaded()

    def reload(self):
        self._acted = time.time()
        self._ui(lambda: self.core.Reload())
        self.wait_loaded()

    # ── reading ──
    def _frame_js(self, fr, script: str, timeout: float = 8.0):
        """Run a script inside one embedded frame (its own document)."""
        task = self._ui(lambda: fr.ExecuteScriptAsync(script))
        raw = self._wait(task, timeout)
        return json.loads(str(raw)) if raw is not None else None

    def _ctx_js(self, fr, script: str, timeout: float = 10.0):
        return self.js(script, timeout) if fr is None else self._frame_js(fr, script, timeout)

    def _live_frames(self) -> list:
        out = []
        for fr in list(self.frames):
            try:
                if not self._ui(lambda: bool(fr.IsDestroyed())):
                    out.append(fr)
            except Exception:
                pass
        return out

    def read(self, max_chars: int = 6000) -> str:
        info = self.js(f"({MARK_JS})('', 120)") or {}
        text = (info.get("text") or "").strip()
        if len(text) > max_chars:
            text = text[:max_chars] + f"\n... [{len(text) - max_chars} more characters: use read with more=true]"
        self.last_visual = float(info.get("visual") or 0)
        self.last_text_len = len(text)
        out = (f"Page: {info.get('title')}\nURL: {info.get('url')}\n\nText:\n{text}\n\n"
               f"Clickable / typeable elements (use the number as target):\n" + "\n".join(info.get("items") or []))
        # what's inside embedded frames (payment boxes, players, comment/chat widgets, consent pop-ups...)
        self._frame_ids = {}
        extra, budget = [], max(1500, max_chars // 3)
        for i, fr in enumerate(self._live_frames()[:8], 1):
            try:
                fi = self._frame_js(fr, f"({MARK_JS})('f{i}-', 60)", 5) or {}
            except Exception:
                continue
            if AD_FRAME.search(fi.get("url") or ""):
                continue
            ftext = (fi.get("text") or "").strip()
            items = fi.get("items") or []
            if not ftext and not items:
                continue
            self._frame_ids[i] = fr
            if len(ftext) > budget:
                ftext = ftext[:budget] + " ..."
            extra.append(f"\n--- Inside embedded frame f{i} ({(fi.get('url') or '')[:90]}) ---\n{ftext}\n"
                         + "\n".join(items))
        return out + ("\n" + "\n".join(extra) if extra else "") + self._drawn_note()

    def _drawn_note(self) -> str:
        """Tells a model that only reads that part of this page is drawn, and where."""
        if self.last_visual < 0.25:
            return ""
        try:
            big = [d for d in self.surfaces() if d["w"] * d["h"] > 0.12 * self._size[0] * self._size[1]]
        except Exception as e:
            log.debug("surfaces: %s", e)
            return ""
        if not big:
            return ""
        d, (vw, vh) = next((d for d in big if d["tag"] == "canvas"), big[0]), self._size
        return (f"\n\nThe page is mostly a drawn area ({d['tag']}{' in frame f%d' % d['frame'] if d['frame'] else ''}) at {1000 * d['x'] / vw:.0f}-"
                f"{1000 * (d['x'] + d['w']) / vw:.0f} across, {1000 * d['y'] / vh:.0f}-{1000 * (d['y'] + d['h']) / vh:.0f} down (0-1000). What is in it "
                "can't be read as text: `look` shows it.")

    def to_page(self, x, y) -> tuple[float, float]:
        """A position as the models give it (0-1000 across and down the visible page) in page pixels."""
        x, y = float(x), float(y)
        if not (0 <= x <= 1000 and 0 <= y <= 1000):
            raise BrowserError(f"({x:g}, {y:g}) is off the page: positions go from 0 to 1000 in both directions")
        vw, vh = self.js("[innerWidth, innerHeight]") or [1200, 800]
        return x * vw / 1000, y * vh / 1000

    def from_page(self, x: float, y: float) -> tuple[int, int]:
        """Page pixels as the models know them (0-1000)."""
        vw, vh = self.js("[innerWidth, innerHeight]") or [1200, 800]
        return round(1000 * x / vw), round(1000 * y / vh)

    def screenshot(self, scale: float = 1.0, quality: int = 80, marks: bool = False, pointer: bool = True) -> bytes:
        """A picture of what's visible.
        marks=True puts each clickable element's number on it in a small yellow tag (like the numbers in read).
        pointer=False leaves Angelic's own arrow out: it isn't something the page did."""
        if marks:
            self.js(f"({MARK_JS})('', 120)")
            self.js(r"""(() => {
              const box = document.createElement('div'); box.id = '__angelic_marks';
              box.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647';
              for (const el of document.querySelectorAll('[data-angelic-id]')) {
                const r = el.getBoundingClientRect();
                if (r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) continue;
                const t = document.createElement('div'); t.textContent = el.getAttribute('data-angelic-id');
                t.style.cssText = `position:fixed;left:${Math.max(0, r.left - 2)}px;top:${Math.max(0, r.top - 2)}px;` +
                  'background:#ffd400;color:#000;font:bold 11px/13px Arial;padding:0 2px;border:1px solid #000;' +
                  'border-radius:3px;opacity:.92';
                box.appendChild(t);
              }
              for (const [n, x, y] of %s) {
                const t = document.createElement('div'); t.textContent = n;
                t.style.cssText = `position:fixed;left:${x}px;top:${y}px;background:#ffd400;color:#000;font:bold 11px/13px Arial;` +
                  'padding:0 2px;border:1px solid #000;border-radius:3px;opacity:.92'; box.appendChild(t);
              }
              document.documentElement.appendChild(box);
            })()""" % json.dumps(self._frame_marks()))
        try:
            return self._shoot(None, scale, quality, pointer)
        finally:
            if marks:
                self.js("(() => { const b = document.getElementById('__angelic_marks'); if (b) b.remove(); })()")

    def _shoot(self, box, scale: float, quality: int, pointer: bool) -> bytes:
        vw, vh, left, top = (self.js(_POINTER_JS % ("''" if pointer else "'none'")) or [1200, 800, 0, 0])
        x, y, w, h = box or (0, 0, vw, vh)
        try:
            # (the clip counts from the top of the DOCUMENT: without the scroll position he saw the top of every page he had scrolled)
            r = self.cdp("Page.captureScreenshot", {"format": "jpeg", "quality": quality, "clip": {
                "x": left + x, "y": top + y, "width": w, "height": h, "scale": scale}})
        finally:
            if not pointer:
                self.js(_POINTER_JS % "''")
        return base64.b64decode(r["data"])

    def picture(self, box: tuple[float, float, float, float] | None = None, scale: float = 1.0, quality: int = 75, pointer: bool = False):
        """What is visible now (or only `box` = x, y, width, height of it, in page pixels) as an RGB array."""
        import io

        import numpy as np
        from PIL import Image
        return np.asarray(Image.open(io.BytesIO(self._shoot(box, scale, quality, pointer))).convert("RGB"))

    # ── what lies in the page: frames (also frames in frames) and drawn surfaces ──
    def frame_map(self) -> list[dict]:
        """Every frame that shows: {n: its number (as in f3-12), fr, x, y, w, h: its inside in page pixels, k: how much it is enlarged,
        href, drawn}. Adverts' frames are left out."""
        top = self.js(FRAME_JS, 8) or {}
        left: list[dict] = []
        for n, fr in enumerate(self._live_frames()[:14], 1):
            try:
                info = self._frame_js(fr, FRAME_JS, 4)
            except Exception:
                continue
            if info:
                left.append({**info, "fr": fr, "n": n})
        out: list[dict] = []
        todo = [(top.get("kids") or [], 0.0, 0.0, 1.0)]
        plain = str.split
        while todo:
            kids, ox, oy, k0 = todo.pop(0)
            taken = {}
            for how in ("address", "size"):            # the frame whose address fits; a page that moved on inside its frame: by its size
                for i, kid in enumerate(kids):
                    if i in taken or not kid["shown"] or kid["w"] < 4 or kid["h"] < 4:
                        continue
                    src = plain(kid["src"], "#")[0]
                    for f in left:
                        href = plain(f["href"] or "", "#")[0]
                        if (src and (href == src or href.startswith(src))) if how == "address" else \
                                (abs(f["vw"] - kid["iw"]) <= 2 and abs(f["vh"] - kid["ih"]) <= 2):
                            taken[i] = f
                            left.remove(f)
                            break
            for i, f in taken.items():
                kid, k = kids[i], k0 * kids[i]["k"]
                x, y = ox + k0 * (kid["x"] + kid["left"] * kid["k"]), oy + k0 * (kid["y"] + kid["top"] * kid["k"])
                todo.append((f["kids"], x, y, k))
                if not AD_FRAME.search(f["href"] or ""):
                    out.append({"n": f["n"], "fr": f["fr"], "x": x, "y": y, "w": f["vw"] * k, "h": f["vh"] * k, "k": k, "href": f["href"],
                                "drawn": f["drawn"]})
        self._top_drawn, self._size = top.get("drawn") or [], (top.get("vw") or 1200, top.get("vh") or 800)
        return out

    def surfaces(self) -> list[dict]:
        """What is drawn rather than written on the visible page (games, maps, charts), biggest first: {tag, x, y, w, h, frame: 0 or its
        number, full: x, y, w, h uncut}, cut to what shows. A frame without any readable drawing of its own counts itself as one (tag 'frame')."""
        frames = self.frame_map()
        vw, vh = self._size
        found = [(d["tag"], d["x"], d["y"], d["w"], d["h"], 0) for d in self._top_drawn]
        for f in frames:
            found += [(d["tag"], f["x"] + f["k"] * d["x"], f["y"] + f["k"] * d["y"], f["k"] * d["w"], f["k"] * d["h"], f["n"]) for d in f["drawn"]]
            found.append(("frame", f["x"], f["y"], f["w"], f["h"], f["n"]))
        out = []
        for tag, x, y, w, h, n in found:
            l, t, r, b = max(0.0, x), max(0.0, y), min(float(vw), x + w), min(float(vh), y + h)
            if w > 60 and h > 60 and (r - l > 60 and b - t > 60 or tag != "video"):          # (also what is still below the fold)
                r, b = max(l, r), max(t, b)
                out.append({"tag": tag, "x": l, "y": t, "w": r - l, "h": b - t, "frame": n, "full": (x, y, w, h)})
        return sorted(out, key=lambda d: -d["w"] * d["h"])

    def _frame_marks(self) -> list:
        """[number, x, y] of everything clickable inside the frames, in page pixels (screenshot draws them like the page's own)."""
        out: list = []
        try:
            for f in self.frame_map()[:6]:
                self._frame_js(f["fr"], f"({MARK_JS})('f{f['n']}-', 60).items.length", 5)
                self._frame_ids[f["n"]] = f["fr"]
                spots = self._frame_js(f["fr"], """[...document.querySelectorAll('[data-angelic-id]')].map(e => { const r = e.getBoundingClientRect();
                    return [e.getAttribute('data-angelic-id'), r.left, r.top, r.right, r.bottom]; })""", 5) or []
                out += [[n, round(f["x"] + f["k"] * max(0, l - 2), 1), round(f["y"] + f["k"] * max(0, t - 2), 1)] for n, l, t, r, b in spots
                        if r > 0 and b > 0 and f["k"] * l < f["w"] and f["k"] * t < f["h"]]
        except Exception as e:
            log.debug("marks in frames: %s", e)
        return out

    def buttons(self, js: str) -> list[dict]:
        """What `js` finds ([{label, x, y}] in one document) on the page and in its frames, in page pixels."""
        out = list(self.js(js, 8) or [])
        for f in self.frame_map()[:8]:
            try:
                out += [{**b, "x": f["x"] + f["k"] * b["x"], "y": f["y"] + f["k"] * b["y"], "frame": f["n"]} for b in self._frame_js(f["fr"], js, 5) or []]
            except Exception as e:
                log.debug("buttons in a frame: %s", e)
        return out

    def words(self, most: int = 6000) -> str:
        """All the text on the page and in its frames (never the adverts')."""
        out = [str(self.js("document.body ? document.body.innerText : ''", 8) or "")]
        for f in self.frame_map()[:8]:
            try:
                out.append(str(self._frame_js(f["fr"], "document.body ? document.body.innerText : ''", 4) or ""))
            except Exception:
                continue
        return "\n".join(x.strip() for x in out if x.strip())[:most]

    # ── boards: games, grids of cells ──
    def board(self, rows: int = 0, cols: int = 0, on_lines: bool = False, picture: bool = True, fit: bool = True,
              frames: bool = True) -> dict | None:
        """The grid of cells on the page: {rows, cols, w, h, how: page | picture, cells: [{x, y, text, names, raw}]}, positions in
        page pixels; None if there is none. rows / cols: only a board of that size. on_lines: stones stand where the lines cross."""
        want = json.dumps({"rows": rows, "cols": cols})
        top = self.js(f"({BOARD_JS})({want})", 10) or {}
        got, how = top if top.get("cells") else None, "page"
        if got is None and rows == cols and rows >= 6:
            got = self.js(f"({PIECES_JS})({rows})", 10) or None
            if got:
                how, top = "picture", {**top, "vw": got["vw"], "vh": got["vh"]}
        if got is None and frames:
            for fr in self._live_frames()[:8]:
                try:
                    inner = self._frame_js(fr, f"({BOARD_JS})({want})", 6) or {}
                    if inner.get("cells"):
                        at = self._place_in_page({"href": inner["href"], "vw": inner["vw"], "vh": inner["vh"], "x": 0, "y": 0}, fr)
                        for c in inner["cells"]:
                            c["x"], c["y"] = c["x"] + at["x"], c["y"] + at["y"]
                        got = inner
                        break
                except Exception as e:
                    log.debug("no board in a frame: %s", e)
        if got is None and picture and rows and cols:
            got, how = self._board_in_picture(rows, cols, on_lines, top.get("drawn") or []), "picture"
        if got is None:
            return None
        got["how"] = how
        cs, w, h = got["cells"], got["w"], got["h"]
        box = (cs[0]["x"] - w / 2, cs[0]["y"] - h / 2, cs[-1]["x"] + w / 2, cs[-1]["y"] + h / 2)
        vw, vh = top.get("vw") or 1200, top.get("vh") or 800
        if fit and (box[0] < -2 or box[1] < -2 or box[2] > vw + 2 or box[3] > vh + 2) and self._fit(box, vw, vh):
            return self.board(rows, cols, on_lines, picture, fit=False)
        return got

    def _fit(self, box, vw, vh) -> bool:
        """Bring the whole board into view: scroll, and when that isn't enough make the page smaller (undone by unfit)."""
        moved = self.js(f"""(() => {{ const was = [scrollX, scrollY];
            scrollBy({{left: {(box[0] + box[2]) / 2 - vw / 2:.0f}, top: {(box[1] + box[3]) / 2 - vh / 2:.0f}, behavior: 'instant'}});
            return [scrollX - was[0], scrollY - was[1]]; }})()""") or [0, 0]
        l, t, r, b = box[0] - moved[0], box[1] - moved[1], box[2] - moved[0], box[3] - moved[1]
        if l >= -2 and t >= -2 and r <= vw + 2 and b <= vh + 2:
            return True
        k = min(vw / (2 * max(vw / 2 - l, r - vw / 2)), vh / (2 * max(vh / 2 - t, b - vh / 2))) * 0.95
        now = float(self.js("+document.documentElement.style.zoom || 1") or 1)
        if not 0.25 <= k * now < 1.0:
            return any(moved)
        self.js(f"document.documentElement.style.zoom = {k * now:.3f}")
        self._zoomed = True
        _rt_sleep(0.3)
        return True

    def unfit(self):
        """The page's own size again."""
        if self._zoomed:
            self._zoomed = False
            try:
                self.js("document.documentElement.style.zoom = ''", 5)
            except Exception as e:
                log.debug("unfit: %s", e)

    def _board_in_picture(self, rows: int, cols: int, on_lines: bool, drawn: list) -> dict | None:
        """A board that is drawn (canvas, one SVG, a picture): its lines or its equal shapes, found in a screenshot."""
        import io

        import numpy as np
        from PIL import Image
        img = Image.open(io.BytesIO(self.screenshot(quality=92, pointer=False))).convert("RGB")
        vw, vh = self.js("[innerWidth, innerHeight]") or img.size
        k = img.width / vw
        places = [(d["x"], d["y"], d["x"] + d["w"], d["y"] + d["h"]) for d in sorted(drawn, key=lambda d: -d["w"] * d["h"]) if d["tag"] != "IMG"]
        for l, t, r, b in [*places[:5], (0, 0, vw, vh)]:
            l, t, r, b = max(0, l), max(0, t), min(vw, r), min(vh, b)
            if r - l < 90 or b - t < 90:
                continue
            part = np.asarray(img.crop((int(l * k), int(t * k), int(r * k), int(b * k))), dtype=np.int16)
            hit = _lattice(part, rows, cols, on_lines)
            if hit:
                x0, y0, dx, dy = (v / k for v in hit)
                return {"rows": rows, "cols": cols, "w": dx, "h": dy, "cells": [
                    {"x": l + x0 + c * dx, "y": t + y0 + n * dy, "text": "", "names": [], "raw": ""}
                    for n in range(rows) for c in range(cols)]}
        return None

    # ── acting like a person: real mouse and keyboard events inside the page ──
    def _find(self, target: str, scroll: bool = True) -> dict:
        t = str(target).strip().strip("[]()")
        xy = re.match(r"^x?\s*=?\s*(\d+(?:\.\d+)?)\s*[,;]\s*y?\s*=?\s*(\d+(?:\.\d+)?)$", t)
        if xy:  # a spot on the page, e.g. "422,28" read off a look (0-1000 scale)
            px, py = self.to_page(xy.group(1), xy.group(2))
            return {"x": px, "y": py, "frame": None, "xy": True}
        rc = re.fullmatch(r"r(\d+)\s*c(\d+)", t, re.I)
        if rc and self.last_board:                       # a cell of the board that was read last, by row and column
            rows, cols = self.last_board
            r, c = int(rc.group(1)), int(rc.group(2))
            g = self.board(rows, cols)
            if g is None or not (1 <= r <= rows and 1 <= c <= cols):
                raise BrowserError(f"there is no cell {t} on the page now (the board was {rows} x {cols}): read the page again")
            cell = g["cells"][(r - 1) * cols + c - 1]
            return {"x": cell["x"], "y": cell["y"], "frame": None, "xy": True}
        arg = f"({json.dumps(t)}, {'false' if scroll else 'true'})"
        m = re.match(r"^f(\d+)-\d+$", t)
        if m:  # an element numbered inside a frame
            fr = self._frame_ids.get(int(m.group(1)))
            if fr is None:
                raise BrowserError(f"frame of {t!r} is gone - read the page again")
            hit = self._frame_js(fr, f"({FIND_JS}){arg}")
            if hit:
                return self._place_in_page(hit, fr)
        else:
            hit = self.js(f"({FIND_JS}){arg}")
            if hit:
                hit["frame"] = None
                _rt_sleep(0.2)
                return hit
            if not t.isdigit():  # not on the page itself: look inside embedded frames
                for fr in self._live_frames()[:8]:
                    try:
                        hit = self._frame_js(fr, f"({FIND_JS}){arg}", 5)
                    except Exception:
                        continue
                    if hit:
                        return self._place_in_page(hit, fr)
        raise BrowserError(f"couldn't find {target!r} on the page (read the page again for fresh numbers)")

    def _place_in_page(self, hit: dict, fr) -> dict:
        """Turn a position inside a frame into a position on the page (the mouse lives on the page), scrolled into view."""
        for turn in range(2):
            f = next((f for f in self.frame_map() if f["fr"] is fr), None)
            if f is None:
                raise BrowserError("found it inside an embedded frame but couldn't work out where that frame sits")
            x, y, (vw, vh) = f["x"] + f["k"] * hit["x"], f["y"] + f["k"] * hit["y"], self._size
            if turn or (0 <= x <= vw and 0 <= y <= vh):
                break
            self.js(f"scrollBy({{left: {x - vw / 2 if not 0 <= x <= vw else 0:.0f}, top: {y - vh / 2 if not 0 <= y <= vh else 0:.0f}, behavior: 'instant'}})")
            _rt_sleep(0.1)
        hit.update(x=x, y=y, frame=fr)
        return hit

    def _glide(self, x: float, y: float, buttons: int = 0):
        """Move Angelic's mouse to (x, y) along a smooth path, like a hand would: every step is a real mouse
        move (hover effects along the way fire), and Angelic's glowing pointer follows it on screen."""
        x0, y0 = self._cur if self._cur else (x, y)
        dist = ((x - x0) ** 2 + (y - y0) ** 2) ** 0.5
        steps = int(min(18, max(1, dist / 40)))
        self._pointer(x, y, steps * 22, "move")   # the on-screen arrow glides along with the real moves
        ev = {"type": "mouseMoved"}
        if buttons:
            ev.update(button="left", buttons=buttons)
        for i in range(1, steps + 1):
            t = i / steps
            e = t * t * (3 - 2 * t)          # ease in and out
            self.cdp("Input.dispatchMouseEvent", {**ev, "x": x0 + (x - x0) * e, "y": y0 + (y - y0) * e})
            if steps > 1:
                _rt_sleep(0.008)
        self._cur = (x, y)

    def _pointer(self, x: float, y: float, ms: int = 0, state: str = "move"):
        """Move Angelic's on-screen arrow. Only Angelic's own actions call this, so your mouse never moves it."""
        try:
            self.js(f"window.__angelicPointer && window.__angelicPointer({x:.1f}, {y:.1f}, {int(ms)}, '{state}')", 3)
        except Exception:
            pass

    def move(self, target: str = "", x: float | None = None, y: float | None = None):
        """Just move the mouse there (no click)."""
        if x is None or y is None:
            hit = self._find(target)
            x, y = hit["x"], hit["y"]
        self._glide(x, y)

    def _mouse(self, x: float, y: float, clicks: int = 1, button: str = "left"):
        mask = {"left": 1, "right": 2, "middle": 4}[button]
        self._glide(x, y)
        self._pointer(x, y, 0, "down")       # the arrow shows the click (pulse) before the page reacts
        for i in range(1, clicks + 1):
            self.cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": button,
                                                  "buttons": mask, "clickCount": i})
            self.cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": button,
                                                  "buttons": 0, "clickCount": i})
        self._pointer(x, y, 0, "up")

    def click(self, target: str = "", double: bool = False, x: float | None = None, y: float | None = None,
              button: str = "left", check=None) -> str:
        """check(x, y) is asked just before the click: None = go, "" = the user was asked and agreed, words = why not."""
        hit = None
        if x is None or y is None:
            hit = self._find(target)
            x, y = self._settle(hit)
        why = check(x, y) if check else None
        if why:
            return why
        if why == "" and hit and not hit.get("xy"):      # the page may have moved while the question was open
            x, y = self._settle(hit)
        fr = (hit or {}).get("frame")
        was = self._pulse(fr)
        self._mouse(x, y, 2 if double else 1, button)
        self.react(was, fr=fr)
        return ""

    def _pulse(self, fr=None) -> str:
        """Changes whenever the address, loading or contents of the page (and of the frame that was clicked in) change."""
        js = ("location.href + '|' + document.readyState + '|' + document.querySelectorAll('*').length + '|' + "
              "(document.body ? document.body.textContent.length : 0)")
        try:
            top = str(self.js(js, 5))
        except BrowserError:
            return ""
        try:
            return top + (" " + str(self._frame_js(fr, js, 3)) if fr is not None else "")
        except Exception:                            # the frame is on its way to another page
            return top + " gone"

    def react(self, was: str, most: float = 1.7, fr=None):
        """Wait for what a click or key did: until the page changed and came to rest again; `most` seconds if nothing changes."""
        t0 = time.time()
        last, since = was, t0
        while True:
            _rt_sleep(0.1)
            now, t = self._pulse(fr), time.time()
            if now != last:
                last, since = now, t
            if "|complete|" not in now:               # on its way to another page
                return self.wait_loaded(10)
            if t - since >= 0.35 and (now != was or t - t0 >= most) or t - t0 > most + 3:
                return None

    def who(self, how: str = "focus", x: float = 0, y: float = 0) -> dict:
        """What has the keyboard focus ("focus") or lies under a point ("at"), also inside embedded frames ({} = can't tell)."""
        w = self.js(f"({WHO_JS})('{how}', {x:.1f}, {y:.1f})", 6) or {}
        if "frame" not in w:
            return w
        src = json.dumps(w["frame"].split("#")[0])
        here = ("document.hasFocus()" if how == "focus" else f"location.href.split('#')[0] === {src}")
        for fr in self._live_frames()[:8]:
            try:
                got = self._frame_js(fr, f"{here} ? ({WHO_JS})('{how}', {x - w['left']:.1f}, {y - w['top']:.1f}) : null", 5)
            except Exception:
                continue
            if got and "frame" not in got:
                return got
        return {}

    def _settle(self, hit: dict) -> tuple[float, float]:
        """Move the pointer over the target, let the page react (menus close, things shift), then aim again."""
        x, y = hit["x"], hit["y"]
        self._glide(x, y)
        _rt_sleep(0.15)
        if hit.get("frame") is None and not hit.get("xy"):
            r = self.js("(() => { const e = window.__angelicLast; if (!e || !e.isConnected) return null; "
                        "const r = e.getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2}; })()")
            if r and (abs(r["x"] - x) > 2 or abs(r["y"] - y) > 2):
                x, y = r["x"], r["y"]
                self._glide(x, y)
                _rt_sleep(0.1)
        return x, y

    def hover(self, target: str = "", x: float | None = None, y: float | None = None):
        if x is None or y is None:
            hit = self._find(target)
            x, y = hit["x"], hit["y"]
        self._glide(x - 6, y)           # arrive like a real pointer, so hover menus open
        self._glide(x, y)
        _rt_sleep(0.9)

    def drag(self, source: str = "", dest: str = "", dx: float = 0, dy: float = 0,
             x: float | None = None, y: float | None = None):
        """Press on source, move the mouse there in small steps, release on dest (or dx/dy pixels away)."""
        if x is None or y is None:
            a = self._find(source)
            x, y = a["x"], a["y"]
        if dest:
            b = self._find(dest, scroll=False)
            x2, y2 = b["x"], b["y"]
        else:
            x2, y2 = x + dx, y + dy
        self._glide(x, y)
        self._pointer(x, y, 0, "down")
        self.cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left",
                                              "buttons": 1, "clickCount": 1})
        _rt_sleep(0.05)
        self._pointer(x2, y2, 16 * 45, "move")   # the pressed arrow travels with the drag
        steps = 16
        for i in range(1, steps + 1):
            self.cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x + (x2 - x) * i / steps,
                                                  "y": y + (y2 - y) * i / steps, "button": "left", "buttons": 1})
            _rt_sleep(0.025)
        self.cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x2, "y": y2, "button": "left",
                                              "buttons": 0, "clickCount": 1})
        self._pointer(x2, y2, 0, "up")
        self._cur = (x2, y2)
        _rt_sleep(0.6)

    def stroke(self, x: float, y: float, x2: float, y2: float, seconds: float = 0.25, rest: float = 0.08):
        """Press, pull and let go at once (a golf shot, a catapult, a swipe). `rest`: how long the pull is held before letting go."""
        self._glide(x, y)
        self._pointer(x, y, 0, "down")
        mouse = lambda kind, px, py, down: self.cdp("Input.dispatchMouseEvent", {"type": kind, "x": px, "y": py, "button": "left", "buttons": down, "clickCount": 1})     # noqa: E731
        mouse("mousePressed", x, y, 1)
        try:
            steps = max(4, int(seconds / 0.025))
            self._pointer(x2, y2, int(seconds * 1000), "move")
            for i in range(1, steps + 1):
                mouse("mouseMoved", x + (x2 - x) * i / steps, y + (y2 - y) * i / steps, 1)
                _rt_sleep(seconds / steps)
            _rt_sleep(rest)
        finally:                                     # (stopped half way: the button never stays down)
            mouse("mouseReleased", x2, y2, 0)
            self._pointer(x2, y2, 0, "up")
            self._cur = (x2, y2)

    def hold(self, name: str = "", seconds: float = 0.5, x: float | None = None, y: float | None = None):
        """Keep a key (or, with x and y, the mouse button) down for a while."""
        if x is not None and y is not None:
            self._glide(x, y)
            ev = {"x": x, "y": y, "button": "left", "clickCount": 1}
            down, up = ("Input.dispatchMouseEvent", {**ev, "type": "mousePressed", "buttons": 1}), ("Input.dispatchMouseEvent", {**ev, "type": "mouseReleased", "buttons": 0})
        else:
            down, up = (("Input.dispatchKeyEvent", e) for e in self._key_events(name))
        self.cdp(*down)
        try:
            _rt_sleep(seconds)
        finally:
            self.cdp(*up)

    def keep_down(self, names):
        """Exactly these keys are down from now on (several at once: run and jump); an empty list lets go of all."""
        want, down = {n.strip().lower(): n for n in names}, getattr(self, "_down", {})
        for n in [n for n in down if n not in want]:
            self.cdp("Input.dispatchKeyEvent", self._key_events(down.pop(n))[1])
        for n in [n for n in want if n not in down]:
            down[n] = want[n]
            self._down = down
            self.cdp("Input.dispatchKeyEvent", self._key_events(want[n])[0])

    KEYS = {"enter": ("Enter", "Enter", 13, "\r"), "return": ("Enter", "Enter", 13, "\r"),
            "tab": ("Tab", "Tab", 9, ""), "escape": ("Escape", "Escape", 27, ""), "esc": ("Escape", "Escape", 27, ""),
            "backspace": ("Backspace", "Backspace", 8, ""), "delete": ("Delete", "Delete", 46, ""),
            "del": ("Delete", "Delete", 46, ""), "insert": ("Insert", "Insert", 45, ""),
            "pagedown": ("PageDown", "PageDown", 34, ""), "pageup": ("PageUp", "PageUp", 33, ""),
            "arrowdown": ("ArrowDown", "ArrowDown", 40, ""), "down": ("ArrowDown", "ArrowDown", 40, ""),
            "arrowup": ("ArrowUp", "ArrowUp", 38, ""), "up": ("ArrowUp", "ArrowUp", 38, ""),
            "arrowleft": ("ArrowLeft", "ArrowLeft", 37, ""), "left": ("ArrowLeft", "ArrowLeft", 37, ""),
            "arrowright": ("ArrowRight", "ArrowRight", 39, ""), "right": ("ArrowRight", "ArrowRight", 39, ""),
            "space": (" ", "Space", 32, " "), "home": ("Home", "Home", 36, ""), "end": ("End", "End", 35, ""),
            **{f"f{n}": (f"F{n}", f"F{n}", 111 + n, "") for n in range(1, 13)}}
    MODS = {"alt": 1, "ctrl": 2, "control": 2, "meta": 4, "win": 4, "cmd": 4, "shift": 8}
    EDIT_COMMANDS = {"a": "selectAll", "c": "copy", "v": "paste", "x": "cut", "z": "undo", "y": "redo"}

    @staticmethod
    def _key_info(ch: str) -> tuple[str, int]:
        if ch.isascii() and ch.isalpha():
            return "Key" + ch.upper(), ord(ch.upper())
        if ch.isascii() and ch.isdigit():
            return "Digit" + ch, ord(ch)
        return {" ": ("Space", 32), ".": ("Period", 190), ",": ("Comma", 188), "-": ("Minus", 189),
                "/": ("Slash", 191), ";": ("Semicolon", 186), "'": ("Quote", 222),
                "=": ("Equal", 187)}.get(ch, ("", 0))

    def key(self, name: str):
        """A real key press; combos like ctrl+a, shift+Tab, ctrl+shift+t work too."""
        for ev in self._key_events(name):
            self.cdp("Input.dispatchKeyEvent", ev)

    def _key_events(self, name: str) -> tuple[dict, dict]:
        parts = [p for p in name.strip().split("+") if p] or ["+"]
        mods = sum(self.MODS.get(p.lower(), 0) for p in parts[:-1])
        last = parts[-1]
        spec = self.KEYS.get(last.lower().replace(" ", ""))
        if spec:
            k, code, vk, text = spec
        elif len(last) == 1:
            code, vk = self._key_info(last)
            k = last.upper() if mods & 8 and last.isalpha() else last
            text = "" if mods & 7 else k
        else:
            k, code, vk, text = last, last, 0, ""
        if mods & 7:
            text = ""
        down = {"type": "keyDown" if text else "rawKeyDown", "key": k, "code": code, "modifiers": mods,
                "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
        if text:
            down["text"] = down["unmodifiedText"] = text
        if mods & 2 and last.lower() in self.EDIT_COMMANDS:
            down["commands"] = [self.EDIT_COMMANDS[last.lower()]]
        return down, {"type": "keyUp", "key": k, "code": code, "modifiers": mods, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}

    def _type_char(self, ch: str):
        if ch == "\n":
            self.key("shift+Enter")   # a new line inside the box, without sending a chat message
            return
        if ch == "\t":
            ch = " "
        if ord(ch) > 0xFFFF or not ch.isprintable():
            self.cdp("Input.insertText", {"text": ch})
            return
        code, vk = self._key_info(ch)
        ev = {"key": ch, "code": code, "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk}
        self.cdp("Input.dispatchKeyEvent", {"type": "keyDown", "text": ch, "unmodifiedText": ch, **ev})
        self.cdp("Input.dispatchKeyEvent", {"type": "keyUp", **ev})

    def type(self, target: str, text: str, submit: bool = False, clear: bool = True, paste: bool | None = None):
        """Click into the box and type: key by key like a person (long text is pasted unless paste=False)."""
        fr = None
        if target:
            hit = self._find(target)
            fr = hit.get("frame")
            if hit.get("select"):
                ok = self._ctx_js(fr, f"""(() => {{ const want = {json.dumps(text.lower())};
                    const el = window.__angelicLast; if (!el || el.tagName !== 'SELECT') return false;
                    const o = [...el.options].find(o => o.text.toLowerCase().includes(want) || o.value.toLowerCase() === want);
                    if (!o) return false;
                    if (o.selected) return 'was:' + o.text.trim().slice(0, 60);
                    el.value = o.value;
                    el.dispatchEvent(new Event('input', {{bubbles: true}}));
                    el.dispatchEvent(new Event('change', {{bubbles: true}}));
                    return 'now:' + el.selectedOptions[0].text.trim().slice(0, 60); }})()""")
                if not ok:
                    raise BrowserError(f"that drop-down has no option like {text!r}")
                return (f"{str(ok)[4:]!r} was chosen already: nothing to do here, go on." if str(ok).startswith("was:") else f"Chosen now: {str(ok)[4:]!r}.")
            self._mouse(*self._settle(hit))
            _rt_sleep(0.15)
        focused = f"({SECRET_JS})(document.activeElement || window.__angelicLast)"
        secret = self._ctx_js(fr, focused)
        if not secret and fr is None and self.js("/^I?FRAME$/.test((document.activeElement || {}).tagName || '')"):
            for f in self._live_frames()[:8]:        # the keyboard is inside an embedded frame (a payment or sign-in box)
                try:
                    secret = secret or self._frame_js(f, f"document.hasFocus() && {focused}", 5)
                except Exception:
                    continue
        if secret:
            raise BrowserError("that's a password / card / code box: I never type those. I've clicked into it - "
                               "ask the user to type it themselves (the browser stays signed in afterwards).")
        if target and clear:                         # only clear AFTER confirming it is NOT a password/card field!
            self.key("ctrl+a")
            self.key("Backspace")
        if paste is None:
            paste = len(text) > self.keystroke_limit
        if paste:
            self.cdp("Input.insertText", {"text": text})
        else:
            for ch in text:
                self._type_char(ch)
        if submit:
            self.enter()

    def enter(self):
        _rt_sleep(0.25)
        self.key("Enter")
        _rt_sleep(1.0)
        self.wait_loaded(15)

    def scroll(self, direction: str = "down", amount: int = 700, target: str = "",
               x: float | None = None, y: float | None = None) -> str:
        """Scroll with the mouse wheel where it matters: over `target` (a panel, list or chat), else mid-page."""
        d = (direction or "down").lower()
        if d in ("top", "bottom"):
            self.js("window.scrollTo(0, %s)" % ("0" if d == "top" else "document.body.scrollHeight"))
            _rt_sleep(0.5)
            return d
        if target:
            hit = self._find(target, scroll=False)
            x, y = hit["x"], hit["y"]
        elif x is None or y is None:
            vw, vh = self.js("[innerWidth, innerHeight]") or [1200, 800]
            x, y = vw / 2, vh / 2
        dx = {"left": -amount, "right": amount}.get(d, 0)
        dy = 0 if dx else (-amount if d == "up" else amount)
        before = self.js("[scrollX, scrollY]")
        self._glide(x, y)
        self.cdp("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy})
        _rt_sleep(0.6)
        return "moved" if target or before != self.js("[scrollX, scrollY]") else "no movement (maybe the end)"

    # ── following the page over time ──
    def _snapshot(self) -> dict:
        s = self.js("""(() => ({u: location.href, t: document.body ? document.body.innerText : '',
            playing: [...document.querySelectorAll('video')].some(v => !v.paused)}))()""") or {}
        for fr in self._live_frames()[:4]:
            try:
                s["t"] = s.get("t", "") + "\n" + (self._frame_js(fr, "document.body ? document.body.innerText : ''",
                                                                 3) or "")
            except Exception:
                pass
        return s

    def _picture_sig(self) -> list[int] | None:
        try:
            from io import BytesIO
            from PIL import Image
            im = Image.open(BytesIO(self.screenshot(scale=0.15, quality=50))).convert("L").resize((40, 24))
            return list(im.getdata())
        except Exception:
            return None

    def watch(self, seconds: float = 60, until: str = "", gone: str = "", cancel=None) -> str:
        """Keep an eye on the page until something changes (or `until` appears / `gone` disappears)."""
        noise = re.compile(r"^[\d\s:.,%/+\-–]*$")
        base = self._snapshot()
        base_lines = {ln.strip() for ln in base.get("t", "").splitlines()}
        visual = getattr(self, "last_visual", 0) >= 0.35
        pic = self._picture_sig() if visual else None
        start = time.time()
        end = start + max(3.0, min(float(seconds or 60), 1800))
        while time.time() < end:
            if cancel is not None and cancel.is_set():
                return "Stopped watching."
            _rt_sleep(1.5)
            cur = self._snapshot()
            text = cur.get("t", "")
            took = int(time.time() - start)
            if until and until.lower() in text.lower():
                return f"'{until}' appeared after {took}s."
            if gone and gone.lower() not in text.lower():
                return f"'{gone}' went away after {took}s."
            if until or gone:
                continue
            if cur.get("u") != base.get("u"):
                return f"After {took}s the page moved to {cur.get('u')}."
            new = [ln.strip() for ln in text.splitlines()
                   if ln.strip() not in base_lines and len(ln.strip()) >= 3 and not noise.match(ln.strip())]
            if sum(len(n) for n in new) >= 15:
                return f"Something changed after {took}s. New on the page:\n" + "\n".join(new[:40])[:3000]
            if pic is not None and not cur.get("playing"):
                now = self._picture_sig()
                if now and sum(abs(a - b) for a, b in zip(pic, now)) / len(now) > 10:
                    return f"The picture on the page changed after {took}s (use look to see it)."
        what = f"'{until}' didn't appear" if until else f"'{gone}' is still there" if gone else "no change"
        return f"Watched for {int(time.time() - start)}s: {what}."

    def download_status(self) -> str:
        if not self.downloads:
            return f"No downloads yet. Files go to {DOWNLOADS}."
        lines = []
        for d in self.downloads[-8:]:
            lines.append(f"- {Path(d['path']).name or d['url']}: {d['state']} ({d['path']})")
        return "Downloads:\n" + "\n".join(lines)


_browser: AngelicBrowser | None = None
_lock = threading.Lock()
HOST = None   # the HUD (chat panel) the browser docks into; None = a normal window


def set_host(host):
    global HOST
    HOST = host


def current_browser() -> AngelicBrowser | None:
    """The browser if it's already running (never starts one)."""
    b = _browser
    return b if b is not None and b._thread.is_alive() and b.form is not None else None


def get_browser() -> AngelicBrowser:
    global _browser
    with _lock:
        if _browser is None or not _browser._thread.is_alive():
            _browser = AngelicBrowser()
        return _browser
