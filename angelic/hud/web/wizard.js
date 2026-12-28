// The first setup (wizard.py): the intro, one question at a time, the services in one list, and the last downloads.
'use strict';
const core = new Core($('core'));
const A = { assistant: '', user: '', gender: '', call: '', models: {}, use: { brain: '', eyes: '', ears: '', voice: '', songs: '' }, local: 'none', voice: 'male', accent: 'british', coder: '', allowed: {} };
const L = { q: '', cost: '', open: new Set() };          // the list of services: what is searched, which are ticked
let D = null, pc = null, at = 0, works = {}, ended = false;
// inside the app the bridge to Python appears a moment after the page: wait for it, and use the made-up answers only in an ordinary browser
const inApp = () => !!(window.chrome && window.chrome.webview) || !!window.pywebview;
const bridge = new Promise((done) => {
  if (api() && api().begin) return done();
  addEventListener('pywebviewready', () => done(), { once: true });
  setTimeout(() => { if (!inApp()) done(); }, 1500);
});
const ask = async (what, ...a) => { await bridge; return api() && api()[what] ? api()[what](...a) : (DEMO[what] ? DEMO[what](...a) : null); };
const page = (...kids) => { $('page').replaceChildren(...kids.filter(Boolean)); $('page').scrollTop = 0; };

// ── small sounds, made here (after the first click; the button at the bottom silences them) ──
const Tone = { ctx: null, on: true, play(f, to = f, long = 0.09, loud = 0.035, type = 'sine', wait = 0) {
  if (!this.on || !this.ctx) return; const t = this.ctx.currentTime + wait, o = this.ctx.createOscillator(), v = this.ctx.createGain();
  o.type = type; o.frequency.setValueAtTime(f, t); o.frequency.exponentialRampToValueAtTime(to, t + long); v.gain.setValueAtTime(0.0001, t); v.gain.exponentialRampToValueAtTime(loud, t + 0.012); v.gain.exponentialRampToValueAtTime(0.0001, t + long); o.connect(v).connect(this.ctx.destination); o.start(t); o.stop(t + long + 0.02); },
tick() { this.play(1500, 1100, 0.04, 0.016); }, step() { this.play(420, 840, 0.16, 0.03); this.play(840, 1260, 0.14, 0.02, 'sine', 0.08); }, good() { [523, 784, 1047].forEach((f, i) => this.play(f, f, 0.24, 0.035, 'sine', i * 0.09)); }, bad() { this.play(240, 150, 0.22, 0.04, 'triangle'); }, wake() { this.play(70, 420, 1.3, 0.06, 'sawtooth'); [392, 587, 880].forEach((f, i) => this.play(f, f, 0.7, 0.03, 'sine', 0.5 + i * 0.16)); } };
addEventListener('click', (e) => { if (e.target.closest('button:not(.go), .opt, .svc > label')) Tone.tick(); });
$('mute').onclick = () => { Tone.on = !Tone.on; $('mute').textContent = Tone.on ? 'Sound on' : 'Sound off'; $('mute').setAttribute('aria-pressed', String(Tone.on)); };

function place(now) {
  const w = innerWidth, h = innerHeight;
  if (document.body.classList.contains('intro')) core.place(w / 2, h * 0.36, Math.min(w * 0.24, h * 0.23), now);
  else if (w > 1040) core.place((w - 690) / 2, h * 0.45, Math.min((w - 690) * 0.27, h * 0.24), now); else core.place(w / 2, h * 0.4, h * 0.24, now);
}
addEventListener('resize', () => place());
addEventListener('pointermove', (e) => { core.mx = e.clientX / innerWidth - 0.5; core.my = e.clientY / innerHeight - 0.5; }, { passive: true });
place(true);
// the name comes out of noise, letter by letter
(() => { const name = 'Angelic Celestial Planetary AI', h = $('intro').querySelector('h1'), glyphs = '\u2571\u2572\u2573\u25C7\u25B3\u22A5\u2237\u2302\u2261\u03A9\u03A3\u03A8', t0 = performance.now() + 1000;
  const run = (t) => { const n = Math.floor((t - t0) / 48); if (n >= name.length + 5) { h.textContent = name; core.pulse(); return; } if (n >= 0) h.replaceChildren(name.slice(0, Math.max(0, n - 4)), el('span', null, [...name.slice(Math.max(0, n - 4), n)].map((c) => (c === ' ' ? ' ' : glyphs[Math.floor(Math.random() * glyphs.length)])).join(''))); requestAnimationFrame(run); }; requestAnimationFrame(run); })();
