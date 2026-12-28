// Runs the real worker in Cloudflare's own engine on this Mac, against a pretend Instagram. Nothing goes online.
// node cloud/test.mjs
import {spawn} from 'node:child_process';
import {createServer} from 'node:http';
import {mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';

const here = dirname(fileURLToPath(import.meta.url)), tmp = mkdtempSync(join(tmpdir(), 'giveaways-')), PORT = 8799;
const wait = ms => new Promise(r => setTimeout(r, ms)), ago = s => new Date(Date.now() - s * 1000).toISOString().replace(/\.\d+Z/, '+0000');
let comments, chats, sent, requests, trouble, slow, follows;
const reset = () => { comments = []; chats = []; sent = []; requests = 0; trouble = () => null; slow = 0; follows = {}; };
reset();

const meta = createServer(async (q, r) => {
  let body = ''; for await (const c of q) body += c;
  requests++;
  if (slow) await wait(slow);
  const u = new URL(q.url, 'http://x'), path = u.pathname.replace('/v1/', ''), data = body && JSON.parse(body), bad = trouble(path, data);
  if (bad === 'drop') { if (data) sent.push([path, data]); return q.socket.destroy(); }
  r.setHeader('Content-Type', 'application/json');
  if (bad) { r.statusCode = 400; return r.end(JSON.stringify({error: {message: bad + ' ' + q.headers.authorization, code: 200}})); }
  if (data) { sent.push([path, data]); return r.end(JSON.stringify({recipient_id: data.recipient?.comment_id?.replace('c', 'p')})); }
  if (follows[path] === 'silent') return;  // never answers
  if (follows[path]) return r.end(JSON.stringify(follows[path]));
  const page = rows => { const from = +(u.searchParams.get('after') || 0), n = +u.searchParams.get('limit'); return {data: rows.slice(from, from + n), paging: from + n < rows.length ? {cursors: {after: String(from + n)}} : {}}; };
  r.end(JSON.stringify(path === 'me/accounts' ? {data: [{id: 'page', access_token: 'page-key', instagram_business_account: {id: 'me'}}]} : path === 'reel/comments' ? page(comments) : path === 'page/conversations' ? page(chats) : {data: []}));
});
await new Promise(r => meta.listen(0, '127.0.0.1', r));

const config = join(tmp, 'wrangler.json');
writeFileSync(config, JSON.stringify({name: 'test', main: join(here, 'worker.js'), compatibility_date: '2026-12-01', d1_databases: [{binding: 'DB', database_name: 't', database_id: 't'}],
  vars: {GRAPH_VERSION: 'v1', INSTAGRAM_USER_ID: 'me', PROFILE: 'https://www.instagram.com/me/', META_URL: `http://127.0.0.1:${meta.address().port}`, META_ACCESS_TOKEN: 'secret-key', SYNC_KEY: 'mac'}}));
let log = '';
const dev = spawn(join(here, 'node_modules/.bin/wrangler'), ['dev', '-c', config, '--local', '--test-scheduled', '--ip', '127.0.0.1', '--port', String(PORT), '--persist-to', tmp],
  {cwd: tmp, env: {...process.env, WRANGLER_SEND_METRICS: 'false', CI: '1'}, detached: true});
for (const s of [dev.stdout, dev.stderr]) s.on('data', d => log += d);
const at = `http://127.0.0.1:${PORT}/`;
const call = async (action, body = {}, key = 'mac') => { const r = await fetch(at + action, {method: 'POST', headers: {Authorization: 'Bearer ' + key}, body: JSON.stringify(body)}); return r.status === 200 ? r.json() : r.status; };
const cron = () => fetch(at + '__scheduled?cron=*+*+*+*+*').then(r => r.text());
const words = {keyword: 'TERM', post: 'reel', replies: ['one', 'two'], dm1: 'Hi', follow_button: 'Follow me', button: "I'm following ✅", dm2: 'Here', link: 'https://x.y/z', link_title: 'Get it'};
let n = 0;
const start = async (people = [], change = {}) => { reset(); if (id) await call('remove', {id}); id = 'g' + ++n; const g = {id, sha: 's', words: {...words, ...change}, status: 'live', since: ago(3600)}; const b = {move: 'm' + n, g, people}; await call('move', b); return b; };
let id = '';
const says = (who, text, s = 0) => chats.unshift({updated_time: ago(s), messages: {data: [{created_time: ago(s), from: {id: who}, message: text}]}});
const asks = (k, text = 'term', s = 60, who = 'p' + k) => comments.unshift({id: 'c' + k, text, username: 'u' + k, from: {id: who}, timestamp: ago(s)});
const person = (k, state, dm = 600) => ({comment: 'c' + k, who: 'p' + k, person: 'p' + k, name: 'u' + k, at: ago(dm), dm_at: ago(dm), state, why: ''});
const dms = () => sent.filter(([p, b]) => b.recipient?.comment_id).map(([, b]) => b.recipient.comment_id), gifts = () => sent.filter(([, b]) => b.recipient?.id).map(([, b]) => b.recipient.id);
const states = async () => Object.fromEntries((await call('state', {since: 0})).people.filter(p => p.giveaway === id).map(p => [p.name, p.state]));

const tests = {
  async 'only the Mac can talk to it'() {
    assert.equal(await call('state', {since: 0}, 'wrong'), 404);
    assert.equal((await fetch(at + 'state')).status, 404);
    assert.deepEqual(await call('key'), {});
  },
  async 'carries on where the Mac stopped'() {
    const move = await start([person(1, 'sent'), person(2, 'delivered'), person(3, 'sending'), person(4, 'sent')]);
    for (const k of [1, 2, 3, 4]) asks(k, 'term', 600);
    says('p1', 'im following'); says('p2', "I'm following ✅"); says('p4', 'thanks');
    asks(5, 'Term please 🙏'); asks(6, 'term again', 50, 'p5'); asks(7, 'this will hurt you in the long term'); asks(8, 'term', 40, 'me'); asks(9, 'term', 7200);
    await cron(); await cron();
    assert.deepEqual([dms(), gifts()], [['c5'], ['p1']]);
    assert.deepEqual(sent.find(([p]) => p === 'c5/replies') && sent.length, 3);
    assert.deepEqual(sent.find(([, b]) => b.recipient?.comment_id)[1].message.attachment.payload, {template_type: 'button', text: 'Hi', buttons: [{type: 'web_url', title: 'Follow me', url: 'https://www.instagram.com/me/'}, {type: 'postback', title: "I'm following ✅", payload: 'SEND'}]});
    assert.deepEqual(await states(), {u1: 'delivered', u2: 'delivered', u3: 'sending', u4: 'sent', u5: 'sent'});
    await call('move', move); await cron();  // the same move again must not undo progress
    assert.equal(sent.length, 3);
  },
  async 'any version of the keyword counts'() {
    assert.deepEqual(await call('versions'), {skip: true});
    await start([], {keyword: 'investor1, investor 1'});
    asks(1, 'INVESTOR1'); asks(2, 'Investor  1 please', 50); asks(3, 'investor', 40); asks(4, 'investor 10', 30); asks(5, '1 investor', 20); asks(6, 'investor 1', 10, 'p1');
    await cron(); assert.deepEqual(dms(), ['c1', 'c2']);
  },
  async 'a new version reaches people who already commented it'() {
    const {g} = await start([], {keyword: 'investor1'}); asks(1, 'investor 1', 1800);
    await cron(); assert.deepEqual(dms(), []);
    await call('live', {g: {...g, sha: 's2', words: {...g.words, keyword: 'investor1, investor 1'}}});
    await cron(); assert.deepEqual(dms(), ['c1']);
  },
  async 'known followers get the giveaway at once'() {
    await start([], {skip: true}); follows = {p1: {is_user_follow_business: true}}; asks(1);
    await cron(); says('p1', "I'm following ✅"); await cron();
    assert.deepEqual([dms(), gifts(), sent.length, await states()], [['c1'], [], 2, {u1: 'skipped'}]);
    assert.deepEqual(sent[0][1].message.attachment.payload, {template_type: 'button', text: 'Here', buttons: [{type: 'web_url', title: 'Get it', url: 'https://x.y/z'}]});
  },
  async 'anything but a clear yes counts as not following'() {
    await start([], {skip: true}); follows = {p1: {is_user_follow_business: false}, p2: {id: 'p2'}, p3: {is_user_follow_business: 'true'}, p4: 'silent'};
    for (const k of [1, 2, 3, 4, 5]) asks(k, 'term', 60 - k);
    trouble = path => path === 'p5' ? 'User consent is required' : null;
    await cron();
    assert.deepEqual(sent.filter(([, b]) => b.recipient).map(([, b]) => b.message.attachment.payload.text), Array(5).fill('Hi'));
    assert.deepEqual([Object.values(await states()), (await call('state', {since: 0})).problem], [Array(5).fill('sent'), '']);
  },
  async 'the follow check is off unless asked for'() {
    await start(); follows = {p1: {is_user_follow_business: true}}; asks(1); await cron();
    assert.deepEqual(await states(), {u1: 'sent'});
  },
  async 'follow checks stay inside the free limits'() {
    await start([], {skip: true}); for (let k = 1; k <= 60; k++) asks(k, 'term', 900 - k);
    let most = 0; for (let k = 0; k < 7; k++) { requests = 0; await cron(); most = Math.max(most, requests); }
    assert.equal(new Set(dms()).size, 60); assert.equal(dms().length, 60); assert.ok(most <= 50, `${most} requests in one check`);
  },
  async 'two checks at once send once'() {
    await start(); asks(1); slow = 150;
    await Promise.all([cron(), cron(), cron()]);
    assert.deepEqual(dms(), ['c1']);
  },
  async 'an unclear answer is never repeated'() {
    await start([person(2, 'sent')]); asks(1); says('p2', "I'm following ✅");
    trouble = (p, b) => b ? 'drop' : null; await cron(); trouble = () => null; await cron();
    assert.deepEqual([dms(), gifts(), await states()], [['c1'], ['p2'], {u1: 'unsure', u2: 'dm2_unsure'}]);
  },
  async 'three refusals pause it'() {
    await start(); for (const k of [1, 2, 3, 4]) asks(k, 'term', 60 - k);
    trouble = (p, b) => b ? 'No' : null; await cron(); trouble = () => null; await cron();
    const g = (await call('state', {since: 0})).giveaways[id];
    assert.equal(g.status, 'paused'); assert.match(g.why, /3 messages in a row/); assert.doesNotMatch(g.why, /secret-key|page-key/); assert.equal(sent.length, 0);
  },
  async 'catches up after Meta blocks access'() {
    await start(); asks(1);
    trouble = () => 'API access blocked.'; await cron();
    let s = await call('state', {since: 0}); assert.match(s.problem, /access blocked/); assert.doesNotMatch(JSON.stringify(s), /secret-key|page-key/); assert.equal(sent.length, 0);
    trouble = () => null; await cron(); s = await call('state', {since: 0});
    assert.deepEqual([dms(), s.problem], [['c1'], '']);
  },
  async 'late taps, text only, pause and return'() {
    await start([person(1, 'sent', 30 * 3600), person(2, 'sent')], {link: '', link_title: ''});
    says('p1', "I'm following ✅", 25 * 3600); says('p2', "I'm following ✅"); await cron();
    assert.deepEqual([await states(), sent[0][1].message], [{u1: 'late', u2: 'delivered'}, {text: 'Here'}]);
    await call('pause', {id}); asks(3); await cron(); assert.equal(sent.length, 1);
    await call('live', {g: {id, sha: 's2', words, status: 'live', since: ago(3600)}}); await cron(); assert.deepEqual(dms(), ['c3']);
    const back = await call('stop', {id}); asks(4); await cron();
    assert.deepEqual([back.known, back.busy, back.people.length, dms().length], [true, false, 3, 1]);
  },
  async 'a busy reel stays inside the free limits'() {
    await start(); for (let k = 1; k <= 130; k++) asks(k, k % 5 ? 'lovely' : 'term', 900 - k);
    let most = 0; for (let k = 0; k < 4; k++) { requests = 0; await cron(); most = Math.max(most, requests); }
    assert.equal(dms().length, 26); assert.equal(new Set(dms()).size, 26); assert.ok(most <= 50, `${most} requests in one check`);
    console.log(`     most requests in one check: ${most} of 50`);
  },
};

let failed = 0;
try {
  for (let k = 0; ; k++) { try { await fetch(at); break; } catch { if (k > 100) throw Error('The worker did not start:\n' + log); await wait(200); } }
  for (const [name, test] of Object.entries(tests)) {
    try { await test(); console.log('ok   ' + name); } catch (e) { failed++; console.log('FAIL ' + name + '\n' + e.message); }
  }
  if (failed) console.log(log.slice(-2500));
} finally { try { process.kill(-dev.pid, 'SIGTERM'); } catch {} meta.closeAllConnections(); meta.close(); await wait(500); rmSync(tmp, {recursive: true, force: true}); }
process.exit(failed ? 1 : 0);
