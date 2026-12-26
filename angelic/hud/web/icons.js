// Small helpers every part of the panel uses: making elements, Angelic's own line icons, file icons.
'use strict';
const SVG = 'http://www.w3.org/2000/svg';
const $ = (id) => document.getElementById(id);
const api = () => (window.pywebview && window.pywebview.api) || null;
// the name the owner chose, in place of "Angelic" (the program's own word for him)
let NAME = 'Angelic'; try { NAME = localStorage.getItem('angelic.name') || NAME; } catch (e) { /* the usual one */ }
const named = (t) => typeof t === 'string' && NAME !== 'Angelic' ? t.replace(/\bAngelic\b(?! Celestial)/g, NAME) : t;
function rename(name) {
  if (name && name !== NAME) { NAME = name; try { localStorage.setItem('angelic.name', name); } catch (e) { /* asked again next time */ } }
  if (NAME === 'Angelic') return;
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (w.nextNode()) if (/Angelic/.test(w.currentNode.data) && !/^(SCRIPT|STYLE)$/.test(w.currentNode.parentNode.nodeName)) w.currentNode.data = named(w.currentNode.data);
  for (const n of document.querySelectorAll('[title],[placeholder],[aria-label]')) for (const k of ['title', 'placeholder', 'aria-label']) if (n.hasAttribute(k)) n.setAttribute(k, named(n.getAttribute(k)));
}

// el('button.small', { title: 'x', onclick: fn }, 'text', node, ...): text is always put in as text, never as HTML
function el(spec, attrs, ...kids) {
  const [tag, ...cls] = spec.split('.');
  const n = document.createElement(tag || 'div');
  if (cls.length) n.className = cls.join(' ');
  for (const k in attrs || {}) {
    const v = attrs[k];
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? '' : /^(title|placeholder|aria-label)$/.test(k) ? named(v) : v);
  }
  for (const c of kids) if (c !== undefined && c !== null) n.append(named(c));
  return n;
}

const PATHS = {
  close: 'M4 4l8 8M12 4l-8 8', check: 'M3.5 8.5l3 3 6-7', cross: 'M4.5 4.5l7 7M11.5 4.5l-7 7', minus: 'M4 8h8', plus: 'M8 3.5v9M3.5 8h9',
  right: 'M6 4l4 4-4 4', down: 'M4 6l4 4 4-4', arrowdown: 'M8 3v10M4 9l4 4 4-4', arrowup: 'M8 13V3M4 7l4-4 4 4',
  mic: 'M8 2.2a1.9 1.9 0 0 1 1.9 1.9v3.8a1.9 1.9 0 0 1-3.8 0V4.100A1.900 1.900 0 0 1 8 2.200M3.800 7.800a4.200 4.200 0 0 0 8.400 0M8 12v2',
  code: 'M5.500 4.500L2 8l3.500 3.500M10.500 4.500L14 8l-3.500 3.500', max: 'M3.500 3.500h9v9h-9z', copy: 'M5.500 5.500h7v7h-7zM3.500 10.500v-7h7',
  retry: 'M12.800 8a4.800 4.800 0 1 1-1.500-3.500M12.800 2.500v2.700h-2.700', edit: 'M3 13l.7-2.700 7-7 2 2-7 7zM9.500 4.500l2 2',
  files: 'M5.500 2.500h4l3 3v6h-7zM9.500 2.500v3h3M3.500 5v8.500h6.500', search: 'M7 2.800a4.200 4.200 0 1 1 0 8.400 4.200 4.200 0 0 1 0-8.400M10.200 10.200L13.500 13.500',
  branch: 'M5 5.200v5.600M5 2.200a1.500 1.500 0 1 1 0 3 1.500 1.500 0 0 1 0-3M5 10.800a1.500 1.500 0 1 1 0 3 1.500 1.500 0 0 1 0-3M11 3.200a1.500 1.500 0 1 1 0 3 1.500 1.500 0 0 1 0-3M11 6.200c0 2.500-3 2.300-6 3.300',
  globe: 'M8 2.300a5.700 5.700 0 1 1 0 11.400A5.700 5.700 0 0 1 8 2.300M2.500 8h11M8 2.300c-3.300 3.500-3.300 7.900 0 11.400M8 2.300c3.300 3.500 3.300 7.900 0 11.400',
  refresh: 'M3.200 8a4.800 4.800 0 0 1 8.500-3.100M12.800 8a4.800 4.800 0 0 1-8.500 3.100M11.900 2.300v2.800H9.100M4.100 13.700v-2.800h2.800',
  newfile: 'M12.500 7V5.500l-3-3h-6v11H7M9.500 2.500v3h3M11 9v5M8.500 11.500h5', newfolder: 'M13.500 7V5h-6l-1.500-2h-3.500v10h5M11 9v5M8.500 11.500h5', collapse: 'M5.500 5.500h7v7h-7zM3.500 10.500v-7h7M7 9h4',
  external: 'M6.500 3.500h-3v9h9v-3M9 3h4v4M13 3L7.500 8.500', panel: 'M2.500 3h11v10h-11zM2.500 9.500h11', side: 'M2.500 3h11v10h-11zM6 3v10',
  chat: 'M2.500 3.500h11v7.500H7.500L4.800 13.300V11H2.500z', stop: 'M5 5h6v6H5z', error: 'M8 2.300a5.700 5.700 0 1 1 0 11.400A5.700 5.700 0 0 1 8 2.300M6 6l4 4M10 6l-4 4',
  warn: 'M8 2.800l5.700 10H2.300zM8 6.500v3M8 11v.4', clock: 'M8 2.300a5.700 5.700 0 1 1 0 11.400A5.700 5.700 0 0 1 8 2.300M8 5v3.200l2 1.300', battery: 'M2.500 5h9.500v6H2.500zM13.700 7v2M4.500 7v2',
  clear: 'M3 4h10M3 8h6M3 12h4M11 9.500l3 3M14 9.500l-3 3', popout: 'M3.500 6.500h6v6h-6zM6.500 6.500v-3h6v6h-3', diff: 'M4 3v7M2 5h4M2 12.500h4M10 4.500h4M10 12.500h4M12 10.500v4',
  circle: 'M8 4.500a3.500 3.500 0 1 1 0 7 3.500 3.500 0 0 1 0-7', eye: 'M1.800 8C4.500 3.500 11.500 3.500 14.200 8 11.500 12.500 4.500 12.500 1.800 8M8 6.200a1.800 1.800 0 1 1 0 3.600 1.800 1.800 0 0 1 0-3.600',
  back: 'M10 4L6 8l4 4', more: 'M3.500 8h.1M8 8h.1M12.500 8h.1',
};
function icon(name, size = 16) {
  const s = document.createElementNS(SVG, 'svg');
  s.setAttribute('viewBox', '0 0 16 16'); s.setAttribute('width', size); s.setAttribute('height', size); s.setAttribute('aria-hidden', 'true');
  s.setAttribute('class', 'i');
  const p = document.createElementNS(SVG, 'path');
  p.setAttribute('d', PATHS[name] || '');
  s.append(p);
  return s;
}
// a button that is only an icon: always has a name for the tooltip and for screen readers
function iconButton(name, title, onclick, cls = '') {
  return el(`button.ib${cls ? '.' + cls : ''}`, { type: 'button', title, 'aria-label': title, onclick }, icon(name));
}

