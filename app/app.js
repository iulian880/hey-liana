// The page asks the PC how things are every two seconds, and shows it. All names and words that come from
// outside go in as text, never as HTML.
const $ = selector => document.querySelector(selector), $$ = selector => [...document.querySelectorAll(selector)];
const LOOK_EVERY = 2000, DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
const DAY_NAMES = ['luni', 'marți', 'miercuri', 'joi', 'vineri', 'sâmbătă', 'duminică'];

let house = null;                    // the last state the PC told
let misses = 0;

function make(tag, {text, ...rest} = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(rest)) {
    if (name.startsWith('on')) element.addEventListener(name.slice(2), value);
    else if (value !== undefined && value !== false) element.setAttribute(name, value === true ? '' : value);
  }
  if (text !== undefined) element.textContent = text;
  element.append(...children);
  return element;
}

function drawing(content, attributes) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  for (const [name, value] of Object.entries(attributes || {})) svg.setAttribute(name, value);
  for (const [tag, details] of content) {
    const part = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [name, value] of Object.entries(details)) part.setAttribute(name, value);
    svg.append(part);
  }
  return svg;
}
const icon = name => drawing([['use', {href: `#${name}`}]]);

// --- the PC --------------------------------------------------------------------
async function ask(path, body, patience = 45000) {
  const how = body ? {method: 'POST', body: JSON.stringify(body)} : {};
  const answer = await fetch(`api/${path}`, {...how, signal: AbortSignal.timeout(patience)});
  if (answer.status === 404) location.replace('/');            // the key was changed: this phone has to enter again
  return answer.json();
}

async function press(tool, args = {}, name = 'Da', confirmed = false) {
  let outcome;
  try {
    outcome = await ask('do', {tool, args, confirmed});
  } catch {
    outcome = {error: 'PC-ul nu a răspuns.'};
  }
  if (outcome.question) return await sure(outcome.question, name) ? press(tool, args, name, true) : false;
  if (outcome.error) toast(outcome.error);
  look();
  return !outcome.error;
}

let looking = 0;
async function look() {
  const mine = ++looking;                                      // only the latest question may answer
  clearTimeout(look.timer);
  try {
    const state = await ask('state', null, 6000);
    if (mine !== looking) return;
    misses = 0;
    show(state);
  } catch {
    if (mine !== looking) return;
    misses++;
  }
  $('#away').hidden = misses < 2;
  if (!document.hidden) look.timer = setTimeout(look, LOOK_EVERY);
}
document.addEventListener('visibilitychange', () => document.hidden || look());

function toast(words) {
  const place = $('#toast');
  place.textContent = words;
  place.classList.add('shown');
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => place.classList.remove('shown'), 4000);
}

function choice(dialog) {
  return new Promise(resolve => {
    dialog.returnValue = '';
    dialog.addEventListener('close', () => resolve(dialog.returnValue), {once: true});
    dialog.showModal();
  });
}
async function sure(question, name) {
  $('#sure [value=yes]').textContent = name;
  $('#question').textContent = question.replace(/ Confirmi\?$/, '');
  return await choice($('#sure')) === 'yes';
}
for (const dialog of $$('dialog')) dialog.addEventListener('click', event => event.target === dialog && dialog.close(''));

// --- every state ----------------------------------------------------------------
function show(state) {
  const before = house;
  house = state;
  showMusic(state);
  showTimers(state.timers);
  const money = dollars => `${dollars.toFixed(2).replace('.', ',')} $`;
  $('#spent').textContent = `Claude: cam ${money(state.spent.today)} azi, ${money(state.spent.month)} luna asta`;
  if (!before || before.talk !== state.talk || before.busy !== state.busy) showTalk();
  if (!before) {
    $('nav a[href="#pc"]').hidden = !state.can.pc;
    $('#find').hidden = !state.can.music;
    $('#apps').replaceChildren(...state.apps.map(name =>
      make('button', {type: 'button', text: name, onclick: () => press('pc_open', {name})})));
  }
}

for (const button of $$('[data-tool]')) {
  button.addEventListener('click', async () => {
    const {tool, action, done} = button.dataset;
    if (await press(tool, {action}, button.textContent.trim() || undefined) && done) toast(done);
  });
}

// --- music -----------------------------------------------------------------------
const ring = $('#ring'), volume = $('#volume');
let held = false, wanted = null, sending = false;