// what is really true at this moment, said the way a ship's computer would
[['Core', 'online'], ['Display', `${screen.width} \u00d7 ${screen.height}`], ['Processor threads', navigator.hardwareConcurrency || '?'], ['Network', navigator.onLine ? 'linked' : 'no signal'], ['Local time', new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })], ['Owner', 'unknown']]
  .forEach(([a, b], i) => $('boot').append(el('li', { style: `animation-delay:${0.5 + i * 0.33}s` }, `${a} `.padEnd(20, '.') + ' ', el('b', null, String(b)))));

const field = (label, key, hint, max = 24) => {
  const i = el('input', { type: 'text', value: A[key], maxlength: max, autocomplete: 'off', spellcheck: 'false', oninput: () => { A[key] = i.value; if (key === 'assistant') showName(); } });
  return el('label.field', null, el('span', null, label), i, hint ? el('small', null, hint) : null);
};
const pick = (key, options, then) => {
  const box = el('div.pick', { role: 'group' });
  for (const [v, text] of options) box.append(el('button', { type: 'button', 'aria-pressed': String(A[key] === v), onclick: () => { A[key] = v; for (const b of box.children) b.setAttribute('aria-pressed', String(b.dataset.v === v)); if (then) then(v); }, 'data-v': v }, text));
  return box;
};
const option = (name, value, title, text, note, checked, onpick, type = 'radio') => el('label.opt', null, el('input', { type, name, value, checked, onchange: (e) => onpick(e.target.checked) }), el('div', null, title, el('small', null, text)), note ? el('em', null, note) : el('span'));
const showName = () => { $('who').textContent = A.assistant || 'Angelic'; };
const list = (x) => x.filter(Boolean).join(', ');