// file icons: a few letters or signs in the colour of the kind of file
const KINDS = {
  py: ['py', 1], pyw: ['py', 1], js: ['JS', 2], mjs: ['JS', 2], cjs: ['JS', 2], jsx: ['JS', 2], ts: ['TS', 1], tsx: ['TS', 1], html: ['<>', 3], htm: ['<>', 3],
  vue: ['V', 4], svelte: ['S', 3], css: ['#', 1], scss: ['#', 3], json: ['{}', 2], md: ['M', 1], txt: ['\u2261', 0], yml: ['Y', 3], yaml: ['Y', 3], toml: ['T', 0], ini: ['T', 0],
  sql: ['DB', 4], java: ['J', 3], c: ['C', 1], h: ['H', 1], cpp: ['C+', 1], cs: ['C#', 4], go: ['Go', 1], rs: ['Rs', 3], php: ['P', 1], rb: ['Rb', 3], ps1: ['>_', 1], bat: ['>_', 0],
  cmd: ['>_', 0], sh: ['$', 4], mq5: ['MQ', 4], mq4: ['MQ', 4], mqh: ['MQ', 4], env: ['\u2022\u2022', 2], gitignore: ['g', 0], lock: ['\u2261', 0],
  png: ['\u25A3', 4], jpg: ['\u25A3', 4], jpeg: ['\u25A3', 4], gif: ['\u25A3', 4], webp: ['\u25A3', 4], svg: ['\u25A3', 4], ico: ['\u25A3', 4],
};
function fileIcon(path) {
  const name = path.split('/').pop().toLowerCase();
  const [sign, colour] = KINDS[name.split('.').pop()] || ['\u2261', 0];
  return el(`span.fi.fi${colour}`, { 'aria-hidden': 'true' }, sign);
}

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* older way below */ }
  const t = el('textarea', { style: 'position:fixed;left:-999px' });
  const was = document.activeElement;
  t.value = text; document.body.append(t); t.select();
  const ok = document.execCommand('copy');
  t.remove(); if (was && was.focus) was.focus({ preventScroll: true });
  return ok;
}
function copyButton(getText) {
  const b = iconButton('copy', 'Copy', async () => {
    const ok = await copyText(getText());
    b.replaceChildren(icon(ok ? 'check' : 'cross')); b.title = ok ? 'Copied' : "Couldn't copy";
    setTimeout(() => { b.replaceChildren(icon('copy')); b.title = 'Copy'; }, 1400);
  });
  return b;
}
const store = {
  get(k, d) { try { const v = JSON.parse(localStorage.getItem('angelic.' + k)); return v === null ? d : v; } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem('angelic.' + k, JSON.stringify(v)); } catch (e) { /* nothing depends on it */ } },
};
