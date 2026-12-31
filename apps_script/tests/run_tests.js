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

test('changing the suggested match lists the other engineer\'s lessons and uses the new choice', () => {
  const W = paired();
  const omar = W.eng['Eng Omar Rashed'], mine = W.L['Eng Hamdy Saied|Excel Lookups'], pick = W.L['Eng Omar Rashed|Orientation'];
  press(W, 'brief'); press(W, 't:' + mine); press(W, 'done'); press(W, 'te:' + omar); press(W, 'sugg');
  press(W, findBtn(lastText(W), /غيّر/));
  assert(/Eng Omar Rashed/.test(lastText(W).text), lastText(W).text);
  press(W, findBtn(lastText(W), /Orientation/));
  press(W, 'go');
  const spec = state(W).jobs[W.github.pop().body.inputs.job_id].spec;
  assert.deepStrictEqual(spec.compare.others, [pick]);
});

test('two of his lessons against the same other lesson run as one job with two comparisons', () => {
  const W = paired();
  const omar = W.eng['Eng Omar Rashed'], other = W.L['Eng Omar Rashed|Orientation'];
  const a = W.L['Eng Hamdy Saied|Excel Lookups'], b = W.L['Eng Hamdy Saied|Orientation Session'];
  press(W, 'brief'); press(W, 't:' + a); press(W, 't:' + b); press(W, 'done'); press(W, 'te:' + omar); press(W, 'sugg');
  press(W, buttons(lastText(W)).find(x => /غيّر/.test(x.text) && /Excel Lookups/.test(x.text)).callback_data);
  press(W, findBtn(lastText(W), /Orientation/));
  W.github = [];
  press(W, 'go');
  assert(!/⚠️/.test(lastText(W).text), lastText(W).text);
  assert.strictEqual(W.github.length, 1);
  const spec = state(W).jobs[W.github[0].body.inputs.job_id].spec;
  assert.strictEqual(spec.lessons.length, 3, 'the shared lesson is analyzed once');
  assert.deepStrictEqual(spec.compares.map(c => c.baseline[0]).sort(), [a, b].sort());
  assert(spec.compares.every(c => c.others[0] === other));
});

test('lessons with different matches still run as separate jobs', () => {
  const W = paired();
  press(W, 'brief');
  press(W, 't:' + W.L['Eng Hamdy Saied|Excel Lookups']); press(W, 't:' + W.L['Eng Hamdy Saied|Orientation Session']);
  press(W, 'done'); press(W, 'te:' + W.eng['Eng Omar Rashed']); press(W, 'sugg');
  W.github = [];
  press(W, 'go');
  assert.strictEqual(W.github.length, 2);
});

test('buttons of an old message say so instead of doing nothing', () => {
  const W = paired();
  const id = W.L['Eng Hamdy Saied|Excel Lookups'];
  for (const d of ['pg:1', 't:' + id, 'done', 'te:' + W.eng['Eng Omar Rashed'], 'sugg', 'nocmp', 'chg:0-0', 'chg:' + id + '|x',
    'pick:none', 'go', 'ml:gone', 'mm:gone', 'rl:gone', 'role:gone:l', 'eng:gone', 'engp:gone:1']) {
    press(W, 'menu');
    const n = W.tg.length, g = W.github.length;
    W.errors = [];
    press(W, d);
    assert.deepStrictEqual(W.errors, [], d);
    const sent = W.tg.slice(n);
    assert(/قايمة قديمة/.test(sent.find(x => x.method === 'answerCallbackQuery').body.text || ''), d);
    assert(/أداة محاضرات روت/.test(lastText(W).text), d);
    assert.strictEqual(W.github.length, g, d);
  }
});

test('a topic comparison needs two lessons, and works when all of them are his', () => {
  const W = paired();
  press(W, 'topic'); msg(W, OWNER, 'XLOOKUP');
  press(W, 'done');
  assert(/محتاجة محاضرتين/.test(lastText(W).text));
  assert(!buttons(lastText(W)).some(b => b.callback_data === 'go'));
  const n = W.github.length;
  press(W, 'go');
  assert.strictEqual(W.github.length, n, 'an old start button does not start it either');
  press(W, 'topic'); msg(W, OWNER, 'Excel');
  press(W, 'done'); press(W, 'go');
  const c = state(W).jobs[W.github.pop().body.inputs.job_id].spec.compare;
  assert(c.baseline.length === 1 && c.others.length === 1, JSON.stringify(c));
});