// ── the pages ──
let localSet = false;
const PAGES = [
  ['You', () => {
    const calls = el('div'), show = () => calls.replaceChildren(pick('call', [...(A.gender === 'woman' ? [['ma', 'Ma']] : A.gender === 'man' ? [['sir', 'Sir']] : [['sir', 'Sir'], ['ma', 'Ma']]), ['boss', 'Boss'], ['chief', 'Chief'], ['name', 'By my name']]));
    if (!A.call) A.call = 'name';
    show();
    page(el('h2', null, 'Identify yourself'), el('p', null, 'So it knows who it belongs to. This stays on your computer, encrypted.'),
      field('What will you call your assistant?', 'assistant', 'You wake it by saying this name. Two or more syllables are heard best. Leave it empty for \u201CAngelic\u201D.'),
      field('What is your name?', 'user'), el('h3', null, 'You are'), pick('gender', [['man', 'A man'], ['woman', 'A woman'], ['', 'I\u2019d rather not say']], show),
      el('h3', null, 'How should you be addressed?'), calls);
  }],
  ['This computer', async () => {
    page(el('h2', null, 'Scanning this computer'), el('p', null, 'What it has decides what works best. Nothing of this leaves it.'));
    core.scan = 1; core.want = 0.9; if (!pc) { const [r] = await Promise.all([ask('scan').catch(() => null), new Promise((r) => setTimeout(r, 1600))]); pc = r; } core.scan = 0; core.want = 0.35; Tone.good();
    if (PAGES[at][0] !== 'This computer') return;
    if (!pc) { page(el('h2', null, 'The scan did not work'), el('p', null, 'This does not stop the setup. Press Continue.')); return; }
    const g = pc.gpus.map(([n, m]) => (m ? `${n} (${m} GB)` : n)).join(', ') || 'not found', yes = (b, no) => (b ? 'found' : no);
    page(el('h2', null, 'Scan complete'), el('p', null, 'What it has decides what works best. Nothing of this leaves it.'),
      el('dl', null, ...[['Windows', pc.windows], ['Processor', `${pc.cpu}, ${pc.cores} cores`], ['Memory', `${pc.ram} GB`], ['Graphics', g], ['Free space', `${pc.disk} GB`], ['Screen', pc.screen.join(' \u00d7 ')],
        ['Microphone', yes(pc.mic, 'none: you can type, or plug one in later')], ['Speakers', yes(pc.speakers, 'none found')], ['Camera', yes(pc.camera, 'none: everything else works without it')],
        ['Already here', list(Object.entries(pc.apps).map(([k, v]) => v && k)) || 'nothing special']].map(([a, b], i) => el(/^(none|not found)/.test(b) ? 'div.lack' : 'div', { style: `--i:${i}` }, el('dt', null, a), el('dd', null, b)))),
      pc.disk < 5 ? el('p.no', null, 'The disk is nearly full. Free about 5 GB, or leave out the offline brain.') : null);
  }],
  ['Services', () => servicesPage()],
  ['Offline', () => {
    const rec = pc ? pc.recommend : 'qwen3.5:4b', ram = pc ? pc.ram : 8, say = (v) => () => { A.local = v; };
    if (!localSet) { A.local = 'none'; localSet = true; }
    page(el('h2', null, 'A brain for when there is no internet?'), el('p', null, 'Optional. It runs on this computer, costs nothing and is private, but it is slower and simpler than the online ones. It can be added later.'),
      option('l', 'none', 'No, online only', 'Alarms, opening apps and other simple things still work without internet.', '', A.local === 'none', say('none')),
      !pc || pc.light ? option('l', 'light', 'The small built-in one', 'Qwen3.5 4B. Loaded only when it is needed. 2.8 GB to download.', ram < 15 ? 'Best for this computer' : '', A.local === 'light', say('light')) : null,
      el('h3', null, 'Or with Ollama'), el('small', null, pc && pc.ollama ? 'Ollama is already here.' : 'Ollama itself is another 2.1 GB. Choose it when you want to try many models.'),
      ...(D.ollama || []).map(([m, gb, need]) => option('l', m, m, `${gb} GB to download, wants ${need} GB of memory or more`, m === rec ? 'Recommended' : ram < need - 1 ? 'Too large here' : '', A.local === m, say(m))));
  }],
  ['Voice', () => {
    page(el('h2', null, `How should ${A.assistant || 'Angelic'} sound?`), el('p', null, 'Online and offline, this stays the same person. You can change it at any time.'),
      pick('voice', [['male', 'A man\u2019s voice'], ['female', 'A woman\u2019s voice']]), el('h3', null, 'English'), pick('accent', [['british', 'British'], ['american', 'American'], ['nigerian', 'Nigerian']]),
      el('button', { type: 'button', onclick: () => ask('hear_voice', A.voice, A.accent, A.assistant) }, 'Listen to it'));
  }],
  ['Coding', () => {
    const set = (v) => () => { A.coder = v; };
    page(el('h2', null, 'When you ask for an app, a website or a game'), el('p', null, 'Who writes the code? You can change this in the Code view.'),
      option('c', '', 'Decide for each job', 'Small jobs by the brain itself, large ones by OpenCode when it is installed.', 'Easiest', A.coder === '', set('')),
      option('c', 'angelic', 'The brain itself', 'Written step by step in the built-in Code view, with every change shown.', '', A.coder === 'angelic', set('angelic')),
      option('c', 'opencode', 'OpenCode', 'A free coding agent, installed for you now (with Node.js if that is missing).', '', A.coder === 'opencode', set('opencode')));
  }],
  ['Privacy', () => {
    const box = (k, t, s) => option(k, k, t, s, '', !!A.allowed[k], (on) => { A.allowed[k] = on; }, 'checkbox');
    page(el('h2', null, 'What is allowed?'), el('p', null, 'You are asked once. Everything is off until you switch it on, and you can take any of it back: say so, or use the menu next to the clock.'),
      box('microphone', 'Listen for the name', 'The microphone stays on, and this computer listens for the name. Only what you say to the assistant goes to the speech service.'),
      box('notice', 'Notice what I am doing', 'It sees which app and window is open, and offers help by itself. Window titles can go to the online brain; private windows never do.'),
      box('screen', 'Read along on the screen, all day', 'The words on the screen are read on this computer and kept in memory for half an hour. Some go to an online service to see if it can help. A sign at the top shows it. Never chats, mail, banks or private windows.'),
      box('camera', 'Use the camera when I ask', 'To look at something, know your face or guard the computer. Never by itself.'),
      box('autostart', 'Start with Windows', 'It is there as soon as you sign in.'));
  }],
  ['Ready', () => {
    page(el('h2', null, 'Bringing it to life'), el('p', null, 'The last parts are being fetched. This depends on your internet; you can leave the window open and do something else.'),
      el('div.bar', null, el('i', { id: 'bar' })), el('p', { id: 'doing' }, 'Starting'), el('ul', { id: 'log' }), el('p.no', { id: 'trouble' }));
    $('back').hidden = true; next('Start without waiting'); core.want = 1;
    ask('finish', A).then(follow, (e) => {          // not saved: say so and let them go back and try again
      $('trouble').textContent = `Your choices could not be saved (${(e && e.message) || e}). Press Back, then Finish to try again.`; $('doing').textContent = 'Stopped'; $('back').hidden = false; $('next').disabled = true;
    });
  }],
];

