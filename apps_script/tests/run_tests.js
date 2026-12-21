// Scenario tests for the Telegram bot (Apps Script code run in Node with fakes).
'use strict';
const assert = require('assert');
const { makeWorld } = require('./gas_mock');

let passed = 0;
const tests = [];
function test(name, fn) { tests.push([name, fn]); }

const OWNER = 5551234;
const STRANGER = 999;
let uid = 1;
function msg(W, chatId, text) {
  return W.ctx.doPost({ parameter: { k: W.props.TG_PATH_SECRET },
    postData: { contents: JSON.stringify({ update_id: uid++, message: { chat: { id: chatId }, text } }) } });
}
function press(W, data, chatId) {
  return W.ctx.doPost({ parameter: { k: W.props.TG_PATH_SECRET },
    postData: { contents: JSON.stringify({ update_id: uid++, callback_query: { id: 'cb' + uid, data,
      message: { message_id: 42, chat: { id: chatId || OWNER } } } }) } });
}
function api(W, body) {
  const out = W.ctx.doPost({ parameter: {}, postData: { contents: JSON.stringify(body) } });
  return JSON.parse(out.content);
}
function lastText(W) {
  const m = W.tg.filter(x => x.method === 'sendMessage' || x.method === 'editMessageText').pop();
  return m ? m.body : null;
}
function buttons(body) {
  return ((body.reply_markup || {}).inline_keyboard || []).flat();
}
function findBtn(body, re) {
  const b = buttons(body).find(x => re.test(x.text));
  assert(b, 'button ' + re + ' not found in: ' + buttons(body).map(x => x.text).join(' | '));
  return b.callback_data;
}
function state(W) {
  W.cache.delete('state');
  return W.ctx.loadState_();
}

function world() {
  const W = makeWorld();
  const root = W.addFile('Materials_C10', W.FOLDER, null);
  const eng = {};
  for (const n of ['Eng Hamdy Saied', 'Eng Omar Rashed', 'Eng Abdullah Nabil']) eng[n] = W.addFile(n, W.FOLDER, root);
  const L = {};
  function lesson(e, title, video) {
    const f = W.addFile(title, W.FOLDER, eng[e]);
    if (video !== false) W.addFile(title + '.mp4', 'video/mp4', f, { size: 900000000 });
    W.addFile(title + '.pdf', 'application/pdf', f);
    L[e + '|' + title] = f;
    return f;
  }
  lesson('Eng Hamdy Saied', 'Orientation Session');
  lesson('Eng Hamdy Saied', 'Excel Lookups');
  lesson('Eng Omar Rashed', 'Orientation');
  lesson('Eng Omar Rashed', 'Lookups and XLOOKUP');
  lesson('Eng Abdullah Nabil', 'Excel Lookup functions');
  const tasks = W.addFile('Tasks', W.FOLDER, eng['Eng Omar Rashed']);
  W.addFile('Lookups and XLOOKUP task.pdf', 'application/pdf', tasks);
  Object.assign(W.props, { TELEGRAM_BOT_TOKEN: '1:BOT', GITHUB_TOKEN: 'ghp_x', GITHUB_REPO: 'ahmed/route-lectures-tool',
    WEBAPP_URL: 'https://script.google.com/macros/s/X/exec' });
  W.eng = eng; W.L = L; W.root = root;
  return W;
}

function paired() {
  const W = world();
  W.ctx.setupAll();
  msg(W, OWNER, '/start ' + W.props.PAIR_CODE);
  press(W, 'ml:' + W.eng['Eng Hamdy Saied']);
  press(W, 'mm:' + W.eng['Eng Abdullah Nabil']);
  press(W, 'rdone');
  W.clockOffset += 30 * 60000; // videos stable for 30 minutes
  W.ctx.timerScan();
  return W;
}