function showMusic({echo, volume: level, music, busy}) {
  const playing = music?.playing;
  ring.classList.toggle('thinking', Boolean(music?.busy || busy));
  $('#song h2').textContent = music?.title || (music?.busy ? 'Caut…' : echo ? 'E liniște' : 'Boxa nu e conectată');
  $('#song p').textContent = music?.ad ? 'Întâi o reclamă YouTube' : music?.artist || (echo ? '' : 'E în priză și pe Wi-Fi?');
  const art = $('#art');
  if (music?.art && art.src !== music.art) art.src = music.art;
  art.hidden = !music?.art;
  const toggle = $('#toggle');
  toggle.setAttribute('aria-label', playing ? 'Pauză' : 'Pornește');
  toggle.querySelector('use').setAttribute('href', playing ? '#pause' : '#play');
  for (const button of $$('#muzica .player button')) button.disabled = !music?.title;
  if (!held && wanted === null) showVolume(level === null ? null : Math.round(level * 100));
}

function showVolume(level) {
  ring.classList.toggle('unknown', level === null);
  volume.disabled = level === null;
  $('#level').textContent = level === null ? '' : `${level}%`;
  if (level === null) return;
  volume.value = level;
  ring.querySelector('.light').style.strokeDasharray = `${level} 100`;
  ring.querySelector('.knob').style.transform = `rotate(${level * 3}deg)`;
}

async function setVolume(level) {                               // the latest wish wins; one request at a time
  showVolume(level);
  wanted = level;
  clearTimeout(setVolume.timer);
  if (sending) return;
  sending = true;
  for (let sent = null; sent !== wanted;) {
    sent = wanted;
    await press('echo_volume', {action: 'set', level: sent});
  }
  sending = false;
  setVolume.timer = setTimeout(() => { wanted = null; }, 600);  // until the Echo has told its new volume
}
volume.addEventListener('input', () => setVolume(Number(volume.value)));

function levelAt(event) {
  const box = ring.getBoundingClientRect();
  const angle = Math.atan2(event.clientY - box.y - box.height / 2, event.clientX - box.x - box.width / 2) * 180 / Math.PI;
  const along = (angle - 120 + 360) % 360;                      // the light starts at the lower left and goes 300 degrees
  return along > 330 ? 0 : Math.min(100, Math.round(along / 3));
}
const grip = ring.querySelector('.grip');
grip.addEventListener('pointerdown', event => {
  grip.setPointerCapture(event.pointerId);
  held = true;
  ring.classList.add('held');
  showVolume(levelAt(event));
});
grip.addEventListener('pointermove', event => {
  const level = levelAt(event);
  if (held && Math.abs(level - volume.value) < 50) showVolume(level);        // not across the gap from full to silent
});
for (const end of ['pointerup', 'pointercancel']) grip.addEventListener(end, () => {
  if (!held) return;
  held = false;
  ring.classList.remove('held');
  setVolume(Number(volume.value));
});

$('#toggle').addEventListener('click', () => press('music_control', {action: house.music.playing ? 'pause' : 'resume'}));
$('#find').addEventListener('submit', async event => {
  event.preventDefault();
  const query = $('#query').value.trim(), button = $('#find button');
  if (!query) return $('#query').focus();
  $('#query').blur();
  button.disabled = true;
  setTimeout(look, 300);                                        // shows that it is looking
  await press('music_play', {kind: $('#find :checked').value, query});
  button.disabled = false;
});

// --- the conversation --------------------------------------------------------------
const talk = [];
let pending = null;                                             // what was typed and is not answered yet

async function showTalk() {
  const {talk: more = []} = await ask(`talk?after=${talk.at(-1)?.n ?? 0}`).catch(() => ({}));
  talk.push(...more.filter(one => one.n > (talk.at(-1)?.n ?? 0)));
  if (pending && (more.some(one => one.where === 'phone' && one.said === pending))) pending = null;
  drawTalk(more.length > 0);
}