const MB = 1000000;
function video(W, name, parent, size) { return W.addFile(name, 'video/mp4', parent, { size: size || 300 * MB, md5Checksum: name + parent }); }
/** The folder shapes the six engineers really use. */
function realFolders() {
  const W = paired();
  const eng = n => W.addFile(n, W.FOLDER, W.root), dir = (n, p) => W.addFile(n, W.FOLDER, p);
  const r = { W };
  r.groups = eng('Eng Groups');
  r.sat = dir('C10 - Sat & Tues', r.groups); r.sun = dir('C10 - Sun & Wed', r.groups);
  r.satLesson = dir('00 - Orientation', r.sat); r.sunLesson = dir('00 - Orientation', r.sun);
  ['part 2.mp4', 'part 1.mp4'].forEach((n, i) => { video(W, n, r.satLesson, (300 + i) * MB); video(W, n, r.sunLesson, (400 + i) * MB); });
  r.nested = dir('Orientation Session', eng('Eng Nested'));
  const vids = dir('Vidoes', r.nested), res = dir('Resources', r.nested);
  [4, 2, 1, 3].forEach(i => video(W, 'Part_' + i + '(x).mp4', vids, (100 + i) * MB));
  W.addFile('slides.pdf', 'application/pdf', res);
  r.parts = dir('01-Orientation', eng('Eng Parts'));
  [10, 1, 2].forEach(i => video(W, i + '-Topic.mp4', r.parts, (900 - i) * MB));
  W.ctx.timerScan();
  return r;
}

test('group folders: each inner folder is a lesson, named with its group', () => {
  const r = realFolders(), st = state(r.W);
  const ls = Object.values(st.lessons).filter(l => l.eng === r.groups && l.video);
  assert.deepStrictEqual(ls.map(l => l.id).sort(), [r.satLesson, r.sunLesson].sort());
  assert.strictEqual(st.lessons[r.satLesson].title, '00 - Orientation (C10 - Sat & Tues)');
  assert.deepStrictEqual(st.lessons[r.satLesson].videos.map(v => v.name), ['part 1.mp4', 'part 2.mp4']);
  assert(ls.every(l => l.ready));
});

test('"Videos"/"Resources" subfolders belong to the lesson around them', () => {
  const r = realFolders(), l = state(r.W).lessons[r.nested];
  assert.deepStrictEqual(l.videos.map(v => v.name), [1, 2, 3, 4].map(i => 'Part_' + i + '(x).mp4'));
  assert.deepStrictEqual(l.docs.map(d => d.name), ['slides.pdf']);
  assert.strictEqual(l.title, 'Orientation Session');
});

test('all parts of a lesson are sent to the pipeline, in watching order', () => {
  const r = realFolders(), W = r.W;
  const spec = W.ctx.lessonSpec_(state(W), r.parts);
  assert.deepStrictEqual(Array.from(spec.videos, v => v.name), ['1-Topic.mp4', '2-Topic.mp4', '10-Topic.mp4']);
  assert(spec.videos.every(v => v.id && v.md5) && spec.video.id === spec.videos[0].id);
});

test('the same file uploaded twice counts once', () => {
  const r = realFolders(), W = r.W;
  W.addFile('Copy of 1-Topic.mp4', 'video/mp4', r.parts, { size: 899 * MB, md5Checksum: '1-Topic.mp4' + r.parts });
  W.ctx.timerScan();
  assert.strictEqual(state(W).lessons[r.parts].videos.length, 3);
});

test('a lesson waits for every part, and a part added later asks for a new analysis', () => {
  const r = realFolders(), W = r.W;
  const st = state(W); st.lessons[r.parts].status = 'analyzed'; W.ctx.saveState_(st);
  W.ctx.timerScan();
  assert.strictEqual(state(W).lessons[r.parts].status, 'analyzed', 'nothing changed');
  W.addFile('11-Topic.mp4', 'video/mp4', r.parts, { size: 5 * MB, md5Checksum: 'new', modifiedTime: new Date(Date.now() + W.clockOffset).toISOString() });
  W.ctx.timerScan();
  const l = state(W).lessons[r.parts];
  assert(l.status === 'new' && !l.ready && l.videos.length === 4, JSON.stringify(l));
});

