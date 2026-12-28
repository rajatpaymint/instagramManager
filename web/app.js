'use strict';
const $ = q => document.querySelector(q), token = $('meta[name=token]').content;
const NAMES = {collect: 'Source collector', news: 'News research', social: 'Social research', competitor: 'Competitor research', validator: 'Validator', scriptwriter: 'Scriptwriter', factcheck: 'Fact check'};
const STAGE = {researching: 'Finding topics', scoring: 'Scoring topics', awaiting_topic_approval: 'Choose a topic', scripting: 'Writing', fact_checking: 'Checking facts', awaiting_script_approval: 'Script to approve', awaiting_footage: 'Ready to film', rejected: 'Discarded'};
const FACTORS = [['shareability', 'Shareability', 30], ['first_hand', 'First-hand', 25], ['hook', 'Hook', 20], ['timeliness', 'Timeliness', 15], ['filming', 'Easy to film', 10]];
const MODES = {
  idea: ['Write it for me', 'Take my idea and write the hooks and script.', ['Write 10 hooks and a script around your idea', 'Check the facts and compliance', 'Bring it to you to approve']],
  shape: ['Shape my words', 'Keep my points and my way of speaking. Fix the hook, order and length.', ['Suggest stronger hooks and tighten it to length', 'Check the facts and compliance', 'Show your original next to the new version']],
  keep: ['Keep my script exactly', 'Do not change a word. Only suggest fixes I can accept or ignore.', ['Add timing, shots and on-screen text', 'Check the facts and compliance, without changing anything', 'Bring it to you to approve, word for word']]};
let state = null, seen = '', tab = 'script', drafts = {}, notes = {}, fresh = {raw: '', mode: 'idea'}, turn = 0, span = '7', order = 'date', gift = null;

// Text from agents, the web and the creator only ever goes in as text nodes.
function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'class') e.className = v;
    else if (k in e && k !== 'list') e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...kids.flat(9).filter(x => x !== null && x !== undefined && x !== false));
  return e;
}
const link = (url, text) => /^https?:\/\//.test(url) ? h('a', {href: url, target: '_blank', rel: 'noopener noreferrer'}, text) : text;
const btn = (text, onclick, cls = 'b2', props = {}) => h('button', {type: 'button', class: cls, onclick: act(onclick), ...props}, text);
const go = (text, to, cls = 'b2') => h('a', {class: cls, href: '#' + to}, text);
const list = items => h('ul', {}, items.map(x => h('li', {}, x)));

async function api(path, body) {
  let r;
  try {
    r = await fetch('/api/' + path, body === undefined ? {} : {method: 'POST', headers: {'X-Token': token, 'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  } catch { throw Error('The app is not running. Open start.command again.'); }
  const data = await r.json();
  if (!r.ok) throw Error(data.error);
  return data;
}
let toastTimer;
function toast(text) { $('#toast').textContent = text; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('#toast').textContent = '', 6000); }
const act = f => async e => {
  const b = e.currentTarget; b.disabled = true;
  try { await f(e); } catch (x) { toast(x.message); } finally { b.disabled = false; }
};
const reload = async () => { await refresh(); await render(true); };
const post = async (path, body, done) => { await api(path, body || {}); if (done) toast(done); await reload(); };

function ask(title, text, send) {
  $('#dt').textContent = title; $('#dp').textContent = text; $('#pw').value = ''; $('#de').textContent = '';
  $('#df').onsubmit = async e => {
    e.preventDefault(); $('#ok').disabled = true; $('#de').textContent = '';
    try { await send($('#pw').value); $('#dlg').close(); await reload(); }
    catch (x) { $('#de').textContent = x.message; } finally { $('#ok').disabled = false; $('#pw').value = ''; }
  };
  $('#dlg').showModal(); $('#pw').focus();
}
$('#no').onclick = () => $('#dlg').close();
$('#dlg').addEventListener('close', () => $('#pw').value = '');

const waiting = r => r.blocked || r.stage.startsWith('awaiting_') && r.stage !== 'awaiting_footage';
const open = () => state.reels.filter(r => r.stage !== 'rejected');
const status = r => r.blocked ? 'Stopped: ' + r.blocked : r.running ? (r.running.map(n => NAMES[n]).join(' and ') || 'Agents') + ' working' : STAGE[r.stage];
const when = iso => new Date(iso).toLocaleDateString('en-IN', {weekday: 'short', day: 'numeric', month: 'short'});

const SVG = 'http://www.w3.org/2000/svg';
const ICON = {today: 'M4 11 12 4l8 7v9h-5v-6H9v6H4z', reels: 'M4 5h16v14H4zM10 9l5 3-5 3z', instagram: 'M5 20V10M12 20V4M19 20v-7', giveaways: 'M4 11h16v9H4zM3 7h18v4H3zM12 7v13M12 7C7 7 7 3 9.5 3S12 7 12 7s0-4 2.5-4S17 7 12 7',
  ideas: 'M9 18h6M10 21h4M8 14.5a6 6 0 1 1 8 0V16H8z', competitors: 'M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7M3 20c0-4 2.5-6 6-6s6 2 6 6M16 4.5a3.5 3.5 0 0 1 0 6M18 14.5c2 .8 3 2.5 3 5.5', sources: 'M5 12a7 7 0 0 1 7 7M5 5a14 14 0 0 1 14 14M5 19h.01', knowledge: 'M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3zM9 8h6M9 12h6'};
function icon(id) {
  const svg = document.createElementNS(SVG, 'svg'), path = document.createElementNS(SVG, 'path');
  svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true'); path.setAttribute('d', ICON[id]); svg.append(path);
  return svg;
}

// Remembers what is unfolded, so a refresh of the page does not fold it again.
const unfolded = new Map();
const fold = (key, title, start, ...kids) => h('details', {open: unfolded.get(key) ?? start, ontoggle: e => unfolded.set(key, e.target.open)}, h('summary', {}, title), kids);
const chip = m => h('span', {class: 'chip' + (m >= 3 ? ' hot' : '')}, m ? `${m}x usual` : 'Usual not known');

function shell(page) {
  const need = open().filter(waiting).length + (state.facts_to_confirm ? 1 : 0);
  $('#nav').replaceChildren(...[['today', 'Today'], ['reels', 'Reels'], ['instagram', 'My Instagram'], ['giveaways', 'Automations'], ['ideas', 'Standout Ideas'], ['competitors', 'Competitors'], ['sources', 'Sources'], ['knowledge', 'Knowledge']].map(([id, name]) =>
    h('a', {href: '#' + id, ...(id === page || id === 'reels' && ['new', 'reel'].includes(page) || id === 'ideas' && page === 'shortlist' ? {'aria-current': 'page'} : {})}, icon(id), name, id === 'today' && need ? h('span', {class: 'n'}, need) : null)));
  $('#foot').replaceChildren(h('i', {class: 'meter'}, h('u', {style: `width:${Math.min(100, state.cap ? state.spent / state.cap * 100 : 0)}%`})), h('span', {}, `$${state.spent.toFixed(2)} of $${state.cap} used this month`), h('span', {}, 'Runs only on this Mac'));
}

function setup() {
  const a = h('input', {type: 'password', autocomplete: 'new-password'}), b = h('input', {type: 'password', autocomplete: 'new-password'}), err = h('p', {class: 'err', role: 'alert'});
  return h('form', {class: 'setup', onsubmit: async e => {
    e.preventDefault(); err.textContent = '';
    if (a.value !== b.value) return err.textContent = 'The two passphrases are different.';
    try { await api('setup', {passphrase: a.value}); a.value = b.value = ''; await reload(); } catch (x) { err.textContent = x.message; }
  }}, h('h1', {}, 'Choose your approval passphrase'), h('p', {class: 'mut'}, 'You will type it to approve a topic or a script, so no agent can approve its own work. Use at least 10 characters. It is not saved anywhere, so keep it in your password manager.'),
  h('label', {}, 'Passphrase', a), h('label', {}, 'Type it again', b), err, h('div', {}, h('button', {class: 'btn'}, 'Save passphrase')));
}

const suggest = btn_ => btn('Find new topics', async () => { const r = await api('reels', {source: 'agents'}); location.hash = 'reel/' + r.id; }, btn_ || 'b2');
const usePlan = p => { fresh = {mode: 'idea', raw: [p.hook, '', ...p.points.map(x => '- ' + x), '', 'End with: ' + p.ending, p.your_part ? `[YOU: ${p.your_part}]` : null, p.check_first ? 'Check first: ' + p.check_first : null].filter(x => typeof x === 'string').join('\n').trim()}; location.hash = 'new'; };

function today(d) {
  const need = open().filter(waiting), work = open().filter(r => r.running), film = open().filter(r => r.stage === 'awaiting_footage' && !r.blocked);
  const count = need.length + (state.facts_to_confirm ? 1 : 0), p = d.page, n = p?.spans['7'].now, days = p ? p.days.slice(-7) : [];
  const box = (cls, tag, title, note, button) => h('section', {class: 'card ' + cls}, h('span', {class: 'tag'}, tag), h('h3', {}, title), note ? h('p', {}, note) : null, button);
  const tile = (name, value, note, cls = '') => h('a', {class: 'tile ' + cls, href: '#instagram'}, h('span', {}, name), h('b', {}, whole(value)), h('small', {}, note));
  const posts = p ? [...p.posts].sort((x, y) => y.date.localeCompare(x.date)).slice(0, 3) : [], live = d.gifts.filter(g => g.status === 'live');
  return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, count ? `${count} ${count === 1 ? 'thing needs' : 'things need'} you` : state.reels.length ? 'Nothing needs you right now' : 'Start your first reel'),
    h('p', {class: 'mut'}, new Date().toLocaleDateString('en-IN', {weekday: 'long', day: 'numeric', month: 'long'}) + (p ? `. Instagram numbers are for the last 7 days, read ${new Date(p.at).toLocaleString('en-IN', {day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'})}.` : '')),
    state.reels.length ? null : h('p', {}, 'Find new topics reads news, trends, social posts and your competitors, then suggests three. Or start with your own idea.')), h('div', {class: 'acts'}, go('Use my own idea', 'new'), suggest('btn'))),
    state.sample ? h('div', {class: 'note'}, h('div', {}, h('b', {}, 'You are looking at a sample page'), h('p', {class: 'mut'}, 'The founder, facts and plan here are invented. Put your own details in the my folder. The README shows how. Giveaways and the daily scan stay off until you do.'))) : null,
    p ? [h('div', {class: 'tiles five'}, tile('People who watched', n.viewers, 'Each person once', 'hot'), tile('Views', n.views, 'Every play'), tile('Followers', p.followers, growth(d) || 'Growth shows from tomorrow'), tile('Saves', n.saves, 'Kept for later'), tile('Shares', n.shares, 'Sent to someone')),
      h('div', {class: 'duo'}, days.length ? h('section', {class: 'card'}, h('h2', {}, 'People who watched, day by day'), weekChart(days)) : null,
        h('section', {class: 'card'}, h('h2', {}, 'Your latest posts'), posts.length ? h('ul', {class: 'lines'}, posts.map(x => h('li', {}, h('div', {}, h('p', {class: 'two', title: x.title || ''}, link(x.url, x.title || 'Open post')), h('span', {class: 'mut'}, when(x.date))), h('div', {class: 'end'}, h('b', {}, whole(x.views)), h('span', {class: 'mut'}, 'views'))))) : h('p', {class: 'mut'}, 'No posts yet.')))]
      : h('div', {class: 'note'}, h('div', {}, h('b', {}, 'Your Instagram numbers will show here'), h('p', {class: 'mut'}, d.trouble || 'Nothing has been read yet. Open My Instagram and press Refresh now.')), go('Open My Instagram', 'instagram')),
    h('div', {class: 'todo'}, state.facts_to_confirm ? box('lime', 'Needs you', 'Confirm what agents may say about you', `${state.facts_to_confirm} facts are waiting. Agents cannot use them until you confirm.`, go('Check facts', 'knowledge', 'btn')) : null,
      need.map(r => box('lime', 'Needs you', r.title, r.blocked ? status(r) : null, go(r.blocked ? 'See problem' : r.stage === 'awaiting_topic_approval' ? 'Choose topic' : 'Read script', 'reel/' + r.id, 'btn'))),
      work.map(r => box('', 'Working now', r.title, status(r), go('Open', 'reel/' + r.id))),
      film.map(r => box('peach', 'Ready to film', r.title, null, go('Open', 'reel/' + r.id, 'btn'))),
      live.length ? h('a', {class: 'card', href: '#giveaways'}, h('h2', {}, 'Live giveaways'), h('div', {}, live.map(g => h('div', {class: 'split line'}, h('b', {}, g.keyword.split(',')[0]), h('span', {class: 'mut'}, g.asked ? `${g.delivered} of ${g.asked} got it` : 'Nobody yet'))))) : null),
    state.plan.length ? h('details', {}, h('summary', {}, 'Backup ideas'), h('p', {class: 'mut'}, 'Written by hand, so they are not based on research. ★ marks the strongest.'), h('br'), h('div', {class: 'week'}, state.plan.map(p => h('div', {class: 'day'}, h('span', {class: 'mut'}, when(p.date + 'T12:00'), p.must_post ? ' ★' : ''), h('b', {}, p.hook), btn('Start this one', () => usePlan(p), 'txt', {'aria-label': 'Start: ' + p.hook}))))) : null];
}

