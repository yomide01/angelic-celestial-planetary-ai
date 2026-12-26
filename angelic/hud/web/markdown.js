// Markdown for Angelic's replies. It never makes HTML: parse() gives plain data, render() builds elements and puts every
// piece of text in as text. Links work only for web and email addresses, and open through Angelic (the person's own browser).
'use strict';
const Markdown = (() => {
  const LINK = /^(?:https?:\/\/[^\s<>"'`\\^{}|]+|mailto:[^\s<>"'`\\]+@[^\s<>"'`\\]+)$/i;
  const goodLink = (u) => (u.length < 2000 && LINK.test(u) ? u : '');

  // ── inline: [type, ...] pieces ──
  const INLINE = new RegExp([
    '\\\\([\\\\`*_{}\\[\\]()#+\\-.!|~<>])',                                // 1 escaped sign
    '(`+)([^`]|[^`][\\s\\S]*?[^`])\\2(?!`)',                                // 2,3 code
    '!?\\[((?:[^\\[\\]\\\\]|\\\\.|\\[[^\\[\\]]*\\])*)\\]\\(\\s*<?([^\\s()<>]*(?:\\([^\\s()]*\\)[^\\s()<>]*)*)>?(?:\\s+["\'][^"\']*["\'])?\\s*\\)',   // 4,5 link
    '<((?:https?:\\/\\/|mailto:)[^\\s<>]+)>',                               // 6 <link>
    '(https?:\\/\\/[^\\s<>"\'`\\\\^{}|]+)',                                   // 7 bare address
    '(\\*\\*\\*|\\*\\*|__|~~|\\*|_)',                                        // 8 strong / em / strike
  ].join('|'), 'g');

  function inline(text, depth = 0) {
    const out = [];
    const put = (t) => { if (!t) return; const p = out[out.length - 1]; if (p && p[0] === 'text') p[1] += t; else out.push(['text', t]); };
    let at = 0, m;
    const re = new RegExp(INLINE.source, 'g'), alone = new Set();          // marks with no partner further on
    while ((m = re.exec(text))) {
      put(text.slice(at, m.index));
      at = re.lastIndex;
      if (m[1]) put(m[1]);
      else if (m[2]) out.push(['code', m[3].replace(/^ (.*[^ ].*) $/s, '$1').replace(/\n/g, ' ')]);
      else if (m[5] !== undefined) {
        const url = goodLink(m[5]);
        if (url) out.push(['link', url, depth < 4 ? inline(m[4] || url, depth + 1) : [['text', m[4]]]]);
        else put(m[4] || m[5]);                                            // an address of any other kind is just words
      } else if (m[6]) { const u = goodLink(m[6]); if (u) out.push(['link', u, [['text', m[6].replace(/^mailto:/i, '')]]]); else put(m[0]); }
      else if (m[7]) {
        let u = m[7].replace(/[.,;:!?*_~]+$/, '');
        while (u.endsWith(')') && (u.match(/\)/g) || []).length > (u.match(/\(/g) || []).length) u = u.slice(0, -1);
        re.lastIndex = at = m.index + u.length;
        out.push(['link', u, [['text', u]]]);
      } else {
        const mark = m[8], before = text[m.index - 1] || ' ', after = text[at] || ' ';
        const word = mark[0] === '_' && /\w/.test(before);                 // snake_case stays as it is
        let end = -1;
        if (!word && !/\s/.test(after) && depth < 6 && !alone.has(mark)) {
          for (let i = text.indexOf(mark, at); i !== -1; i = text.indexOf(mark, i + mark.length)) {
            if (i === at || /\s/.test(text[i - 1]) || text[i - 1] === '\\') continue;
            if (mark.length === 1 && (text[i + 1] === mark || text[i - 1] === mark)) { i++; continue; }
            if (mark[0] === '_' && /\w/.test(text[i + mark.length] || ' ')) continue;
            end = i; break;
          }
          if (end < 0) alone.add(mark);
        }
        if (end < 0) { put(mark); continue; }
        const inner = inline(text.slice(at, end), depth + 1);
        out.push(mark === '***' ? ['strong', [['em', inner]]] : [mark === '~~' ? 'del' : mark.length === 2 ? 'strong' : 'em', inner]);
        re.lastIndex = at = end + mark.length;
      }
    }
    put(text.slice(at));
    return out;
  }

  // ── blocks ──
  const FENCE = /^( {0,3})(`{3,}|~{3,})\s*([^`]*)$/, ITEM = /^(\s*)([-*+\u2022]|\d{1,9}[.)])\s+(.*)$/, HEAD = /^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
  const RULE = /^ {0,3}([-*_])(?:\s*\1){2,}\s*$/, SEP = /^\s*\|?\s*:?-{1,}:?\s*(?:\|\s*:?-{1,}:?\s*)*\|?\s*$/;
  const cells = (row) => {
    const out = []; let cur = '', code = false;
    const s = row.trim().replace(/^\|/, '').replace(/\|$/, '');
    for (let i = 0; i < s.length; i++) {
      if (s[i] === '\\' && s[i + 1] === '|') { cur += '|'; i++; continue; }
      if (s[i] === '`') code = !code;
      if (s[i] === '|' && !code) { out.push(cur.trim()); cur = ''; } else cur += s[i];
    }
    out.push(cur.trim());
    return out;
  };
  const width = (s) => s.replace(/\t/g, '    ').length;

  function parse(text, depth = 0) {
    const lines = String(text).replace(/\r\n?/g, '\n').split('\n'), out = [];
    let i = 0;
    const starts = (l, n) => FENCE.test(l) || HEAD.test(l) || RULE.test(l) || /^ {0,3}>/.test(l) || ITEM.test(l) || (l.includes('|') && n !== undefined && SEP.test(n) && n.includes('-') && n.includes('|'));
    while (i < lines.length) {
      const l = lines[i];
      let m;
      if (!l.trim()) { i++; continue; }
      if ((m = FENCE.exec(l))) {
        const body = [], pad = m[1].length, close = new RegExp(`^ {0,3}${m[2][0] === '~' ? '~' : '`'}{${m[2].length},}\\s*$`);
        i++;
        while (i < lines.length && !close.test(lines[i])) { body.push(lines[i].slice(0, pad).trim() ? lines[i] : lines[i].slice(pad)); i++; }
        i++;
        out.push({ t: 'code', lang: (m[3].trim().split(/[\s{]/)[0] || '').slice(0, 30), text: body.join('\n') });
      } else if ((m = HEAD.exec(l))) { out.push({ t: 'h', n: m[1].length, c: inline(m[2]) }); i++; }
      else if (RULE.test(l)) { out.push({ t: 'hr' }); i++; }
      else if (/^ {0,3}>/.test(l)) {
        const body = [];
        while (i < lines.length && lines[i].trim() && (/^ {0,3}>/.test(lines[i]) || !starts(lines[i], lines[i + 1]))) { body.push(lines[i].replace(/^ {0,3}> ?/, '')); i++; }
        out.push({ t: 'quote', c: depth < 6 ? parse(body.join('\n'), depth + 1) : [{ t: 'p', c: [['text', body.join('\n')]] }] });
      } else if ((m = ITEM.exec(l))) {
        const base = width(m[1]), ordered = /\d/.test(m[2]), list = { t: 'list', ordered, start: ordered ? parseInt(m[2], 10) : 1, items: [] };
        while (i < lines.length) {
          m = ITEM.exec(lines[i]);
          if (!m || width(m[1]) > base + 1 || width(m[1]) < base - 1 || /\d/.test(m[2]) !== ordered || RULE.test(lines[i])) break;
          const body = [m[3]], indent = width(m[1]) + m[2].length + 1;
          i++;
          while (i < lines.length) {
            const n = lines[i];
            if (!n.trim()) {                                                 // an empty line belongs to the item only if more of it follows
              const next = lines[i + 1];
              if (next !== undefined && next.trim() && width(/^\s*/.exec(next)[0]) >= Math.min(indent, base + 2)) { body.push(''); i++; continue; }
              break;
            }
            const w = width(/^\s*/.exec(n)[0]);
            if (w >= base + 2) body.push(n.replace(/\t/g, '    ').slice(Math.min(w, indent)));
            else if (starts(n, lines[i + 1])) break;
            else body.push(n.trim());
            i++;
          }
          let done = null; const box = /^\[([ xX])\]\s+/.exec(body[0]);
          if (box) { done = box[1] !== ' '; body[0] = body[0].slice(box[0].length); }
          list.items.push({ done, c: depth < 8 ? parse(body.join('\n'), depth + 1) : [{ t: 'p', c: [['text', body.join('\n')]] }] });
          if (i < lines.length && !lines[i].trim()) {                        // items may have one empty line between them
            const n = ITEM.exec(lines[i + 1] || '');
            if (n && Math.abs(width(n[1]) - base) < 2 && /\d/.test(n[2]) === ordered) i++;
          }
        }
        if (!list.items.length) { out.push({ t: 'p', c: inline(l) }); i++; } else out.push(list);
      } else if (l.includes('|') && lines[i + 1] !== undefined && lines[i + 1].includes('-') && SEP.test(lines[i + 1]) && cells(l).length === cells(lines[i + 1]).length) {
        const head = cells(l), align = cells(lines[i + 1]).map((c) => (/^:.*:$/.test(c) ? 'center' : /:$/.test(c) ? 'right' : '')), rows = [];
        i += 2;
        while (i < lines.length && lines[i].trim() && lines[i].includes('|')) { rows.push(cells(lines[i])); i++; }
        out.push({ t: 'table', align, head: head.map((c) => inline(c)), rows: rows.map((r) => head.map((_, k) => inline(r[k] || ''))) });
      } else {
        const body = [l]; i++;
        while (i < lines.length && lines[i].trim() && !starts(lines[i], lines[i + 1])) { body.push(lines[i]); i++; }
        out.push({ t: 'p', c: inline(body.map((x) => x.trim()).join('\n')) });
      }
    }
    return out;
  }

  // ── elements ──
  const host = (u) => { try { return new URL(u).host.replace(/^www\./, ''); } catch (e) { return ''; } };
  function link(url, kids) {
    const a = el('a', { href: url, title: url, rel: 'noreferrer noopener' });
    a.dataset.url = url;                                                       // opened by the one click handler in panel.js
    inlineTo(a, kids);
    const said = /(?:https?:\/\/|www\.)?((?:[\w-]+\.)+[a-z]{2,})/i.exec(a.textContent), real = host(url);
    if (said && real && !(`.${real}`).endsWith(`.${said[1].toLowerCase().replace(/^www\./, '')}`) && /^\s*(https?:|www\.|[\w-]+(\.[\w-]+)+\s*$)/i.test(a.textContent)) {
      const f = document.createDocumentFragment();                           // it says one site and goes to another: say so
      f.append(a, el('span.realhost', null, ` (${real})`));
      return f;
    }
    return a;
  }
  function inlineTo(box, list) {
    for (const p of list) {
      if (p[0] === 'text') p[1].split('\n').forEach((s, i) => { if (i) box.append(el('br')); box.append(s); });
      else if (p[0] === 'code') box.append(el('code', null, p[1]));
      else if (p[0] === 'link') box.append(link(p[1], p[2]));
      else { const n = el(p[0]); inlineTo(n, p[1]); box.append(n); }
    }
  }
  function codeBlock(text, lang) {
    const name = Highlight.languageNamed(lang), pre = el('pre', { tabindex: '0' }, el('code'));
    pre.firstChild.append(text.length < 60000 ? Highlight.block(text, name) : text);
    return el('div.cb', null, el('div.cbh', null, el('span', null, name === 'text' ? (lang || 'Text') : Highlight.info(name).name), copyButton(() => text)), pre);
  }
  function blocksTo(box, list) {
    for (const b of list) {
      if (b.t === 'p') { const n = el('p'); inlineTo(n, b.c); box.append(n); }
      else if (b.t === 'h') { const n = el(`h${Math.min(6, b.n + 1)}`); inlineTo(n, b.c); box.append(n); }
      else if (b.t === 'hr') box.append(el('hr'));
      else if (b.t === 'code') box.append(codeBlock(b.text, b.lang));
      else if (b.t === 'quote') { const n = el('blockquote'); blocksTo(n, b.c); box.append(n); }
      else if (b.t === 'list') {
        const n = el(b.ordered ? 'ol' : 'ul', b.ordered && b.start !== 1 ? { start: b.start } : null);
        for (const it of b.items) {
          const li = el('li');
          if (it.done !== null) { li.className = 'task'; li.append(el(`span.box${it.done ? '.on' : ''}`, { role: 'img', 'aria-label': it.done ? 'done' : 'to do' }, it.done ? icon('check', 11) : '')); }
          if (it.c.length && it.c[0].t === 'p') { inlineTo(li, it.c[0].c); blocksTo(li, it.c.slice(1)); } else blocksTo(li, it.c);
          n.append(li);
        }
        box.append(n);
      } else if (b.t === 'table') {
        const row = (tag, cs) => el('tr', null, ...cs.map((c, k) => { const n = el(tag, b.align[k] ? { class: `al-${b.align[k]}` } : null); inlineTo(n, c); return n; }));
        box.append(el('div.tw', { tabindex: '0' }, el('table', null, el('thead', null, row('th', b.head)), el('tbody', null, ...b.rows.map((r) => row('td', r))))));
      }
    }
  }
  function render(text) { const f = document.createDocumentFragment(); blocksTo(f, parse(text)); return f; }
  return { parse, inline, render, goodLink };
})();
if (typeof module !== 'undefined') module.exports = Markdown;
