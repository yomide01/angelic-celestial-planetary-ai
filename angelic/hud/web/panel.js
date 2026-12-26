// Angelic's panel: the conversation, the live list of what Angelic is doing, questions, the keys setup, and the window itself.
// The Code view is in code.js; Markdown in markdown.js. Text from models, pages and files is only ever added as text.
'use strict';
const LABELS = { idle: 'Ready', listening: 'Listening', thinking: 'Working', speaking: 'Speaking', asking: 'Needs your answer', error: 'Something went wrong' };
let info = { name: 'Angelic', hotkey: '', wake: false, user: '' };
let state = 'idle', shown = false, turn = null, lastAsk = '', toastTimer = 0, clock = 0, stick = true;
const him = new Cosmos($('sky'), { stars: 3200, far: 260, clouds: false }), meters = {};        // he himself behind the words, and the laptop's readings
const cards = new Map();                                             // open cards by id: { el, kind }

const clockTime = (d) => d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
const inCode = () => document.body.classList.contains('coding');
const chatVisible = () => !inCode() || document.body.classList.contains('withchat');

// ── the conversation ──
// before the first words he fills the top of the panel; when you talk he moves up beside his name
function place(now) {
  const w = $('chat').clientWidth, first = !!$('empty'); if (!w) return;
  document.body.classList.toggle('first', first);
  if (first) { const top = $('log').offsetTop, r = Math.min(110, w * 0.15, $('chat').clientHeight * 0.1); him.place(w / 2, top + r * 1.75, r, now); } else him.place(40, 36, 15, now);
  him.most = first ? 30 : 24;
}
new MutationObserver(() => place()).observe($('thread'), { childList: true });
const nearEnd = () => { const l = $('log'); return l.scrollHeight - l.scrollTop - l.clientHeight < 60; };
function toEnd(force) { if (force) stick = true; if (stick) $('log').scrollTop = $('log').scrollHeight; $('latest').hidden = stick || nearEnd(); }
function add(node) {
  const empty = $('empty'); if (empty) empty.remove();
  const t = $('thread');
  t.append(node);
  while (t.children.length > 400) t.firstElementChild.remove();
  toEnd();
  return node;
}
function addMsg(who, text, { voice = false, kind = '', when = new Date(), quiet = false, at = null } = {}) {
  text = String(text || ''); if (!text.trim()) return null;
  const m = el(`article.msg.${who}`, { 'aria-label': who === 'you' ? 'You' : 'Angelic' }), body = el('div.body'), foot = el('div.foot');
  if (who === 'you') {
    body.append(text);
    foot.append(...(voice ? [el('span', { title: 'Said out loud' }, icon('mic', 12))] : []), ...(when ? [el('time', null, clockTime(when))] : []), copyButton(() => text), iconButton('edit', 'Edit and send again', () => { $('input').value = text; grow(); $('input').focus(); }));
  } else {
    const label = { reminder: ['clock', 'Reminder'], alarm: ['clock', 'Alarm'], timer: ['clock', 'Timer'], task: ['clock', 'Scheduled'], battery: ['battery', 'Battery'] }[kind];
    if (label) m.append(el('div.kind', null, icon(label[0], 13), label[1]));
    body.className = 'body md'; body.append(Markdown.render(text));
    const asked = lastAsk;
    foot.append(copyButton(() => text), ...(asked && !kind && !quiet ? [iconButton('retry', 'Ask this again', () => ask(asked))] : []), ...(when ? [el('time', null, clockTime(when))] : []));
  }
  m.append(body, foot);
  if (!quiet) { if (who === 'you') stick = true; if (at && at.isConnected) { at.replaceWith(m); toEnd(); } else add(m); }
  return m;
}
// the words while you are still talking: rough at first, replaced by the exact ones when you stop
let saying = null, sayingOff = 0;
function hearing(text) {
  clearTimeout(sayingOff);
  if (!text) { if (saying) saying.remove(); saying = null; return; }
  if (!saying || !saying.isConnected) {
    const empty = $('empty'); if (empty) empty.remove();
    saying = el('article.msg.you.saying', { 'aria-label': 'You, still talking' }, el('div.body')); stick = true; add(saying);
  }
  saying.firstElementChild.textContent = text; saying.classList.remove('wait'); toEnd();
  sayingOff = setTimeout(() => hearing(''), 30000);
}
// you have stopped talking and the exact words are on their way: what you said stays up (or its place, if nothing is there yet)
function writing() {
  if (!saying || !saying.isConnected) { hearing('\u2026'); saying.classList.add('wait'); }
}
const SONGS = { christmas: 'Sing me a Christmas song', newyear: 'Sing me a New Year song', love: 'Sing me a love song', easter: 'Sing me an Easter song', birthday: 'Sing Happy Birthday', eid: 'Sing me an Eid song' };
function welcome() {
  if ($('thread').children.length) return;
  const h = new Date().getHours(), part = h < 12 ? 'morning' : h < 18 ? 'afternoon' : 'evening';
  const box = el('div', { id: 'empty' }, el('h1', null, `${info.festive && info.festive.wish || `Good ${part}`}${info.user ? `, ${info.user}` : ''}`),
    el('p', null, info.wake ? 'Type a message, or say \u201CAngelic\u201D and what you want. You can do that without opening this panel.' : 'Type a message below, or press the microphone and speak.'));
  box.append(el('div.tries', null, ...['What is on my schedule today?', 'Check how my laptop is doing', 'Play chess with me', (info.festive && SONGS[info.festive.look]) || 'Be my home screen'].map((t) => el('button', { type: 'button', onclick: () => ask(t) }, t))));
  if (info.hotkey) box.append(el('p.quiet', null, el('kbd', null, info.hotkey), ' opens and closes this panel.'));
  if (api() && api().history) box.append(el('button.link', { type: 'button', onclick: earlier }, 'Show earlier messages'));
  $('thread').append(box);
}
// ── the readings ──
for (const [id, name, wide] of [['cpu', 'Processor'], ['ram', 'Memory'], ['power', 'Battery'], ['net', 'Internet'], ['brain', 'Brain', 1]]) {
  const b = el('b', null, '\u2013'), bar = el('i'), box = el(wide ? 'div.wide' : 'div', null, el('span', null, name), b, bar); meters[id] = { b, bar, box }; $('vitals').append(box);
}
async function readings() {
  if (!shown || document.hidden || !api() || !api().vitals) return;
  let v; try { v = await api().vitals(); } catch (e) { return; }
  const put = (id, words, part, hot, title) => { const m = meters[id]; m.b.textContent = words; m.bar.style.transform = `scaleX(${Math.max(0, Math.min(1, part || 0))})`; m.box.classList.toggle('hot', !!hot); m.box.title = title || ''; };
  him.readings(v.cpu / 100, v.ram / 100, v.battery === null ? 1 : v.battery / 100);
  put('cpu', `${Math.round(v.cpu)}%`, v.cpu / 100, v.cpu > 90, v.heat ? `${v.heat} \u00B0C` : ''); put('ram', `${Math.round(v.ram)}%`, v.ram / 100, v.ram > 90);
  meters.power.box.hidden = v.battery === null; put('power', `${v.battery}%`, v.battery / 100, !v.plugged && v.battery <= 20, v.plugged ? 'Plugged in' : 'On battery');
  put('net', v.online === false ? 'Offline' : speedText(v.net), Math.min(1, v.net / 1000), v.online === false); put('brain', v.brain || 'None free', 0, false, v.secs ? `${v.brain}, answers in about ${v.secs} s` : v.brain);
}
setInterval(readings, 3000);
async function earlier() {
  let rows = []; try { rows = await api().history(); } catch (e) { /* nothing to show then */ }
  const empty = $('empty'); if (empty) empty.remove();
  if (!rows.length) { toast('There are no earlier messages.'); welcome(); return; }
  const f = document.createDocumentFragment();
  for (const r of rows) { const m = addMsg(r.role, r.text, { when: null, quiet: true }); if (m) f.append(m); }
  f.append(el('div.divider', null, 'Earlier messages'));
  $('thread').prepend(f); toEnd(true);
}
function ask(text) {
  if (!text || !api()) return;
  const answering = [...cards.values()].some((c) => c.kind === 'question');
  addMsg('you', text); if (!answering) { lastAsk = text; if (!['thinking', 'asking'].includes(state)) newTurn(); }
  api().ask(text);
}