function reels() {
  const cols = [['Choosing', ['researching', 'scoring', 'awaiting_topic_approval']], ['Writing', ['scripting', 'fact_checking', 'awaiting_script_approval']], ['Ready to film', ['awaiting_footage']]];
  const none = h('p', {class: 'mut sm'}, 'Nothing here'), gone = state.reels.filter(r => r.stage === 'rejected');
  return [h('div', {class: 'head'}, h('h1', {}, 'All reels'), h('div', {class: 'acts'}, suggest(), go('Use my own idea', 'new', 'btn'))),
    h('div', {class: 'board'}, cols.map(([name, stages]) => { const mine = open().filter(r => stages.includes(r.stage)); return h('div', {}, h('h3', {}, name), mine.length ? mine.map(r => h('a', {class: 'card' + (waiting(r) ? ' lime' : r.stage === 'awaiting_footage' ? ' peach' : ''), href: '#reel/' + r.id}, r.title, h('span', {class: 'mut sm'}, status(r)))) : h('div', {class: 'empty'}, none.cloneNode(true))); }),
      h('div', {}, h('h3', {}, 'Posted'), state.posted.map(p => h('a', {class: 'card', href: p.permalink, target: '_blank', rel: 'noopener noreferrer'}, p.title, h('span', {class: 'mut sm'}, when(p.posted_at)))))),
    gone.length ? h('details', {}, h('summary', {}, `Discarded (${gone.length})`), h('ul', {class: 'plain'}, gone.map(r => h('li', {}, go(r.title, 'reel/' + r.id, ''))))) : null];
}

function newReel() {
  const steps = h('ul', {}), start = btn('Start this reel', async () => { const r = await api('reels', {source: 'own', ...fresh}); fresh = {raw: '', mode: fresh.mode}; location.hash = 'reel/' + r.id; }, 'btn', {disabled: !fresh.raw.trim()});
  const show = () => steps.replaceChildren(...MODES[fresh.mode][2].map(x => h('li', {}, x)));
  show();
  return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, 'Start with your own idea'), h('p', {class: 'mut'}, 'A topic, rough notes or a finished script. Messy is fine.')), suggest()),
    h('div', {class: 'cols'}, h('div', {class: 'card'}, h('label', {}, h('h2', {}, 'What do you want to say?'), h('textarea', {rows: 11, value: fresh.raw, placeholder: 'Type or paste it here, in English, Hindi or a mix', oninput: e => { fresh.raw = e.target.value; start.disabled = !fresh.raw.trim(); }})),
      h('br'), h('h2', {}, 'How much can the agents change?'), Object.entries(MODES).map(([k, m]) => h('label', {class: 'opt'}, h('input', {type: 'radio', name: 'mode', checked: k === fresh.mode, onchange: () => { fresh.mode = k; show(); }}), h('span', {}, h('b', {}, m[0]), h('span', {class: 'mut'}, m[1]))))),
      h('div', {class: 'side card'}, h('div', {}, h('h3', {}, 'What happens next'), steps), h('p', {class: 'mut sm'}, 'What you know first-hand stays in, even when no public source confirms it. You will just see a note.'), h('div', {}, start)))];
}

function topicCard(r, t, kind) {
  return h('article', {class: 'top' + (kind === 'Recommended' ? ' win' : '')}, h('div', {class: 'split'}, h('span', {class: 'mut'}, kind), h('span', {class: 'score'}, t.total)), h('h2', {}, t.hook || t.topic), h('p', {}, t.promise), t.why_now ? h('p', {}, h('b', {}, 'Why now: '), t.why_now) : null,
    h('div', {}, FACTORS.map(([k, name, max]) => { const u = h('u'); u.style.width = t.scores[k] / max * 100 + '%'; return h('div', {class: 'f', title: t.reasons[k] || ''}, h('span', {}, name), h('i', {}, u), h('span', {}, `${t.scores[k]}/${max}`)); })),
    h('div', {class: 'sm'}, h('p', {}, h('b', {}, 'You supply: '), t.needs_from_creator), h('p', {}, h('b', {}, 'Who would share it: '), t.forwarder), h('p', {}, h('b', {}, 'Risk: '), t.risk)),
    t.evidence.length ? h('div', {class: 'sm'}, h('b', {}, 'Sources'), t.evidence.map(e => h('p', {}, e.source ? h('span', {class: 'mut'}, e.source + ': ') : null, link(e.url, e.claim || e.url), e.date ? ` (${e.date})` : ''))) : h('p', {class: 'sm mut'}, 'No public source'),
    btn('Choose this topic', async () => { const {sha} = await api(`reels/${r.id}/choose`, {topic_id: t.id}); ask('Use this topic?', t.hook || t.topic, p => api(`reels/${r.id}/approve`, {gate: 'topic', passphrase: p, seen_sha: sha})); }, kind === 'Recommended' ? 'btn' : 'b2'));
}