// ------------------------------------------------------------------ tests
test('old uploads are ready right after setup; tapping a lesson still uploading explains why', () => {
  const W = world();
  const old = new Date(Date.now() - 2 * 86400000).toISOString();
  Object.values(W.files).filter(f => /video/.test(f.mimeType)).forEach(f => { f.modifiedTime = old; });
  const fresh = W.addFile('Fresh upload', W.FOLDER, W.eng['Eng Hamdy Saied']);
  W.addFile('Fresh upload.mp4', 'video/mp4', fresh, { size: 500000000 });
  W.ctx.setupAll();
  const st = state(W);
  assert.strictEqual(Object.values(st.lessons).filter(l => l.ready).length, 5, 'old videos ready at once');
  assert(!st.lessons[fresh].ready, 'a video changed minutes ago waits');
  msg(W, OWNER, '/start ' + W.props.PAIR_CODE);
  press(W, 'ml:' + W.eng['Eng Hamdy Saied']);
  press(W, 'mm:' + W.eng['Eng Abdullah Nabil']);
  press(W, 'rdone');
  press(W, 'brief');
  const n = W.tg.length;
  press(W, 't:' + fresh);
  const ans = W.tg.slice(n).find(x => x.method === 'answerCallbackQuery');
  assert(ans && /لسه بيترفع/.test(ans.body.text), 'tap on a not-ready lesson gets a note');
  assert.deepStrictEqual(state(W).session.sel, []);
});

test('setup refuses to run without the keys he must type', () => {
  const W = makeWorld();
  assert.throws(() => W.ctx.setupAll(), /TELEGRAM_BOT_TOKEN/);
});

test('setup creates results folder, sheet, timers, webhook with secret path and a pairing code', () => {
  const W = world();
  W.ctx.setupAll();
  assert(W.props.RESULTS_FOLDER && W.props.PIPELINE_SECRET.length >= 40 && W.props.TG_PATH_SECRET.length >= 30);
  assert(/^\d{6}$/.test(W.props.PAIR_CODE));
  const hook = W.tg.find(x => x.method === 'setWebhook');
  assert(hook.body.url.endsWith('?k=' + W.props.TG_PATH_SECRET));
  assert.deepStrictEqual(W.triggers.map(t => t.handler).sort(), ['timerHeartbeat', 'timerScan']);
  const st = state(W);
  assert.strictEqual(Object.keys(st.engineers).length, 3);
  assert.strictEqual(Object.values(st.lessons).filter(l => l.video).length, 5);
  assert(st.sheet_id && W.files[st.sheet_id].mimeType.includes('spreadsheet'));
  // nothing is written outside the results folder; no video is copied
  const scriptFiles = Object.values(W.files).filter(f => f.byScript);
  assert(scriptFiles.every(f => f.id === W.props.RESULTS_FOLDER || f.parents[0] === W.props.RESULTS_FOLDER));
  assert(!scriptFiles.some(f => /video/.test(f.mimeType)));
  // the task file in "Tasks" was attached to the matching lesson
  const l = st.lessons[W.L['Eng Omar Rashed|Lookups and XLOOKUP']];
  assert(l.docs.some(d => /task/.test(d.name)));
});

test('bot ignores strangers and wrong pairing codes', () => {
  const W = world();
  W.ctx.setupAll();
  const n = W.tg.length;
  msg(W, STRANGER, '/start');
  msg(W, STRANGER, '/start 000000');
  assert.strictEqual(W.tg.length, n);
  msg(W, OWNER, '/start ' + W.props.PAIR_CODE);
  assert(!W.props.PAIR_CODE, 'pair code is one-time');
  assert.strictEqual(state(W).owner_chat_id, OWNER);
  const n2 = W.tg.length;
  msg(W, STRANGER, '/start');
  press(W, 'menu', STRANGER);
  assert.strictEqual(W.tg.length, n2, 'still silent for others after pairing');
});