const next = (t) => { $('next').firstElementChild.textContent = t; };
const gives = (id) => works[id] || D.saved[id] || null;           // what a connected service was found to give
const connected = (job) => D.services.filter((s) => gives(s.id) && (!job || gives(s.id).includes(job)));

function service(s) {
  const have = gives(s.id), row = el(`div.svc${have ? '.ok' : ''}`), dock = el('div.dock');
  const tick = el('input', { type: 'checkbox', checked: !!have || L.open.has(s.id), 'aria-label': s.name, onchange: () => { if (tick.checked) L.open.add(s.id); else L.open.delete(s.id); show(); if (tick.checked) { const i = dock.querySelector('input'); if (i) i.focus(); row.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } } });
  const tags = el('div.tags'), paint = () => { const g = gives(s.id); row.classList.toggle('ok', !!g); tags.replaceChildren(el(s.cost === 'free' ? 'span.tag.free' : 'span.tag', null, s.cost === 'free' ? 'Free plan' : 'Paid'), ...s.gives.map((x) => el(g && g.includes(x) ? 'span.tag.lit' : 'span.tag', null, D.jobs[x]))); };
  const show = () => {
    row.classList.toggle('on', tick.checked); if (!tick.checked) { dock.remove(); return; } if (dock.childElementCount) { row.append(dock); return; }
    const said = el('p.said', { role: 'status' }, gives(s.id) ? 'Connected. Its key is saved, encrypted.' : s.gives.length > 1 ? 'One key for everything it offers.' : '');
    const key = s.nokey ? null : el('input', { type: 'password', autocomplete: 'off', spellcheck: 'false', placeholder: gives(s.id) ? 'Paste a new key to replace it' : 'Paste the key here', 'aria-label': `Key for ${s.name}` });
    const base = s.ask ? el('input', { type: 'text', spellcheck: 'false', value: s.ask.includes('...') ? '' : s.ask, placeholder: s.ask, 'aria-label': 'Address of the service' }) : null, deploy = s.needs_model ? el('input', { type: 'text', spellcheck: 'false', placeholder: `Model: ${s.needs_model}`, 'aria-label': 'Model' }) : null;
    const pay = s.payable ? el('input', { type: 'checkbox' }) : null, models = el('select', { 'aria-label': `Model of ${s.name}`, onchange: () => { A.models[s.id] = models.value; } }), pickModel = el('div.row', { hidden: '' }, models);
    const go = el('button', { type: 'button', onclick: async () => {
      go.disabled = true; said.className = 'said'; said.textContent = 'Testing the link\u2026'; core.want = 1;
      const r = await ask('try_key', s.id, key ? key.value : '', base ? base.value : '', deploy ? deploy.value : '', !!(pay && pay.checked)) || { ok: false, said: 'That didn\u2019t work. Try again.' };
      go.disabled = false; core.want = 0.35; said.classList.add(r.ok ? 'ok' : 'no'); said.textContent = r.said;
      if (!r.ok) { Tone.bad(); return; }
      works[s.id] = r.gives; if (key) key.value = ''; const lacks = s.gives.filter((x) => !r.gives.includes(x));
      said.textContent = `Connected${r.model ? ` with ${r.model}` : ''}. Works for: ${r.gives.map((x) => D.jobs[x].toLowerCase()).join(', ')}.${lacks.length ? ` Not open on this account: ${lacks.map((x) => D.jobs[x].toLowerCase()).join(', ')}.` : ''}`;
      if (r.models && r.models.length > 1) { models.replaceChildren(el('option', { value: '' }, `Best model, chosen automatically (${r.model})`), ...r.models.map((m) => el('option', { value: m }, m))); pickModel.hidden = false; }
      Tone.good(); core.pulse(); paint(); jobs();
    } }, 'Connect');
    for (const i of [key, base, deploy]) if (i) i.addEventListener('keydown', (e) => { if (e.key === 'Enter') go.click(); });
    dock.append(...[base && el('div.row', null, base), deploy && el('div.row', null, deploy), el('div.row', null, ...[key, s.url && el('button', { type: 'button', onclick: () => ask('open_url', s.url) }, s.nokey ? 'Their page' : 'Get a key'), go].filter(Boolean)), pay && el('label.pay', null, pay, 'Use its paid models too (needs credit on that account)'), pickModel, said].filter(Boolean)); row.append(dock);
  };
  row.append(el('label', null, tick, el('div', null, s.name, s.about ? el('small', null, s.about) : null), tags)); paint(); if (tick.checked && !have) show(); else if (have) tick.addEventListener('click', () => {}, { once: true });
  return row;
}
// who does what: any connected service that can, or automatic
function jobs() {
  const box = $('jobs'); if (!box) return;
  const extra = { ears: ['offline', 'This computer only (offline)'], voice: ['microsoft', 'Microsoft voices (free, no key)'], songs: ['builtin', 'Pre-installed built-in singing'] }, auto = { brain: 'Automatic: the best free moment of each', eyes: 'Automatic', ears: 'Automatic', voice: 'Automatic', songs: 'Automatic: a free studio when one is free, else built-in' };
  box.replaceChildren(...['brain', 'eyes', 'ears', 'voice', 'songs'].map((j) => { const can = connected(j), sel = el('select', { onchange: () => { A.use[j] = sel.value; } }, el('option', { value: '' }, can.length || extra[j] ? auto[j] : 'Connect a service first'), ...can.map((s) => el('option', { value: s.id, selected: A.use[j] === s.id }, s.name)), extra[j] ? el('option', { value: extra[j][0], selected: A.use[j] === extra[j][0] }, extra[j][1]) : null);
    return el('label', null, el('span', null, D.jobs[j]), sel); }));
  for (const j of Object.keys(D.jobs)) core.light(j, connected(j).length > 0 || j === 'voice' || j === 'songs' || j === 'ears');
  const n = connected('brain').length, s = $('spare'); s.className = ''; s.textContent = n > 1 ? `${n} brains connected. When one is busy, used up or down, the next takes over by itself. Stronger or paid models make live mode, computer control, coding, trading analysis, and web navigation faster and more accurate.` : n ? 'One brain connected. A second one takes over whenever the first is busy or used up. Stronger or paid models make live mode, computer control, coding, trading analysis, and web navigation faster and more accurate.' : 'Hearing, speaking and built-in singing already work without a key. Connect at least one brain (free or paid); Google Gemini and Groq are quick free ones to start with.';
}
function servicesPage() {
  const box = el('div', { id: 'list', tabindex: '0', role: 'group', 'aria-label': 'AI services' });
  const draw = () => { const q = L.q.toLowerCase(), some = D.services.filter((s) => (!L.cost || s.cost === L.cost) && (!q || `${s.name} ${s.about || ''} ${s.gives.map((x) => D.jobs[x]).join(' ')}`.toLowerCase().includes(q))); box.replaceChildren(...(some.length ? some.map(service) : [el('p', { style: 'padding:0 14px;color:var(--muted)' }, 'Nothing by that name. \u201CAny other service\u201D takes every address that works like OpenAI\u2019s.')])); };
  const q = el('input', { type: 'search', placeholder: `Search ${D.services.length} services, or \u201Cvoice\u201D, \u201Ceyes\u201D\u2026`, value: L.q, 'aria-label': 'Search the services', oninput: () => { L.q = q.value; draw(); } });
  const cost = el('div.pick'); for (const [v, t] of [['', 'All'], ['free', 'Free'], ['paid', 'Paid']]) cost.append(el('button', { type: 'button', 'aria-pressed': String(L.cost === v), onclick: (e) => { L.cost = v; for (const b of cost.children) b.setAttribute('aria-pressed', String(b === e.currentTarget)); draw(); } }, t));
  page(el('h2', null, 'Connect its intelligence'), el('p', null, 'Tick as many as you like. One key covers everything a service offers: thinking, seeing, hearing, speaking.'), el('div.find', null, q, cost), box, el('h3', null, 'Who does what'), el('div.jobs', { id: 'jobs' }), el('p', { id: 'spare', style: 'margin-top:12px;color:var(--muted)' }));
  draw(); jobs();
}

