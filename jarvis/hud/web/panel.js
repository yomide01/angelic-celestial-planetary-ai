// Junior's chat panel: opens only when you click the dot (or press the hotkey).
const $ = (id) => document.getElementById(id);
const api = () => (window.pywebview && window.pywebview.api) || null;
const COLORS = {
  idle: '76,201,255', listening: '96,170,255', thinking: '170,120,255',
  speaking: '60,235,210', asking: '255,184,77', error: '255,99,88',
};
const LABELS = { idle: 'Ready', listening: 'Listening...', thinking: 'Thinking...', speaking: 'Speaking',
                 asking: 'Needs your OK', error: 'Problem' };
let info = { name: 'Junior', hotkey: 'Ctrl+Alt+J', wake: false };
let state = 'idle', cardKind = null, typingEl = null, lastVoice = false, toastTimer = null;

function el(tag, attrs = {}, text) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (text !== undefined) n.textContent = text;
  return n;
}
function scrollDown() { $('log').scrollTop = $('log').scrollHeight; }

function addMsg(who, text, voice = false) {
  if (!text) return;
  const empty = $('empty'); if (empty) empty.remove();
  removeTyping();
  const m = el('div', { class: `msg ${who}${voice && who === 'you' ? ' voice' : ''}` });
  // light formatting: **bold**, `code`, headings/bullets tidied; built from text nodes only (no HTML injection)
  const clean = who === 'junior'
    ? text.replace(/^#{1,6}\s*/gm, '').replace(/^\s*[-*]\s+/gm, '\u2022 ') : text;
  for (const part of clean.split(/(\*\*[^*]+\*\*|`[^`]+`)/g)) {
    if (!part) continue;
    if (who === 'junior' && /^\*\*[^*]+\*\*$/.test(part)) m.append(el('b', {}, part.slice(2, -2)));
    else if (who === 'junior' && /^`[^`]+`$/.test(part)) m.append(el('code', {}, part.slice(1, -1)));
    else m.append(document.createTextNode(part));
  }
  $('log').append(m);
  const all = $('log').querySelectorAll('.msg');
  if (all.length > 60) all[0].remove();
  scrollDown();
}
function showTyping() {
  if (typingEl) return;
  typingEl = el('div', { class: 'typing' });
  typingEl.append(el('i'), el('i'), el('i'));
  $('log').append(typingEl); scrollDown();
}
function removeTyping() { if (typingEl) { typingEl.remove(); typingEl = null; } }

function setState(s, text) {
  state = s;
  document.documentElement.style.setProperty('--c', COLORS[s] || COLORS.idle);
  $('status').textContent = text || LABELS[s] || '';
  $('mic').classList.toggle('live', s === 'listening');
  if (s === 'thinking') showTyping();
  if (s === 'idle' || s === 'error') removeTyping();
}

function toast(text, ms = 5000) {
  $('toast').textContent = text;
  $('toast').classList.remove('hidden');
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $('toast').classList.add('hidden'), ms);
}

function closeCard() { $('card').classList.add('hidden'); $('card').replaceChildren(); cardKind = null; }

function showPermission(id, question) {
  cardKind = 'permission';
  const card = $('card'); card.replaceChildren();
  card.append(el('h3', {}, 'Allow this?'));
  const parts = question.split('--- code ---');
  card.append(el('p', {}, parts[0].trim()));
  if (parts[1]) card.append(el('pre', {}, parts[1].replace('--- end ---', '').trim()));
  const actions = el('div', { class: 'actions' });
  const no = el('button', { class: 'btn', type: 'button' }, 'Deny (N)');
  const yes = el('button', { class: 'btn primary', type: 'button' }, 'Allow');
  no.onclick = () => answer(id, false);
  // a click already on its way when the card popped up under the mouse is not a yes
  const since = Date.now();
  yes.onclick = (ev) => { if (ev.isTrusted && Date.now() - since > 800) answer(id, true); };
  actions.append(no, yes); card.append(actions);
  card.dataset.id = id;
  card.classList.remove('hidden');
  // never put the focus on Allow: an Enter meant for the chat box would approve it
  if (document.activeElement !== $('input')) no.focus();
}
function answer(id, ok) { closeCard(); const a = api(); if (a) a.answer_permission(id, ok); }

// ── a clarifying question: answer with a button, by typing in the box below, or by voice ──
function showQuestion(id, question, choices) {
  cardKind = 'question';
  const card = $('card'); card.replaceChildren();
  card.append(el('h3', {}, 'Question'));
  card.append(el('p', {}, question));
  if (choices && choices.length) {
    const row = el('div', { class: 'choices' });
    for (const c of choices) {
      const b = el('button', { class: 'btn small', type: 'button' }, c);
      b.onclick = () => { addMsg('you', c); api() && api().ask(c); };
      row.append(b);
    }
    card.append(row);
  }
  card.append(el('p', { class: 'hint' }, 'Type your answer below, or say it. Esc stops the task.'));
  card.dataset.id = id;
  card.classList.remove('hidden');
  setTimeout(() => $('input').focus(), 50);
}

// ── the plan of the task being worked on, updated live ──
const STEP_MARK = { done: '\u2713', running: '\u25B8', failed: '\u2715', skipped: '\u2013', pending: '\u25CB' };
const TASK_LABEL = { running: 'working', waiting_user: 'waiting for you', done: 'done', incomplete: 'not all done',
                     cancelled: 'stopped', failed: 'failed', interrupted: 'interrupted', paused: 'paused' };
function planEvent(e) {
  let box = document.querySelector(`.plan[data-id="${e.id}"]`);
  if (!box) {
    const empty = $('empty'); if (empty) empty.remove();
    box = el('div', { class: 'plan' }); box.dataset.id = e.id;
    $('log').append(box);
  }
  box.replaceChildren();
  const done = e.steps.filter((s) => s.status === 'done').length;
  const h = el('h4'); h.append(el('span', {}, 'Plan'), el('em', {}, `${done}/${e.steps.length} \u00B7 ${TASK_LABEL[e.status] || e.status}`));
  box.append(h);
  const ol = el('ol');
  for (const s of e.steps) {
    const li = el('li', { class: s.status });
    li.append(el('i', {}, STEP_MARK[s.status] || STEP_MARK.pending));
    const t = el('div', {}, `${s.idx}. ${s.text}`);
    if (s.note) t.append(el('small', {}, s.note));
    li.append(t); ol.append(li);
  }
  box.append(ol);
  if (e.verified && e.verified.startsWith('problems')) box.append(el('div', { class: 'bad' }, 'Check: ' + e.verified.slice(10)));
  if (['running', 'waiting_user'].includes(e.status)) {
    const a = el('div', { class: 'actions' });
    const stop = el('button', { class: 'btn small', type: 'button' }, 'Stop');
    stop.onclick = () => api() && api().stop();
    a.append(stop); box.append(a);
  }
  scrollDown();
}

// ── after a restart: offer to pick up the task that was cut off ──
function resumeEvent(e) {
  const empty = $('empty'); if (empty) empty.remove();
  const box = el('div', { class: 'plan' });
  box.append(el('h4', {}, 'Unfinished task'));
  box.append(el('div', {}, `I was interrupted while working on: \u201C${e.request}\u201D${e.progress}.`));
  const a = el('div', { class: 'actions' });
  const no = el('button', { class: 'btn small', type: 'button' }, 'Dismiss');
  const go = el('button', { class: 'btn small primary', type: 'button' }, 'Resume');
  no.onclick = () => { box.remove(); api() && api().dismiss_task(e.id); };
  go.onclick = () => { box.remove(); addMsg('you', 'continue'); api() && api().ask('continue'); };
  a.append(no, go); box.append(a);
  $('log').append(box); scrollDown();
}

function showSetup(brains) {
  cardKind = 'setup';
  const card = $('card'); card.replaceChildren();
  card.append(el('h3', {}, 'Connect my brains'));
  const inputs = {};
  for (const b of brains) {
    const row = el('div', { class: 'row' });
    row.append(el('label', {}, b.label));
    const inp = el('input', { type: 'password', placeholder: b.has_key ? 'saved (paste to replace)' : 'paste key' });
    inputs[b.env] = inp;
    const get = el('button', { class: 'btn small', type: 'button' }, 'Get key');
    get.onclick = () => api() && api().open_url(b.url);
    row.append(inp, get); card.append(row);
  }
  const actions = el('div', { class: 'actions' });
  const later = el('button', { class: 'btn', type: 'button' }, 'Later');
  const save = el('button', { class: 'btn primary', type: 'button' }, 'Save & connect');
  later.onclick = closeCard;
  save.onclick = async () => {
    const keys = {};
    for (const [env, inp] of Object.entries(inputs)) if (inp.value.trim()) keys[env] = inp.value.trim();
    if (!Object.keys(keys).length) { toast('Paste at least one key first.'); return; }
    save.textContent = 'Connecting...';
    const res = await api().save_keys(keys);
    closeCard(); toast(res, 8000);
  };
  actions.append(later, save); card.append(actions);
  card.classList.remove('hidden');
}

window.junior = {
  onEvent(e) {
    switch (e.type) {
      case 'show':
        $('panel').classList.remove('hidden');
        if (e.focus) setTimeout(() => $('input').focus(), 50);
        scrollDown();
        break;
      case 'hide': $('panel').classList.add('hidden'); break;
      case 'state': setState(e.state, e.text); break;
      case 'config':
        Object.assign(info, e);
        document.body.classList.toggle('opaque', info.transparent === false);
        $('input').placeholder = info.wake ? 'Message Junior... (or just say "Junior")' : 'Message Junior...';
        break;
      case 'you': lastVoice = !!e.voice; addMsg('you', e.text, e.voice); break;
      case 'reply':
        addMsg('junior', e.text);
        if (document.body.classList.contains('coding')) toast(e.text.slice(0, 200), 8000);
        break;
      case 'tool': $('status').textContent = e.label; break;
      case 'notice': toast(e.text); break;
      case 'permission': showPermission(e.id, e.question); break;
      case 'permission_done': if (cardKind === 'permission') closeCard(); break;
      case 'question': showQuestion(e.id, e.question, e.choices); break;
      case 'question_done': if (cardKind === 'question') closeCard(); break;
      case 'plan': planEvent(e); break;
      case 'resume': resumeEvent(e); break;
      case 'setup': showSetup(e.brains); break;
      case 'dock':
        document.body.classList.toggle('docked', !!e.open);
        if (e.open) reportSlot();
        break;
      case 'code': codeEvent(e); break;
    }
  },
};

// ── Code tab: the project Junior is working on, its files, and every step it took (live) ──
let codeOpenFile = null;
function codeFiles(project, files) {
  $('codeproj').textContent = project || 'No project yet';
  $('codeproj').title = project || '';
  const ul = $('codefiles'); ul.replaceChildren();
  for (const f of files || []) {
    const li = el('li', { title: f }, f);
    if (f === codeOpenFile) li.classList.add('on');
    li.onclick = () => openCodeFile(f);
    ul.append(li);
  }
}
async function openCodeFile(f) {
  if (!api()) return;
  codeOpenFile = f;
  for (const li of $('codefiles').children) li.classList.toggle('on', li.title === f);
  $('codevname').textContent = f;
  $('codevtext').textContent = await api().code_file(f);
  $('codeview').classList.remove('hidden');
}
function codeEvent(e) {
  codeFiles(e.project, e.files);
  const log = $('codelog');
  const hint = log.querySelector('.hint'); if (hint) hint.remove();
  const step = el('div', { class: `cstep${e.ok ? '' : ' bad'}` });
  step.append(el('b', {}, e.title));
  if (e.out) step.append(el('pre', {}, e.out));
  log.append(step);
  while (log.children.length > 40) log.firstElementChild.remove();
  log.scrollTop = log.scrollHeight;
  if (codeOpenFile && e.title.endsWith(codeOpenFile.split('/').pop())) openCodeFile(codeOpenFile);
  if (!document.body.classList.contains('coding')) $('codebtn').classList.add('new');
}
async function toggleCode(on) {
  document.body.classList.toggle('coding', on);
  $('codebtn').classList.remove('new');
  if (on && api()) { const s = await api().code_state(); codeFiles(s.project, s.files); }
  if (!on) scrollDown();
}
$('codebtn').onclick = () => toggleCode(!document.body.classList.contains('coding'));
$('codeback').onclick = () => toggleCode(false);

// ── Junior's browser inside the panel: tell Junior where the browser area is, so it can sit exactly there ──
function reportSlot() {
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (!document.body.classList.contains('docked') || !api()) return;
    const r = $('slot').getBoundingClientRect();
    api().dock_slot(r.left, r.top, r.width, r.height, window.innerWidth);
  }));
}
window.addEventListener('resize', reportSlot);
$('dsize').onclick = () => api() && api().dock_cycle();
$('dpop').onclick = () => api() && api().dock_pop();
$('dclose').onclick = () => api() && api().dock_close();
// drag the top-left corner to make the panel (and the browser in it) bigger or smaller
let drag = null;
$('grip').addEventListener('pointerdown', (ev) => {
  drag = { x: ev.screenX, y: ev.screenY };
  $('grip').setPointerCapture(ev.pointerId);
  document.body.classList.add('resizing');
  ev.preventDefault();
});
$('grip').addEventListener('pointermove', (ev) => {
  if (!drag) return;
  const dx = drag.x - ev.screenX, dy = drag.y - ev.screenY;
  $('dockhint').textContent = `${dx >= 0 ? 'bigger' : 'smaller'}: release to resize`;
});
$('grip').addEventListener('pointerup', (ev) => {
  if (!drag) return;
  const dx = drag.x - ev.screenX, dy = drag.y - ev.screenY;
  drag = null;
  document.body.classList.remove('resizing');
  $('dockhint').textContent = '';
  if ((Math.abs(dx) > 4 || Math.abs(dy) > 4) && api()) api().dock_resize(dx * devicePixelRatio, dy * devicePixelRatio);
});