// ── what Angelic is doing: one line while it works, everything when you open it ──
function newTurn() { finish(); turn = null; }
function activity() {
  if (turn) return turn;
  const t = { rows: new Map(), n: 0, began: Date.now(), live: true, word: 'Thinking', detail: '' };
  t.line = el('span.al'); t.more = el('span.ad'); t.time = el('span.at'); t.mark = el('span.spin');
  t.head = el('button.ah', { type: 'button', 'aria-expanded': 'false', onclick: () => { const on = t.box.classList.toggle('open'); t.head.setAttribute('aria-expanded', String(on)); toEnd(); } }, t.mark, t.line, t.more, t.time, icon('right', 12));
  t.list = el('ol.alist'); t.box = el('section.act.live', { 'aria-label': 'What Angelic is doing' }, t.head, t.list);
  turn = t; add(t.box); paintHead(t); tickOn();
  return t;
}
function paintHead(t) {
  const secs = Math.round(((t.ended || Date.now()) - t.began) / 1000), time = secs < 60 ? `${secs} s` : `${Math.floor(secs / 60)} min ${secs % 60} s`;
  t.time.textContent = secs >= 2 ? time : '';
  if (t.live) { t.line.textContent = state === 'asking' ? 'Waiting for you' : t.word; t.more.textContent = state === 'asking' ? '' : t.detail; }
  else { t.line.textContent = `${t.n} step${t.n === 1 ? '' : 's'}`; t.more.textContent = ''; }
}
function tickOn() { if (!clock && turn && turn.live && shown) clock = setInterval(() => { if (turn && turn.live && shown) paintHead(turn); else { clearInterval(clock); clock = 0; } }, 1000); }
function stepOn(e) {
  const t = activity(); t.word = e.label || 'Working'; t.detail = e.detail || '';
  if (t.note) { settle(t.note, 'ok'); t.note = null; }
  const row = el('li.live', null, el('span.am'), el('span.al', null, t.word), el('span.ad', { title: t.detail }, t.detail));
  t.list.append(row); t.n++;
  while (t.list.children.length > 200) t.list.firstElementChild.remove();
  if (e.id) t.rows.set(e.id, row); else t.note = row;
  paintHead(t); toEnd();
}
function settle(row, how) { row.className = how; row.firstChild.replaceChildren(icon(how === 'bad' ? 'cross' : how === 'ok' ? 'check' : 'minus', 12)); }
function stepOff(e) {
  if (!turn) return;
  let row = turn.rows.get(e.id);
  if (!row) { row = el('li', null, el('span.am'), el('span.al', null, e.label), el('span.ad', { title: e.detail }, e.detail)); turn.list.append(row); turn.n++; }
  settle(row, e.ok ? 'ok' : 'bad'); turn.rows.delete(e.id);
  if (e.out && e.out.trim()) {
    const d = el('details', null, el('summary', null, 'Result'), el('pre', { tabindex: '0' }, e.out.trim())); row.append(d);
  }
  paintHead(turn);
}
function finish() {
  const t = turn; if (!t || !t.live) return;
  t.live = false; t.ended = Date.now();
  for (const r of t.rows.values()) settle(r, 'was'); if (t.note) settle(t.note, 'ok');
  t.box.classList.remove('live'); t.mark.className = 'am'; t.mark.replaceChildren(icon('check', 12));
  if (!t.n) t.box.remove(); else paintHead(t);
  Workbench.endSteps();
}