async function follow() {
  while (!ended) {
    const p = await ask('progress'); if (!p) return;
    core.done = p.done; $('bar').style.width = `${Math.round(p.done * 100)}%`; $('doing').textContent = p.ready ? 'Everything is in place.' : `${p.at} \u00b7 ${Math.round(p.done * 100)}%`;
    $('log').replaceChildren(...p.log.map((x) => el('li', null, x)));
    if (p.ready) {
      $('trouble').textContent = p.error ? `${p.error}. You can start anyway and run the setup again later.` : ''; $('page').querySelector('h2').textContent = `${A.assistant || 'Angelic'} is ready`; $('page').querySelector('p').textContent = `Say \u201C${A.assistant || 'Angelic'}\u201D and what you want, or click the orb and type.`;
      next(`Start ${A.assistant || 'Angelic'}`); core.want = 0.7; core.pulse(); Tone.wake(); ended = true; return;
    }
    await new Promise((r) => setTimeout(r, 500));
  }
}
async function quiet() { while (at < PAGES.length - 1) { const p = await ask('progress'); if (p && !document.body.classList.contains('intro')) $('fetch').textContent = p.at && p.done < 1 ? `Fetching ${p.at.toLowerCase()} \u00b7 ${Math.round(p.done * 100)}%` : ''; await new Promise((r) => setTimeout(r, 900)); } $('fetch').textContent = ''; }
function go(n) {
  at = n; $('steps').replaceChildren(...PAGES.map(([t], i) => el(i === n ? 'li.on' : i < n ? 'li.was' : 'li', { 'aria-current': i === n ? 'step' : null, title: t }, t)));
  $('back').hidden = n === 0; $('next').disabled = false; next(n === PAGES.length - 2 ? 'Finish' : 'Continue'); core.done = n / (PAGES.length - 1); core.pulse(); Tone.step(); PAGES[n][1]();
}
$('back').onclick = () => go(at - 1);
$('next').onclick = async () => {
  if (at === PAGES.length - 1) { $('next').disabled = true; core.pulse(); $('doing').textContent = 'Starting'; ask(ended ? 'launch' : 'without'); return; }
  if (PAGES[at][0] === 'Services' && !connected('brain').length && !A.sure) { A.sure = true; $('spare').textContent = 'No brain is connected yet. Connect one above, or press Continue again and use only an offline brain.'; $('spare').className = 'no'; $('spare').scrollIntoView(); return; }
  go(at + 1);
};
$('begin').onclick = async () => {
  $('begin').disabled = true; try { Tone.ctx = new AudioContext(); } catch (e) { Tone.on = false; } Tone.wake(); core.want = 1;
  try {
    if (!D) D = await Promise.race([ask('begin'), new Promise((_, no) => setTimeout(() => no(new Error('no answer after 90 seconds')), 90000))]);
    if (!D) throw new Error('no answer');
  } catch (e) {          // never leave a dead button: say what went wrong and let them press it again
    $('line').textContent = `It could not start (${(e && e.message) || e}). Press Initialize to try again. Details: data\\setup.log in the program's folder.`;
    $('begin').disabled = false; core.want = 0.35; Tone.bad(); return;
  }
  const w = D.was || {}; Object.assign(A, { assistant: w.assistant || '', user: w.user || '', gender: w.gender || '', call: w.call || '', voice: w.voice || 'male', accent: w.accent || 'british', allowed: { ...(w.allowed || {}) }, use: { ...A.use, ...(w.use || {}) } });
  const l = w.local || {}; if (l.enabled) { localSet = true; A.local = l.engine === 'ollama' ? l.ollama_model : 'light'; }
  core.modules(Object.entries(D.jobs)); showName();
  document.body.classList.remove('intro'); place(); $('setup').hidden = false; core.want = 0.35; go(0); quiet();
};
window.setup = { voice: (v) => { core.level = Math.max(core.level, v); } };