function topicView(r) {
  const T = r.topics, by = id => T.topics.find(t => t.id === id), shown = [T.winner, ...T.backups], rest = T.topics.filter(t => !shown.includes(t.id));
  return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, 'Choose a topic'), h('p', {class: 'mut'}, 'Scored out of 100.'), coverage(r)), h('div', {class: 'acts'}, btn('Ask for new ones', () => post(`reels/${r.id}/new-topics`)), go('Use my own idea', 'new'))),
    T.below_minimum ? h('section', {}, h('h2', {}, 'Nothing scored 70 this time'), h('p', {class: 'mut'}, 'These from your 30-day plan may be stronger.'), T.evergreen.map(p => h('div', {class: 'row'}, h('h3', {}, p.hook), btn('Start this one', () => usePlan(p))))) : null,
    h('div', {class: 'pick'}, topicCard(r, by(T.winner), 'Recommended'), T.backups.map(id => topicCard(r, by(id), 'Backup'))),
    rest.length ? h('details', {}, h('summary', {}, `${rest.length} other topics`), h('ul', {class: 'plain'}, rest.map(t => h('li', {}, `${t.total}: ${t.hook || t.topic}`, t.vetoes.length ? h('span', {class: 'mut'}, ' Ruled out: ' + t.vetoes.join('; ')) : [' ', btn('Choose', async () => { const {sha} = await api(`reels/${r.id}/choose`, {topic_id: t.id}); ask('Use this topic?', t.hook || t.topic, p => api(`reels/${r.id}/approve`, {gate: 'topic', passphrase: p, seen_sha: sha})); }, 'txt')])))) : null];
}

const ON = {ok: 'read', partly: 'partly read', failed: 'failed', off: 'not connected'};
function coverage(r) {
  if (!r.coverage) return null;
  const read = r.coverage.filter(c => c.count);
  return h('details', {}, h('summary', {}, `Researched ${read.reduce((n, c) => n + c.count, 0)} posts and articles from ${read.length} sources`),
    h('ul', {class: 'plain'}, r.coverage.map(c => h('li', {}, h('b', {}, c.source + ': '), c.count ? `${c.count} ${ON[c.status]}. ` : ON[c.status] + '. ', h('span', {class: 'mut'}, c.problems.join('; ')))), (r.unreachable || []).map(x => h('li', {class: 'mut'}, x))));
}

