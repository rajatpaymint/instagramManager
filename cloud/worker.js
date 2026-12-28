// The giveaway replies, running on Cloudflare every minute so the creator's Mac can be off.
// Same rules as app/giveaways.py. Only the creator's Mac can start, pause or read it, with a shared secret.
const MINUTE = 60e3, HOUR = 60 * MINUTE, DAY = 24 * HOUR;
const FETCHES = 44;       // the free plan allows 50 outside requests a run
const NEW_DMS = 10;        // new people a run, which stays under Meta's 750 an hour
const REPLY_DAYS = 7;     // Meta allows one DM per comment, within 7 days
const OPEN_HOURS = 24;    // and more messages only within 24 hours of the person's reply
const MAX_WORDS = 5;      // longer comments are conversation, not a request
const COMMENT_PAGES = 10, CHAT_PAGES = 12;

class Refusal extends Error {}  // Meta clearly said no
class Unsure extends Error {}   // no clear answer, so the message may have gone out
class Full extends Error {}     // this run has used its requests; the next one carries on

export const words = text => text.toLowerCase().match(/[\p{L}\p{N}_]+/gu) || [];
// A giveaway can listen for several versions, saved as "investor1, investor 1".
export const wants = (text, keyword) => { const w = words(text); return w.length <= MAX_WORDS && keyword.toLowerCase().split(',').some(v => v.trim() && ` ${w.join(' ')} `.includes(` ${v.trim()} `)); };
export const plain = text => words(text.replace(/['’]/g, '')).join(' ') || text.trim();
const iso = ms => new Date(ms).toISOString(), ms = text => new Date(text).getTime();

const TABLES = [
  `CREATE TABLE IF NOT EXISTS giveaways (id TEXT PRIMARY KEY, sha TEXT NOT NULL, words TEXT NOT NULL, post TEXT NOT NULL, status TEXT NOT NULL, why TEXT NOT NULL DEFAULT '', since INTEGER NOT NULL, seen INTEGER)`,
  `CREATE TABLE IF NOT EXISTS people (giveaway TEXT NOT NULL, comment TEXT NOT NULL, who TEXT NOT NULL, person TEXT, name TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL, dm_at INTEGER, state TEXT NOT NULL, why TEXT NOT NULL DEFAULT '', changed INTEGER NOT NULL, PRIMARY KEY (giveaway, comment), UNIQUE (giveaway, who))`,
  `CREATE INDEX IF NOT EXISTS people_state ON people (state, person)`,
  `CREATE INDEX IF NOT EXISTS people_at ON people (giveaway, at)`,
  `CREATE INDEX IF NOT EXISTS people_changed ON people (changed)`,
  `CREATE TABLE IF NOT EXISTS moves (id TEXT PRIMARY KEY)`,
  `CREATE TABLE IF NOT EXISTS status (id INTEGER PRIMARY KEY, checked INTEGER, problem TEXT NOT NULL DEFAULT '', busy INTEGER NOT NULL DEFAULT 0, taps INTEGER)`,
  `INSERT OR IGNORE INTO status (id) VALUES (1)`];
const tables = env => env.DB.batch(TABLES.map(t => env.DB.prepare(t)));
const run = async (env, sql, ...args) => (await env.DB.prepare(sql).bind(...args).run()).meta.changes;
const all = async (env, sql, ...args) => (await env.DB.prepare(sql).bind(...args).all()).results;

// ---- Meta
class Meta {
  constructor(env) { this.env = env; this.left = FETCHES; this.dms = NEW_DMS; }

  async ask(path, token, query, body, patience = 20e3) {
    if (this.left < 1) throw new Full();
    this.left--;
    const url = `${this.env.META_URL || 'https://graph.facebook.com'}/${this.env.GRAPH_VERSION}/${path}` + (query ? '?' + new URLSearchParams(query) : '');
    let r, data;
    try {
      r = await fetch(url, {method: body ? 'POST' : 'GET', headers: {Authorization: 'Bearer ' + token, ...(body ? {'Content-Type': 'application/json'} : {})},
        body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(patience)});
    } catch (e) { throw new Unsure(e.name); }
    if (r.status >= 500) throw new Unsure('error ' + r.status);
    try { data = await r.json(); } catch { data = null; }
    if (!r.ok) throw new Refusal(`error ${r.status}. ${data?.error?.message || 'no details'} (code ${data?.error?.code})`.replaceAll(token, '[hidden]').replaceAll(this.env.META_ACCESS_TOKEN, '[hidden]'));
    if (!data) throw new Unsure('unreadable answer');
    return data;
  }

  // The Page's own token stays in memory only.
  async page() {
    if (!this.env.META_ACCESS_TOKEN) throw new Refusal('the Instagram key is missing on Cloudflare');
    const got = await this.ask('me/accounts', this.env.META_ACCESS_TOKEN, {fields: 'id,access_token,instagram_business_account', limit: 100});
    const mine = (got.data || []).find(p => p.instagram_business_account?.id === this.env.INSTAGRAM_USER_ID);
    if (!mine) throw new Refusal('the key cannot see the Page linked to your Instagram');
    this.id = mine.id;
    this.token = mine.access_token;
  }

  get(path, query) { return this.ask(path, this.token, query); }
  // Meta only answers for people who have messaged the creator before. Anything but a clear yes counts as no.
  async follows(person) {
    try { return (await this.ask(person, this.token, {fields: 'is_user_follow_business'}, null, 5e3)).is_user_follow_business === true; } catch { return false; }
  }
  send(path, body) { return this.ask(path, this.token, null, body); }

  // Newest first, until `from`. Returns whether it got that far.
  async pages(path, query, most, stamp, from) {
    const rows = [];
    let after = {};
    for (let n = 0; n < most; n++) {
      const got = await this.get(path, {...query, ...after}), data = got.data || [], cursor = got.paging?.cursors?.after;
      rows.push(...data);
      if (!data.length || !cursor || ms(data.at(-1)[stamp]) < from) return [rows, true];
      after = {after: cursor};
    }
    return [rows, false];
  }
}

const mark = (env, id, comment, state, why, more = {}) => run(env, 'UPDATE people SET state = ?, why = ?, person = COALESCE(?, person), dm_at = COALESCE(?, dm_at), changed = ? WHERE giveaway = ? AND comment = ?',
  state, why, more.person ?? null, more.dm_at ?? null, Date.now(), id, comment);
const gift = g => g.link ? {attachment: {type: 'template', payload: {template_type: 'button', text: g.dm2, buttons: [{type: 'web_url', title: g.link_title, url: g.link}]}}} : {text: g.dm2};
const LIVE = `EXISTS (SELECT 1 FROM giveaways WHERE id = ? AND sha = ? AND status = 'live')`;  // read again before every message

// ---- the work, once a minute
export async function check(env) {
  const start = Date.now();
  if (!await run(env, 'UPDATE status SET busy = ? WHERE id = 1 AND busy < ?', start + 3 * MINUTE, start)) return;
  let problem = '';
  const note = e => { if (!(e instanceof Full)) problem = e instanceof Refusal || e instanceof Unsure ? e.message : `Something broke on Cloudflare (${e.name}: ${e.message}).`; };
  try {
    const live = (await all(env, `SELECT * FROM giveaways WHERE status = 'live'`)).map(g => ({...g, ...JSON.parse(g.words)}));
    if (live.length) {
      const meta = new Meta(env);
      await meta.page();
      try { await second(env, meta, live, start); } catch (e) { note(e); }
      for (const g of live) try { await first(env, meta, g, start); } catch (e) { note(e); }
    }
  } catch (e) { note(e); }
  await run(env, 'UPDATE status SET checked = ?, problem = ?, busy = 0 WHERE id = 1', start, problem);
}

async function first(env, meta, g, start) {
  const from = Math.max(g.since, (g.seen ?? g.since) - 10 * MINUTE, start - REPLY_DAYS * DAY);
  const [rows, reached] = await meta.pages(g.post + '/comments', {fields: 'id,text,timestamp,username,from', limit: 50}, COMMENT_PAGES, 'timestamp', from);
  const asked = rows.reverse().map(c => ({...c, who: c.from?.id || c.username, at: ms(c.timestamp)}))
    .filter(c => c.who && c.who !== env.INSTAGRAM_USER_ID && c.at >= from && wants(c.text || '', g.keyword));
  const known = new Set();
  if (asked.length) for (const p of await all(env, 'SELECT comment, who FROM people WHERE giveaway = ?1 AND (who IN (SELECT value FROM json_each(?2)) OR comment IN (SELECT value FROM json_each(?3)))',
    g.id, JSON.stringify(asked.map(c => c.who)), JSON.stringify(asked.map(c => c.id)))) known.add(p.who).add(p.comment);
  for (const c of asked) {
    if (known.has(c.who) || known.has(c.id)) continue;
    if (meta.left < (g.skip ? 3 : 2) || !meta.dms) return;  // the follow check, the DM and its public reply. The next run carries on from here.
    known.add(c.who);
    const skip = g.skip && c.from?.id && await meta.follows(c.from.id);
    // Claimed before sending, and the database allows each person once, so nobody can get it twice.
    if (!await run(env, `INSERT OR IGNORE INTO people (giveaway, comment, who, name, at, state, changed) SELECT ?, ?, ?, ?, ?, 'sending', ? WHERE ${LIVE}`,
      g.id, c.id, c.who, c.username || '', c.at, Date.now(), g.id, g.sha)) continue;
    meta.dms--;
    let got;
    try {
      got = await meta.send(meta.id + '/messages', {recipient: {comment_id: c.id}, message: skip ? gift(g) : {attachment: {type: 'template', payload: {template_type: 'button', text: g.dm1, buttons: [
        {type: 'web_url', title: g.follow_button, url: env.PROFILE}, {type: 'postback', title: g.button, payload: 'SEND'}]}}}});
    } catch (e) {
      if (e instanceof Unsure) await mark(env, g.id, c.id, 'unsure', `No clear answer from Meta (${e.message}). It was not sent again.`);
      else if (e instanceof Refusal) { await mark(env, g.id, c.id, 'failed', e.message); if (await broken(env, g)) return; }
      else throw e;
      continue;
    }
    const state = skip ? 'skipped' : 'sent';
    await mark(env, g.id, c.id, state, '', {person: got.recipient_id || c.who, dm_at: Date.now()});
    try { await meta.send(c.id + '/replies', {message: g.replies[Math.floor(c.at / 1000) % g.replies.length]}); }
    catch (e) { await mark(env, g.id, c.id, state, `The DM went out, but the public reply did not: ${e.message}`); }
  }
  await run(env, 'UPDATE giveaways SET seen = ?, why = CASE WHEN ? THEN why ELSE ? END WHERE id = ? AND sha = ?', start, reached ? 1 : 0,
    'Too many comments came in at once, so some of the oldest were missed. Those people can comment again.', g.id, g.sha);
}

async function broken(env, g) {
  const last = await all(env, 'SELECT state, why FROM people WHERE giveaway = ? ORDER BY at DESC LIMIT 3', g.id);
  if (last.length < 3 || last.some(p => p.state !== 'failed')) return false;
  await run(env, `UPDATE giveaways SET status = 'paused', why = ? WHERE id = ? AND status = 'live'`, 'Paused because Meta refused 3 messages in a row: ' + last[0].why, g.id);
  return true;
}

// Send the giveaway to people who tapped the button. Other messages are left for the creator.
async function second(env, meta, live, start) {
  const waiting = await all(env, `SELECT 1 FROM people p JOIN giveaways g ON g.id = p.giveaway WHERE p.state = 'sent' AND g.status = 'live' LIMIT 1`);
  if (waiting.length) {
    const [{taps}] = await all(env, 'SELECT taps FROM status WHERE id = 1'), from = (taps ?? start - OPEN_HOURS * HOUR) - 5 * MINUTE;
    const [chats, reached] = await meta.pages(meta.id + '/conversations', {platform: 'instagram', limit: 25, fields: 'updated_time,messages.limit(10){created_time,from,message}'}, CHAT_PAGES, 'updated_time', from);
    const said = {};
    for (const chat of chats) for (const m of chat.messages?.data || []) (said[m.from?.id] ||= []).push([ms(m.created_time), plain(m.message || '')]);
    const people = await all(env, `SELECT * FROM people WHERE state = 'sent' AND person IN (SELECT value FROM json_each(?))`, JSON.stringify(Object.keys(said)));
    for (const p of people) {
      const g = live.find(x => x.id === p.giveaway);
      if (!g) continue;
      const tapped = said[p.person].filter(([at, text]) => text === plain(g.button) && at >= p.dm_at - 30e3).map(([at]) => at);
      if (!tapped.length) continue;
      if (start - Math.max(...tapped) > OPEN_HOURS * HOUR) { await mark(env, g.id, p.comment, 'late', `They tapped while replies were off, and Meta's 24 hours have passed.`); continue; }
      if (meta.left < 1) return;
      if (!await run(env, `UPDATE people SET state = 'dm2_unsure', why = 'The second message was being sent when Cloudflare stopped.', changed = ? WHERE giveaway = ? AND comment = ? AND state = 'sent' AND ${LIVE}`, Date.now(), g.id, p.comment, g.id, g.sha)) continue;
      try {
        await meta.send(meta.id + '/messages', {recipient: {id: p.person}, message: gift(g)});
        await mark(env, g.id, p.comment, 'delivered', '');
      } catch (e) {
        if (e instanceof Unsure) await mark(env, g.id, p.comment, 'dm2_unsure', `No clear answer from Meta (${e.message}). It was not sent again.`);
        else if (e instanceof Refusal) await mark(env, g.id, p.comment, 'dm2_failed', e.message);
        else throw e;
      }
    }
    if (!reached) await run(env, `UPDATE giveaways SET why = 'Too many chats came in at once, so some taps were missed. Those people can tap again.' WHERE status = 'live'`);
  }
  await run(env, 'UPDATE status SET taps = ? WHERE id = 1', start);
}

// ---- the creator's Mac
async function same(a, b) {
  const [x, y] = await Promise.all([a, b].map(async t => new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(t)))));
  return x.reduce((d, v, i) => d | (v ^ y[i]), 0) === 0;
}

const ROWS = 'giveaway, comment, who, person, name, at, dm_at, state, why';
const row = p => ({...p, at: iso(p.at), dm_at: p.dm_at && iso(p.dm_at)});
// Taps made while it was paused or on the Mac are looked for again.
const recheck = env => env.DB.prepare('UPDATE status SET taps = MIN(COALESCE(taps, ?1), ?1) WHERE id = 1').bind(Date.now() - OPEN_HOURS * HOUR);
const put = (env, g) => env.DB.prepare(`INSERT INTO giveaways (id, sha, words, post, status, since) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET
  seen = CASE WHEN since = excluded.since AND words ->> 'keyword' = excluded.words ->> 'keyword' THEN seen END, sha = excluded.sha, words = excluded.words, post = excluded.post, status = excluded.status, why = '', since = excluded.since`)
  .bind(g.id, g.sha, JSON.stringify(g.words), g.words.post, g.status, g.since ? ms(g.since) : Date.now());

const actions = {
  // Everything that changed since the Mac last asked.
  async state(env, b) {
    const now = Date.now(), giveaways = {};
    const [status] = await all(env, 'SELECT checked, problem FROM status WHERE id = 1');
    const people = await all(env, `SELECT ${ROWS} FROM people WHERE changed >= ?`, b.since - 5 * MINUTE);
    for (const g of await all(env, 'SELECT id, sha, status, why FROM giveaways')) giveaways[g.id] = g;
    return {now, checked: status.checked && iso(status.checked), problem: status.problem, giveaways, people: people.map(row)};
  },
  // Takes over one giveaway with everyone's progress, all or nothing. The same move can never be applied twice.
  async move(env, b) {
    const {g, people} = b;
    const rows = JSON.stringify(people.map(p => ({...p, at: ms(p.at), dm_at: p.dm_at ? ms(p.dm_at) : null})));
    if ((await all(env, 'SELECT 1 FROM moves WHERE id = ?', b.move)).length) return {};
    await env.DB.batch([
      env.DB.prepare('INSERT INTO moves (id) VALUES (?)').bind(b.move),
      env.DB.prepare('DELETE FROM people WHERE giveaway = ?').bind(g.id),
      env.DB.prepare('DELETE FROM giveaways WHERE id = ?').bind(g.id),
      env.DB.prepare(`INSERT OR IGNORE INTO people (giveaway, comment, who, person, name, at, dm_at, state, why, changed) SELECT ?1, value ->> 'comment', value ->> 'who', value ->> 'person',
        COALESCE(value ->> 'name', ''), value ->> 'at', value ->> 'dm_at', value ->> 'state', COALESCE(value ->> 'why', ''), ?2 FROM json_each(?3)`).bind(g.id, Date.now(), rows),
      recheck(env), put(env, g)]);
    return {};
  },
  async live(env, b) { await env.DB.batch([recheck(env), put(env, b.g)]); return {}; },
  async pause(env, b) { await run(env, `UPDATE giveaways SET status = 'paused', why = '' WHERE id = ?`, b.id); return {}; },
  // Before going back to the Mac. While `busy`, one last message may still be on its way.
  async stop(env, b) {
    const known = await run(env, `UPDATE giveaways SET status = 'stopped' WHERE id = ?`, b.id) > 0;
    const [{busy}] = await all(env, 'SELECT busy FROM status WHERE id = 1');
    return {known, busy: busy > Date.now(), people: (await all(env, `SELECT ${ROWS} FROM people WHERE giveaway = ?`, b.id)).map(row)};
  },
  async remove(env, b) {
    await env.DB.batch(['DELETE FROM giveaways WHERE id = ?', 'DELETE FROM people WHERE giveaway = ?'].map(q => env.DB.prepare(q).bind(b.id)));
    return {};
  },
  async versions() { return {skip: true}; },  // tells the Mac this sender understands several versions of a keyword, and follow checks
  async key(env) { await new Meta(env).page(); return {}; },  // can Cloudflare use the Instagram key?
};

export default {
  scheduled: (event, env) => check(env),
  async fetch(request, env) {
    const action = actions[new URL(request.url).pathname.slice(1)], given = request.headers.get('Authorization') || '';
    if (!env.SYNC_KEY || request.method !== 'POST' || !await same(given, 'Bearer ' + env.SYNC_KEY) || !action) return new Response('Not found', {status: 404});
    try {
      await tables(env);
      return Response.json(await action(env, await request.json()));
    } catch (e) { return Response.json({error: e.message}, {status: 500}); }
  },
};