// opened in an ordinary browser: made-up answers, to look at the pages
const DEMO = { begin: () => ({ services: [['gemini', 'Google Gemini', 'free', 'brain eyes ears voice live', 'Thinks, sees, hears, speaks and runs live mode'], ['openai', 'OpenAI (ChatGPT models)', 'paid', 'brain eyes ears voice'], ['anthropic', 'Anthropic Claude', 'paid', 'brain eyes'], ['groq', 'Groq', 'free', 'brain eyes ears voice', 'Answers fast and understands speech very well'], ['openrouter', 'OpenRouter (hundreds of models)', 'free', 'brain eyes'], ['xai', 'xAI Grok', 'paid', 'brain eyes ears voice'], ['mistral', 'Mistral', 'free', 'brain eyes ears'], ['deepseek', 'DeepSeek', 'paid', 'brain'], ['elevenlabs', 'ElevenLabs', 'free', 'voice ears', 'Very human voices']].map(([id, name, cost, g, about]) => ({ id, name, cost, gives: g.split(' '), about, url: 'x', payable: id === 'gemini' })),
  jobs: { brain: 'Brain', eyes: 'Eyes', ears: 'Ears', voice: 'Voice', live: 'Live mode', songs: 'Songs' }, ollama: [['qwen3.5:2b', 2.7, 7], ['qwen3.5:9b', 6.6, 15]], saved: {}, was: {} }),
scan: () => ({ windows: 'Windows 10', cpu: 'Example processor', cores: 4, ram: 8, disk: 100, gpus: [['Example graphics', 0]], mic: true, speakers: true, camera: false, screen: [1920, 1080], apps: { Git: true }, recommend: 'qwen3.5:2b', light: true, ollama: false }),
try_key: (id) => new Promise((r) => setTimeout(() => r({ ok: true, said: 'Works.', model: 'example-model', models: ['a', 'b'], gives: ['brain', 'eyes', 'ears'] }), 700)), progress: () => ({ at: 'Ready', done: 1, log: ['\u2713 Shortcuts'], error: '', ready: true }) };