const grow = t => { t.style.height = 'auto'; t.style.height = t.scrollHeight + 2 + 'px'; };
function scriptView(r) {
  const base = JSON.stringify({rows: r.script.rows, caption: r.script.caption}), editable = ['awaiting_script_approval', 'awaiting_footage'].includes(r.stage) && !r.running;
  let d = drafts[r.id]; if (!d || d.sha !== r.sha.script) d = drafts[r.id] = {sha: r.sha.script, ...JSON.parse(base)};
  const dirty = () => JSON.stringify({rows: d.rows, caption: d.caption}) !== base, C = r.factcheck || {claims: [], flags: []};
  const save = btn('Save and check again', async () => { await api(`reels/${r.id}/script`, {rows: d.rows, caption: d.caption}); delete drafts[r.id]; await reload(); }, 'btn');
  const undo = btn('Undo edits', () => { delete drafts[r.id]; render(true); });
  const approve = btn('Approve script', () => ask('Approve this script?', 'If the script changes later, this approval is cancelled.', p => api(`reels/${r.id}/approve`, {gate: 'script', passphrase: p, seen_sha: r.sha.script})), 'btn');
  const sync = () => { const x = dirty(); save.hidden = undo.hidden = !x; approve.hidden = x || r.stage !== 'awaiting_script_approval'; approve.disabled = r.problems.length > 0; };
  const field = (o, k, label, cls = '') => { const t = h('textarea', {rows: 1, value: o[k], readOnly: !editable, 'aria-label': label, class: cls, oninput: e => { o[k] = e.target.value; mark(); grow(t); sync(); }}); const mark = () => t.classList.toggle('gap', /\[YOU\b/i.test(o[k])); mark(); return t; };
  const note = h('textarea', {rows: 4, value: notes[r.id] || '', placeholder: 'Example: make the ending stronger and add a point about...', oninput: e => notes[r.id] = e.target.value});
  const gaps = r.problems.filter(p => p.startsWith('Fill this gap')), fixes = r.problems.filter(p => !p.startsWith('Fill this gap')), facts = C.flags.filter(f => ['false', 'unsupported'].includes(f.kind));
  sync();
  const change = editable ? h('section', {}, h('label', {}, h('h2', {}, 'Change this script'), h('p', {class: 'mut'}, 'Type new points, a new hook or anything to fix. The scriptwriter rewrites it and the facts are checked again.'), note), h('div', {class: 'acts'}, btn('Rewrite script', async () => { if (dirty()) throw Error('Save or undo your edits first.'); if (!note.value.trim()) throw Error('Type what should change first.'); await api(`reels/${r.id}/send-back`, {notes: note.value}); delete notes[r.id]; await reload(); }, 'btn')), h('p', {class: 'mut sm'}, 'For small wording changes, click any line in the script below and type.')) : null;
  return [change, h('div', {class: 'cols'}, h('div', {class: 'paper'}, h('table', {class: 'stk'}, h('thead', {}, h('tr', {}, ['Time', 'You say', 'On screen', 'Shot and sound'].map(x => h('th', {}, x)))), h('tbody', {}, d.rows.map((row, i) => h('tr', {}, h('td', {class: 't'}, row.time), h('td', {}, field(row, 'say', `What you say, part ${i + 1}`, 'say')), h('td', {}, field(row, 'screen', `On screen, part ${i + 1}`)), h('td', {class: 'sm mut'}, h('p', {}, row.motion), h('p', {}, row.sound)))))),
      h('h3', {}, 'Caption'), h('br'), field(d, 'caption', 'Caption')),
    h('div', {class: 'side card'},
      h('div', {}, r.script_approved && !dirty() ? h('p', {}, h('b', {}, 'Approved. '), 'Editing it will cancel the approval.') : null, gaps.length ? h('div', {}, h('h3', {}, `${gaps.length} ${gaps.length === 1 ? 'gap' : 'gaps'} only you can fill`), h('p', {class: 'mut sm'}, 'Type over the green [YOU] parts in the script, then save.')) : null, h('div', {class: 'acts'}, approve, save, undo)),
      fixes.length ? h('div', {}, h('h3', {class: 'fix'}, 'Fix before approving'), list(fixes.map(p => { const f = C.flags.find(f => `${f.quote}: ${f.reason}` === p); return f ? [h('b', {}, `"${f.quote}" `), f.reason, f.smallest_fix ? h('p', {class: 'mut'}, 'Suggested: ' + f.smallest_fix) : null] : p; }))) : null,
      r.script.left_out?.length ? h('div', {}, h('h3', {}, 'Left out of your words'), list(r.script.left_out.map(x => [h('b', {}, `"${x.what}" `), x.why]))) : null,
      facts.length ? h('div', {}, h('h3', {}, 'For your information'), h('p', {class: 'mut sm'}, 'These do not stop you from approving.'), list(facts.map(f => [h('b', {}, `"${f.quote}" `), (f.kind === 'false' ? 'A source disagrees. ' : 'Could not verify. ') + f.reason]))) : null,
      C.claims.some(c => c.result === 'verified') ? h('div', {}, h('h3', {}, 'Verified'), list(C.claims.filter(c => c.result === 'verified').map(c => [c.quote + ' ', c.url ? link(c.url, 'Open source') : '', c.date ? ` (${c.date})` : '']))) : null,
      r.raw ? h('details', {open: r.mode === 'shape'}, h('summary', {}, 'Your original'), h('p', {class: 'pre'}, r.raw)) : null,
      r.script.hooks.length ? h('details', {open: true}, h('summary', {}, 'Other hooks'), list(r.script.hooks.map(k => [k.line + ' ', editable ? btn('Ask for this one', () => { note.value = notes[r.id] = 'Use this hook: ' + k.line; note.focus(); }, 'txt') : null]))) : null))];
}

function filmView(r) {
  let done = {}; try { done = JSON.parse(localStorage.getItem('film-' + r.id)) || {}; } catch {}
  return h('div', {class: 'cols'}, h('div', {class: 'card'}, h('h2', {}, 'Before you film'), h('br'), ['Sit further back, with clear space above your head', 'Record in 1080p or 4K', 'Say the hook three different ways', 'Leave two seconds of silence at the start and end', ...new Set(r.script.rows.map(x => x.motion).filter(Boolean).map(x => 'Shot: ' + x))].map((x, i) => h('label', {class: 'opt'}, h('input', {type: 'checkbox', checked: !!done[i], onchange: e => { done[i] = e.target.checked; localStorage.setItem('film-' + r.id, JSON.stringify(done)); }}), x))),
    h('div', {class: 'side card'}, h('div', {}, h('h3', {}, 'What to say'), r.script.rows.filter(x => x.say).map(x => h('p', {class: 'pre'}, x.say))), h('p', {class: 'mut sm'}, 'Editing is not built yet. For now, film and edit the way you do today.')));
}

function reelView(r) {
  const top = [r.running ? h('div', {class: 'note'}, h('div', {}, h('b', {}, status(r)), h('p', {class: 'mut'}, 'You can leave this page. It keeps going while the app is open.')), btn('Stop', () => post(`reels/${r.id}/stop`))) : null,
    r.blocked ? h('div', {class: 'note'}, h('div', {}, h('b', {}, 'This reel has stopped'), h('p', {class: 'mut'}, r.blocked)), btn('Retry', () => post(`reels/${r.id}/retry`), 'btn')) : null,
    r.stage !== 'awaiting_topic_approval' ? coverage(r) : null,
    r.errors.length ? h('p', {class: 'mut'}, r.errors.join(' ')) : null,
    r.injection.length ? h('div', {class: 'note'}, h('div', {}, h('b', {}, 'Ignored instructions hidden in the material'), r.injection.map(x => h('p', {class: 'mut'}, x)))) : null];
  const discard = r.stage !== 'rejected' && !r.running ? btn('Discard reel', () => post(`reels/${r.id}/reject`, {}, 'Discarded. You can still open it from Reels.'), 'txt mut') : null;
  if (r.stage === 'awaiting_topic_approval' && !r.running) return [top, topicView(r), discard];
  const film = r.stage === 'awaiting_footage' && !r.running;
  return [h('div', {class: 'head strip' + (film ? ' peach' : waiting(r) ? ' lime' : '')}, h('div', {}, h('p', {class: 'tag'}, STAGE[r.stage]), h('h1', {}, r.title)), discard), top,
    r.script ? [film ? h('div', {class: 'tabs'}, [['script', 'Script'], ['film', 'Filming']].map(([k, n]) => h('button', {'aria-pressed': String(tab === k), onclick: () => { tab = k; render(true); }}, n))) : null, film && tab === 'film' ? filmView(r) : scriptView(r)] : r.raw ? h('section', {}, h('h2', {}, 'Your original'), h('p', {class: 'pre mut'}, r.raw)) : null];
}

function competitors(c) {
  const f = {account: c.accounts[0]?.username || ''}, inp = (k, p = {}) => h('input', {oninput: e => f[k] = e.target.value, ...p}), num = n => n.toLocaleString('en-IN');
  const count = (n, what) => typeof n === 'number' ? h('td', {class: 'nobr'}, num(n), h('span', {class: 'mut small-only'}, ' ' + what)) : h('td', {class: 'nobr mut'}, 'Not read', h('span', {class: 'small-only'}, ': ' + what));
  let name = '';
  const change = async (path, body) => { await api(path, body); await render(true); };
  let channel = '';
  const w = c.watch, hits = w.items.filter(i => i.multiple >= 3);
  return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, 'Competitors'), h('p', {class: 'mut'}, `${c.accounts.length} accounts, ${c.accounts.filter(a => a.youtube).length} with YouTube. A standout gets at least 3 times that account's usual views.`)), btn('Refresh now', async () => { toast('Reading competitor channels...'); await change('competitors', {do: 'refresh'}); toast('Updated.'); }, 'btn')),
    h('section', {class: 'card'}, h('h2', {}, 'Standouts right now'), w.at ? h('p', {class: 'mut sm'}, `Read ${new Date(w.at).toLocaleString('en-IN', {day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'})}. ` + w.report.map(r => `${r.source}: ${r.count ? r.count + ' posts' : ON[r.status]}`).join('. ') + '.') : null, h('p', {class: 'mut sm'}, 'Saves are private to the owner of each reel, so they cannot be shown for competitors. YouTube comment counts are not read.'), h('br'),
      hits.length ? h('table', {class: 'stk'}, h('thead', {}, h('tr', {}, ['Against usual', 'Title', 'Account', 'Views', 'Likes', 'Comments'].map(x => h('th', {}, x)))), h('tbody', {}, hits.map(i => h('tr', {}, h('td', {class: 'nobr'}, chip(i.multiple), h('p', {class: 'mut sm'}, `of ${i.compared_with} posts`)), h('td', {}, h('p', {class: 'two', title: i.title || ''}, link(i.url, i.title || 'Open post'))), h('td', {class: 'nobr'}, '@' + i.who, h('p', {class: 'mut sm'}, i.source + (i.format ? ', ' + i.format : ''))), count(i.views, 'views'), count(i.likes, 'likes'), count(i.comments, 'comments'))))) : h('p', {class: 'mut'}, w.at ? 'No standouts this time.' : 'Click Refresh now. It is free and takes a few seconds.')),
    h('section', {class: 'card'}, h('h2', {}, 'Paste an Instagram reel'), h('div', {class: 'form'}, h('label', {}, 'Account', h('select', {onchange: e => f.account = e.target.value}, c.accounts.map(a => h('option', {}, a.username)))), h('label', {}, 'Link', inp('url', {placeholder: 'https://www.instagram.com/reel/...'})), h('label', {}, 'Views', inp('views', {inputMode: 'numeric'})), h('label', {class: 'wide'}, 'Hook, or what it is about', inp('about')), h('div', {}, btn('Add reel', () => change('competitor-reels', {do: 'add', url: '', views: '', about: '', ...f}), 'btn')))),
    h('section', {class: 'card'}, h('h2', {}, 'Reels you pasted'), c.reels.length ? h('table', {class: 'stk'}, h('thead', {}, h('tr', {}, ['Account', 'About', 'Views', 'Against usual', ''].map(x => h('th', {}, x)))), h('tbody', {}, c.reels.map(r => h('tr', {}, h('td', {}, link(r.url, '@' + r.account)), h('td', {}, r.about), h('td', {}, num(r.views)), h('td', {}, r.multiple === null ? h('span', {class: 'mut'}, 'Needs 10 reels') : r.multiple + 'x' + (r.multiple >= 3 ? ', standout' : '')), h('td', {}, btn('Remove', () => change('competitor-reels', {do: 'remove', id: r.id}), 'txt', {'aria-label': 'Remove reel by ' + r.account})))))) : h('p', {class: 'mut'}, 'None yet. Useful for Instagram reels until Instagram is connected in Sources.')),
    h('section', {class: 'card'}, h('h2', {}, 'Accounts'), h('div', {class: 'form'}, h('label', {}, 'Instagram username', h('input', {oninput: e => name = e.target.value})), h('label', {}, 'YouTube channel link (optional)', h('input', {placeholder: 'https://www.youtube.com/@...', oninput: e => channel = e.target.value})), h('div', {}, btn('Add account', () => change('competitors', {do: 'add', username: name, youtube: channel})))), h('br'), h('ul', {class: 'plain'}, c.accounts.map(a => h('li', {class: 'split'}, h('span', {}, link('https://www.instagram.com/' + a.username + '/', '@' + a.username), h('span', {class: 'mut'}, ' ' + a.group.replaceAll('_', ' ') + (a.youtube ? ', YouTube read' : ''))), btn('Remove', () => change('competitors', {do: 'remove', username: a.username}), 'txt', {'aria-label': 'Remove ' + a.username})))))];
}

const whole = n => typeof n === 'number' ? Math.round(n).toLocaleString('en-IN') : 'Not given';
const per100 = (n, of) => typeof n === 'number' && of ? (n / of * 100).toFixed(1) : null;
// Followers gained since the first day the app wrote them down.
const growth = d => { const first = d.followers[0], n = d.followers.length > 1 ? d.page.followers - first[1] : null; return n === null ? '' : `${n >= 0 ? '+' : ''}${n} since ${when(first[0])}`; };
const clock = ms => { const m = Math.round(ms / 60000); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };

// Round numbers for the scale, and a line for each.
function scale(days) {
  const top = Math.max(1, ...days.map(d => d[1])), tens = 10 ** Math.floor(Math.log10(top)), step = Math.max(1, [tens / 5, tens / 2, tens, tens * 2].find(x => top / x <= 4) || tens * 2), max = Math.ceil(top / step) * step;
  return {max, lines: Array.from({length: Math.round(max / step) + 1}, (_, k) => h('div', {class: 'grid-line', style: `bottom:${k * step / max * 100}%`}, h('span', {}, whole(k * step))))};
}
function weekChart(days) {
  const {max, lines} = scale(days), best = Math.max(...days.map(d => d[1]));
  return h('div', {class: 'chart'}, h('div', {class: 'plot'}, lines, h('div', {class: 'cols7'}, days.map(d => h('div', {class: d[1] && d[1] === best ? 'best' : ''}, h('b', {}, whole(d[1])), h('i', {style: `height:${d[1] / max * 100}%`}))))),
    h('div', {class: 'days mut'}, days.map(d => h('span', {}, new Date(d[0]).toLocaleDateString('en-IN', {weekday: 'short', day: 'numeric'})))));
}

// One bar for each day. Meta's end_time is really the start of its day: numbers for a reel appear under a time before it was posted.
// Hover, tap or tab to a bar to read it.
function bars(days) {
  const {max, lines} = scale(days), to = iso => new Date(iso).toLocaleString('en-IN', {day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'});
  const best = days.reduce((a, d) => d[1] > a[1] ? d : a, days[0]), say = d => `${whole(d[1])} people in the 24 hours from ${to(d[0])}`;
  const read = h('p', {class: 'mut sm', 'aria-live': 'polite'}, 'Busiest: ' + say(best));
  const show = d => () => read.textContent = say(d), back = () => read.textContent = 'Busiest: ' + say(best);
  return [read, h('div', {class: 'chart'}, h('div', {class: 'plot'}, lines, h('div', {class: 'bars'}, days.map(d => h('button', {type: 'button', 'aria-label': say(d), onmouseenter: show(d), onfocus: show(d), onclick: show(d), onmouseleave: back, onblur: back}, h('i', {style: `height:${d[1] ? Math.max(1.5, d[1] / max * 100) : 0}%`}))))),
    h('div', {class: 'split mut sm'}, h('span', {}, when(days[0][0])), h('span', {}, when(days.at(-1)[0])))),
    h('details', {}, h('summary', {}, 'Show as a table'), h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, '24 hours from'), h('th', {}, 'People who watched'))), h('tbody', {}, [...days].reverse().map(d => h('tr', {}, h('td', {}, to(d[0])), h('td', {}, whole(d[1])))))))];
}

function instagram(d) {
  const p = d.page, again = btn('Refresh now', async () => { toast('Reading your page...'); await api('instagram', {}); toast('Updated.'); await render(true); }, 'btn');
  const trouble = d.problem ? h('div', {class: 'note'}, h('div', {}, h('b', {}, 'The last read failed'), h('p', {class: 'mut'}, d.problem)), go('Open Sources', 'sources')) : null;
  if (!p) return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, 'My Instagram'), h('p', {class: 'mut'}, 'Nothing has been read yet.')), again), trouble];
  const {now: n, before: b} = p.spans[span], old = Object.values(b).some(Boolean);
  const change = k => !old || !b[k] ? null : `${n[k] >= b[k] ? 'Up' : 'Down'} ${Math.abs(Math.round((n[k] / b[k] - 1) * 100))}% from ${whole(b[k])}`;
  const tile = ([k, name, note]) => h('div', {class: 'tile' + (k === 'viewers' ? ' hot' : '')}, h('span', {}, name), h('b', {}, whole(n[k])), h('small', {}, change(k) || note));
  const total = p.who.reduce((a, x) => a + x[1], 0), others = p.who.find(x => x[0] === 'NON_FOLLOWER')?.[1] || 0;
  const SORT = {date: 'Newest', views: 'Most views', saved: 'Most saves', shares: 'Most shares', comments: 'Most comments', reels_skip_rate: 'Fewest early exits', ig_reels_avg_watch_time: 'Longest average watch'};
  const posts = [...p.posts].sort((x, y) => order === 'date' ? y.date.localeCompare(x.date) : order === 'reels_skip_rate' ? (x[order] ?? 999) - (y[order] ?? 999) : (y[order] ?? -1) - (x[order] ?? -1));
  const views = p.posts.filter(x => x.reel && x.views).map(x => x.views).sort((x, y) => x - y), usual = views.length >= 5 ? (views[Math.floor((views.length - 1) / 2)] + views[Math.ceil((views.length - 1) / 2)]) / 2 : 0;
  const rate = (name, value, note) => h('div', {}, h('dt', {}, name), h('dd', {}, value), note ? h('p', {class: 'mut sm'}, note) : null);
  const each = (v, x) => per100(v, x.viewers) === null ? null : `${per100(v, x.viewers)} for every 100 people`;
  const card = x => h('article', {class: 'post'}, h('div', {class: 'orig'}, h('p', {class: 'mut sm'}, `${x.reel ? 'Reel' : 'Post'}, ${when(x.date)}`), h('p', {}, link(x.url, x.title || 'Open post')), x.problem ? h('p', {class: 'fix sm'}, 'Some numbers are missing: ' + x.problem) : null, x.reel ? player(x.url) : null),
    h('dl', {class: 'stats'}, rate('Views', whole(x.views), x.gained !== null && x.gained !== undefined ? `${whole(x.gained)} more since ${when(d.since)}` : usual && x.reel ? `${(x.views / usual).toFixed(1)}x your usual` : null), rate('People who watched', whole(x.viewers)),
      x.reel ? rate('Left in the first 3 seconds', typeof x.reels_skip_rate === 'number' ? x.reels_skip_rate.toFixed(1) + '%' : 'Not given', 'Lower is better. This tests your hook.') : null,
      x.reel ? rate('Average watch time', typeof x.ig_reels_avg_watch_time === 'number' ? (x.ig_reels_avg_watch_time / 1000).toFixed(1) + ' sec' : 'Not given', typeof x.ig_reels_video_view_total_time === 'number' ? clock(x.ig_reels_video_view_total_time) + ' in total' : null) : null,
      rate('Saves', whole(x.saved), each(x.saved, x)), rate('Shares', whole(x.shares), each(x.shares, x)), rate('Likes', whole(x.likes), each(x.likes, x)), rate('Comments', whole(x.comments), each(x.comments, x)), rate('Reposts', whole(x.reposts))));
  return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, 'My Instagram'), h('p', {class: 'mut'}, link(`https://www.instagram.com/${p.username}/`, '@' + p.username), `. Read ${new Date(p.at).toLocaleString('en-IN', {day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'})}. Press Refresh now for the latest numbers.`)), again), trouble,
    h('section', {}, h('div', {class: 'tabs'}, [['7', 'Last 7 days'], ['28', 'Last 28 days']].map(([k, t]) => h('button', {'aria-pressed': String(span === k), onclick: () => { span = k; render(true); }}, t))),
      h('div', {class: 'tiles'}, h('div', {class: 'tile'}, h('span', {}, 'Followers now'), h('b', {}, whole(p.followers)), h('small', {}, growth(d) || 'Growth shows from tomorrow')),
        [['views', 'Views', 'Every play'], ['viewers', 'People who watched', 'Each person once'], ['total_interactions', 'Interactions', 'Likes, comments, saves, shares'], ['saves', 'Saves', ''], ['shares', 'Shares', ''], ['profile_views', 'Profile visits', ''], ['website_clicks', 'Link taps', 'From your bio']].map(tile)),
      old ? null : h('p', {class: 'mut sm'}, `No activity in the ${span} days before that, so there is nothing to compare with yet.`)),
    p.days.length ? h('section', {class: 'card'}, h('h2', {}, 'People who watched, day by day'), bars(p.days)) : null,
    total ? h('section', {class: 'card'}, h('h2', {}, 'Who is watching'), h('p', {}, `${(others / total * 100).toFixed(0)}% of your views in the last 28 days came from people who do not follow you.`)) : null,
    h('section', {class: 'card'}, h('div', {class: 'head slim'}, h('h2', {}, `Your posts (${p.posts.length})`), p.posts.length > 1 ? h('label', {class: 'sm'}, 'Sort by', h('select', {onchange: e => { order = e.target.value; render(true); }}, Object.entries(SORT).map(([k, t]) => h('option', {value: k, selected: k === order}, t)))) : null),
      posts.length ? posts.map(card) : h('p', {class: 'mut'}, 'No posts yet.'), p.media > p.posts.length ? h('p', {class: 'mut sm'}, `Showing your newest ${p.posts.length} of ${p.media}.`) : null),
    h('section', {class: 'card'}, h('h2', {}, 'Your followers'), Object.values(p.audience).some(x => x.length) ? h('div', {class: 'aud'}, Object.entries(p.audience).filter(([, x]) => x.length).map(([k, rows]) => h('div', {}, h('h3', {}, {country: 'Country', city: 'City', age: 'Age', gender: 'Gender'}[k]), h('ul', {class: 'plain'}, rows.map(([a, v]) => h('li', {class: 'split'}, h('span', {}, k === 'gender' ? {F: 'Women', M: 'Men', U: 'Not stated'}[a] || a : a), h('span', {}, whole(v)))))))) : h('p', {class: 'mut'}, p.followers < 100 ? `Meta shows country, city, age and gender once you have 100 followers. You have ${p.followers}.` : 'Meta gave no follower details this time.')),
    h('p', {class: 'mut sm'}, 'Meta can take up to 48 hours to finish counting, so recent numbers may still change.')];
}