test('webhook with wrong secret path is ignored, and Telegram retries are handled once', () => {
  const W = paired();
  const n = W.tg.length;
  W.ctx.doPost({ parameter: { k: 'nope' }, postData: { contents: JSON.stringify({ update_id: 77, message: { chat: { id: OWNER }, text: '/menu' } }) } });
  assert.strictEqual(W.tg.length, n);
  const upd = JSON.stringify({ update_id: 88, message: { chat: { id: OWNER }, text: '/menu' } });
  W.ctx.doPost({ parameter: { k: W.props.TG_PATH_SECRET }, postData: { contents: upd } });
  W.ctx.doPost({ parameter: { k: W.props.TG_PATH_SECRET }, postData: { contents: upd } });
  assert.strictEqual(W.tg.length, n + 1);
});

test('onboarding: lecturer, mentor, roles; then main menu', () => {
  const W = paired();
  const st = state(W);
  assert.strictEqual(st.my_lecturer, W.eng['Eng Hamdy Saied']);
  assert.strictEqual(st.my_mentor, W.eng['Eng Abdullah Nabil']);
  assert.strictEqual(st.engineers[W.eng['Eng Abdullah Nabil']].role, 'mentor');
  assert.strictEqual(st.engineers[W.eng['Eng Omar Rashed']].role, 'lecturer');
});

test('videos still uploading are not offered; once stable he gets one alert with his lessons pre-ticked', () => {
  const W = world();
  W.ctx.setupAll();
  msg(W, OWNER, '/start ' + W.props.PAIR_CODE);
  press(W, 'ml:' + W.eng['Eng Hamdy Saied']);
  press(W, 'mm:none');
  press(W, 'rdone');
  // a new lesson starts uploading
  const f = W.addFile('Pivot Tables', W.FOLDER, W.eng['Eng Hamdy Saied']);
  const v = W.addFile('Pivot.mp4', 'video/mp4', f, { size: 1000 });
  W.ctx.timerScan();
  assert(!state(W).lessons[f].ready);
  W.clockOffset += 25 * 60000; // still growing: Drive bumps modifiedTime when the file changes
  W.files[v].size = 5000; W.files[v].modifiedTime = new Date(Date.now() + W.clockOffset).toISOString();
  W.ctx.timerScan();
  assert(!state(W).lessons[f].ready, 'size changed, must wait again');
  const before = W.tg.length;
  W.clockOffset += 25 * 60000;
  W.ctx.timerScan();
  assert(state(W).lessons[f].ready);
  const alert = W.tg.slice(before).find(x => /محاضرات جديدة/.test(x.body.text || ''));
  assert(alert, 'alert sent');
  assert(buttons(alert.body).some(b => b.text.startsWith('☑️') && /Pivot/.test(b.text)));
  const n = W.tg.length;
  W.ctx.timerScan();
  assert(!W.tg.slice(n).some(x => /محاضرات جديدة/.test(x.body.text || '')), 'no repeat alert');
});

test('brief + compare: pick my lesson, pick other engineer, matching lesson suggested, job dispatched', () => {
  const W = paired();
  press(W, 'brief');
  let b = lastText(W);
  press(W, findBtn(b, /Excel Lookups/));
  b = lastText(W);
  assert(buttons(b).some(x => x.text.startsWith('☑️') && /Excel Lookups/.test(x.text)));
  press(W, 'done');
  press(W, 'te:' + W.eng['Eng Omar Rashed']);
  press(W, 'sugg');
  b = lastText(W);
  assert(/Lookups and XLOOKUP/.test(b.text), 'suggested the matching lesson: ' + b.text);
  press(W, 'go');
  const d = W.github.find(g => g.url.endsWith('/actions/workflows/analyze.yml/dispatches'));
  assert(d && d.body.ref === 'main' && /^j[0-9a-f]{12}$/.test(d.body.inputs.job_id));
  assert.deepStrictEqual(Object.keys(d.body.inputs), ['job_id'], 'only a random id goes to the public workflow');
  const st = state(W);
  const job = st.jobs[d.body.inputs.job_id];
  const mine = W.L['Eng Hamdy Saied|Excel Lookups'], other = W.L['Eng Omar Rashed|Lookups and XLOOKUP'];
  assert.deepStrictEqual(job.spec.compare.baseline, [mine]);
  assert.deepStrictEqual(job.spec.compare.others, [other]);
  assert.strictEqual(job.spec.lessons.find(l => l.lesson_id === mine).send_brief, true);
  assert.strictEqual(job.spec.lessons.find(l => l.lesson_id === other).send_brief, false);
  assert(job.spec.lessons.find(l => l.lesson_id === other).docs.some(x => /task/.test(x.name)));
  assert.strictEqual(st.lessons[mine].status, 'queued');
  W.jobId = d.body.inputs.job_id;
});