function drawTalk(fresh) {
  const list = $('#talk'), low = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
  const items = [];
  let day = '';
  for (const one of talk) {
    const at = new Date(one.at * 1000), today = at.toDateString();
    if (today !== day) items.push(make('li', {class: 'when', text: at.toLocaleDateString('ro', {weekday: 'long', day: 'numeric', month: 'long'})}));
    day = today;
    const hour = at.toLocaleTimeString('ro', {hour: '2-digit', minute: '2-digit'});
    items.push(make('li', {class: 'mine', text: one.said, title: one.where === 'voice' ? `Spus la boxă la ${hour}` : `Scris la ${hour}`}),
               make('li', {class: 'theirs', text: one.answer}));
  }
  if (pending) items.push(make('li', {class: 'mine', text: pending}));
  if (house?.busy) items.push(make('li', {class: 'theirs waiting', 'aria-label': 'Liana scrie'}));
  else if (talk.at(-1)?.asks && talk.at(-1).where === 'phone' && !pending) {
    items.push(make('li', {class: 'answers'}, ...['Da', 'Nu'].map(words =>
      make('button', {type: 'button', text: words, onclick: () => say(words)}))));
  }
  if (!items.length) items.push(make('li', {class: 'empty', text: 'Aici apare tot ce vorbiți, la boxă sau în scris.'}));
  list.replaceChildren(...items);
  if (low || fresh) list.scrollTop = list.scrollHeight;
  const send = $('#say button');
  send.setAttribute('aria-label', house?.busy ? 'Oprește răspunsul' : 'Trimite');
  send.querySelector('use').setAttribute('href', house?.busy ? '#stop' : '#send');
}

async function say(words) {
  pending = words;
  drawTalk(true);
  const outcome = await ask('say', {words}, 10000).catch(() => ({error: 'PC-ul nu a răspuns.'}));
  if (outcome.error) {                                          // back where it was, before what was typed meanwhile
    if (pending === words) pending = null;
    toast(outcome.error);
    $('#words').value = [words, $('#words').value].filter(Boolean).join('\n');
    drawTalk(false);
  }
  await look();
  showTalk();
}
$('#say').addEventListener('submit', event => {
  event.preventDefault();
  const words = $('#words').value.trim();
  if (house?.busy) return ask('stop', {}).then(look, look);
  if (!words) return;
  $('#words').value = '';
  say(words);
});
$('#words').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    if (house?.busy) toast('Liana încă răspunde la mesajul dinainte.');    // only a tap on the button stops it
    else $('#say').requestSubmit();
  }
});

// --- timers ---------------------------------------------------------------------------
const dials = new Map();                                        // timer -> its element and when it ends
const same = ({id, total, name}) => `${id}/${total}/${name}`;   // after a restart of the program the ids begin at 1 again

function showTimers(timers) {
  for (const [key, dial] of dials) if (!timers.some(timer => same(timer) === key)) { dial.item.remove(); dials.delete(key); }
  for (const timer of timers) {
    const ends = performance.now() + timer.left * 1000, dial = dials.get(same(timer));
    if (dial) {
      if (Math.abs(dial.ends - ends) > 1500) dial.ends = ends;
      continue;
    }
    const clock = make('span', {class: 'clock'}), circle = {cx: 50, cy: 50, r: 46, pathLength: 100};
    const picture = drawing([['circle', circle], ['circle', circle]], {class: 'dial', viewBox: '0 0 100 100', 'aria-hidden': 'true'});
    const name = timer.name || `${Math.round(timer.total / 60) || 1} min`;
    const item = make('li', {}, picture, make('div', {}, clock, make('small', {text: name}),
      make('button', {type: 'button', 'aria-label': `Anulează cronometrul ${name}`, onclick: () => press('timer_cancel', {which: timer.id})}, icon('close'))));
    $('#timers').append(item);
    dials.set(same(timer), {item, clock, ends, total: timer.total, light: picture.lastChild});
  }
  tick();
}

function tick() {
  for (const {clock, ends, total, light} of dials.values()) {
    const left = Math.max(0, Math.round((ends - performance.now()) / 1000));
    const [hours, minutes, seconds] = [Math.floor(left / 3600), Math.floor(left / 60) % 60, String(left % 60).padStart(2, '0')];
    clock.textContent = hours ? `${hours}:${String(minutes).padStart(2, '0')}:${seconds}` : `${minutes}:${seconds}`;
    light.style.strokeDasharray = `${Math.min(100, left / total * 100)} 100`;
  }
}
setInterval(tick, 500);