const GIFT = {id: '', keyword: '', post: '', replies: ['Sent! Check your DMs 📩'], dm1: '', follow_button: '', button: '', dm2: '', link: '', link_title: '', skip: false};
const either = g => g.keyword.replaceAll(', ', ' or ');
const confirmDelete = new Set();
const PERSON = {sending: 'Sending', sent: 'DM sent, waiting for a tap', delivered: 'Got the giveaway', skipped: 'Already follows, got the giveaway at once', failed: 'DM refused', unsure: 'Not sure it arrived', late: 'Tapped too late', dm2_failed: 'Second message refused', dm2_unsure: 'Not sure the second message arrived'};

// The same chat the person will see.
const chat = g => h('div', {class: 'chat', 'aria-label': 'Preview of the messages'}, h('p', {class: 'them'}, g.keyword.split(',')[0].trim() || 'KEYWORD', h('span', {class: 'mut sm'}, ' as a comment')), h('p', {class: 'us pub'}, g.replies[0] || '', h('span', {class: 'mut sm'}, ' as a public reply')),
  h('div', {class: 'us pre'}, g.dm1, h('span', {class: 'lnk'}, g.follow_button), h('span', {class: 'lnk'}, g.button)), h('p', {class: 'them'}, g.button), h('div', {class: 'us pre'}, g.dm2, g.link_title ? h('span', {class: 'lnk'}, g.link_title) : null));

function giftForm(d) {
  const g = gift, look = h('div', {}), draw = () => look.replaceChildren(chat(g)), on = k => e => { g[k] = k === 'replies' ? e.target.value.split('\n') : e.target.value; draw(); };
  const text = (k, name, rows, note, more = {}) => h('label', {}, name, note ? h('span', {class: 'mut sm'}, ' ' + note) : null, rows ? h('textarea', {rows, value: k === 'replies' ? g.replies.join('\n') : g[k], oninput: on(k), ...more}) : h('input', {value: g[k], oninput: on(k), ...more}));
  const same = Object.keys(d.follow).every(k => g[k] === d.follow[k]), first = h('div', {class: 'stack'});
  const showFirst = usual => { if (usual) Object.assign(g, d.follow); first.replaceChildren(text('dm1', 'Message', 6, '', {disabled: usual}), text('follow_button', 'Follow button', 0, 'Opens your profile, where they can follow. Up to 20 characters.', {maxLength: 20, disabled: usual}), text('button', 'Second button', 0, 'Tapping it sends the second message. Up to 20 characters.', {maxLength: 20, disabled: usual}),
    usual ? h('p', {class: 'mut sm'}, 'Untick the box to change it.') : h('div', {}, btn('Save as my default', async () => { d.follow = await api('giveaways', {do: 'follow', dm1: g.dm1, follow_button: g.follow_button, button: g.button}); tick.checked = true; showFirst(true); toast('Saved. New giveaways will start with this message.'); }))); draw(); };
  const tick = h('input', {type: 'checkbox', checked: same, onchange: e => showFirst(e.target.checked)});
  showFirst(same);
  return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, g.id ? 'Edit giveaway' : 'New giveaway'), h('p', {class: 'mut'}, 'Saving sends nothing. You approve the exact words before it goes live.'))),
    h('div', {class: 'cols'}, h('div', {},
      h('section', {class: 'stack card'}, h('h2', {}, 'When someone comments'), text('keyword', 'Keyword to look for', 0, 'Add up to 5 versions with commas between them. Counts in comments of up to 5 words. Capitals do not matter.', {maxLength: 120, placeholder: 'GUIDE1, GUIDE 1'}),
        h('label', {}, 'On this reel', h('select', {onchange: on('post')}, h('option', {value: '', selected: !g.post}, 'Choose after you post it'), d.posts.map(p => h('option', {value: p.id, selected: p.id === g.post}, `${when(p.date)}: ${p.title.slice(0, 60)}`)))),
        text('replies', 'Public reply', 3, 'Add more lines to rotate between them.')),
      h('section', {class: 'stack card'}, h('h2', {}, 'First message: follow'), h('label', {class: 'opt'}, tick, h('b', {}, 'Use my default follow message')), first,
        h('label', {class: 'opt'}, h('input', {type: 'checkbox', checked: g.skip, onchange: e => { g.skip = e.target.checked; }}), h('span', {}, h('b', {}, 'Skip this message for followers Meta can confirm'), h('span', {class: 'mut sm'}, ' They get the giveaway straight away. Meta can only confirm people who have messaged you before. Everyone else gets both messages.')))),
      h('section', {class: 'stack card'}, h('h2', {}, 'Second message: the giveaway'), h('p', {class: 'mut sm'}, 'Sent only after they tap the second button.'), text('dm2', 'Message', 5, '', {placeholder: 'Here it is 👇 What it is, and anything they should know.'}), text('link_title', 'Link button text', 0, 'Optional. Up to 20 characters.', {maxLength: 20, placeholder: 'Get the template'}), text('link', 'Link it opens', 0, 'Optional. Must open for anyone.', {placeholder: 'https://'})),
      h('div', {class: 'acts'}, btn('Save', async () => { await api('giveaways', {do: 'save', ...g}); gift = null; toast('Saved. Nothing is live yet.'); await render(true); }, 'btn'), btn('Cancel', async () => { gift = null; await render(true); }))), h('div', {class: 'stay'}, h('h3', {}, 'What people will see'), look))];
}

const stuck = new Set();  // Cloudflare could not be reached when these were asked to come back
function giveaways(d) {
  if (gift) return giftForm(d);
  const send = async (id, what, done) => { await api('giveaways', {do: what, id}); toast(done); await render(true); };
  const home = async id => {
    try { await api('giveaways', {do: 'to_mac', id, force: stuck.has(id)}); stuck.delete(id); toast('This Mac is sending it now. Keep the app open.'); }
    catch (x) { if (/no clear answer|did not accept/.test(x.message)) { stuck.add(id); toast('Cloudflare did not answer. Turn off the sender in Cloudflare first, then click Move back without Cloudflare. Otherwise people could be messaged twice.'); } else toast(x.message); }
    await render(true);
  };
  const card = g => { const p = d.posts.find(x => x.id === g.post), live = g.status === 'live'; return h('article', {class: 'card gift'}, h('div', {class: 'mine'},
    h('p', {class: live && !g.moving ? 'on' : 'mut'}, g.moving ? 'Move not finished. Nobody is being messaged' : {live: 'Live', paused: 'Paused', draft: 'Not live yet'}[g.status] + (d.cloud.ready || g.place === 'cloud' ? g.place === 'cloud' ? ', on Cloudflare' : ', on this Mac' : '')), h('h2', {}, `Comment ${either(g)}`), g.skip ? h('p', {class: 'mut'}, 'Confirmed followers skip the first message') : null, h('p', {}, p ? link(p.url, p.title.slice(0, 90)) : h('span', {class: 'mut'}, 'No reel chosen yet')), h('p', {class: 'mut one'}, g.link ? link(g.link, g.link) : 'No link, message only'), g.why ? h('p', {class: 'fix'}, g.why) : null,
    g.asked ? h('dl', {class: 'steps'}, [['Asked', g.asked], ['DM sent', g.sent], ['Tapped', g.tapped], ['Got the giveaway', g.delivered]].map(([a, b]) => h('div', {}, h('dt', {}, a), h('i', {class: 'meter'}, h('u', {style: `width:${Math.min(100, b / g.asked * 100)}%`})), h('dd', {}, whole(b))))) : null,
    h('div', {class: 'acts'}, live ? btn('Pause', () => send(g.id, 'pause', 'Paused. Nothing more will be sent.'), 'btn') : btn('Approve and go live', () => ask('Go live with these messages?', `Everyone who comments ${either(g)} on this reel will get these exact messages from your account${g.skip ? ', and followers Meta can confirm will get only the second one' : ''}${g.since ? ', including earlier comments that were not answered' : ', starting with new comments from now'}. ${g.place === 'cloud' ? 'Cloudflare sends them, even with your Mac off.' : 'This Mac sends them while the app is open.'}`, async passphrase => { await api('giveaways', {do: 'live', id: g.id, seen_sha: g.sha, passphrase}); toast('It is live.'); }), 'btn', {disabled: !g.post}),
      live ? null : btn('Delete', () => confirmDelete.has(g.id) ? send(g.id, 'remove', 'Deleted.') : (confirmDelete.add(g.id), toast('Click Delete again to remove it and its list of people.')), 'txt'), g.moving || g.place === 'mac' && d.cloud.ready ? btn(g.moving ? 'Try the move again' : 'Move to Cloudflare', () => ask('Move this giveaway to Cloudflare?', `This Mac stops sending ${either(g)}, and Cloudflare carries on with the same words and the same people.`, async passphrase => { await api('giveaways', {do: 'to_cloud', id: g.id, passphrase}); toast('Moved to Cloudflare.'); }), 'txt') : null,
      g.place === 'cloud' ? btn(stuck.has(g.id) ? 'Move back without Cloudflare' : 'Move back to this Mac', () => home(g.id), 'txt') : null, live || g.moving ? null : btn('Edit', async () => { gift = Object.fromEntries(Object.keys(GIFT).map(k => [k, g[k]])); await render(true); })),
    fold('chat ' + g.id, 'Messages', !live, chat(g)),
    g.people.length ? fold('people ' + g.id, `People (${g.people.length})`, false, h('ul', {class: 'plain'}, g.people.map(x => h('li', {}, h('div', {class: 'split'}, h('span', {}, '@' + x.name), h('span', {class: 'mut'}, PERSON[x.state])), x.why ? h('p', {class: 'mut sm'}, x.why) : null)))) : null)); };
  const any = d.giveaways.some(g => g.status === 'live' && g.place === 'mac'), cloudy = d.giveaways.some(g => g.place === 'cloud');
  const at = iso => new Date(iso).toLocaleString('en-IN', {day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'});
  return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, 'Automations'), h('p', {class: 'mut'}, 'Someone comments a keyword, gets a DM, taps the button and gets the giveaway.')), btn('New giveaway', async () => { gift = {...GIFT, ...d.follow, replies: [...GIFT.replies]}; await render(true); }, 'btn')),
    any && d.problem ? h('div', {class: 'note'}, h('div', {}, h('b', {}, 'The last check failed'), h('p', {class: 'mut'}, d.problem + ' It keeps trying.')), go('Open Sources', 'sources')) : null,
    cloudy && d.cloud.problem ? h('div', {class: 'note'}, h('div', {}, h('b', {}, 'Problem on Cloudflare'), h('p', {class: 'mut'}, d.cloud.problem))) : null,
    any ? h('p', {class: 'mut'}, (d.cloud.ready ? 'Some giveaways run on this Mac. ' : '') + 'Keep this app open and your Mac awake. Replies wait while it is closed, and catch up when it opens.') : null,
    cloudy && d.cloud.checked ? h('p', {class: 'mut'}, `Cloudflare last checked ${at(d.cloud.checked)}.`) : null, h('br'),
    d.giveaways.length ? h('div', {class: 'gifts'}, d.giveaways.map(card)) : h('p', {class: 'mut'}, 'No giveaways yet.')];
}