// ── the answer while it is being written: a draft (all of it so far; no text = it came to nothing). It is still being checked; the "reply" takes its place ──
let draft = null;
function fromStart(m) {           // a long answer: from its beginning
  if (m.offsetHeight > $('log').clientHeight - 30) { stick = false; $('log').scrollTop += m.getBoundingClientRect().top - $('log').getBoundingClientRect().top - 8; $('latest').hidden = false; }
}
function showDraft(text) {
  if (!text) { if (draft) draft.remove(); draft = null; toEnd(); return; }
  if (!draft || !draft.isConnected) { draft = el('article.msg.angelic.draft', { 'aria-label': 'Angelic, draft', 'aria-live': 'off' }, el('div.body.md'), el('div.foot', null, 'Draft, not checked yet')); add(draft); }
  draft.firstChild.replaceChildren(Markdown.render(text)); toEnd(); if (stick) fromStart(draft);
}
function reply(e) {
  const was = draft && draft.isConnected && !e.kind && draft === $('thread').lastElementChild ? draft : null; if (!was) showDraft('');
  const follow = stick, m = addMsg('angelic', e.text, { kind: e.kind, at: was }); if (was) { was.remove(); draft = null; }
  if (m && follow) fromStart(m);
  if (m && !chatVisible()) toast(e.text.replace(/[*_`#]/g, '').slice(0, 220), 9000);
}

function setState(s, text) {
  const was = state, ears = s === 'thinking' && text === 'Understanding'; state = s;     // ears: still turning your voice into words, no work yet
  $('status').textContent = ears ? 'Understanding' : text || LABELS[s] || ''; him.set(s);
  if (ears) writing();
  document.body.dataset.state = s;
  $('mic').classList.toggle('on', s === 'listening');
  $('mic').title = s === 'listening' ? 'Stop listening' : 'Speak instead';
  $('stop').hidden = !['thinking', 'speaking', 'asking', 'listening'].includes(s);
  if (s === 'thinking' && !ears && !(turn && turn.live)) { if (was !== 'asking') turn = null; activity(); }
  if (s === 'idle' || s === 'error' || s === 'speaking') finish();
  if (turn && turn.live) paintHead(turn);
}
function toast(text, ms = 5000) {
  $('toast').textContent = text; $('toast').hidden = false;
  ($('toast').parentElement !== $('chat')) === chatVisible() && (chatVisible() ? $('chat').insertBefore($('toast'), $('bar')) : $('work').append($('toast')));
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, ms);
}

// ── the plan, live ──
const MARK = { done: 'check', failed: 'cross', skipped: 'minus', running: 'right', pending: 'circle' };
const TASK = { running: 'In progress', waiting_user: 'Waiting for you', done: 'Done', incomplete: 'Not all done', cancelled: 'Stopped', failed: 'Failed', interrupted: 'Interrupted', paused: 'Paused' };
function planEvent(e) {
  let box = [...document.querySelectorAll('.plan')].find((p) => p.dataset.id === String(e.id));
  const open = box ? !box.classList.contains('shut') : true, fresh = !box;
  if (!box) { box = el('section.plan', { 'data-id': e.id, 'aria-label': 'Plan' }); }
  const done = e.steps.filter((s) => s.status === 'done').length;
  const head = el('button.ph', { type: 'button', 'aria-expanded': String(open), onclick: () => { const shut = box.classList.toggle('shut'); head.setAttribute('aria-expanded', String(!shut)); } },
    el('span.pt', null, 'Plan'), el('span.pc', null, `${done} of ${e.steps.length}`), el('span.ps', null, TASK[e.status] || e.status || ''), icon('down', 12));
  const track = el('div.track', { role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': e.steps.length, 'aria-valuenow': done }, el('i', { style: `width:${e.steps.length ? (100 * done) / e.steps.length : 0}%` }));
  const list = el('ol', null, ...e.steps.map((s) => el(`li.${/^\w+$/.test(s.status) ? s.status : 'pending'}`, null, icon(MARK[s.status] || 'circle', 13), el('div', null, s.text, s.note ? el('small', null, s.note) : null))));
  box.replaceChildren(head, track, list);
  if (e.verified && e.verified.startsWith('problems')) box.append(el('p.bad', null, 'Check: ' + e.verified.slice(9).replace(/^[:\s]+/, '')));
  if (fresh) add(box); else toEnd();
}

// ── a job the last restart cut off ──
function resumeEvent(e) {
  const box = el('section.note', null, el('strong', null, 'Unfinished task'), el('p', null, `${e.request}${e.progress || ''}`),
    el('div.actions', null, el('button.btn', { type: 'button', onclick: () => { box.remove(); api() && api().dismiss_task(e.id); welcome(); } }, 'Dismiss'), el('button.btn.primary', { type: 'button', onclick: () => { box.remove(); ask('continue'); } }, 'Carry on')));
  add(box);
}

// ── cards: may I, a question, the keys ──
function openCard(id, kind, box) {
  closeCard(id); cards.set(id, { el: box, kind }); $('cards').append(box);
  if (kind !== 'setup' && !chatVisible()) document.body.classList.add('withchat', 'peek');      // you can't answer what you can't see
  layout(); toEnd();
}
function closeCard(id) {
  const c = cards.get(id); if (!c) return;
  c.el.remove(); cards.delete(id);
  if (!cards.size && document.body.classList.contains('peek')) { document.body.classList.remove('withchat', 'peek'); layout(); }
  placeholder();
}
const topCard = (kind) => [...cards].filter(([, c]) => c.kind === kind).pop();
// what you type somewhere else must never land in a card or be taken away from you
const typing = () => { const a = document.activeElement; return a && a !== $('input') && /^(INPUT|TEXTAREA)$/.test(a.tagName); };

function showPermission(id, question) {
  const [words, code] = String(question).split('--- code ---'), i = words.indexOf('\n  ');
  const box = el('section.card', { role: 'alertdialog', 'aria-label': 'Angelic needs your permission' }, el('h2', null, 'Allow this?'));
  const text = i > 0 ? words.slice(0, i).trim() : words.trim(), cmd = [i > 0 ? words.slice(i).trim() : '', (code || '').replace('--- end ---', '').trim()].filter(Boolean).join('\n\n');
  box.append(el('p', null, text)); if (cmd) box.append(el('pre', { tabindex: '0' }, cmd));
  const no = el('button.btn', { type: 'button', onclick: () => answer(id, false) }, 'Deny', el('kbd', null, 'N'));
  const yes = el('button.btn.primary', { type: 'button' }, 'Allow');
  // a click already on its way when the card came up under the mouse is not a yes
  const since = Date.now();
  yes.onclick = (ev) => { if (ev.isTrusted && Date.now() - since > 800) answer(id, true); };
  box.append(el('div.actions', null, el('small', null, 'No answer within 3 minutes counts as no.'), no, yes));
  openCard(id, 'permission', box);
  // never put the focus on Allow: an Enter meant for something else would approve it
  if (document.activeElement !== $('input') && !typing()) no.focus({ preventScroll: true });
}
function answer(id, ok) { closeCard(id); const a = api(); if (a) a.answer_permission(id, ok); }

function showQuestion(id, question, choices) {
  const q = el('div.md'); q.append(Markdown.render(question));
  const box = el('section.card', { role: 'dialog', 'aria-label': 'Angelic has a question' }, q);
  if (choices && choices.length) {
    box.append(el('div.choices', null, ...choices.map((c, i) => {
      const b = el('button.choice', { type: 'button', onclick: () => { for (const x of box.querySelectorAll('button')) x.disabled = true; addMsg('you', c); api() && api().ask(c); } }, i < 9 ? el('kbd', null, String(i + 1)) : null, el('span', null, c));
      return b;
    })));
  }
  box.append(el('small', null, choices && choices.length ? 'Choose one, or type or say your own answer. Esc stops the task.' : 'Type or say your answer. Esc stops the task.'));
  openCard(id, 'question', box); placeholder();
  if (!typing()) setTimeout(() => $('input').focus({ preventScroll: true }), 50);
}
function placeholder() { $('input').placeholder = topCard('question') ? 'Your answer' : `Message ${info.short || 'Angelic'}`; }

function showSetup(brains) {
  const inputs = {}, box = el('section.card.setup', { role: 'dialog', 'aria-label': 'Connect AI services' }, el('h2', null, 'Connect AI services'), el('p', null, 'Each service gives you a free key. Paste it here; it stays on this laptop.'));
  for (const b of brains) {
    const inp = el('input', { type: 'password', autocomplete: 'off', placeholder: b.has_key ? 'Saved. Paste to replace' : 'Paste key', 'aria-label': `Key for ${b.label}` });
    inputs[b.env] = inp;
    const drop = b.has_key ? el('button.btn.small', { type: 'button', 'aria-label': `Remove the key for ${b.label}`, onclick: async () => {
      if (drop.dataset.sure !== '1') { drop.dataset.sure = '1'; drop.textContent = 'Sure?'; setTimeout(() => { drop.dataset.sure = ''; drop.textContent = 'Remove'; }, 4000); return; }
      drop.disabled = true;
      let res; try { res = await api().remove_key(b.env); } catch (e) { res = 'That didn\u2019t work. Please try again.'; }
      closeCard('setup'); toast(res, 9000);
    } }, 'Remove') : null;
    box.append(el('div.krow', null, el('label', null, b.label), inp, drop, b.url ? el('button.btn.small', { type: 'button', onclick: () => api() && api().open_url(b.url) }, 'Get key') : null));
  }
  const save = el('button.btn.primary', { type: 'button', onclick: async () => {
    const keys = {};
    for (const [env, inp] of Object.entries(inputs)) if (inp.value.trim()) keys[env] = inp.value.trim();
    if (!Object.keys(keys).length) { toast('Paste at least one key first.'); return; }
    save.disabled = true; save.textContent = 'Checking the keys';
    let res; try { res = await api().save_keys(keys); } catch (e) { res = 'That didn\u2019t work. Please try again.'; }
    closeCard('setup'); toast(res, 14000);
  } }, 'Save and connect');
  box.append(el('div.actions', null, el('button.btn', { type: 'button', onclick: () => closeCard('setup') }, 'Later'), save));
  openCard('setup', 'setup', box);
}

// ── the window: chat, Code view, Angelic's browser ──
const sky = () => him.show(shown && !document.hidden && chatVisible() && document.documentElement.dataset.theme === 'dark');       // drawn only where it can be seen
document.addEventListener('visibilitychange', sky);
document.addEventListener('pointermove', (e) => him.point(e.clientX / innerWidth, e.clientY / innerHeight), { passive: true });
function layout() {
  place(); sky();
  const w = $('panel').clientWidth, b = document.body.classList;
  b.toggle('over', inCode() && b.contains('withchat') && w < 860);         // too narrow for both: the chat lies over the code
  if (b.contains('docked')) reportSlot();
}
function code(on) {
  if (on === inCode()) return;
  const b = document.body.classList;
  b.toggle('coding', on); b.remove('peek'); $('codebtn').classList.remove('new');
  b.toggle('withchat', on && !b.contains('docked') && store.get('withchat', true) && window.screen.availWidth > 1000);
  if (cards.size && on) b.add('withchat');
  if (api() && api().code_mode) api().code_mode(on);
  Workbench.show(on).then(() => { if (on && !typing() && document.hasFocus()) Workbench.focus(); });
  if (!on) { toEnd(true); $('input').focus({ preventScroll: true }); }
  $('toast').hidden = true; layout();
}
function chat() {
  const b = document.body.classList, on = b.toggle('withchat'); b.remove('peek');
  store.set('withchat', on); layout(); if (on) { toEnd(true); $('input').focus({ preventScroll: true }); }
}

window.angelic = {
  toast, code, chat,
  onEvent(e) {
    switch (e.type) {
      case 'show':
        shown = true; $('panel').classList.remove('hidden'); tickOn(); welcome(); place(true); sky(); readings();
        if (e.focus && !typing()) setTimeout(() => { if (inCode() && !document.body.classList.contains('withchat')) Workbench.focus(); else $('input').focus({ preventScroll: true }); }, 50);
        toEnd(true); break;
      case 'hide': shown = false; $('panel').classList.add('hidden'); sky(); break;
      case 'level': him.voice(e.v); break;
      case 'state': setState(e.state, e.text); break;
      case 'config':
        Object.assign(info, e); rename(e.short); if ('festive' in e) { const look = (e.festive && e.festive.look) || ''; document.documentElement.dataset.look = look; him.dress(look); } if (e.theme) { store.set('theme', e.theme); theme(); } document.body.classList.toggle('opaque', info.transparent === false); placeholder();
        if ($('empty')) { $('empty').remove(); welcome(); }
        break;
      case 'hearing': hearing(e.text); break;
      case 'you': addMsg('you', e.text, { voice: !!e.voice, at: saying }); hearing(''); if (!topCard('question')) { lastAsk = e.text; if (!['thinking', 'asking'].includes(state)) newTurn(); } break;
      case 'draft': showDraft(e.text); break;
      case 'reply': reply(e); break;
      case 'tool': $('status').textContent = e.label; stepOn(e); him.pulse(); break;
      case 'tool_done': stepOff(e); break;
      case 'notice': toast(e.text); break;
      case 'permission': showPermission(e.id, e.question); break;
      case 'permission_done': if (e.id) closeCard(e.id); else for (const [id, c] of [...cards]) if (c.kind === 'permission') closeCard(id); break;
      case 'question': showQuestion(e.id, e.question, e.choices); break;
      case 'question_done': closeCard(e.id); break;
      case 'plan': planEvent(e); break;
      case 'resume': resumeEvent(e); break;
      case 'setup': showSetup(e.brains); break;
      case 'dock': document.body.classList.toggle('docked', !!e.open); if (e.open && inCode() && !cards.size) document.body.classList.remove('withchat'); layout(); break;
      case 'code_start': Workbench.stepStart(e); break;
      case 'code': Workbench.stepDone(e); if (!inCode()) $('codebtn').classList.add('new'); break;
      case 'term': case 'term_done': Workbench.term(e); break;
      default:
    }
  },
};

// Angelic's browser sits exactly over this space: tell Angelic where it is
function reportSlot() {
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (!document.body.classList.contains('docked') || !api()) return;
    const r = $('slot').getBoundingClientRect();
    api().dock_slot(r.left, r.top, r.width, r.height, window.innerWidth);
  }));
}
window.addEventListener('resize', layout);
// drag the top or left edge, or the corner between them, to make the panel bigger or smaller
for (const [id, x, y] of [['grip', 1, 1], ['gripx', 1, 0], ['gripy', 0, 1]]) {
  const g = $(id); let from = null;
  const by = (ev) => [x * (from.x - ev.screenX), y * (from.y - ev.screenY)];
  g.addEventListener('pointerdown', (ev) => { from = { x: ev.screenX, y: ev.screenY }; g.setPointerCapture(ev.pointerId); document.body.classList.add('resizing'); ev.preventDefault(); });
  g.addEventListener('pointermove', (ev) => { if (from) { const [dx, dy] = by(ev); g.dataset.size = `${window.innerWidth + dx} \u00D7 ${window.innerHeight + dy}`; } });
  g.addEventListener('pointerup', (ev) => {
    if (!from) return;
    const [dx, dy] = by(ev); from = null; document.body.classList.remove('resizing'); delete g.dataset.size;
    if ((Math.abs(dx) > 4 || Math.abs(dy) > 4) && api()) (api().panel_resize || api().dock_resize)(dx * devicePixelRatio, dy * devicePixelRatio);
  });
  g.addEventListener('pointercancel', () => { from = null; document.body.classList.remove('resizing'); delete g.dataset.size; });
}
$('chatsash').addEventListener('pointerdown', (e) => {
  const s = $('chatsash'), at = e.clientX, was = $('chat').offsetWidth; s.setPointerCapture(e.pointerId); e.preventDefault();
  const move = (m) => { const w = Math.max(260, Math.min($('panel').clientWidth * 0.55, was - m.clientX + at)); $('panel').style.setProperty('--chat', `${w}px`); store.set('chat', w); };
  const up = () => { s.removeEventListener('pointermove', move); s.removeEventListener('pointerup', up); };
  s.addEventListener('pointermove', move); s.addEventListener('pointerup', up);
});

// ── writing ──
function grow() { const i = $('input'); i.style.height = 'auto'; i.style.height = `${Math.min(180, i.scrollHeight)}px`; i.style.overflowY = i.scrollHeight > 180 ? 'auto' : 'hidden'; $('send').disabled = !i.value.trim(); }
function send() { const text = $('input').value.trim(); if (!text || !api()) return; $('input').value = ''; grow(); ask(text); }
$('bar').addEventListener('submit', (ev) => { ev.preventDefault(); send(); });
$('input').addEventListener('input', grow);
$('input').addEventListener('keydown', (ev) => {
  if (ev.isComposing) return;
  if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); send(); return; }
  if (ev.key === 'ArrowUp' && !$('input').value && lastAsk) { ev.preventDefault(); $('input').value = lastAsk; grow(); return; }
  if (state === 'listening' && ev.key.length === 1) api() && api().cancel_listen();
});
$('mic').append(icon('mic')); $('stop').append(icon('stop')); $('send').append(icon('arrowup')); $('latest').append(icon('arrowdown', 14), 'Latest');
$('mic').onclick = () => { if (!api()) return; if (state === 'listening') api().cancel_listen(); else api().listen(); };
$('stop').onclick = () => { if (!api()) return; if (state === 'listening') api().cancel_listen(); else api().stop(); };
$('latest').onclick = () => toEnd(true);
$('log').addEventListener('scroll', () => { stick = nearEnd(); $('latest').hidden = stick; }, { passive: true });
new ResizeObserver(() => toEnd()).observe($('log'));                    // a card or a taller box took some room
$('head').append(iconButton('code', 'Code', () => code(true)), iconButton('max', 'Bigger / back', () => api() && api().panel_max && api().panel_max()), iconButton('close', 'Hide (Esc)', () => { if (inCode()) chat(); else if (api()) api().hide_panel(); }));
$('head').querySelectorAll('.ib')[0].id = 'codebtn'; $('head').querySelectorAll('.ib')[1].id = 'maxbtn';
$('dockbar').append(iconButton('max', 'Bigger / smaller', () => api() && api().dock_cycle()), iconButton('popout', 'Pop out into its own window', () => api() && api().dock_pop()), iconButton('close', 'Put the browser away (it keeps its pages)', () => api() && api().dock_close()));

document.addEventListener('keydown', (ev) => {
  const a = document.activeElement, field = a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName), p = topCard('permission'), q = topCard('question');
  if (p && !field && !ev.ctrlKey && !ev.altKey && (ev.key === 'n' || ev.key === 'N')) { ev.preventDefault(); answer(p[0], false); return; }   // (no key for Allow: a letter typed for another window must never approve anything)
  if (q && !field && !ev.ctrlKey && !ev.altKey && /^[1-9]$/.test(ev.key)) { const b = q[1].el.querySelectorAll('.choice')[+ev.key - 1]; if (b && !b.disabled) { ev.preventDefault(); b.click(); return; } }
  if (ev.key === 'F5' || (ev.ctrlKey && ev.key.toLowerCase() === 'r')) { ev.preventDefault(); return; }                                          // a reload would lose the conversation
  if (ev.key === 'Escape') {
    ev.preventDefault();
    if (inCode() && Workbench.escape()) return;
    if (p) { answer(p[0], false); return; }
    if (q) { api() && api().stop(); return; }
    if (cards.has('setup')) { closeCard('setup'); return; }
    if (['speaking', 'thinking', 'listening', 'asking'].includes(state)) api() && api().stop();
    else if (document.body.classList.contains('over')) chat();
    else if (!inCode() || !field) api() && api().hide_panel();
  }
});
// every link: checked again, then opened in your own browser by Angelic; the panel itself never goes anywhere
document.addEventListener('click', (ev) => {
  const a = ev.target.closest && ev.target.closest('a'); if (!a) return;
  ev.preventDefault();
  const u = Markdown.goodLink(a.dataset.url || ''); if (!u || !api()) return;
  if (/^https?:\/\/(localhost|127\.0\.0\.1)[:/]/i.test(u) && a.closest('.termlog')) Workbench.openPreview(u); else api().open_url(u);
});
document.addEventListener('auxclick', (ev) => { if (ev.target.closest && ev.target.closest('a')) ev.preventDefault(); });
for (const t of ['dragover', 'drop']) document.addEventListener(t, (ev) => { if (!/^(INPUT|TEXTAREA)$/.test(ev.target.tagName) || [...ev.dataTransfer.types].includes('Files')) ev.preventDefault(); });
document.addEventListener('contextmenu', (ev) => { if (!ev.target.closest('input, textarea, .msg, .card, pre, .md')) ev.preventDefault(); });

// light, dark, or as Windows has it
const windowsDark = matchMedia('(prefers-color-scheme: dark)');
function theme() { const want = store.get('theme', 'dark'); document.documentElement.dataset.theme = want === 'auto' ? (windowsDark.matches ? 'dark' : 'light') : want; sky(); }
windowsDark.addEventListener('change', theme); theme();
{ const w = store.get('chat', 0); if (w) $('panel').style.setProperty('--chat', `${w}px`); }
window.addEventListener('pywebviewready', async () => {
  const now = await api().ready();
  window.angelic.onEvent(Object.assign({ type: 'config' }, now));
  setState(state === 'idle' && now.state ? now.state : state);
  if (now.coding && api().code_mode) api().code_mode(false);        // a page that has just loaded starts with the chat
  if (now.docked) window.angelic.onEvent({ type: 'dock', open: true });
});
// Preview in a normal browser
setTimeout(() => { if (!window.pywebview) { document.body.classList.add('opaque'); shown = true; $('panel').classList.remove('hidden'); welcome(); place(true); sky(); } }, 300);
