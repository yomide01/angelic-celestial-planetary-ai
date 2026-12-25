// Junior as the home screen: the time, what is coming up, the laptop's readings, your desktop and apps, and a place to talk to him.
// Everything from outside (names, answers, reminders) is only ever added as text.
'use strict';
const WORDS = { idle: 'Ready', listening: 'Listening', thinking: 'Working', speaking: 'Speaking', asking: 'Needs your answer', error: 'Something went wrong' };
const core = new Core($('core'), 96), past = { cpu: [], ram: [], net: [] };
let state = 'idle', apps = null;
const plain = (t) => String(t || '').replace(/```[\s\S]*?```/g, ' (code in the chat) ').replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/[*_`#>|]/g, '').trim();

function tick() {
  const d = new Date();
  $('hm').textContent = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false }); $('sec').textContent = String(d.getSeconds()).padStart(2, '0');
  $('date').textContent = d.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' });
}
function setState(s, text) {
  state = s; document.body.dataset.state = s; core.set(s); $('state').textContent = text || WORDS[s] || '';
  $('mic').classList.toggle('on', s === 'listening'); $('stop').hidden = !['thinking', 'speaking', 'asking', 'listening'].includes(s);
}
function said(text) { $('said').textContent = text; $('answer').textContent = ''; $('talk').scrollTop = 0; }

const gauges = {};
for (const [id, name] of [['cpu', 'Processor'], ['ram', 'Memory'], ['net', 'Internet']]) {
  const c = el('canvas'), b = el('b'), row = el('div.g', null, el('span', null, name), c, b); gauges[id] = { c, b, row }; $('gauges').append(row);
}
async function readings() {
  if (!api() || document.hidden) return;
  let v; try { v = await api().vitals(); } catch (e) { return; }
  const put = (id, val, words, top, hot) => { const p = past[id]; p.push(val); if (p.length > 60) p.shift(); spark(gauges[id].c, p, core.k.on, top); gauges[id].b.textContent = words; gauges[id].row.classList.toggle('hot', !!hot); };
  put('cpu', v.cpu, `${Math.round(v.cpu)}%`, 100, v.cpu > 90); put('ram', v.ram, `${Math.round(v.ram)}%`, 100, v.ram > 90); put('net', v.net, v.online === false ? 'offline' : speedText(v.net), 200, v.online === false);
  core.load(v.cpu);
  const rows = [['Battery', v.battery === null ? '' : `${v.battery}%${v.plugged ? ', charging' : ''}`], ['Heat', v.heat ? `${v.heat} \u00B0C` : ''], ['Free space', v.free ? `${v.free} GB` : ''], ['Brain', v.brain]];
  $('facts').replaceChildren(...rows.filter((r) => r[1]).flatMap(([a, b]) => [el('dt', null, a), el('dd', null, b)]));
}
async function agenda() {
  if (!api() || document.hidden) return;
  let rows; try { rows = await api().agenda(); } catch (e) { return; }
  $('agenda').replaceChildren(...(rows.length ? rows.map((r) => el('li', null, el('time', null, r.when), el('span', null, r.text))) : [el('li.none', null, 'Nothing planned. Say \u201CJunior, remind me to\u2026\u201D')]));
}
async function shelf() {
  if (!api()) return;
  let rows; try { rows = await api().items(); } catch (e) { return; }
  $('items').replaceChildren(...rows.map((r) => el('button.it', { type: 'button', title: r.name, onclick: () => api().open_item(r.id) }, r.icon ? el('img', { src: r.icon, alt: '', draggable: 'false' }) : el('span.ph', null, icon('files', 18)), el('span', null, r.name))));
}

// all apps
function drawer(on) { $('drawer').hidden = !on; if (on) { $('appfind').value = ''; list(''); $('appfind').focus(); if (!apps) load(); } else $('input').focus(); }
async function load() { try { apps = await api().apps(); } catch (e) { apps = null; } list($('appfind').value); }
function list(words) {
  const w = words.trim().toLowerCase();
  if (!apps) { $('apps').replaceChildren(el('p', null, 'Reading your apps')); return; }
  const hits = apps.filter((a) => a.name.toLowerCase().includes(w));
  $('apps').replaceChildren(...(hits.length ? hits.map((a) => el('button.app', { type: 'button', onclick: () => { drawer(false); api().open_app(a.id); } }, a.name)) : [el('p', null, 'No app has that name.')]));
}
$('appfind').addEventListener('input', () => list($('appfind').value));
$('appfind').addEventListener('keydown', (e) => { if (e.key === 'Enter') { const b = $('apps').querySelector('.app'); if (b) b.click(); } });

$('acts').append(el('button.btn', { type: 'button', onclick: () => drawer(true) }, 'All apps'), el('button.btn', { type: 'button', onclick: () => api() && api().chat() }, 'Open chat'), el('button.btn', { type: 'button', title: 'Back to the normal Windows desktop', onclick: () => api() && api().leave() }, 'Leave'));
$('mic').append(icon('mic')); $('stop').append(icon('stop')); $('send').append(icon('arrowup'));
$('mic').onclick = () => { if (api()) (state === 'listening' ? api().cancel_listen() : api().listen()); };
$('stop').onclick = () => api() && api().stop();
$('cmd').addEventListener('submit', (e) => { e.preventDefault(); const t = $('input').value.trim(); if (!t || !api()) return; $('input').value = ''; said(t); api().ask(t); });
document.addEventListener('keydown', (e) => {
  if (e.key === 'F5' || (e.ctrlKey && e.key.toLowerCase() === 'r')) { e.preventDefault(); shelf(); agenda(); }
  else if (e.key === 'Escape') { if (!$('drawer').hidden) drawer(false); else if (state !== 'idle' && api()) api().stop(); }
});
document.addEventListener('pointerdown', (e) => { if (!$('drawer').hidden && !e.target.closest('#drawer, #acts')) drawer(false); });
document.addEventListener('contextmenu', (e) => { if (!e.target.closest('input, #talk')) e.preventDefault(); });
for (const t of ['dragover', 'drop']) document.addEventListener(t, (e) => e.preventDefault());

const windowsDark = matchMedia('(prefers-color-scheme: dark)'); let look = 'auto';
function theme() { document.documentElement.dataset.theme = look === 'auto' ? (windowsDark.matches ? 'dark' : 'light') : look; core.colours(); }
windowsDark.addEventListener('change', theme);
window.junior = {
  onEvent(e) {
    switch (e.type) {
      case 'config': look = e.theme || 'auto'; theme(); break;
      case 'state': setState(e.state, e.text); break;
      case 'level': core.level(e.v); break;
      case 'you': said(e.text); break;
      case 'hearing': if (e.text) said(e.text); break;
      case 'reply': $('answer').textContent = plain(e.text); break;
      case 'tool': $('state').textContent = [e.label, e.detail].filter(Boolean).join(': '); break;
      case 'refresh': shelf(); agenda(); break;
      default:
    }
  },
};
tick(); setInterval(tick, 1000); setState('idle'); theme(); core.show(true);
document.addEventListener('visibilitychange', () => core.show(!document.hidden));
window.addEventListener('resize', () => core.draw());
window.addEventListener('pywebviewready', async () => {
  const now = await api().ready(); window.junior.onEvent(Object.assign({ type: 'config' }, now)); setState(now.state || 'idle');
  readings(); agenda(); shelf(); setInterval(readings, 3000); setInterval(agenda, 30000); setInterval(shelf, 120000);
});