// The original plays in the platform's own player, and only after a click.
function player(url) {
  const insta = url.match(/^https:\/\/www\.instagram\.com\/(?:reel|p)\/([\w-]+)/), tube = url.match(/^https:\/\/www\.youtube\.com\/(?:shorts\/|watch\?v=)([\w-]+)/);
  const src = insta ? `https://www.instagram.com/reel/${insta[1]}/embed/` : tube ? `https://www.youtube-nocookie.com/embed/${tube[1]}` : '';
  if (!src) return null;
  const box = h('div', {class: 'play'});
  box.append(btn('Watch here', () => box.replaceChildren(h('iframe', {referrerPolicy: 'strict-origin-when-cross-origin', allow: 'fullscreen; encrypted-media; picture-in-picture', title: 'Original post', src}))));
  return box;
}

let sortBy = 'best';
function ideas(d, shortlist) {
  const num = n => typeof n === 'number' ? n.toLocaleString('en-IN') : 'Not read', liked = d.items.filter(i => i.review?.keep), kept = liked.filter(i => !i.deleted && !i.shortlisted), picked = liked.filter(i => !i.deleted && i.shortlisted), gone = liked.filter(i => i.deleted), dropped = d.items.filter(i => i.review && !i.review.keep), left = d.items.length - liked.length - dropped.length;
  const move = async (i, what, done) => { await api('ideas', {do: what, url: i.url}); toast(done); await reload(); };
  const post = (i, dated = true) => h('p', {class: 'mut sm'}, `@${i.who} on ${i.source}` + (i.format ? `, ${i.format}` : '') + (dated && i.date ? `, ${when(i.date)}` : ''));
  const ago = iso => { const day = x => new Date(x).setHours(0, 0, 0, 0), n = Math.round((day(Date.now()) - day(iso)) / 864e5); return n < 1 ? 'Today' : n === 1 ? 'Yesterday' : `${n} days ago`; };
  const posted = i => h('div', {class: 'date'}, i.date ? [h('b', {}, new Date(i.date).toLocaleDateString('en-IN', {day: 'numeric', month: 'short', year: 'numeric'})), h('span', {class: 'mut sm'}, ago(i.date))] : h('b', {}, 'Date not known'));
  const sorted = items => sortBy === 'best' ? items : [...items].sort((a, b) => !a.date - !b.date || (sortBy === 'new' ? 1 : -1) * (new Date(b.date) - new Date(a.date)));
  const sorter = h('label', {class: 'sort'}, 'Sort by', h('select', {onchange: async e => { sortBy = e.target.value; e.target.blur(); await render(true); }}, [['best', 'Strongest first'], ['new', 'Newest post first'], ['old', 'Oldest post first']].map(([v, t]) => h('option', {value: v, selected: v === sortBy}, t))));
  const card = i => { const r = i.review; return h('article', {class: 'card idea'},
    h('div', {class: 'mine'}, h('p', {class: 'mut sm'}, `${r.format} · ${r.topic}`), h('h2', {}, r.hook), h('p', {}, r.angle),
      fold('make ' + i.url, r.needs.length ? 'How to make it, and what you need' : 'How to make it', false, h('ol', {}, r.steps.map(x => h('li', {}, x))), r.needs.length ? h('div', {}, h('h3', {}, 'Needed from you'), list(r.needs)) : null),
      fold('why ' + i.url, 'Why this one', false, h('p', {class: 'mut'}, r.reason), h('p', {class: 'mut'}, r.why_it_worked)),
      h('div', {class: 'acts'}, btn('Use this idea', () => { fresh = {raw: [r.hook, r.angle, ...r.steps].join('\n'), mode: 'idea'}; location.hash = 'new'; }, 'btn'),
        i.shortlisted ? btn('Remove from shortlist', () => move(i, 'unlist', 'Moved back to Standout Ideas.'), 'b2', {'aria-label': 'Remove from shortlist: ' + r.hook}) : btn('Shortlist', () => move(i, 'shortlist', 'Moved to your shortlist.'), 'b2', {'aria-label': 'Shortlist idea: ' + r.hook}), btn('Delete', () => move(i, 'delete', 'Deleted. You can put it back from the bottom of Standout Ideas.'), 'txt', {'aria-label': 'Delete idea: ' + r.hook}))),
    h('div', {class: 'orig'}, h('div', {class: 'split'}, h('h3', {}, 'The original'), chip(i.multiple)), h('p', {class: 'two', title: i.title || ''}, link(i.url, i.title || 'Open post')), post(i, false), posted(i),
      h('dl', {class: 'nums'}, [['Views', num(i.views)], ['Likes', num(i.likes)], ['Comments', num(i.comments)]].map(([a, b]) => h('div', {}, h('dt', {}, a), h('dd', {}, b)))), player(i.url))); };
  const group = (title, items) => items.length ? h('section', {}, h('h2', {}, `${title} (${items.length})`), items.map(card)) : null;
  const bad = d.report.filter(r => r.status === 'failed' || r.status === 'off'), last = d.items[0]?.first_seen === d.today;
  if (shortlist) return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, 'Shortlist'), h('p', {class: 'mut'}, 'Ideas you picked. They stay here until you remove or delete them.')), go('Back to Standout Ideas', 'ideas')),
    picked.length > 1 ? sorter : null, picked.length ? sorted(picked).map(card) : h('p', {class: 'mut'}, 'Nothing here yet. Click Shortlist on any idea in Standout Ideas.')];
  return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, 'Standout Ideas'), h('p', {class: 'mut'}, 'Every new competitor post, narrowed to the ones you could make.')), h('div', {class: 'acts'}, go(`Shortlist (${picked.length})`, 'shortlist'), btn(d.step ? 'Working...' : 'Scan now', async () => { await api('ideas', {do: 'run'}); await reload(); }, 'btn', {disabled: !!d.step}))),
    d.step ? h('div', {class: 'note'}, h('div', {}, h('b', {}, d.step), h('p', {class: 'mut'}, 'You can leave this page. It keeps going while the app is open.'))) : null,
    d.error && !d.step ? h('div', {class: 'note'}, h('div', {}, h('b', {}, 'The last run did not finish'), h('p', {class: 'mut'}, d.error))) : null,
    bad.map(r => h('div', {class: 'note'}, h('div', {}, h('b', {}, r.source + ' was not read'), h('p', {class: 'mut'}, r.problems[0])), go('Open Sources', 'sources'))),
    h('p', {class: 'mut sm'}, (d.done_at ? `Last finished ${new Date(d.done_at).toLocaleString('en-IN', {day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'})}. ` : 'Not run yet. ') + 'Runs once a day after 7 am while the app is open. Notes come from captions, not from watching the videos.'), h('br'),
    kept.length > 1 ? sorter : null,
    sortBy === 'best' ? [group('New today', kept.filter(i => i.first_seen === d.today)), group('Earlier', kept.filter(i => i.first_seen !== d.today))] : group('All ideas', sorted(kept)),
    kept.length ? null : h('p', {class: 'mut'}, liked.length ? 'You have sorted every idea here.' : d.done_at ? 'Nothing suited you yet.' : 'Click Scan now for the first list, or wait for the daily run.'),
    left ? h('p', {class: 'mut'}, `${left} still to be reviewed.`) : null,
    gone.length ? h('details', {}, h('summary', {}, `Deleted by you (${gone.length})`), h('ul', {class: 'plain'}, gone.map(i => h('li', {class: 'split'}, h('div', {}, h('b', {}, i.review.hook), post(i)), btn('Put back', () => move(i, 'restore', i.shortlisted ? 'Back in your shortlist.' : 'Put back.'), 'txt', {'aria-label': 'Put back: ' + i.review.hook}))))) : null,
    dropped.length ? h('details', {}, h('summary', {}, `Did not fit you (${dropped.length})`), h('ul', {class: 'plain'}, dropped.map(i => h('li', {}, link(i.url, i.title || 'Open post'), post(i), h('p', {}, i.review.reason))))) : null];
}

