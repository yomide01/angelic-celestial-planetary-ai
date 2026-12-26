// The Code view: a workbench for the projects in Documents\Code. Files, tabs, editor, search, changes, problems, Angelic's
// live steps and a terminal. Everything it knows comes from Bridge (hud/workbench.py), which only ever looks inside a project.
'use strict';
const Workbench = (() => {
  const S = { project: '', projects: [], files: [], empty: [], coder: '', dirs: new Set(), open: new Set(), tabs: [], tab: null, view: 'files', bottom: 'terminal', git: new Map(), angelic: new Map(), problems: [],
    branch: '', cwd: '', on: false, runs: new Map(), steps: [], history: [], back: -1, url: '', built: false };
  const N = {};                                                       // the elements that change
  const call = async (name, ...args) => {
    const a = api();
    if (!a || !a[name]) return { ok: false, error: 'Angelic needs a restart before this works.' };
    try { return await a[name](...args); } catch (e) { return { ok: false, error: String((e && e.message) || e) }; }
  };
  const say = (t) => window.angelic && window.angelic.toast(t);
  const base = (p) => p.split('/').pop(), folder = (p) => p.split('/').slice(0, -1).join('/');
  const current = () => (S.on && S.tab && S.tab.ed) || null;

  // ── the frame ──
  function build() {
    if (S.built) return;
    S.built = true;
    const act = (id, ic, name) => { const b = iconButton(ic, name, () => showSide(id)); b.dataset.view = id; return b; };
    N.project = el('button.wb-proj', { type: 'button', title: 'Switch project', 'aria-haspopup': 'listbox', onclick: pickProject }, el('span', null, 'No project'), icon('down', 12));
    N.quick = el('button.wb-quick', { type: 'button', title: 'Go to file (Ctrl+P)', onclick: () => palette('') }, icon('search', 13), el('span', null, 'Go to file'), el('kbd', null, 'Ctrl+P'));
    N.chat = iconButton('chat', 'Show or hide the chat', () => window.angelic.chat());
    N.act = el('nav.wb-act', { 'aria-label': 'Views' }, act('files', 'files', 'Explorer (Ctrl+Shift+E)'), act('search', 'search', 'Search (Ctrl+Shift+F)'), act('changes', 'branch', 'Changes (Ctrl+Shift+G)'), iconButton('globe', 'Preview the site', () => openPreview()));
    N.badge = el('i.badge', { hidden: true }); N.act.children[2].append(N.badge);
    N.tree = el('div.tree', { role: 'tree', tabindex: '0', 'aria-label': 'Files' });
    N.q = el('input', { type: 'text', placeholder: 'Search in files', 'aria-label': 'Search in files', spellcheck: 'false' });
    N.qcase = toggle('Aa', 'Match case', runSearch); N.qword = toggle('ab', 'Whole word', runSearch);
    N.qinfo = el('div.side-note'); N.qlist = el('div.results');
    N.changes = el('div.changes');
    N.sides = {
      files: el('div.side', null, el('div.side-h', null, el('span', null, 'Explorer'), iconButton('newfile', 'New file', () => newFile()), iconButton('newfolder', 'New folder', () => newFile(true)), iconButton('refresh', 'Refresh', () => refresh()), iconButton('collapse', 'Close all folders', () => { S.open.clear(); drawTree(); }), iconButton('external', 'Open in VS Code', vscode)), N.tree),
      search: el('div.side', null, el('div.side-h', null, el('span', null, 'Search')), el('div.side-in', null, N.q, N.qcase, N.qword), N.qinfo, N.qlist),
      changes: el('div.side', null, el('div.side-h', null, el('span', null, 'Changes'), iconButton('refresh', 'Refresh', () => loadChanges())), N.changes),
    };
    N.side = el('aside.wb-side', null, ...Object.values(N.sides));
    N.tabs = el('div.wb-tabs', { role: 'tablist' }); N.crumb = el('div.wb-crumb'); N.main = el('div.wb-editor');
    N.bar = el('div.wb-bar', { hidden: true, role: 'alert' });
    N.problems = el('div.pane.problems'); N.output = el('div.pane.output', { tabindex: '0' }); N.termlog = el('div.termlog', { tabindex: '0' });
    N.prompt = el('label', { for: 'termin' }); N.input = el('input', { id: 'termin', type: 'text', spellcheck: 'false', autocomplete: 'off', 'aria-label': 'Command' });
    N.stop = el('button.btn.small', { type: 'button', hidden: true, onclick: stopRuns, title: 'Stop (Ctrl+C)' }, 'Stop');
    N.terminal = el('div.pane.terminal', null, N.termlog, el('form.termbar', { onsubmit: (e) => { e.preventDefault(); runCommand(N.input.value); } }, N.prompt, N.input, N.stop));
    const ptab = (id, name) => el('button.ptab', { type: 'button', role: 'tab', 'data-p': id, onclick: () => showBottom(id) }, el('span', null, name), el('i'));
    N.ptabs = el('div.ptabs', { role: 'tablist' }, ptab('problems', 'Problems'), ptab('output', "Angelic's steps"), ptab('terminal', 'Terminal'), el('span.sp'), iconButton('clear', 'Clear', clearBottom), iconButton('close', 'Close (Ctrl+J)', () => toggleBottom(false)));
    N.bottom = el('section.wb-bottom', { 'aria-label': 'Problems, steps and terminal' }, N.ptabs, N.problems, N.output, N.terminal);
    N.center = el('div.wb-center', null, N.tabs, N.crumb, N.bar, N.main, sash('h', 'bottom'), N.bottom);
    N.branch = el('button.st', { type: 'button', title: 'Changes', onclick: () => showSide('changes', true) }, icon('branch', 13), el('span'));
    N.count = el('button.st', { type: 'button', title: 'Problems', onclick: () => showBottom('problems') });
    N.busy = el('span.st.quiet'); N.pos = el('button.st', { type: 'button', title: 'Go to line (Ctrl+G)', onclick: () => palette(':') }); N.coder = el('select.st', { 'aria-label': 'Who writes the code', title: 'Who writes the code', onchange: async () => { const r = await call('code_coder', N.coder.value); if (r.ok) S.coder = N.coder.value; else { N.coder.value = S.coder; say(r.error); } } },
      el('option', { value: '' }, 'Coder: Angelic chooses'), el('option', { value: 'angelic' }, 'Coder: Angelic'), el('option', { value: 'opencode' }, 'Coder: OpenCode'));
    N.lang = el('span.st'); N.enc = el('span.st.enc');
    N.status = el('footer.wb-status', null, N.branch, N.count, N.coder, N.busy, el('span.sp'), N.pos, N.enc, N.lang);
    $('work').append(
      el('div.wb-title', null, N.project, N.quick, el('span.sp'), iconButton('side', 'Show or hide the sidebar (Ctrl+B)', () => toggleSide()), iconButton('panel', 'Show or hide the terminal (Ctrl+J)', () => toggleBottom()), N.chat, iconButton('max', 'Bigger / back', () => call('panel_max')), iconButton('back', 'Back to the chat', () => window.angelic.code(false)), iconButton('close', 'Hide', () => api() && api().hide_panel())),
      el('div.wb-main', null, N.act, N.side, sash('v', 'side'), N.center), N.status);
    N.side.style.width = `${store.get('side', 210)}px`; N.bottom.style.height = `${store.get('bottom', 190)}px`;
    let wait; N.q.addEventListener('input', () => { clearTimeout(wait); wait = setTimeout(runSearch, 300); });
    N.q.addEventListener('keydown', (e) => { if (e.key === 'Enter') { clearTimeout(wait); runSearch(); } });
    N.input.addEventListener('keydown', termKeys); N.tree.addEventListener('keydown', treeKeys);
    N.tree.addEventListener('contextmenu', (e) => { const row = e.target.closest('.row'); if (row && rowPath(row)) { e.preventDefault(); menu(row, e.clientX, e.clientY); } });
    document.addEventListener('keydown', keys, true);
    $('work').addEventListener('click', refs);
    new ResizeObserver(() => {
      const w = $('work').clientWidth, h = $('work').clientHeight; if (!w) return;
      const slim = w < 640, was = $('work').classList.contains('slim');
      $('work').classList.toggle('slim', slim); $('work').classList.toggle('tight', w < 480); $('work').classList.toggle('low', h < 460);
      if (slim !== was) toggleSide(!slim);
      if (S.tab && S.tab.kind === 'diff' && S.tab.wide !== (N.main.clientWidth > 780)) drawDiff(S.tab);
    }).observe($('work'));
    showBottom('terminal'); showSide('files', true); prompt(); drawTab();
  }
  function toggle(sign, name, fn) { const b = el('button.tg', { type: 'button', title: name, 'aria-label': name, 'aria-pressed': 'false', onclick: () => { b.setAttribute('aria-pressed', String(!pressed(b))); fn(); } }, sign); return b; }
  const pressed = (b) => b.getAttribute('aria-pressed') === 'true';
  function sash(kind, what) {
    const s = el(`div.sash.${kind}`, { role: 'separator', 'aria-orientation': kind === 'v' ? 'vertical' : 'horizontal', tabindex: '0', 'aria-label': 'Resize' });
    const box = () => (what === 'side' ? N.side : N.bottom), size = (px) => {
      const most = kind === 'v' ? $('work').clientWidth * 0.6 : N.center.clientHeight - 120;
      const v = Math.round(Math.max(kind === 'v' ? 130 : 70, Math.min(most, px)));
      box().style[kind === 'v' ? 'width' : 'height'] = `${v}px`; store.set(what, v);
    };
    s.addEventListener('pointerdown', (e) => {
      const at = kind === 'v' ? e.clientX : e.clientY, was = kind === 'v' ? box().offsetWidth : box().offsetHeight;
      s.setPointerCapture(e.pointerId); e.preventDefault();
      const move = (m) => size(kind === 'v' ? was + m.clientX - at : was - m.clientY + at), up = () => { s.removeEventListener('pointermove', move); s.removeEventListener('pointerup', up); };
      s.addEventListener('pointermove', move); s.addEventListener('pointerup', up);
    });
    s.addEventListener('keydown', (e) => { const by = { ArrowLeft: -20, ArrowUp: 20, ArrowRight: 20, ArrowDown: -20 }[e.key]; if (by) { e.preventDefault(); size((kind === 'v' ? box().offsetWidth : box().offsetHeight) + by); } });
    return s;
  }
  function showSide(id, stay) {
    if (S.view === id && !stay && !N.side.hidden) return toggleSide(false);
    S.view = id; toggleSide(true);
    for (const k in N.sides) N.sides[k].hidden = k !== id;
    if (id === 'search') { N.q.focus(); N.q.select(); } else if (id === 'changes') loadChanges();
    return undefined;
  }
  function toggleSide(on = N.side.hidden) { N.side.hidden = !on; for (const b of N.act.children) b.classList.toggle('on', on && b.dataset.view === S.view); }
  function showBottom(id) {
    S.bottom = id; toggleBottom(true);
    for (const b of N.ptabs.querySelectorAll('.ptab')) { const on = b.dataset.p === id; b.classList.toggle('on', on); b.setAttribute('aria-selected', String(on)); }
    N.problems.hidden = id !== 'problems'; N.output.hidden = id !== 'output'; N.terminal.hidden = id !== 'terminal';
    if (id === 'output') N.output.scrollTop = N.output.scrollHeight;
  }
  function toggleBottom(on = N.bottom.hidden) { N.bottom.hidden = !on; N.bottom.previousSibling.hidden = !on; }
  function clearBottom() { if (S.bottom === 'terminal') { for (const n of [...N.termlog.children]) if (!n.dataset.live) n.remove(); } else if (S.bottom === 'output') { S.steps = []; N.output.replaceChildren(); countSteps(); } }

  // ── opening the view, choosing a project ──
  async function show(on) {
    S.on = on;
    if (!on) return;
    build();
    const r = await call('code_state');
    if (!r.ok) { if (!S.project) message(r.error); return; }
    S.projects = r.projects; S.coder = N.coder.value = r.coder || '';
    const want = r.project || S.project || store.get('project', '');
    if (want && r.projects.includes(want) && want !== S.project) await setProject(want, false);
    else if (!S.project && r.projects.length) await setProject(r.projects[0], false);
    else if (S.project) refresh();
    else message('');
  }
  async function setProject(name, chosen = true) {
    if (name === S.project) return;
    for (const t of S.tabs) keepDraft(t);
    if (chosen && S.tabs.some((t) => t.dirty && !hasDraft(t)) && !window.confirm(`You have unsaved changes in ${S.project}. Leave them?`)) return;
    for (const t of S.tabs) if (t.ed) t.ed.destroy();
    Object.assign(S, { project: name, tabs: [], tab: null, open: new Set(), cwd: '', url: '', problems: [], files: [], empty: [] });
    S.git.clear(); S.angelic.clear();
    store.set('project', name);
    N.project.firstChild.textContent = name; prompt();
    if (chosen) call('code_choose', name);
    drawTabs(); drawTab();
    await refresh();
    for (const p of store.get('tabs.' + name, []).filter((x) => S.files.includes(x)).slice(0, 8)) await openFile(p, { quiet: true });
    if (S.tabs.length) activate(S.tabs[0], false);
  }
  function pickProject() { palette('', S.projects.map((p) => ({ name: p, note: p === S.project ? 'open now' : '', go: () => setProject(p) })), 'Switch project'); }
  async function vscode() { if (S.project) { const r = await call('code_vscode', S.project); say(r.ok ? `Opened ${S.project} in VS Code.` : r.error); } }
  let busy = null, again = false;
  function refresh() {                                                // one at a time; asked for in between: once more after it
    if (busy) { again = true; return busy; }
    busy = (async () => {
      const p = S.project; if (!p) return;
      const r = await call('code_tree', p);
      if (r.ok && p === S.project) {
        S.files = r.files; S.empty = r.empty || []; S.more = r.more; S.branch = r.branch; N.branch.lastChild.textContent = r.branch || 'no git'; drawTree();
        for (const t of [...S.tabs]) if (t.kind === 'file') await freshen(t);
        await loadChanges(); await loadProblems();
      } else if (!r.ok) message(r.error);
    })().finally(() => { busy = null; if (again) { again = false; refresh(); } });
    return busy;
  }
  function message(text) {
    N.main.replaceChildren(el('div.wb-empty', null, el('p', null, text || (S.projects.length ? 'Choose a project to start.' : 'No projects yet. Ask Angelic to build something and it appears here.'))));
  }

  // ── the file tree ──
  function drawTree() {
    if (N.tree.querySelector('.row.new')) { S.redraw = true; return; }                          // a name is being typed: draw when that's over
    S.redraw = false;
    const top = { dirs: new Map(), files: [] };
    for (const f of S.files) { const parts = f.split('/'); let n = top; for (const d of parts.slice(0, -1)) { if (!n.dirs.has(d)) n.dirs.set(d, { dirs: new Map(), files: [] }); n = n.dirs.get(d); } n.files.push(f); }
    for (const e of S.empty) { let n = top; for (const d of e.split('/')) { if (!n.dirs.has(d)) n.dirs.set(d, { dirs: new Map(), files: [] }); n = n.dirs.get(d); } }
    const rows = [], touched = new Set([...S.angelic.keys(), ...S.git.keys()].map(folder));
    const walk = (n, path, deep) => {
      for (const [d, sub] of n.dirs) {
        const p = path ? `${path}/${d}` : d, open = S.open.has(p);
        const hot = [...touched].some((t) => t === p || t.startsWith(p + '/'));
        rows.push(el(`div.row.dir${hot ? '.hot' : ''}`, { role: 'treeitem', 'aria-expanded': String(open), 'aria-level': deep + 1, 'data-d': p, style: `--d:${deep}` }, icon(open ? 'down' : 'right', 12), el('span.nm', null, d)));
        if (open) walk(sub, p, deep + 1);
      }
      for (const f of n.files) {
        const mark = S.git.get(f) || S.angelic.get(f);
        rows.push(el(`div.row${S.tab && S.tab.path === f && S.tab.kind === 'file' ? '.on' : ''}${mark ? '.m' + mark : ''}`, { role: 'treeitem', 'aria-level': deep + 1, 'data-f': f, title: f + (S.angelic.has(f) ? '\nChanged by Angelic since it started' : ''), style: `--d:${deep}` },
          fileIcon(f), el('span.nm', null, base(f)), S.angelic.has(f) ? el('i.dot', { 'aria-label': 'changed by Angelic' }) : null, mark ? el('b', null, mark) : null));
      }
    };
    walk(top, '', 0);
    if (S.more) rows.push(el('div.side-note', null, 'Only the first 4000 files are listed.'));
    if (!S.files.length && !S.empty.length && S.project) rows.push(el('div.side-note', null, 'This project is empty.'));
    const at = N.tree.scrollTop; N.tree.replaceChildren(...rows); N.tree.scrollTop = at;
    const cur = N.tree.querySelector(`[data-k]`) || N.tree.querySelector('.on'); if (cur) cur.classList.add('cur');
  }
  function treeRow(row) {
    if (row.dataset.d) { const d = row.dataset.d; if (S.open.has(d)) S.open.delete(d); else S.open.add(d); drawTree(); const n = [...N.tree.children].find((x) => x.dataset.d === d); if (n) n.classList.add('cur'); }
    else openFile(row.dataset.f);
  }
  function treeKeys(e) {
    const rows = [...N.tree.querySelectorAll('.row')]; if (!rows.length || e.target.tagName === 'INPUT') return;
    let i = rows.findIndex((r) => r.classList.contains('cur'));
    const cur = rows[i];
    if (cur && e.key === 'F2') { e.preventDefault(); rename(cur); return; }
    if (cur && e.key === 'Delete') { e.preventDefault(); remove(rowPath(cur)); return; }
    if (cur && (e.key === 'ContextMenu' || (e.key === 'F10' && e.shiftKey))) { e.preventDefault(); const b = cur.getBoundingClientRect(); menu(cur, b.left + 30, b.bottom); return; }
    if (e.key === 'ArrowDown') i++; else if (e.key === 'ArrowUp') i = i < 0 ? 0 : i - 1; else if (e.key === 'Home') i = 0; else if (e.key === 'End') i = rows.length - 1;
    else if (cur && (e.key === 'Enter' || (e.key === 'ArrowRight' && cur.dataset.d && !S.open.has(cur.dataset.d)) || (e.key === 'ArrowLeft' && cur.dataset.d && S.open.has(cur.dataset.d)))) { e.preventDefault(); treeRow(cur); return; } else return;
    e.preventDefault(); i = Math.max(0, Math.min(rows.length - 1, i));
    if (cur) cur.classList.remove('cur'); rows[i].classList.add('cur'); rows[i].scrollIntoView({ block: 'nearest' });
  }
  // rename and delete: right click, F2 and Delete in the tree
  const rowPath = (row) => row.dataset.f || row.dataset.d;
  const under = (p, at) => p === at || p.startsWith(at + '/');
  function menu(row, x, y) {
    closeMenu();
    const p = rowPath(row); if (!p) return;
    const item = (name, key, go) => el('button', { type: 'button', role: 'menuitem', onclick: () => { closeMenu(); go(); } }, el('span', null, name), el('kbd', null, key));
    const m = el('div.wb-menu', { role: 'menu', onkeydown: (e) => {
      const all = [...m.children], i = all.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.stopPropagation(); closeMenu(); N.tree.focus(); }
      else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); all[(i + (e.key === 'ArrowDown' ? 1 : -1) + all.length) % all.length].focus(); }
    } }, item('Rename or move', 'F2', () => rename(row)), item('Delete', 'Del', () => remove(p)));
    $('work').append(m);
    const box = $('work').getBoundingClientRect();
    m.style.left = `${Math.max(4, Math.min(x - box.left, box.width - m.offsetWidth - 4))}px`; m.style.top = `${Math.max(4, Math.min(y - box.top, box.height - m.offsetHeight - 4))}px`;
    m.firstChild.focus();
    document.addEventListener('mousedown', offMenu, true);
  }
  function offMenu(e) { if (!e.target.closest('.wb-menu')) closeMenu(); }
  function closeMenu() { document.removeEventListener('mousedown', offMenu, true); const m = $('work').querySelector('.wb-menu'); if (m) m.remove(); }
  function rename(row) {
    const from = rowPath(row), project = S.project;
    if (S.tabs.some((t) => t.dirty && under(t.path || '', from))) { say('Save the open changes in it first.'); return; }
    const box = el('input', { type: 'text', 'aria-label': 'New name', spellcheck: 'false' }); box.value = from;
    const edit = el('div.row.new', null, icon('edit'), box); let over = false; const done = () => { if (!over) { over = true; edit.replaceWith(row); drawTree(); } };
    box.addEventListener('keydown', async (e) => {
      e.stopPropagation();
      if (e.key === 'Escape') { done(); N.tree.focus(); return; }
      const to = box.value.trim().replace(/\\/g, '/');
      if (e.key !== 'Enter' || !to) return;
      if (to === from) { done(); return; }
      const r = await call('code_rename', project, from, to);
      if (!r.ok) { say(r.error); return; }
      done();
      for (const t of S.tabs) if (t.path && under(t.path, from)) { t.path = r.path + t.path.slice(from.length); t.lang = t.ed ? t.lang : Highlight.languageOf(t.path); }
      keepTabs(); drawTabs(); await refresh();
    });
    box.addEventListener('blur', () => setTimeout(done, 200));
    row.replaceWith(edit); box.focus(); const cut = from.lastIndexOf('/') + 1, dot = from.lastIndexOf('.'); box.setSelectionRange(cut, dot > cut ? dot : from.length);
  }
  function remove(p) {
    const n = S.files.filter((f) => under(f, p)).length, open = S.tabs.some((t) => t.dirty && under(t.path || '', p)), project = S.project;
    bar(`Delete ${p}${n > 1 ? ` (${n} files)` : ''}${open ? ', which has unsaved changes' : ''}? It goes to the Recycle Bin.`, [['Delete', async () => {
      bar(); const r = await call('code_delete', project, p);
      if (!r.ok) { say(r.error); return; }
      for (const t of S.tabs.filter((x) => under(x.path || '', p))) closeTab(t, true);
      await refresh();
    }], ['Cancel', () => bar()]]);
    const b = N.bar.querySelector('button:last-child'); if (b) b.focus();
  }
  function newFile(dir = false) {
    if (!S.project) return;
    const at = S.tab && S.tab.path && folder(S.tab.path), box = el('input', { type: 'text', 'aria-label': `Name of the new ${dir ? 'folder' : 'file'}`, placeholder: dir ? 'folder' : 'folder/name.js', spellcheck: 'false' });
    box.value = at ? at + '/' : '';
    const row = el('div.row.new', null, icon(dir ? 'newfolder' : 'newfile'), box), done = () => { row.remove(); if (S.redraw) drawTree(); };
    box.addEventListener('keydown', async (e) => {
      e.stopPropagation();
      if (e.key === 'Escape') { done(); return; }
      if (e.key !== 'Enter' || !box.value.trim()) return;
      const p = box.value.trim().replace(/\\/g, '/'), r = await call(dir ? 'code_folder' : 'code_new', S.project, p);
      if (!r.ok) { say(r.error); return; }
      done(); if (dir) for (let d = folder(p); d; d = folder(d)) S.open.add(d);
      await refresh(); if (!dir) openFile(p);
    });
    box.addEventListener('blur', () => setTimeout(done, 200));
    N.tree.prepend(row); N.tree.scrollTop = 0; box.focus();
  }

  // ── drafts: what isn't saved yet survives a restart, a crash and another project ──
  // (never for files that hold keys: those would lie readable in the panel's own storage)
  const KEYS = /(^|\/)(\.env[^/]*|[^/]*\.env|[^/]*(secret|credential|token|password)[^/]*|id_(rsa|dsa|ecdsa|ed25519)|[^/]*\.(pem|key|pfx|p12|ppk))$/i;
  const draftKey = (t, project = S.project) => `angelic.draft.${project}/${t.path}`;
  const hasDraft = (t) => { try { return localStorage.getItem(draftKey(t)) !== null; } catch (e) { return false; } };
  function keepDraft(t) {
    clearTimeout(t.later); if (t.kind !== 'file' || !t.ed) return;
    try {
      const text = t.ed.text;
      if (text === t.saved) localStorage.removeItem(draftKey(t)); else if (!KEYS.test(t.path) && text.length < 1e6) localStorage.setItem(draftKey(t), JSON.stringify({ id: t.id, text, at: Date.now() }));
    } catch (e) { if (!t.nodraft) { t.nodraft = true; say(`${base(t.path)}: there's no room to keep unsaved changes. Save it soon.`); } }
  }
  function takeDraft(t) {
    let d = null; try { d = JSON.parse(localStorage.getItem(draftKey(t))); } catch (e) { /* none */ }
    if (!d || typeof d.text !== 'string' || !t.ed || d.text === t.saved) return;
    if (d.id !== t.id) { t.id = d.id; t.stale = true; }                  // the file has changed since: saving asks first
    t.ed.setText(d.text); t.dirty = true; t.back = true;
  }
  addEventListener('pagehide', () => { for (const t of S.tabs) keepDraft(t); });

  // ── tabs ──
  const keepTabs = () => store.set('tabs.' + S.project, S.tabs.filter((x) => x.kind === 'file').map((x) => x.path));
  async function openFile(path, { line = 0, col = 1, len = 0, quiet = false } = {}) {
    let t = S.tabs.find((x) => x.kind === 'file' && x.path === path);
    if (!t) {
      const p = S.project, r = await call('code_read', p, path);
      if (p !== S.project) return;
      t = S.tabs.find((x) => x.kind === 'file' && x.path === path);
      if (!t) {
        if (!r.ok && quiet) return;
        t = { kind: 'file', path, dirty: false, lang: Highlight.languageOf(path) };
        if (!r.ok) t.error = r.error; else if (r.image) t.image = r.image; else { fill(t, r); takeDraft(t); }
        S.tabs.push(t);
      }
    }
    if (quiet) return;
    if ($('work').classList.contains('slim')) toggleSide(false);
    for (let d = folder(path); d; d = folder(d)) S.open.add(d);
    activate(t);
    if (line && t.ed) t.ed.goTo(line, col, len);
  }
  function fill(t, r) {
    Object.assign(t, { id: r.id, enc: r.encoding, eol: r.eol, saved: r.text, dirty: false, stale: false });
    if (t.ed) { t.ed.setText(r.text); return; }
    t.ed = new Editor(r.text, t.lang, {
      change: () => { const d = t.ed.text !== t.saved; if (d !== t.dirty) { t.dirty = d; drawTabs(); } clearTimeout(t.later); t.later = setTimeout(() => { if (S.tabs.includes(t)) keepDraft(t); }, 500); },
      caret: (l, c, n) => { if (S.tab === t) N.pos.textContent = `Ln ${l}, Col ${c}${n ? ` (${n} selected)` : ''}`; },
    });
  }
  function activate(t, focus = true) {
    S.tab = t; drawTabs(); drawTab(); drawTree();
    if (t && t.ed && focus) t.ed.ta.focus({ preventScroll: true });
    if (t) store.set('tabs.' + S.project, S.tabs.filter((x) => x.kind === 'file').map((x) => x.path));
  }
  function closeTab(t, sure) {
    if (t.dirty && !sure) { S.tab = t; drawTabs(); drawTab(); bar(`${base(t.path)} has unsaved changes.`, [['Save', async () => { if (await save(t)) closeTab(t); }], ["Don't save", () => closeTab(t, true)], ['Cancel', () => bar()]]); return; }
    clearTimeout(t.later); try { localStorage.removeItem(draftKey(t)); } catch (e) { /* none */ }
    const i = S.tabs.indexOf(t); S.tabs.splice(i, 1); if (t.ed) t.ed.destroy(); bar();
    if (S.tab === t) S.tab = S.tabs[Math.min(i, S.tabs.length - 1)] || null;
    activate(S.tab); store.set('tabs.' + S.project, S.tabs.filter((x) => x.kind === 'file').map((x) => x.path));
  }
  const title = (t) => (t.kind === 'diff' ? `${base(t.path)} (changes)` : t.kind === 'preview' ? 'Preview' : base(t.path));
  function drawTabs() {
    N.tabs.replaceChildren(...S.tabs.map((t) => {
      const n = el(`div.tab${t === S.tab ? '.on' : ''}${t.dirty ? '.dirty' : ''}`, { role: 'tab', 'aria-selected': String(t === S.tab), title: t.path || 'Preview', onmousedown: (e) => { if (e.button === 1) { e.preventDefault(); closeTab(t); } else if (e.button === 0 && !e.target.closest('button')) { e.preventDefault(); activate(t); } } },
        t.kind === 'preview' ? icon('globe', 14) : t.kind === 'diff' ? icon('diff', 14) : fileIcon(t.path), el('span', null, title(t)), iconButton('close', t.dirty ? 'Close (unsaved changes)' : 'Close (Ctrl+W)', () => closeTab(t), 'x'));
      return n;
    }));
    N.tabs.hidden = !S.tabs.length;
    const on = N.tabs.querySelector('.on'); if (on) on.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }
  function drawTab() {
    const t = S.tab;
    N.crumb.hidden = !t || t.kind === 'preview'; N.pos.hidden = N.enc.hidden = N.lang.hidden = !(t && t.ed);
    bar(); N.crumb.replaceChildren();
    if (!t) { if (S.project) N.main.replaceChildren(hints()); else message(''); return; }
    if (t.path) {
      const parts = t.path.split('/');
      parts.forEach((p, i) => { if (i) N.crumb.append(icon('right', 10)); N.crumb.append(el('span', null, p)); });
      N.crumb.append(el('span.sp'));
    }
    if (t.kind === 'file') {
      if (S.angelic.has(t.path) || S.git.has(t.path)) N.crumb.append(el('button.link', { type: 'button', onclick: () => openDiff(t.path, S.angelic.has(t.path) ? 'angelic' : 'git') }, 'See changes'));
      if (t.lang === 'markdown' && t.ed) N.crumb.append(el('button.link', { type: 'button', onclick: () => { t.read = !t.read; drawTab(); } }, t.read ? 'Edit' : 'Read'));
      if (/\.html?$/i.test(t.path)) N.crumb.append(el('button.link', { type: 'button', onclick: () => openPreview() }, 'Preview'));
      if (t.error) N.main.replaceChildren(el('div.wb-empty', null, el('p', null, t.error), el('button.btn', { type: 'button', onclick: vscode }, 'Open in VS Code')));
      else if (t.image) N.main.replaceChildren(el('div.pic', null, el('img', { src: t.image, alt: t.path })));
      else if (t.read) { const d = el('div.reading.md', { tabindex: '0' }); d.append(Markdown.render(t.ed.text)); N.main.replaceChildren(d); }
      else {
        N.main.replaceChildren(t.ed.root); t.ed.draw(true);
        N.lang.textContent = Highlight.info(t.lang).name; N.enc.textContent = `${{ 'utf-8': 'UTF-8', 'utf-8-sig': 'UTF-8 with BOM', cp1252: 'Windows 1252' }[t.enc] || 'UTF-16'}  ${(t.eol || 'lf').toUpperCase()}`;
        if (t.top !== undefined) t.ed.scroll.scrollTop = t.top;
        t.ed.scroll.onscroll = () => { t.top = t.ed.scroll.scrollTop; };
        t.ed.setProblems(S.problems.filter((p) => p.path === t.path)); t.ed.moved();
        if (t.stale) staleBar(t);
        else if (t.back) bar('Your unsaved changes from last time are back.', [['Save', () => save(t)], ['Drop them', () => { t.back = false; t.ed.setText(t.saved); t.dirty = false; keepDraft(t); drawTabs(); bar(); }], ['OK', () => { t.back = false; bar(); }]]);
      }
    } else if (t.kind === 'diff') drawDiff(t); else drawPreview(t);
  }
  function hints() {
    const row = (k, t) => el('div', null, el('span', null, t), el('kbd', null, k));
    return el('div.wb-empty', null, el('h2', null, S.project), el('div.keys', null, row('Ctrl+P', 'Go to file'), row('Ctrl+Shift+F', 'Search in files'), row('Ctrl+Shift+P', 'All commands'), row('Ctrl+J', 'Terminal'), row('Ctrl+S', 'Save')));
  }
  function bar(text, actions = []) { N.bar.hidden = !text; N.bar.replaceChildren(); if (text) N.bar.append(el('span', null, text), ...actions.map(([n, f]) => el('button.btn.small', { type: 'button', onclick: f }, n))); }
  async function save(t = S.tab, force = false) {
    if (!t || t.kind !== 'file' || !t.ed) return false;
    const text = t.ed.text, r = await call('code_save', S.project, t.path, text, t.id, t.enc, t.eol, force);
    if (r.conflict) { t.stale = true; staleBar(t); return false; }
    if (!r.ok) { say(r.error); return false; }
    Object.assign(t, { id: r.id, enc: r.encoding, saved: text, stale: false }); t.dirty = t.ed.text !== text; t.back = false; keepDraft(t);
    if (S.tab === t) bar(); drawTabs(); soon(); return true;
  }
  function staleBar(t) {
    if (S.tab !== t) return;
    bar('This file changed on disk while you were editing it.', [['Keep mine', () => save(t, true)], ['Load the new one', async () => { const r = await call('code_read', S.project, t.path); if (r.ok) { t.back = false; fill(t, r); keepDraft(t); drawTabs(); drawTab(); } }]]);
  }
  async function freshen(t) {                                             // Angelic may have changed an open file
    if (!S.files.includes(t.path) || !t.ed) return;
    const r = await call('code_read', S.project, t.path);
    if (!r.ok || r.image || r.id === t.id) return;
    if (t.dirty) { t.stale = true; staleBar(t); return; }
    const sel = [t.ed.ta.selectionStart, t.ed.ta.selectionEnd];
    fill(t, r); t.ed.ta.setSelectionRange(...sel.map((x) => Math.min(x, r.text.length))); drawTabs();
  }
  let later; function soon(ms = 400) { clearTimeout(later); later = setTimeout(() => { if (S.on) refresh(); }, ms); }

  // ── changes ──
  async function loadChanges() {
    const p = S.project; if (!p) return;
    const r = await call('code_changes', p);
    if (!r.ok || p !== S.project) return;
    S.git = new Map(r.git.map((x) => [x.path, x.status])); S.angelic = new Map(r.angelic.map((x) => [x.path, x.status]));
    S.branch = r.branch; N.branch.lastChild.textContent = r.branch || 'no git';
    const n = new Set([...S.git.keys(), ...S.angelic.keys()]).size;
    N.badge.hidden = !n; N.badge.textContent = n > 99 ? '99+' : String(n);
    drawTree();
    const row = (from) => (x) => el(`button.chg.m${x.status}`, { type: 'button', title: x.path, onclick: () => openDiff(x.path, from) }, fileIcon(x.path), el('span.nm', null, base(x.path)), el('small', null, folder(x.path)), el('b', { title: { M: 'changed', A: 'new', U: 'new, not in git yet', D: 'deleted' }[x.status] }, x.status));
    const kept = N.msg ? N.msg.value : '';
    N.msg = el('textarea', { rows: '2', placeholder: 'What did you change?', 'aria-label': 'Commit message' }); N.msg.value = kept;
    const commit = el('button.btn.small.primary', { type: 'button', onclick: async () => {
      commit.disabled = true; const c = await call('code_commit', S.project, N.msg.value); commit.disabled = false;
      if (c.ok) N.msg.value = ''; say(c.ok ? 'Committed.' : c.error); loadChanges();
    } }, 'Commit all');
    N.changes.replaceChildren(el('h3', null, "Angelic's changes", el('small', null, 'since it started')), ...(r.angelic.length ? r.angelic.map(row('angelic')) : [el('div.side-note', null, 'None yet.')]),
      ...(r.repo ? [el('h3', null, 'Not committed'), ...(r.git.length ? [el('div.commit', null, N.msg, commit), ...r.git.slice(0, 300).map(row('git'))] : [el('div.side-note', null, 'Everything is committed.')])] : [el('div.side-note', null, "This project doesn't use git.")]));
  }
  async function openDiff(path, from) {
    let t = S.tabs.find((x) => x.kind === 'diff' && x.path === path && x.base === from);
    const r = await call('code_diff', S.project, path, from);
    if (!r.ok) { say(r.error); return; }
    if (!t) { t = { kind: 'diff', path, base: from }; S.tabs.push(t); }
    const split = (s) => { const l = s.split('\n'); if (l.length > 1 && !l[l.length - 1]) l.pop(); return s ? l : []; };
    t.a = split(r.old); t.b = split(r.new); t.rows = diffLines(t.a, t.b); t.shown = new Set(); t.gone = r.gone; t.old = r.old;
    if ($('work').classList.contains('slim')) toggleSide(false);
    activate(t);
  }
  function drawDiff(t) {
    const lang = Highlight.languageOf(t.path), wide = N.main.clientWidth > 780; t.wide = wide;
    const add = t.rows.filter((r) => r[0] === '+').length, del = t.rows.filter((r) => r[0] === '-').length;
    N.crumb.replaceChildren(el('span', null, t.path), el('span.plus', null, `+${add}`), el('span.less', null, `\u2212${del}`), el('small', null, t.base === 'angelic' ? 'compared with before Angelic started' : 'compared with the last commit'), el('span.sp'),
      t.gone ? '' : el('button.link', { type: 'button', onclick: () => openFile(t.path) }, 'Open file'), !t.gone && t.old ? el('button.link', { type: 'button', title: 'Puts the earlier text in the editor. Nothing is written until you save.', onclick: async () => { await openFile(t.path); const x = S.tab; if (x && x.ed) { x.ed.ta.focus(); x.ed.ta.select(); x.ed.insert(t.old); say('This is the earlier version. Save it to keep it.'); } } }, 'Bring back') : '');
    const colour = (lines) => { let st = ''; const long = lines.length > 20000; return lines.map((l) => { if (long) return [['', l]]; const r = Highlight.tokens(l, st, lang); st = r.state; return r.list; }); };
    const A = colour(t.a), B = colour(t.b), out = [], rows = t.rows;
    const words = (x, y) => { let a = 0; const m = Math.min(x.length, y.length); while (a < m && x[a] === y[a]) a++; let e = 0; while (e < m - a && x[x.length - 1 - e] === y[y.length - 1 - e]) e++; return a + e > m * 0.3 ? [[a, x.length - e], [a, y.length - e]] : null; };
    const text = (list, mark) => { const d = el('span.dt'); for (const [c, s, m] of mark && mark[1] > mark[0] ? cut(list, [[mark[0], mark[1], 'w']]) : list) d.append(c || m ? el('span', { class: `${c ? 'h' + c : ''}${m ? ' ' + m : ''}`.trim() }, s) : s); return d; };
    const cell = (kind, no, list, mark) => [el(`span.dn${kind}`, null, no), el(`span.ds${kind}`, null, kind === '.add' ? '+' : kind === '.del' ? '\u2212' : ''), text(list, mark)];
    let i = 0, made = 0;
    while (i < rows.length && made < 6000) {
      if (rows[i][0] === ' ') {
        let j = i; while (j < rows.length && rows[j][0] === ' ') j++;
        const from = i, hide = !t.shown.has(from) && j - i > 9;
        const upto = hide ? (i ? i + 3 : i) : j, on = hide ? (j < rows.length ? j - 3 : j) : j;
        const same = (k) => { const [, x, y] = rows[k]; out.push(el('div.dr', null, ...cell('', String(x + 1), A[x]), ...(wide ? cell('', String(y + 1), B[y]) : []))); made++; };
        for (let k = i; k < upto; k++) same(k);
        if (hide && on > upto) out.push(el('button.dgap', { type: 'button', onclick: () => { t.shown.add(from); const s = N.main.firstChild.scrollTop; drawDiff(t); N.main.firstChild.scrollTop = s; } }, `${on - upto} unchanged lines`));
        for (let k = on; k < j; k++) same(k);
        i = j;
      } else {
        const dels = [], adds = []; while (i < rows.length && rows[i][0] !== ' ') { (rows[i][0] === '-' ? dels : adds).push(rows[i]); i++; }
        const pairs = dels.map((d, k) => (dels.length === adds.length ? words(t.a[d[1]], t.b[adds[k][2]]) : null));
        if (wide) for (let k = 0; k < Math.max(dels.length, adds.length); k++) {
          const d = dels[k], a = adds[k]; made++;
          out.push(el('div.dr', null, ...(d ? cell('.del', String(d[1] + 1), A[d[1]], pairs[k] && pairs[k][0]) : cell('.none', '', [])), ...(a ? cell('.add', String(a[2] + 1), B[a[2]], pairs[k] && pairs[k][1]) : cell('.none', '', []))));
        } else {
          dels.forEach((d, k) => { made++; out.push(el('div.dr', null, ...cell('.del', String(d[1] + 1), A[d[1]], pairs[k] && pairs[k][0]))); });
          adds.forEach((a, k) => { made++; out.push(el('div.dr', null, ...cell('.add', String(a[2] + 1), B[a[2]], pairs[k] && pairs[k][1]))); });
        }
      }
    }
    if (i < rows.length) out.push(el('div.side-note', null, 'The rest is too long to show here.'));
    if (!add && !del) out.splice(0, out.length, el('div.wb-empty', null, el('p', null, 'No differences.')));
    N.main.replaceChildren(el(`div.diff${wide ? '.wide' : ''}`, { tabindex: '0' }, ...out));
  }

  // ── search in files ──
  let asked = 0;
  async function runSearch() {
    const q = N.q.value, n = ++asked; if (!q.trim()) { N.qinfo.textContent = ''; N.qlist.replaceChildren(); return; }
    N.qinfo.textContent = 'Searching';
    const r = await call('code_search', S.project, q, pressed(N.qcase), pressed(N.qword));
    if (n !== asked) return;
    N.qinfo.textContent = !r.ok ? r.error : r.count ? `${r.count}${r.more ? '+' : ''} lines in ${r.files.length} file${r.files.length === 1 ? '' : 's'}` : 'Nothing found';
    N.qlist.replaceChildren(...(r.files || []).map((f) => el('details', { open: true }, el('summary', { title: f.path }, icon('right', 12), fileIcon(f.path), el('span.nm', null, base(f.path)), el('small', null, folder(f.path)), el('b', null, String(f.hits.length))),
      ...f.hits.map((h) => el('button.hitrow', { type: 'button', onclick: () => openFile(f.path, { line: h.line, col: h.col, len: h.len }) }, h.text.slice(0, h.at).trimStart(), el('mark', null, h.text.slice(h.at, h.at + h.len)), h.text.slice(h.at + h.len))))));
  }

  // ── problems ──
  async function loadProblems() {
    const p = S.project; if (!p) return;
    const r = await call('code_problems', p, (S.tab && S.tab.path) || '');
    if (!r.ok || p !== S.project) return;
    S.problems = r.problems;
    const e = r.problems.filter((x) => x.severity === 'error').length, w = r.problems.length - e;
    N.count.replaceChildren(icon('error', 13), String(e), icon('warn', 13), String(w)); N.count.title = `${e} error${e === 1 ? '' : 's'}, ${w} warning${w === 1 ? '' : 's'}`;
    N.ptabs.querySelector('[data-p=problems] i').textContent = r.problems.length || '';
    N.problems.replaceChildren(...r.problems.map((x) => el(`button.prob.${x.severity}`, { type: 'button', onclick: () => openFile(x.path, { line: x.line, col: x.col }) }, icon(x.severity === 'error' ? 'error' : 'warn', 14), el('span.pm', null, x.message), el('small', null, `${x.source}   ${x.path}:${x.line}:${x.col}`))),
      ...(r.problems.length ? [] : [el('div.side-note', null, 'No problems found in the Python, JavaScript and JSON files.')]), ...(r.note ? [el('div.side-note', null, r.note)] : []));
    for (const t of S.tabs) if (t.ed) t.ed.setProblems(r.problems.filter((x) => x.path === t.path));
  }

  // ── Angelic's steps, live ──
  function countSteps() { const live = S.steps.filter((s) => s.live).length; N.busy.textContent = live ? 'Angelic is working in this project' : ''; }
  function stepStart(e) {
    build(); const s = { id: e.id, live: true };
    s.box = el('div.step.live', null, el('div.sh', null, el('span.nm', null, e.title), el('small', null, 'running')));
    addStep(s);
  }
  function addStep(s) {
    S.steps.push(s); if (S.steps.length > 150) S.steps.shift().box.remove();
    const down = N.output.scrollHeight - N.output.scrollTop - N.output.clientHeight < 40;
    N.output.append(s.box); if (down) N.output.scrollTop = N.output.scrollHeight; countSteps();
  }
  function stepDone(e) {
    build(); let s = e.id && S.steps.find((x) => x.id === e.id && x.live);
    if (!s) { s = { id: e.id, box: el('div.step') }; addStep(s); }
    s.live = false;
    const t = new Date(), out = e.out ? el('pre', { tabindex: '0' }, clean(e.out)) : null;
    s.box.className = `step${e.ok ? '' : ' bad'}`;
    s.box.replaceChildren(el('div.sh', null, icon(e.ok ? 'check' : 'cross', 13), el('span.nm', null, e.title), el('small', null, t.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }))));
    if (out) s.box.append(out);
    if (!N.output.hidden) N.output.scrollTop = N.output.scrollHeight;
    countSteps(); if (out) out.scrollTop = out.scrollHeight;
    const name = (e.project || '').split(/[\\/]/).pop();
    if (!S.on) return;
    if (name && name !== S.project && !S.tabs.some((x) => x.dirty)) { call('code_state').then((r) => { if (r.ok && r.projects.includes(name)) { S.projects = r.projects; setProject(name, false); } }); } else soon(700);
  }
  function endSteps() { for (const s of S.steps) if (s.live) { s.live = false; s.box.classList.remove('live'); s.box.querySelector('small').textContent = 'ended'; } if (S.built) countSteps(); }

  // ── the terminal ──
  const clean = (t) => t.replace(/\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07]*\x07|\x1b./g, '').replace(/\r\n/g, '\n').replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, (c) => (c === '\r' ? c : ''));
  function prompt() { N.prompt.textContent = `${S.project || 'no project'}${S.cwd && S.cwd !== '.' ? '\\' + S.cwd.replace(/\//g, '\\') : ''}>`; }
  function linked(text) {                                                  // addresses and file:line become buttons; everything stays text
    const f = document.createDocumentFragment(), re = /(https?:\/\/[^\s<>"'`]+)|((?:File ")?((?:[A-Za-z]:)?[\w.\\/ -]*?[\w-]+\.(?:py|js|mjs|cjs|ts|tsx|jsx|html|css|json|php|go|rs|java|cs|c|cpp|h))(?:", line |[:(])(\d+)(?:[:,](\d+))?)/g;
    let at = 0, m;
    while ((m = re.exec(text))) {
      f.append(text.slice(at, m.index)); at = re.lastIndex;
      if (m[1]) { const u = m[1].replace(/[.,;:)\]]+$/, ''); at -= m[1].length - u.length; re.lastIndex = at; f.append(el('a', { href: u, 'data-url': u }, u)); }
      else { const p = known(m[3]); f.append(p ? el('button.ref', { type: 'button', 'data-ref': p, 'data-line': m[4], 'data-col': m[5] || 1 }, m[0]) : m[0]); }
    }
    f.append(text.slice(at)); return f;
  }
  function known(p) { const s = p.trim().replace(/\\/g, '/').replace(/^\.\//, ''); if (S.files.includes(s)) return s; const tail = S.files.filter((f) => s.endsWith('/' + f)); return tail.sort((a, b) => b.length - a.length)[0] || ''; }
  function refs(e) {
    const r = e.target.closest('[data-ref]'); if (r) { openFile(r.dataset.ref, { line: +r.dataset.line, col: +r.dataset.col }); return; }
    const row = e.target.closest('.tree .row'); if (row && (row.dataset.f || row.dataset.d)) { for (const c of N.tree.querySelectorAll('.cur')) c.classList.remove('cur'); row.classList.add('cur'); treeRow(row); }
  }
  async function runCommand(text) {
    const cmd = text.trim(); N.input.value = ''; if (!cmd) return;
    if (/^(cls|clear|clear-host)$/i.test(cmd)) { clearBottom(); return; }
    if (S.history[S.history.length - 1] !== cmd) S.history.push(cmd); S.back = -1;
    const out = el('pre'), box = el('div.run', { 'data-live': '1' }, el('div.rc', null, el('span', null, N.prompt.textContent), ' ' + cmd), out);
    N.termlog.append(box); down(true);
    const r = await call('code_run', S.project, cmd);
    if (r.cwd !== undefined) { S.cwd = r.cwd; prompt(); }
    if (r.denied) out.append('Not run: you said no.');
    if (!r.ok) { out.className = 'bad'; out.append(r.error); }
    if (r.id) { const early = S.runs.get(r.id); S.runs.set(r.id, { box, out, size: 0, line: null }); N.stop.hidden = false; if (early) for (const e of early.wait) term(e); } else delete box.dataset.live;
    down(true);
  }
  const down = (force) => { const t = N.termlog; if (force || t.scrollHeight - t.scrollTop - t.clientHeight < 60) t.scrollTop = t.scrollHeight; };
  function term(e) {
    const r = S.runs.get(e.id);
    if (!r) { S.runs.set(e.id, { wait: [e] }); return; }                   // its first words overtook the answer to code_run
    if (r.wait) { r.wait.push(e); return; }
    const stick = N.termlog.scrollHeight - N.termlog.scrollTop - N.termlog.clientHeight < 60;
    if (e.type === 'term') {
      const parts = ((r.rest || '') + clean(e.text)).split('\n');
      if (r.last) r.last.remove();
      const tidy = (l) => { const p = l.replace(/\r+$/, '').split('\r'); return p[p.length - 1]; };   // a progress line writes over itself
      r.rest = tidy(parts.pop());
      if (parts.length) { const span = el('span'); span.append(linked(parts.map(tidy).join('\n') + '\n')); r.out.append(span); r.size += span.textContent.length; }
      r.last = el('span', null, r.rest); r.out.append(r.last);
      while (r.size > 300000 && r.out.childNodes.length > 2) { r.size -= r.out.firstChild.textContent.length; r.out.firstChild.remove(); }
      const site = /https?:\/\/(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::\d+)?[^\s"'<>)]*/.exec(e.text);
      if (site) { S.url = site[0].replace(/0\.0\.0\.0|\[::1\]/, 'localhost'); if (!r.offer) { r.offer = el('button.btn.small', { type: 'button', onclick: () => openPreview(S.url) }, 'Open the preview'); r.box.append(r.offer); } }
    } else {
      if (r.rest) { r.last.remove(); r.out.append(linked(r.rest)); }
      r.box.append(el(`div.rend${e.code && !e.stopped ? '.bad' : ''}`, null, e.stopped ? `Stopped after ${e.seconds} s` : e.code ? `Exit code ${e.code} after ${e.seconds} s` : `Done in ${e.seconds} s`));
      if (r.offer) r.offer.remove(); delete r.box.dataset.live; S.runs.delete(e.id); N.stop.hidden = !S.runs.size; soon(200);
    }
    if (stick) down(true);
  }
  function stopRuns() { for (const id of S.runs.keys()) call('code_stop', id); N.input.focus(); }
  function termKeys(e) {
    if (e.key === 'c' && e.ctrlKey && N.input.selectionStart === N.input.selectionEnd && !String(window.getSelection()).trim()) { e.preventDefault(); if (S.runs.size) stopRuns(); else N.input.value = ''; }
    else if (e.key === 'l' && e.ctrlKey) { e.preventDefault(); clearBottom(); }
    else if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
      if (!S.history.length) return; e.preventDefault();
      if (S.back < 0) S.back = S.history.length;
      S.back = Math.max(0, Math.min(S.history.length, S.back + (e.key === 'ArrowUp' ? -1 : 1))); N.input.value = S.history[S.back] || '';
    }
  }

  // ── the preview of a site running on this laptop ──
  const local = (u) => { try { const x = new URL(/^https?:/i.test(u) ? u : 'http://' + u); return /^https?:$/.test(x.protocol) && ['localhost', '127.0.0.1', '[::1]'].includes(x.hostname) && x.port !== window.location.port && !x.username ? x.href : ''; } catch (e) { return ''; } };
  function openPreview(url) {
    build(); let t = S.tabs.find((x) => x.kind === 'preview');
    if (!t) { t = { kind: 'preview', url: '' }; S.tabs.push(t); }
    if (url || (!t.url && S.url)) t.url = local(url || S.url);
    if ($('work').classList.contains('slim')) toggleSide(false);
    activate(t);
  }
  function drawPreview(t) {
    const go = () => { const u = local(box.value.trim()); if (!u) { say('Only a site running on this laptop opens here, like localhost:3000.'); return; } t.url = u; drawPreview(t); };
    const box = el('input', { type: 'text', placeholder: 'localhost:3000', 'aria-label': 'Address', spellcheck: 'false', onkeydown: (e) => { if (e.key === 'Enter') { e.preventDefault(); go(); } } }); box.value = t.url;
    const stage = el('div.stage');
    // no way out of its frame: omit allow-same-origin so the preview can never escape its sandbox
    if (t.url) stage.append(el('iframe', { src: t.url, sandbox: 'allow-scripts allow-forms allow-modals', referrerpolicy: 'no-referrer', title: 'Preview' }));
    else stage.append(el('div.wb-empty', null, el('p', null, 'Start the project in the terminal (for example "npm run dev" or "python -m http.server 8000"), then put its address above.'), S.files.includes('index.html') ? el('button.btn', { type: 'button', onclick: () => { showBottom('terminal'); N.input.value = 'python -m http.server 8000 --bind 127.0.0.1'; N.input.focus(); S.url = 'http://localhost:8000/'; } }, 'Write the command for me') : null));
    const sizes = el('select', { 'aria-label': 'Width', onchange: () => { t.w = sizes.value; stage.style.setProperty('--w', t.w || '100%'); } }, el('option', { value: '' }, 'Full width'), el('option', { value: '768px' }, 'Tablet 768'), el('option', { value: '375px' }, 'Phone 375')); sizes.value = t.w || ''; if (t.w) stage.style.setProperty('--w', t.w);
    N.main.replaceChildren(el('div.preview', null, el('div.pbar', null, iconButton('refresh', 'Reload', go), box, sizes, iconButton('popout', "Open in Angelic's browser", async () => { const u = local(box.value.trim()); if (u) { const r = await call('code_browse', u); if (!r.ok) say(r.error); } })), stage));
  }

  // ── Ctrl+P: files, ":12" a line, ">" commands ──
  const COMMANDS = () => [
    ['Save', 'Ctrl+S', () => save()], ['Find in this file', 'Ctrl+F', () => current() && current().openFind(false)], ['Replace in this file', 'Ctrl+H', () => current() && current().openFind(true)], ['Go to line', 'Ctrl+G', () => palette(':')],
    ['Search in files', 'Ctrl+Shift+F', () => showSide('search', true)], ['Show changes', 'Ctrl+Shift+G', () => showSide('changes', true)], ['Show problems', 'Ctrl+Shift+M', () => showBottom('problems')], ["Show Angelic's steps", '', () => showBottom('output')],
    ['Terminal', 'Ctrl+J', () => { showBottom('terminal'); N.input.focus(); }], ['Preview the site', '', () => openPreview()], ['Comment lines in or out', 'Ctrl+/', () => current() && current().comment()], ['New file', '', () => { showSide('files', true); newFile(); }],
    ['Switch project', '', () => setTimeout(pickProject)], ['Open in VS Code', '', vscode], ['Close this tab', 'Ctrl+W', () => S.tab && closeTab(S.tab)], ['Close all saved tabs', '', () => { for (const t of S.tabs.filter((x) => !x.dirty)) closeTab(t); }], ['Sidebar', 'Ctrl+B', () => toggleSide()], ['Back to the chat', '', () => window.angelic.code(false)],
  ].map(([name, note, go]) => ({ name, note, go }));
  function score(q, s) {                                                   // letters in order; together, at a word's start and in the name count more
    const t = s.toLowerCase(), cutAt = t.lastIndexOf('/') + 1; let at = 0, sum = 0, last = -2;
    const whole = t.indexOf(q, cutAt); if (whole >= 0) return 1000 - whole + cutAt - s.length / 10;
    for (const c of q) { const i = t.indexOf(c, at); if (i < 0) return -1; sum += (i === last + 1 ? 8 : 1) + (i >= cutAt ? 4 : 0) + (!i || /[\W_]/.test(t[i - 1]) ? 6 : 0); last = i; at = i + 1; }
    return sum - s.length / 20;
  }
  function palette(start, fixed, label) {
    const old = $('work').querySelector('.palette'); if (old) old.remove();
    const was = document.activeElement, box = el('input', { type: 'text', placeholder: label || 'File name, :line, or > for commands', 'aria-label': label || 'Go to file', spellcheck: 'false', role: 'combobox', 'aria-expanded': 'true' }), list = el('div.plist', { role: 'listbox' }), pal = el('div.palette', { role: 'dialog', 'aria-label': label || 'Go to file' }, box, list);
    let rows = [], at = 0;
    const close = (back) => { pal.remove(); document.removeEventListener('mousedown', away, true); if (back && was && was.focus) was.focus({ preventScroll: true }); };
    const away = (e) => { if (!pal.contains(e.target)) close(false); };
    const pick = (i) => { const r = rows[i]; close(true); if (r) r.go(); };
    const draw = () => {
      const q = box.value.trim(); let all;
      if (fixed) all = fixed; else if (q[0] === '>') all = COMMANDS(); else if (q[0] === ':') { const n = parseInt(q.slice(1), 10); rows = n && current() ? [{ name: `Go to line ${n}`, go: () => current().goTo(n) }] : []; all = null; } else all = S.files.map((f) => ({ name: base(f), note: folder(f), full: f, go: () => openFile(f) }));
      if (all) { const w = q.replace(/^>\s*/, '').toLowerCase().replace(/\s+/g, ''); rows = !w ? all.slice(0, 60) : all.map((r) => [score(w, r.full || r.name), r]).filter((x) => x[0] >= 0).sort((a, b) => b[0] - a[0]).slice(0, 60).map((x) => x[1]); }
      at = 0;
      list.replaceChildren(...rows.map((r, i) => el(`button.pi${i === at ? '.on' : ''}`, { type: 'button', role: 'option', tabindex: '-1', onclick: () => pick(i) }, r.full ? fileIcon(r.full) : null, el('span.nm', null, r.name), el('small', null, r.note || ''))), ...(rows.length || (q[0] === ':' && !current()) ? [] : [el('div.side-note', null, q[0] === ':' ? 'Type a line number' : 'Nothing found')]));
    };
    box.addEventListener('input', draw);
    pal.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Escape') { e.preventDefault(); close(true); } else if (e.key === 'Enter') { e.preventDefault(); pick(at); } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault(); if (!rows.length) return; list.children[at].classList.remove('on'); at = (at + (e.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length; list.children[at].classList.add('on'); list.children[at].scrollIntoView({ block: 'nearest' });
      }
    });
    $('work').append(pal); document.addEventListener('mousedown', away, true);
    box.value = start; draw(); box.focus();
  }

  // ── keys ──
  function keys(e) {
    if (!S.on || !e.target.closest || e.target.closest('.palette, #chat')) return;              // the chat has its own keys
    const k = e.key.toLowerCase(), c = e.ctrlKey && !e.altKey, s = e.shiftKey;
    const hit = c && !s ? { s: () => save(), p: () => palette(''), g: () => palette(':'), w: () => S.tab && closeTab(S.tab), b: () => toggleSide(), j: () => toggleBottom(), '`': () => { showBottom('terminal'); N.input.focus(); }, f: S.tab && S.tab.ed && !S.tab.read && !e.target.classList.contains('ed-ta') && !e.target.closest('.find') ? () => S.tab.ed.openFind(false) : null,
      tab: S.tabs.length > 1 ? () => activate(S.tabs[(S.tabs.indexOf(S.tab) + 1) % S.tabs.length]) : null }[k]
      : c && s ? { p: () => palette('>'), f: () => { const ed = current(), t = ed ? ed.ta.value.slice(ed.ta.selectionStart, ed.ta.selectionEnd) : ''; if (t && !t.includes('\n')) N.q.value = t; showSide('search', true); if (t) runSearch(); }, e: () => { showSide('files', true); N.tree.focus(); }, g: () => showSide('changes', true), m: () => showBottom('problems'),
        tab: S.tabs.length > 1 ? () => activate(S.tabs[(S.tabs.indexOf(S.tab) - 1 + S.tabs.length) % S.tabs.length]) : null }[k] : null;
    if (hit) { e.preventDefault(); e.stopPropagation(); hit(); }
  }
  // Esc inside the workbench: close what's open on top of it. Says whether it did anything.
  function escape() {
    if ($('work').querySelector('.wb-menu')) { closeMenu(); N.tree.focus(); return true; }
    const p = $('work').querySelector('.palette'); if (p) { p.remove(); return true; }
    if (current() && current().findBox) { current().closeFind(); return true; }
    return false;
  }
  return { show, current, stepStart, stepDone, endSteps, term, escape, focus() { const t = current(); if (t) t.ta.focus({ preventScroll: true }); else N.quick.focus(); }, state: S, openFile, openDiff, openPreview, showSide, showBottom, palette, refresh };
})();