test('one-video lessons already analyzed by the old version are not reset', () => {
  const W = paired(), id = W.L['Eng Hamdy Saied|Excel Lookups'];
  const st = state(W), l = st.lessons[id];
  l.status = 'analyzed'; delete l.videos; delete l.name; l.seenSize = '900000000';
  W.ctx.saveState_(st);
  W.ctx.timerScan();
  assert.strictEqual(state(W).lessons[id].status, 'analyzed');
});

test('a part added while the job runs leaves the lesson as new when it finishes', () => {
  const r = realFolders(), W = r.W;
  const st = state(W), spec = { lessons: [W.ctx.lessonSpec_(st, r.parts)] };
  st.jobs.jx = { id: 'jx', status: 'running', created: new Date().toISOString(), spec };
  st.lessons[r.parts].status = 'queued'; W.ctx.saveState_(st);
  video(W, '12-Topic.mp4', r.parts); W.ctx.timerScan();
  const s2 = state(W);
  W.ctx.applyDone_(s2, 'jx', { lessons: [{ lesson_id: r.parts, status: 'full', topics: [], tasks: [] }] });
  assert.strictEqual(s2.lessons[r.parts].status, 'new');
});

const enables = W => W.github.filter(g => g.url.endsWith('/workflows/watch.yml/enable') && g.method === 'put').length;

test('the timer turns the watch back on when GitHub stopped it for inactivity', () => {
  const W = paired();
  W.watchState = 'disabled_inactivity';
  W.ctx.timerScan();
  assert.strictEqual(enables(W), 1);
});

test('the timer leaves the watch alone when it runs or when he stopped it himself', () => {
  for (const s of ['active', 'disabled_manually']) {
    const W = paired();
    W.watchState = s;
    W.ctx.timerScan();
    assert.strictEqual(enables(W), 0, s);
  }
});

test('GitHub being unreachable does not stop the lesson scan', () => {
  const W = paired();
  W.ctx.github_ = () => { throw new Error('down'); };
  W.ctx.timerScan();
  assert(state(W).last_scan);
});

test('videos numbered at the end of their names are in that order', () => {
  const W = world();
  const names = list => W.ctx.lessonVideos_(list.map(n => ({ name: n, id: n, key: W.ctx.partKey_(n) }))).map(v => v.name);
  assert.deepEqual([...names(['Auto fill 3.mp4', 'Questions 2.mp4', 'Why Excel 1.mp4'])], ['Why Excel 1.mp4', 'Questions 2.mp4', 'Auto fill 3.mp4']);
  assert.deepEqual([...names(['b 10.mp4', 'c 9.mp4'])], ['c 9.mp4', 'b 10.mp4']);
  // Not numbered that way: as before.
  assert.deepEqual([...names(['2 - Intro 1.mp4', '1 - Tables 2.mp4'])], ['1 - Tables 2.mp4', '2 - Intro 1.mp4']);
  assert.deepEqual([...names(['b 1.mp4', 'a.mp4'])], ['a.mp4', 'b 1.mp4']);
  assert.deepEqual([...names(['b 1.mp4', 'a 1.mp4'])], ['a 1.mp4', 'b 1.mp4']);
});

test('dist/AllInOne.gs (the file he pastes) is up to date with the sources', () => {
  const fs = require('fs'), path = require('path'), dir = path.join(__dirname, '..');
  const bundle = fs.readFileSync(path.join(dir, '..', 'dist', 'AllInOne.gs'), 'utf8');
  for (const f of fs.readdirSync(dir).filter(x => x.endsWith('.gs'))) {
    assert(bundle.includes(fs.readFileSync(path.join(dir, f), 'utf8').trim()), f + ' changed: rebuild the bundle');
  }
});

// ------------------------------------------------------------------ run
for (const [name, fn] of tests) {
  try { fn(); passed++; console.log('✓ ' + name); }
  catch (e) { console.log('✗ ' + name + '\n   ' + (e.stack || e).toString().split('\n').slice(0, 4).join('\n   ')); }
}
console.log(`\n${passed}/${tests.length} passed`);
process.exit(passed === tests.length ? 0 : 1);