function knowledge(facts, rules) {
  const change = async body => { await api('facts', body); await reload(); };
  const editor = (f, done) => { const t = h('textarea', {rows: 2, value: f.text}), l = h('textarea', {rows: 2, value: f.limits}); return h('div', {class: 'row'}, h('div', {}, h('label', {}, 'Fact', t), h('br'), h('label', {}, 'Limits agents must respect (optional)', l)), h('div', {class: 'acts'}, btn('Save and confirm', () => change({do: f.text ? 'confirm' : 'add', old: f.text, text: t.value, limits: l.value}), 'btn'), btn('Cancel', done))); };
  const add = h('div', {});
  return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, 'What agents may say about you'), h('p', {class: 'mut'}, 'Agents can use a personal fact only after you confirm it.')), btn('Add a fact', () => add.replaceChildren(editor({text: '', limits: ''}, () => add.replaceChildren())))), add,
    h('section', {class: 'card'}, facts.map(f => { const row = h('div', {class: 'row'}, h('div', {}, h('p', {}, f.text), f.limits ? h('p', {class: 'mut sm'}, f.limits) : null), h('div', {class: 'acts'}, f.confirmed ? h('span', {class: 'mut'}, 'Confirmed') : btn('Confirm', () => change({do: 'confirm', old: f.text, text: f.text, limits: f.limits}), 'btn'), btn('Edit', () => { const e = editor(f, () => e.replaceWith(row)); row.replaceWith(e); }, 'txt'), btn('Remove', () => change({do: 'remove', old: f.text}), 'txt'))); return row; })),
    h('section', {class: 'card'}, h('h2', {}, 'Rules every script must follow'), h('ul', {class: 'plain'}, rules.text.split('\n').filter(x => x.startsWith('- ')).map(x => h('li', {}, x.slice(2)))))];
}

function sources(s) {
  const key = (name, title, on, text, warn) => { const v = h('input', {type: 'password', autocomplete: 'off', 'aria-label': title + ' key'});
    const send = async body => { try { toast((await api('sources', {name, ...body})).message); } finally { v.value = ''; await render(true); } };
    return h('section', {class: 'card'}, h('h2', {}, title), h('p', {class: 'mut'}, on ? 'Connected. ' : 'Not connected. ', text), h('div', {class: 'form'}, h('label', {class: 'wide'}, on ? 'Replace the key' : 'Paste the key', v), h('div', {class: 'acts wide'}, btn('Save and test', () => { if (!v.value.trim()) throw Error('Paste the key first.'); return send({do: 'save', value: v.value}); }, 'btn'), on ? btn('Test again', () => send({do: 'test'})) : null, on ? btn('Remove', () => send({do: 'save', value: ''}), 'txt') : null)), h('p', {class: 'mut sm'}, warn)); };
  return [h('div', {class: 'head'}, h('div', {}, h('h1', {}, 'Where research comes from'), h('p', {class: 'mut'}, 'Everything here is read each time you click Find new topics.'))),
    h('section', {class: 'card'}, h('h2', {}, 'Working without a key'), h('ul', {class: 'plain'}, [['News', s.news.join(', ')], ['Google Trends', 'India'], ['YouTube', `Latest videos and views from ${s.youtube} competitors`], ['Hacker News', 'Popular startup stories'], ['Web search', 'Public posts on Reddit, X, LinkedIn and Instagram, but only what search engines can see. Reddit refuses direct reading']].map(([a, b]) => h('li', {}, h('b', {}, a + ': '), h('span', {class: 'mut'}, b))))),
    key('META_ACCESS_TOKEN', 'Instagram', s.keys.META_ACCESS_TOKEN, "Reads your competitors' recent reels and views through Meta's official API.", 'Free. The key is saved only on this Mac and never shown to agents. Meta keys last about 60 days.'),
    key('X_BEARER_TOKEN', 'X', s.keys.X_BEARER_TOKEN, `Reads popular posts on your search words from the last 7 days. $${s.x_spent.toFixed(2)} of $${s.x_cap} used this month.`, 'Paid. X lists $0.005 for each post read, so a full run is about $0.30 and each test is about $0.05. The app stops at the monthly cap. Set a limit in the X console too.')];
}

async function refresh() { state = await api('state'); }
// Today still opens when Instagram or the giveaways cannot be read. A slow Cloudflare never holds it up: the count follows on the next refresh.
let gifts = [];
async function overview() {
  const later = api('giveaways').then(g => { gifts = g.giveaways.map(({keyword, status, asked, delivered}) => ({keyword, status, asked, delivered})); }).catch(() => {});
  const [i] = await Promise.all([api('instagram').catch(x => ({problem: x.message})), Promise.race([later, new Promise(done => setTimeout(done, 1500))])]);
  return {page: i.page || null, followers: i.followers || [], trouble: i.problem || '', gifts};
}
async function render(force) {
  const mine = ++turn, [page, id] = (location.hash.slice(1) || 'today').split('/');
  let data = null, view;
  if (!state.passphrase_set) view = setup;
  else if (page === 'reel') { data = await api('reels/' + encodeURIComponent(id)); view = () => reelView(data); }
  else if (page === 'new') view = newReel;
  else if (page === 'reels') view = reels;
  else if (page === 'competitors') { data = await api('competitors'); view = () => competitors(data); }
  else if (page === 'instagram') { data = await api('instagram'); view = () => instagram(data); }
  else if (page === 'giveaways') { data = await api('giveaways'); view = () => giveaways(data); }
  else if (page === 'ideas') { data = await api('ideas'); view = () => ideas(data); }
  else if (page === 'shortlist') { data = await api('ideas'); view = () => ideas(data, true); }
  else if (page === 'sources') { data = await api('sources'); view = () => sources(data); }
  else if (page === 'knowledge') { data = await Promise.all([api('facts'), api('rules')]); view = () => knowledge(...data); }
  else { data = await overview(); view = () => today(data); }
  if (mine !== turn) return;
  shell(state.passphrase_set ? page : '');
  const now = JSON.stringify([location.hash, state.passphrase_set, data, ['today', '', 'reels'].includes(page) ? state : 0]);
  if (!force && now === seen) return;
  seen = now;
  $('#main').replaceChildren(...[view()].flat(9).filter(Boolean));
  document.querySelectorAll('.paper textarea').forEach(grow);
}
const typing = () => $('#main').contains(document.activeElement) && /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);
async function tick() {
  try { await refresh(); if (!typing() && !$('#dlg').open && !(gift && location.hash === '#giveaways') && (!seen || !['new', 'knowledge', 'competitors', 'sources'].includes(location.hash.slice(1)))) await render(); }
  catch (x) { toast(x.message); }
  setTimeout(tick, state?.ideas_running || state?.reels.some(r => r.running) ? 3000 : 15000);
}
addEventListener('hashchange', async () => { tab = 'film'; try { await refresh(); await render(true); } catch (x) { $('#main').replaceChildren(h('h1', {}, 'This page could not open'), h('p', {class: 'mut'}, x.message)); } scrollTo(0, 0); $('#main').focus(); });
addEventListener('resize', () => document.querySelectorAll('.paper textarea').forEach(grow));
tick();