$('bar').addEventListener('submit', (ev) => {
  ev.preventDefault();
  const text = $('input').value.trim();
  if (!text || !api()) return;
  $('input').value = '';
  addMsg('you', text);
  api().ask(text);
});
$('input').addEventListener('keydown', (ev) => {
  if (state === 'listening' && ev.key.length === 1) api() && api().cancel_listen();
});
$('mic').onclick = () => {
  if (!api()) return;
  if (state === 'listening') api().cancel_listen(); else api().listen();
};
$('close').onclick = () => api() && api().hide_panel();
document.addEventListener('keydown', (ev) => {
  if (cardKind === 'permission' && document.activeElement !== $('input')) {
    const id = $('card').dataset.id;
    // (no key for Allow: a letter typed for another window must never approve anything)
    if (ev.key === 'n' || ev.key === 'N') { ev.preventDefault(); answer(id, false); return; }
  }
  if (ev.key === 'Escape') {
    ev.preventDefault();
    if (cardKind === 'permission') { answer($('card').dataset.id, false); return; }
    if (cardKind === 'question') { api() && api().stop(); return; }
    if (cardKind) { closeCard(); return; }
    if (state === 'speaking' || state === 'thinking' || state === 'listening') api() && api().stop();
    else api() && api().hide_panel();
  }
});
document.addEventListener('contextmenu', (ev) => {
  if (!ev.target.closest('input, .msg, #card p, #card pre, #code pre')) ev.preventDefault();
});

window.addEventListener('pywebviewready', async () => {
  info = await api().ready();
  window.junior.onEvent(Object.assign({ type: 'config' }, info));
  setState('idle');
});

// Preview in a normal browser
setTimeout(() => {
  if (!window.pywebview) {
    document.body.classList.add('opaque');
    $('panel').classList.remove('hidden');
  }
}, 300);
