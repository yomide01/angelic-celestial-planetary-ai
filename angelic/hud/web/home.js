// Angelic as the home screen: him in the middle, the time, what is coming up, the laptop's readings, what he is doing, and a line to talk to him.
// Everything from outside (answers, reminders) is only ever added as text.
'use strict';
const WORDS = { idle: '', listening: 'I\u2019m listening', thinking: 'Working on it', speaking: '', asking: 'I need your answer', error: 'Something went wrong' };
const him = new Cosmos($('sky'), { stars: 11000, far: 1100, clouds: true });
const past = { cpu: [], ram: [], net: [] }, gauges = {};
let state = 'idle', user = '', fade = 0, moved = 0, feast = null;
const plain = (t) => String(t || '').replace(/```[\s\S]*?```/g, ' (code in the chat) ').replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/[*_`#>|]/g, '').trim();

function place(now) { const w = innerWidth, h = innerHeight; him.place(w / 2, h * 0.385, Math.min(h * 0.235, w * 0.15), now); }
function tick() {
  const d = new Date();
  $('hm').textContent = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false }); $('sec').textContent = String(d.getSeconds()).padStart(2, '0');
  $('date').textContent = d.toLocaleDateString([], { weekday: 'long', day: 'numeric', month: 'long' });
}
function dress(f) {           // a special day: its name under the date, its colours, and what falls
  feast = f && f.look ? f : null; him.dress(feast ? feast.look : ''); document.documentElement.dataset.look = feast ? feast.look : '';
  $('feast').textContent = feast ? feast.name : ''; $('feast').hidden = !feast;
}
function hello() { if (feast && feast.wish) return `${feast.wish}${user ? `, ${user}` : ''}`; const h = new Date().getHours(); return `Good ${h < 12 ? 'morning' : h < 18 ? 'afternoon' : 'evening'}${user ? `, ${user}` : ''}`; }
function setState(s, text) {
  state = s; document.body.dataset.state = s; him.set(s);
  const quiet = s === 'idle' && !$('answer').textContent && !$('said').textContent;
  $('state').textContent = text || (quiet ? hello() : WORDS[s]) || '';
  $('mic').classList.toggle('on', s === 'listening'); $('stop').hidden = !['thinking', 'speaking', 'asking', 'listening'].includes(s);
  clearTimeout(fade); if (s === 'idle') fade = setTimeout(() => { $('said').textContent = $('answer').textContent = ''; setState('idle'); }, 60000);        // an old answer doesn't stay for ever
}
function said(text) { $('said').textContent = text; $('answer').textContent = ''; $('talk').scrollTop = 0; }

// ── readings ──
for (const [id, name, long] of [['cpu', 'Processor'], ['ram', 'Memory'], ['net', 'Internet'], ['power', 'Battery', 1], ['heat', 'Heat', 1], ['free', 'Free space', 1], ['brain', 'Brain', 1]]) {
  const b = el('b'), c = long ? null : el('canvas'), row = el(long ? 'div.g.long' : 'div.g', null, el('span', null, name), c, b); gauges[id] = { b, c, row }; $('read').append(row);
}
async function readings() {
  if (!api() || document.hidden || !him.on) return;
  let v; try { v = await api().vitals(); } catch (e) { return; }
  const put = (id, words, hot, val, top) => {
    const q = gauges[id]; q.row.hidden = !words; q.b.textContent = words; q.b.title = words; q.row.classList.toggle('hot', !!hot);
    if (q.c) { const p = past[id]; p.push(val); if (p.length > 60) p.shift(); spark(q.c, p, hot ? '#ffd08a' : '#8fe3ff', top); }
  };
  put('cpu', `${Math.round(v.cpu)}%`, v.cpu > 90, v.cpu, 100); put('ram', `${Math.round(v.ram)}%`, v.ram > 90, v.ram, 100); put('net', v.online === false ? 'Offline' : speedText(v.net), v.online === false, v.net, 200);
  put('power', v.battery === null ? '' : `${v.battery}%${v.plugged ? ', charging' : ''}`, !v.plugged && v.battery !== null && v.battery <= 20); put('heat', v.heat ? `${v.heat} \u00B0C` : '', v.heat > 85); put('free', v.free ? `${v.free} GB` : ''); put('brain', v.brain || '');
  him.readings(v.cpu / 100, v.ram / 100, v.battery === null ? 1 : v.battery / 100);
}
async function agenda() {
  if (!api() || document.hidden) return;
  let rows; try { rows = await api().agenda(); } catch (e) { return; }
  $('agenda').replaceChildren(...(rows.length ? rows.slice(0, 4).map((r) => el('li', null, el('time', null, r.when), el('span', null, r.text))) : [el('li.none', null, 'Nothing planned. Say \u201CAngelic, remind me to\u2026\u201D')]));
}

// ── what he is doing ──
function did(e) {
  const list = $('acts'), now = list.querySelector('.now'); if (now) now.className = '';
  list.append(el('li.now', { title: e.detail || '' }, e.label || 'Working')); while (list.children.length > 4) list.firstElementChild.remove();
  $('doing').classList.remove('empty'); him.pulse();
}
$('doing').classList.add('empty');

// ── talking to him ──
$('ways').append(el('button', { type: 'button', onclick: () => api() && api().chat() }, 'Open the chat'), el('button', { type: 'button', onclick: () => api() && api().leave() }, 'Back to Windows'));
$('mic').append(icon('mic')); $('stop').append(icon('stop')); $('send').append(icon('arrowup'));
$('mic').onclick = () => { if (api()) (state === 'listening' ? api().cancel_listen() : api().listen()); };
$('stop').onclick = () => api() && api().stop();
$('cmd').addEventListener('submit', (e) => { e.preventDefault(); const t = $('input').value.trim(); if (!t || !api()) return; $('input').value = ''; said(t); api().ask(t); });
document.addEventListener('keydown', (e) => {
  if (e.key === 'F5' || (e.ctrlKey && e.key.toLowerCase() === 'r')) { e.preventDefault(); agenda(); }
  else if (e.key === 'Escape') { if (state !== 'idle' && api()) api().stop(); }
  else if (e.key.length === 1 && !e.ctrlKey && !e.altKey && document.activeElement !== $('input')) $('input').focus();          // just start typing
});
document.addEventListener('pointermove', (e) => {
  him.point(e.clientX / innerWidth, e.clientY / innerHeight); document.body.classList.add('moving'); document.body.classList.remove('quiet'); clearTimeout(moved);
  moved = setTimeout(() => { document.body.classList.remove('moving'); document.body.classList.add('quiet'); }, 3500);
});
document.addEventListener('contextmenu', (e) => { if (!e.target.closest('input, #talk')) e.preventDefault(); });
for (const t of ['dragover', 'drop']) document.addEventListener(t, (e) => e.preventDefault());

window.angelic = {
  onEvent(e) {
    switch (e.type) {
      case 'config': rename(e.short); user = e.user || user; if ('festive' in e) dress(e.festive); if (state === 'idle') setState('idle'); break;
      case 'state': setState(e.state, e.text); break;
      case 'level': him.voice(e.v); break;
      case 'you': said(e.text); break;
      case 'hearing': if (e.text) said(e.text); break;
      case 'reply': $('answer').textContent = plain(e.text); $('talk').scrollTop = 0; if (state === 'idle') setState('idle'); break;
      case 'tool': did(e); $('state').textContent = e.label || WORDS.thinking; break;
      case 'tool_done': { const now = $('acts').querySelector('.now'); if (now) now.className = e.ok === false ? 'bad' : ''; break; }
      case 'seen': him.show(!!e.on); if (e.on) { readings(); agenda(); } break;                                                    // something covers the whole screen: nothing is drawn
      case 'refresh': agenda(); break;
      default:
    }
  },
};
place(true); tick(); setInterval(tick, 1000); setState('idle'); him.show(true);
document.addEventListener('visibilitychange', () => him.show(!document.hidden));
window.addEventListener('resize', () => place(true));
window.addEventListener('pywebviewready', async () => {
  const now = await api().ready(); window.angelic.onEvent(Object.assign({ type: 'config' }, now)); setState(now.state || 'idle');
  readings(); agenda(); setInterval(readings, 3000); setInterval(agenda, 30000);
});