for (const button of $$('[data-minutes]')) {
  button.addEventListener('click', () => startTimer(Number(button.dataset.minutes)));
}
$('#start').addEventListener('submit', event => { event.preventDefault(); startTimer(Number($('#minutes').value)); });
async function startTimer(minutes) {
  const name = $('#timer-name').value.trim();
  if (await press('timer_start', {seconds: Math.round(minutes * 60), ...name && {name}})) $('#start').reset();
}

// --- alarms -----------------------------------------------------------------------------
async function showAlarms() {
  clearTimeout(showAlarms.timer);
  if (here() !== 'ceas') return;
  const {alarms, error} = await ask('alarms').catch(() => ({error: 'PC-ul nu a răspuns.'}));
  const items = (alarms || []).sort((a, b) => a.time.localeCompare(b.time)).map(alarm => {
    const words = [alarm.name, rings(alarm)].filter(Boolean).join(', ');
    const toggle = make('input', {type: 'checkbox', role: 'switch', checked: alarm.enabled, 'aria-label': `Alarma de la ${alarm.time}`,
      onchange: event => press('alarm_change', {id: alarm.id, action: event.target.checked ? 'on' : 'off'}).then(showAlarms)});
    return make('li', {class: alarm.enabled ? '' : 'off'},
      make('button', {type: 'button', class: 'edit', onclick: () => editAlarm(alarm)},
        make('time', {class: 'clock', text: alarm.time}), make('br'), make('small', {text: words})),
      make('label', {class: 'switch'}, toggle, make('span')));
  });
  $('#alarms').replaceChildren(...items.length ? items : [make('li', {class: 'none', text: error || 'Nicio alarmă.'})]);
  $('#add-alarm').disabled = Boolean(error);
  showAlarms.timer = setTimeout(showAlarms, 10000);
}

function rings({time, days, enabled}) {
  const which = DAYS.map(day => days.includes(day)), key = which.map(Number).join('');
  if (key === '1111111') return 'în fiecare zi';
  if (key === '1111100') return 'de luni până vineri';
  if (key === '0000011') return 'sâmbătă și duminică';
  if (days.length) return DAY_NAMES.filter((_, index) => which[index]).join(', ');
  if (!enabled) return 'o singură dată';
  const now = new Date(), clock = [now.getHours(), now.getMinutes()].map(part => String(part).padStart(2, '0')).join(':');
  return time > clock ? 'o dată, azi' : 'o dată, mâine';
}

async function editAlarm(alarm) {
  const dialog = $('#alarm'), boxes = $$('#alarm [type=checkbox]');
  $('#alarm-title').textContent = alarm ? 'Schimbă alarma' : 'Alarmă nouă';
  $('#alarm-time').value = alarm?.time || '07:00';
  $('#alarm-name').value = alarm?.name || '';
  for (const box of boxes) box.checked = Boolean(alarm?.days.includes(box.value));
  dialog.querySelector('[value=delete]').hidden = !alarm;
  const answer = await choice(dialog);
  if (answer === 'delete') await press('alarm_change', {id: alarm.id, action: 'delete'});
  if (answer === 'save') {
    const days = boxes.filter(box => box.checked).map(box => box.value).join(','), name = $('#alarm-name').value.trim();
    await press('alarm_set', {time: $('#alarm-time').value.slice(0, 5), days, name, ...alarm && {id: alarm.id}});
  }
  if (answer) showAlarms();
}
$('#add-alarm').addEventListener('click', () => editAlarm(null));

// --- screens ------------------------------------------------------------------------------
const here = () => $(`section${location.hash || '#muzica'}`)?.id || 'muzica';
function turnTo() {
  for (const section of $$('section')) section.hidden = section.id !== here();
  for (const link of $$('nav a')) {
    if (link.hash === `#${here()}`) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  if (here() === 'jarvis') $('#talk').scrollTop = $('#talk').scrollHeight;
  showAlarms();
}
addEventListener('hashchange', turnTo);
for (const link of $$('nav a')) link.addEventListener('click', event => {  // no history: back leaves the app
  event.preventDefault();
  history.replaceState(null, '', link.hash);
  turnTo();
});

const HIDE = 'install hint hidden';
$('#install').hidden = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true
  || !matchMedia('(pointer: coarse)').matches || Boolean(localStorage.getItem(HIDE));
$('#install button').addEventListener('click', () => { localStorage.setItem(HIDE, '1'); $('#install').hidden = true; });

turnTo();
look();