test('pipeline API: secret required, token, job spec, done updates state and sheet', () => {
  const W = paired();
  press(W, 'lb:' + W.L['Eng Hamdy Saied|Orientation Session']);
  const jobId = W.github.pop().body.inputs.job_id;
  assert.deepStrictEqual(api(W, { action: 'token', secret: 'wrong' }), { ok: false, error: 'forbidden' });
  const t = api(W, { action: 'token', secret: W.props.PIPELINE_SECRET });
  assert(t.ok && t.token === 'script-token');
  const j = api(W, { action: 'job', secret: W.props.PIPELINE_SECRET, job_id: jobId });
  assert(j.ok && j.job.chat_id === OWNER && j.job.results_folder_id === W.props.RESULTS_FOLDER);
  const lid = j.job.lessons[0].lesson_id;
  const sheetsBefore = W.sheets.length;
  api(W, { action: 'done', secret: W.props.PIPELINE_SECRET, job_id: jobId, result: {
    lessons: [{ lesson_id: lid, status: 'full', track: 'Orientation', topics: ['roadmap', 'tools'], tasks: 1 }] } });
  const st = state(W);
  assert.strictEqual(st.lessons[lid].status, 'analyzed');
  assert.deepStrictEqual(st.lessons[lid].topics, ['roadmap', 'tools']);
  assert.strictEqual(st.jobs[jobId].status, 'done');
  assert(W.sheets.length > sheetsBefore && W.sheets.pop().some(r => r[2] === 'Orientation Session' && r[4] === 'اتحللت'));
  assert.strictEqual(api(W, { action: 'job', secret: W.props.PIPELINE_SECRET, job_id: jobId }).ok, false, 'finished job cannot be fetched again');
});

test('a lesson already being analyzed is not started twice', () => {
  const W = paired();
  const id = W.L['Eng Hamdy Saied|Excel Lookups'];
  press(W, 'lb:' + id);
  const n = W.github.length;
  press(W, 'lb:' + id);
  assert.strictEqual(W.github.length, n);
  assert(/بتتحلل دلوقتي/.test(lastText(W).text));
});

test('compare on a topic across all engineers, his lessons are the baseline', () => {
  const W = paired();
  press(W, 'topic');
  msg(W, OWNER, 'Lookup');
  let b = lastText(W);
  assert(/Lookup/.test(b.text));
  const ticked = buttons(b).filter(x => x.text.startsWith('☑️'));
  assert(ticked.length >= 3, 'found lessons of several engineers: ' + ticked.map(x => x.text));
  press(W, 'done');
  assert(/الأساس: محاضرات محاضرك/.test(lastText(W).text));
  press(W, 'go');
  const jobId = W.github.pop().body.inputs.job_id;
  const spec = state(W).jobs[jobId].spec;
  assert.strictEqual(spec.compare.topic, 'Lookup');
  assert(spec.compare.baseline.includes(W.L['Eng Hamdy Saied|Excel Lookups']));
  assert(spec.compare.baseline.includes(W.L['Eng Abdullah Nabil|Excel Lookup functions']), 'mentor counts as baseline');
  assert(spec.compare.others.includes(W.L['Eng Omar Rashed|Lookups and XLOOKUP']));
});

test('new engineer folder: asked once whether lecturer or mentor', () => {
  const W = paired();
  const nf = W.addFile('Eng Ahmed Ghanem', W.FOLDER, W.root);
  W.ctx.timerScan();
  const q = W.tg.filter(x => /فولدر جديد/.test(x.body.text || ''));
  assert.strictEqual(q.length, 1);
  press(W, findBtn(q[0].body, /منتور/));
  assert.strictEqual(state(W).engineers[nf].role, 'mentor');
  W.ctx.timerScan();
  assert.strictEqual(W.tg.filter(x => /فولدر جديد/.test(x.body.text || '')).length, 1);
});

test('manual folder by link stays in the list', () => {
  const W = paired();
  const other = W.addFile('Extra Recording', W.FOLDER, null);
  W.addFile('rec.mp4', 'video/mp4', other, { size: 100 });
  press(W, 'add');
  msg(W, OWNER, 'https://drive.google.com/drive/folders/' + other + '?usp=sharing');
  const st = state(W);
  assert(st.engineers[other] && st.engineers[other].extra);
  assert(st.lessons[other] && st.lessons[other].video, 'folder with a video becomes one lesson');
  W.ctx.timerScan();
  assert(state(W).engineers[other], 'kept after rescans');
});

test('export all, weekly heartbeat, and stuck job report', () => {
  const W = paired();
  press(W, 'expgo');
  const jobId = W.github.pop().body.inputs.job_id;
  assert.strictEqual(state(W).jobs[jobId].spec.type, 'export_all');
  W.ctx.timerHeartbeat();
  assert(/تقرير الأسبوع/.test(lastText(W).text));
  press(W, 'lb:' + W.L['Eng Hamdy Saied|Excel Lookups']);
  W.clockOffset += 8 * 3600000;
  W.ctx.timerScan();
  assert(W.tg.some(x => /تشغيلة متأخرة/.test(x.body.text || '')));
  assert.strictEqual(state(W).lessons[W.L['Eng Hamdy Saied|Excel Lookups']].status, 'failed');
});

test('the who-teaches-what map is sent as a PDF job with every engineer and lesson', () => {
  const W = paired();
  press(W, 'map');
  const jobId = W.github.pop().body.inputs.job_id;
  const spec = state(W).jobs[jobId].spec;
  assert.strictEqual(spec.type, 'map');
  assert(spec.map.engineers.length >= 2);
  assert(spec.map.engineers.some(e => e.mine), 'my lecturer is marked');
  assert(spec.map.engineers.some(e => e.lessons.some(l => /Lookups/.test(l.title))));
  assert(/PDF/.test(lastText(W).text));
});

test('GitHub refusing the dispatch is reported and nothing stays queued', () => {
  const W = paired();
  W.githubCode = 401;
  const id = W.L['Eng Hamdy Saied|Excel Lookups'];
  press(W, 'lb:' + id);
  assert(/GITHUB_TOKEN/.test(lastText(W).text));
  assert.strictEqual(state(W).lessons[id].status, 'new');
});

test('every button callback fits Telegram\'s 64-byte limit and menus render', () => {
  const W = paired();
  for (const d of ['menu', 'map', 'engs', 'set', 'brief', 'roles', 'exp']) {
    press(W, d);
    for (const b of buttons(lastText(W))) assert(Buffer.byteLength(b.callback_data) <= 64, b.callback_data);
  }
  press(W, 'eng:' + W.eng['Eng Omar Rashed']);
  press(W, findBtn(lastText(W), /Lookups and XLOOKUP/));
  assert(/Lookups and XLOOKUP/.test(lastText(W).text));
});

// ------------------------------------------------------------------ run
for (const [name, fn] of tests) {
  try { fn(); passed++; console.log('✓ ' + name); }
  catch (e) { console.log('✗ ' + name + '\n   ' + (e.stack || e).toString().split('\n').slice(0, 4).join('\n   ')); }
}
console.log(`\n${passed}/${tests.length} passed`);
process.exit(passed === tests.length ? 0 : 1);
