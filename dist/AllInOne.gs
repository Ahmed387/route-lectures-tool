// ===== Config.gs =====
/**
 * Settings live in Script Properties (Project Settings > Script properties).
 * You type these yourself:
 *   TELEGRAM_BOT_TOKEN   from BotFather
 *   GITHUB_TOKEN         fine-grained token, only this repo, "Actions: Read and write"
 *   GITHUB_REPO          owner/name, e.g. ahmed/route-lectures-tool
 *   WEBAPP_URL           the /exec link you get after "Deploy > New deployment"
 *   MATERIALS_FOLDER     optional: link or id of Materials_C10 (else found by name)
 * setupAll() creates these for you (never share them):
 *   PIPELINE_SECRET, TG_PATH_SECRET, PAIR_CODE
 */
const CFG = {
  MATERIALS_NAME: 'Materials_C10',
  RESULTS_NAME: 'Route_Lectures_Results',
  SHEET_NAME: 'Route Lectures Map',
  STATE_FILE: 'state.json',
  WORKFLOW: 'analyze.yml',
  WATCH_WORKFLOW: 'watch.yml',
  BRANCH: 'main',
  STABLE_MINUTES: 20,        // video size must stay the same this long before it counts as uploaded
  MAX_DEPTH: 4,              // how many folder levels under an engineer are searched for lessons
  STUCK_HOURS: 7,            // a job with no answer after this is reported as stuck
  MATCH_MIN: 0.25,           // minimum similarity to suggest a matching lesson
  TOPIC_MIN: 0.18,           // minimum similarity for "compare on a topic"
  MAX_BUTTON_TEXT: 60,
};

function prop_(key) {
  return PropertiesService.getScriptProperties().getProperty(key) || '';
}

function setProp_(key, value) {
  PropertiesService.getScriptProperties().setProperty(key, String(value));
}

// ===== Util.gs =====
/** Text helpers (Arabic + English), same idea as the Python side. */

const STOP_ = new Set(('the a an and or of to in on for with is are was were be this that it as at by from we you i ' +
  'session lecture part lesson eng engineer okay ok one two ' +
  'في من على الى إلى عن مع هو هي ده دي دا اللي الي ان أن إن او أو و ما مش لا يا كده بس يعني محاضرة سيشن جلسة').split(/\s+/));

function normalize_(t) {
  return String(t || '').toLowerCase()
    .replace(/[\u0610-\u061A\u064B-\u065F\u0670\u0640]/g, '')
    .replace(/[إأآا]/g, 'ا').replace(/ى/g, 'ي').replace(/ة/g, 'ه').replace(/ؤ/g, 'و').replace(/ئ/g, 'ي')
    .replace(/[_\-./\\]+/g, ' ');
}

function tokens_(t) {
  const out = [];
  const m = normalize_(t).match(/[a-z0-9]+|[\u0621-\u064A]+/g) || [];
  m.forEach(function (tok) {
    if (STOP_.has(tok) || tok.length < 2) return;
    if (tok.indexOf('ال') === 0 && tok.length > 4) tok = tok.slice(2);
    if (/^[a-z]{4,}s$/.test(tok) && !/ss$/.test(tok)) tok = tok.slice(0, -1); // lookups -> lookup
    out.push(tok);
  });
  return out;
}

function similarity_(a, b) {
  const ca = {}, cb = {};
  tokens_(a).forEach(function (x) { ca[x] = (ca[x] || 0) + 1; });
  tokens_(b).forEach(function (x) { cb[x] = (cb[x] || 0) + 1; });
  const ka = Object.keys(ca), kb = Object.keys(cb);
  if (!ka.length || !kb.length) return 0;
  let dot = 0;
  ka.forEach(function (k) { if (cb[k]) dot += ca[k] * cb[k]; });
  const na = Math.sqrt(ka.reduce(function (s, k) { return s + ca[k] * ca[k]; }, 0));
  const nb = Math.sqrt(kb.reduce(function (s, k) { return s + cb[k] * cb[k]; }, 0));
  const cos = dot / (na * nb);
  const sa = new Set(ka), sb = new Set(kb);
  let inter = 0;
  sa.forEach(function (x) { if (sb.has(x)) inter++; });
  const jac = inter / (sa.size + sb.size - inter);
  return Math.max(cos, jac);
}

/** Share of the query's words found inside the text (also as part of a word: lookup in xlookup). */
function coverage_(query, text) {
  const q = tokens_(query), t = tokens_(text);
  if (!q.length || !t.length) return 0;
  let hit = 0;
  q.forEach(function (w) { if (t.some(function (x) { return x === w || (w.length >= 3 && x.indexOf(w) >= 0); })) hit++; });
  return hit / q.length;
}

function esc_(s) {
  return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function short_(s, n) {
  s = String(s || '');
  n = n || CFG.MAX_BUTTON_TEXT;
  return s.length > n ? s.slice(0, n - 1) + '…' : s;
}

function fmtDate_(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  return Utilities.formatDate(d, 'Africa/Cairo', 'd/M');
}

function randomSecret_(n) {
  let s = '';
  while (s.length < (n || 40)) s += Utilities.getUuid().replace(/-/g, '');
  return s.slice(0, n || 40);
}

function newId_(prefix) {
  return (prefix || 'j') + Utilities.getUuid().replace(/-/g, '').slice(0, 12);
}

function parseDriveId_(text) {
  const s = String(text || '').trim();
  let m = s.match(/\/folders\/([A-Za-z0-9_-]{10,})/) || s.match(/[?&]id=([A-Za-z0-9_-]{10,})/) ||
    s.match(/\/d\/([A-Za-z0-9_-]{10,})/);
  if (m) return m[1];
  return /^[A-Za-z0-9_-]{15,}$/.test(s) ? s : '';
}

function safeEqual_(a, b) {
  a = String(a || ''); b = String(b || '');
  if (!a || !b || a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}

// ===== Api.gs =====
/** Outside calls: Telegram, Google Drive v3, Google Sheets v4, GitHub. */

// ---------------- Telegram ----------------
function tg_(method, payload) {
  const token = prop_('TELEGRAM_BOT_TOKEN');
  if (!token) throw new Error('TELEGRAM_BOT_TOKEN missing');
  const res = UrlFetchApp.fetch('https://api.telegram.org/bot' + token + '/' + method, {
    method: 'post', contentType: 'application/json', payload: JSON.stringify(payload || {}),
    muteHttpExceptions: true,
  });
  let data = {};
  try { data = JSON.parse(res.getContentText()); } catch (e) { data = {}; }
  if (!data.ok && payload && payload.parse_mode && res.getResponseCode() === 400 &&
      String(data.description || '').indexOf('parse') >= 0) {
    const plain = Object.assign({}, payload);
    delete plain.parse_mode;
    plain.text = String(plain.text || '').replace(/<[^>]+>/g, '');
    return tg_(method, plain);
  }
  return data;
}

function kb_(rows) {
  return { inline_keyboard: rows.filter(function (r) { return r && r.length; }) };
}

function btn_(text, data) {
  // Cutting the data would make a button that silently does the wrong thing.
  if (String(data).length > 64) throw new Error('button data over 64 bytes: ' + String(data).split(':')[0]);
  return { text: short_(text), callback_data: String(data) };
}

function send_(chatId, text, rows) {
  const parts = splitText_(text, 3900);
  let last = null;
  parts.forEach(function (p, i) {
    const body = { chat_id: chatId, text: p, parse_mode: 'HTML', disable_web_page_preview: true };
    if (rows && i === parts.length - 1) body.reply_markup = kb_(rows);
    last = tg_('sendMessage', body);
  });
  return last;
}

function edit_(chatId, messageId, text, rows) {
  if (!messageId || text.length > 3900) return send_(chatId, text, rows);
  const body = { chat_id: chatId, message_id: messageId, text: text, parse_mode: 'HTML',
    disable_web_page_preview: true };
  if (rows) body.reply_markup = kb_(rows);
  const r = tg_('editMessageText', body);
  if (!r.ok && String(r.description || '').indexOf('not modified') < 0) return send_(chatId, text, rows);
  return r;
}

function splitText_(text, limit) {
  const out = [];
  let cur = '';
  String(text).split('\n').forEach(function (line) {
    if ((cur + '\n' + line).length > limit && cur) { out.push(cur); cur = line; }
    else cur = cur ? cur + '\n' + line : line;
  });
  if (cur) out.push(cur);
  return out.length ? out : [''];
}

// ---------------- Drive (REST, with this script's own token) ----------------
function drive_(path, params, opts) {
  opts = opts || {};
  const q = Object.keys(params || {}).map(function (k) {
    return encodeURIComponent(k) + '=' + encodeURIComponent(params[k]);
  }).join('&');
  const url = 'https://www.googleapis.com' + path + (q ? '?' + q : '');
  const res = UrlFetchApp.fetch(url, {
    method: opts.method || 'get',
    headers: Object.assign({ Authorization: 'Bearer ' + ScriptApp.getOAuthToken() }, opts.headers || {}),
    contentType: opts.contentType, payload: opts.payload, muteHttpExceptions: true,
  });
  const code = res.getResponseCode();
  if (code >= 300) throw new Error('drive ' + code + ' ' + path + ' ' + apiReason_(res.getContentText()));
  const txt = res.getContentText();
  return opts.raw ? txt : (txt ? JSON.parse(txt) : {});
}

// Short reason from a Google API error body (e.g. "accessNotConfigured: Drive API has not been used..."), no file data.
function apiReason_(txt) {
  try {
    const e = JSON.parse(txt).error || {};
    const why = (e.errors && e.errors[0] && e.errors[0].reason) || e.status || '';
    return (why + ': ' + (e.message || '')).slice(0, 300);
  } catch (err) { return String(txt || '').slice(0, 200); }
}

const FIELDS_ = 'id,name,mimeType,size,md5Checksum,modifiedTime,createdTime';
const FOLDER_MIME_ = 'application/vnd.google-apps.folder';

function driveList_(folderId) {
  let out = [], token = '';
  do {
    const p = { q: "'" + folderId + "' in parents and trashed=false", fields: 'nextPageToken,files(' + FIELDS_ + ')',
      pageSize: 1000, supportsAllDrives: true, includeItemsFromAllDrives: true };
    if (token) p.pageToken = token;
    const r = drive_('/drive/v3/files', p);
    out = out.concat(r.files || []);
    token = r.nextPageToken || '';
  } while (token);
  return out;
}

function driveMeta_(id) {
  return drive_('/drive/v3/files/' + id, { fields: FIELDS_, supportsAllDrives: true });
}

function driveFindFolderByName_(name) {
  const r = drive_('/drive/v3/files', {
    q: "name='" + name.replace(/'/g, "\\'") + "' and mimeType='" + FOLDER_MIME_ + "' and trashed=false",
    fields: 'files(' + FIELDS_ + ')', supportsAllDrives: true, includeItemsFromAllDrives: true, corpora: 'allDrives' });
  return (r.files || [])[0] || null;
}

function driveCreate_(name, mime, parentId) {
  const meta = { name: name, mimeType: mime };
  if (parentId) meta.parents = [parentId];
  return drive_('/drive/v3/files', { fields: 'id', supportsAllDrives: true },
    { method: 'post', contentType: 'application/json', payload: JSON.stringify(meta) });
}

function driveFindIn_(folderId, name) {
  const r = drive_('/drive/v3/files', { q: "'" + folderId + "' in parents and name='" + name + "' and trashed=false",
    fields: 'files(id,name)', supportsAllDrives: true, includeItemsFromAllDrives: true });
  return (r.files || [])[0] || null;
}

function driveReadText_(id) {
  return drive_('/drive/v3/files/' + id, { alt: 'media' }, { raw: true });
}

/** Create or replace a small text file inside the results folder. */
function driveWriteText_(folderId, name, text, existingId, mime) {
  mime = mime || 'application/json';
  const boundary = 'rltb' + Date.now();
  const meta = { name: name, mimeType: mime };
  if (!existingId) meta.parents = [folderId];
  const body = '--' + boundary + '\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n' + JSON.stringify(meta) +
    '\r\n--' + boundary + '\r\nContent-Type: ' + mime + '; charset=UTF-8\r\n\r\n' + text + '\r\n--' + boundary + '--';
  const path = existingId ? '/upload/drive/v3/files/' + existingId : '/upload/drive/v3/files';
  return drive_(path, { uploadType: 'multipart', fields: 'id' },
    { method: existingId ? 'patch' : 'post', contentType: 'multipart/related; boundary=' + boundary, payload: body });
}

// ---------------- Sheets ----------------
function sheetsWrite_(sheetId, rows) {
  const base = 'https://sheets.googleapis.com/v4/spreadsheets/' + sheetId;
  const h = { Authorization: 'Bearer ' + ScriptApp.getOAuthToken() };
  UrlFetchApp.fetch(base + '/values/A1:Z5000:clear', { method: 'post', headers: h, muteHttpExceptions: true });
  const r = UrlFetchApp.fetch(base + '/values/A1?valueInputOption=RAW', {
    method: 'put', headers: h, contentType: 'application/json',
    payload: JSON.stringify({ values: rows }), muteHttpExceptions: true });
  if (r.getResponseCode() >= 300) throw new Error('sheets ' + r.getResponseCode() + ' ' + apiReason_(r.getContentText()));
}

// ---------------- GitHub ----------------
function github_(path, method, payload) {
  const res = UrlFetchApp.fetch('https://api.github.com' + path, {
    method: method || 'get', contentType: 'application/json',
    headers: { Authorization: 'Bearer ' + prop_('GITHUB_TOKEN'), Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28' },
    payload: payload ? JSON.stringify(payload) : undefined, muteHttpExceptions: true,
  });
  return { code: res.getResponseCode(), text: res.getContentText() };
}

function dispatchWorkflow_(jobId) {
  const r = github_('/repos/' + prop_('GITHUB_REPO') + '/actions/workflows/' + CFG.WORKFLOW + '/dispatches', 'post',
    { ref: CFG.BRANCH, inputs: { job_id: jobId } });
  if (r.code !== 204) throw new Error('github ' + r.code);
}

/** GitHub stops scheduled workflows of a public repo after 60 days without commits: turn the watch back on.
 *  Only that case; a watch he stopped himself stays stopped. */
function keepWatchOn_() {
  try {
    const path = '/repos/' + prop_('GITHUB_REPO') + '/actions/workflows/' + CFG.WATCH_WORKFLOW;
    const r = github_(path);
    if (r.code !== 200 || JSON.parse(r.text).state !== 'disabled_inactivity') return;
    const on = github_(path + '/enable', 'put');
    console.log('watch was stopped for inactivity; enable: HTTP ' + on.code);
  } catch (e) { console.error('watch check failed: ' + e); }
}

function lastWorkflowRun_() {
  const r = github_('/repos/' + prop_('GITHUB_REPO') + '/actions/workflows/' + CFG.WORKFLOW + '/runs?per_page=1');
  if (r.code !== 200) return null;
  const runs = JSON.parse(r.text).workflow_runs || [];
  return runs[0] || null;
}

// ===== State.gs =====
/** One JSON state file in the results folder, cached for speed, written under a lock. */

function emptyState_() {
  return { version: 1, owner_chat_id: null, materials_id: '', results_id: '', sheet_id: '',
    engineers: {}, lessons: {}, jobs: {}, my_lecturer: '', my_mentor: '', session: null,
    settings: { store_pdf: true }, last_scan: '', stateFileId: '' };
}

function loadState_() {
  const cache = CacheService.getScriptCache();
  const c = cache.get('state');
  if (c) return JSON.parse(c);
  const results = prop_('RESULTS_FOLDER');
  if (!results) return emptyState_();
  const f = driveFindIn_(results, CFG.STATE_FILE);
  const st = f ? Object.assign(emptyState_(), JSON.parse(driveReadText_(f.id))) : emptyState_();
  st.results_id = results;
  if (f) st.stateFileId = f.id;
  putCache_(st);
  return st;
}

function putCache_(st) {
  const s = JSON.stringify(st);
  if (s.length < 95000) CacheService.getScriptCache().put('state', s, 21600);
  else CacheService.getScriptCache().remove('state');
}

function saveState_(st) {
  pruneJobs_(st);
  const text = JSON.stringify(st);
  const r = driveWriteText_(st.results_id, CFG.STATE_FILE, text, st.stateFileId);
  if (!st.stateFileId && r && r.id) st.stateFileId = r.id;
  putCache_(st);
}

/** Run fn(state) under a script lock and save afterwards. */
function withState_(fn) {
  const lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    const st = loadState_();
    const out = fn(st);
    saveState_(st);
    return out;
  } finally {
    lock.releaseLock();
  }
}

function pruneJobs_(st) {
  const ids = Object.keys(st.jobs || {}).sort(function (a, b) {
    return (st.jobs[b].created || '').localeCompare(st.jobs[a].created || '');
  });
  ids.slice(40).forEach(function (id) { delete st.jobs[id]; });
}

// ===== Catalog.gs =====
/** Scans Materials_C10: one folder per engineer, inside one folder per lesson (video + slides). */

function isVideo_(f) {
  return /^video\//.test(f.mimeType || '') || /\.(mp4|mkv|mov|webm|m4v|avi)$/i.test(f.name || '');
}

function isDoc_(f) {
  return /pdf|presentation|document|text\/plain/.test(f.mimeType || '') || /\.(pdf|pptx|txt)$/i.test(f.name || '');
}

function isTasksFolder_(name) {
  return /^(tasks?|assignments?|تاسكات|تاسك|واجبات?)$/i.test(String(name || '').trim());
}

/** Folders that only organise one lesson's files ("Videos", "Resources", "Part 2"), not lessons themselves. */
function isPartsFolder_(name) {
  const n = String(name || '').toLowerCase().replace(/[\d_\-.,()\[\]&+]+/g, ' ').trim();
  return /^(videos?|vidoes?|vedios?|vids?|recordings?|recorded|records?|parts?|resources?|materials?|slides?|files?|docs?|documents?|pdfs?|presentations?|فيديو|فيديوهات|الفيديوهات|تسجيل|تسجيلات|جزء|الجزء|اجزاء|أجزاء|ملفات|مصادر|سلايدز)$/.test(n);
}

/** Sort key that puts "Part 2" before "Part 10". */
function partKey_(path) {
  return String(path || '').toLowerCase().replace(/\d+/g, function (d) { return ('000000' + d).slice(-Math.max(6, d.length)); });
}

/**
 * Reads a folder and everything under it (up to CFG.MAX_DEPTH levels).
 * videos/docs: files that belong to this folder itself, including its "Videos"/"Resources" subfolders.
 * lessons: subfolders that are lessons of their own, e.g. "C10 - Sat & Tues/00 - Orientation".
 */
function readFolder_(files, depth, group) {
  const out = { videos: [], docs: [], tasks: [], lessons: [] };
  files.forEach(function (f) {
    if (f.mimeType === FOLDER_MIME_) return;
    if (isVideo_(f)) out.videos.push(Object.assign({ key: partKey_(f.name) }, f));
    else if (isDoc_(f)) out.docs.push(f);
  });
  if (depth >= CFG.MAX_DEPTH) return out;
  files.forEach(function (sub) {
    if (sub.mimeType !== FOLDER_MIME_) return;
    const tasksFolder = isTasksFolder_(sub.name);
    const inside = readFolder_(driveList_(sub.id), depth + 1, group.concat(sub.name));
    if (tasksFolder) { out.tasks = out.tasks.concat(inside.docs, inside.tasks); return; }
    out.lessons = out.lessons.concat(inside.lessons);
    if (inside.videos.length && (depth === 0 || !isPartsFolder_(sub.name))) {
      out.lessons.push({ folder: sub, group: group.join(' / '), videos: inside.videos, docs: inside.docs.concat(inside.tasks) });
      return;
    }
    inside.videos.forEach(function (v) { v.key = partKey_(sub.name) + '/' + v.key; });
    out.videos = out.videos.concat(inside.videos);
    out.docs = out.docs.concat(inside.docs);
    out.tasks = out.tasks.concat(inside.tasks);
  });
  return out;
}

/** "Why Excel 1", "Questions 2", "Auto fill 3": the order is the number at the end of the name.
 *  Only when every video of one folder ends with its own number and none starts with one; else null. */
function lastNumbers_(videos) {
  const seen = {};
  const out = videos.map(function (v) {
    const m = v.key.indexOf('/') < 0 && /^\D.*?(\d+)\s*$/.exec(v.name.trim().replace(/\.[^.]+$/, ''));
    if (!m || (seen[+m[1]] && seen[+m[1]] !== v.md5Checksum)) return null;
    seen[+m[1]] = v.md5Checksum || v.id;
    return partKey_(m[1]);
  });
  return out.length > 1 && out.every(Boolean) ? out : null;
}

/** The videos of one lesson in watching order; the same file uploaded twice counts once. */
function lessonVideos_(videos) {
  const seen = {};
  const last = lastNumbers_(videos);
  if (last) videos = videos.map(function (v, i) { return Object.assign({}, v, { key: last[i] }); });
  return videos.slice().sort(function (a, b) { return a.key < b.key ? -1 : a.key > b.key ? 1 : 0; })
    .filter(function (v) {
      if (!v.md5Checksum) return true;
      if (seen[v.md5Checksum]) return false;
      return (seen[v.md5Checksum] = true);
    });
}

/** Reads the folders and updates st.engineers / st.lessons. Returns list of newly ready lesson ids. */
function scanCatalog_(st) {
  const now = new Date();
  const newEngineers = [];
  const roots = [];
  if (st.materials_id) {
    driveList_(st.materials_id).forEach(function (f) {
      if (f.mimeType === FOLDER_MIME_) roots.push({ id: f.id, name: f.name, extra: false });
    });
  }
  Object.keys(st.engineers).forEach(function (id) {
    const e = st.engineers[id];
    if (e.extra) roots.push({ id: id, name: e.name, extra: true, single: !!e.single });
  });
  roots.forEach(function (r) {
    if (!st.engineers[r.id]) {
      st.engineers[r.id] = { name: r.name, role: null, extra: r.extra, asked: false };
      newEngineers.push(r.id);
    }
    st.engineers[r.id].name = r.name;
    const root = readFolder_(driveList_(r.id), 0, []);
    const found = root.lessons;
    // Videos straight in the engineer's folder (or a folder added as one lesson).
    if (root.videos.length && (r.single || !found.length)) {
      found.push({ folder: { id: r.id, name: r.name, createdTime: '' }, group: '', videos: root.videos, docs: root.docs });
    }
    const seen = {};
    found.forEach(function (x) {
      seen[x.folder.id] = true;
      // Task files whose name looks like this lesson go with it.
      const docs = x.docs.concat(root.tasks.filter(function (t) { return similarity_(t.name, x.folder.name) >= 0.4; }));
      updateLesson_(st, r.id, x, lessonVideos_(x.videos), docs, now);
    });
    // Folders whose video is gone, or that turned out to be a group of lessons.
    Object.keys(st.lessons).forEach(function (id) {
      const l = st.lessons[id];
      if (l.eng === r.id && !seen[id]) { l.video = null; l.videos = []; l.ready = false; }
    });
  });
  st.last_scan = now.toISOString();
  const ready = [];
  Object.keys(st.lessons).forEach(function (id) {
    const l = st.lessons[id];
    if (l.ready && l.status === 'new' && !l.alerted) ready.push(id);
  });
  return { ready: ready, newEngineers: newEngineers };
}

function updateLesson_(st, engId, found, videos, docs, now) {
  const folder = found.folder;
  let l = st.lessons[folder.id];
  if (!l) {
    l = st.lessons[folder.id] = { id: folder.id, eng: engId, title: folder.name, status: 'new', alerted: false,
      ready: false, seenSize: '', stableSince: '', topics: [], track: '' };
  }
  l.name = folder.name; // what lessons are matched on; the title also says which group it is
  l.title = folder.name + (found.group ? ' (' + found.group + ')' : '');
  l.eng = engId;
  l.docs = docs.map(function (d) { return { id: d.id, name: d.name, mimeType: d.mimeType }; });
  l.videos = videos.map(function (v) { return { id: v.id, name: v.name, size: v.size || '', md5: v.md5Checksum || '' }; });
  l.video = l.videos[0];
  l.date = videos[0].createdTime || folder.createdTime || l.date || '';
  const sizes = videos.map(function (v) { return String(v.size || ''); }).join('+');
  if (l.seenSize !== sizes) {
    l.seenSize = sizes;
    l.stableSince = now.toISOString();
    if (l.status !== 'new' && l.status !== 'queued') {
      // A video was replaced or a part was added: allow a fresh analysis.
      l.status = 'new'; l.alerted = false;
    }
  }
  // Stable = Drive says no file has changed for STABLE_MINUTES (old uploads are ready at once),
  // or we've seen the same sizes for that long (covers files whose modifiedTime is missing or odd).
  const stable = (now - new Date(l.stableSince)) / 60000 >= CFG.STABLE_MINUTES;
  l.ready = videos.every(function (v) {
    const untouchedFor = v.modifiedTime ? (now - new Date(v.modifiedTime)) / 60000 : 0;
    return !!v.md5Checksum && Number(v.size || 0) > 0 && (stable || untouchedFor >= CFG.STABLE_MINUTES);
  });
}

function engLessons_(st, engId) {
  return Object.keys(st.lessons).map(function (k) { return st.lessons[k]; })
    .filter(function (l) { return l.eng === engId && l.video; })
    .sort(function (a, b) { return String(a.date || '').localeCompare(String(b.date || '')); });
}

function lessonBadge_(l) {
  if (!l.ready) return '⏳';
  if (l.status === 'analyzed') return '✅';
  if (l.status === 'partial') return '🟡';
  if (l.status === 'queued') return '⚙️';
  if (l.status === 'failed') return '❌';
  return '🆕';
}

function lessonLine_(st, l) {
  return lessonBadge_(l) + ' ' + l.title + (l.date ? ' (' + fmtDate_(l.date) + ')' : '');
}

function engName_(st, id) {
  const e = st.engineers[id];
  return e ? e.name : '?';
}

function roleLabel_(st, id) {
  const e = st.engineers[id] || {};
  const mine = id === st.my_lecturer || id === st.my_mentor ? ' ⭐' : '';
  return (e.role === 'mentor' ? 'منتور' : e.role === 'lecturer' ? 'محاضر' : 'لسه متحددش') + mine;
}

/** Best matching lesson of another engineer for a given lesson (by title + stored topics). */
function suggestMatch_(st, lesson, otherEngId) {
  const text = (lesson.name || lesson.title) + ' ' + (lesson.topics || []).join(' ');
  let best = null, score = 0;
  engLessons_(st, otherEngId).forEach(function (o) {
    const s = similarity_(text, (o.name || o.title) + ' ' + (o.topics || []).join(' '));
    if (s > score) { score = s; best = o; }
  });
  return score >= CFG.MATCH_MIN ? { lesson: best, score: score } : null;
}

/** Lessons from anyone that match a free-text topic. */
function lessonsForTopic_(st, topic) {
  return Object.keys(st.lessons).map(function (k) { return st.lessons[k]; })
    .filter(function (l) { return l.video; })
    .map(function (l) {
      const text = l.title + ' ' + (l.topics || []).join(' ') + ' ' + (l.track || '');
      return { l: l, s: Math.max(similarity_(topic, text), coverage_(topic, text)) };
    })
    .filter(function (x) { return x.s >= CFG.TOPIC_MIN; })
    .sort(function (a, b) { return b.s - a.s; })
    .map(function (x) { return x.l; });
}

/** Google Sheet map: who teaches what. */
function updateSheet_(st) {
  if (!st.sheet_id) return;
  const rows = [['المهندس', 'الدور', 'المحاضرة', 'التاريخ', 'الحالة', 'المسار', 'المواضيع', 'عدد التاسكات', 'الفولدر']];
  const labels = { new: 'جديدة', queued: 'بتتحلل', analyzed: 'اتحللت', partial: 'اتحللت جزئيًا', failed: 'فشلت' };
  Object.keys(st.engineers).forEach(function (eid) {
    engLessons_(st, eid).forEach(function (l) {
      rows.push([engName_(st, eid), roleLabel_(st, eid), l.title, l.date ? String(l.date).slice(0, 10) : '',
        l.ready ? (labels[l.status] || l.status) : 'لسه بتترفع', l.track || '', (l.topics || []).join(' | '),
        l.tasks == null ? '' : l.tasks, 'https://drive.google.com/drive/folders/' + l.id]);
    });
  });
  try { sheetsWrite_(st.sheet_id, rows); } catch (e) { console.warn('sheet update failed: ' + e); }
}

// ===== Jobs.gs =====
/** Jobs for GitHub Actions, and the small API the pipeline calls back. */

function lessonSpec_(st, id, sendBrief) {
  const l = st.lessons[id];
  const e = st.engineers[l.eng] || {};
  return { lesson_id: id, title: l.title, person: e.name || '', role: e.role || 'lecturer',
    is_mine: l.eng === st.my_lecturer || l.eng === st.my_mentor, date: l.date || '',
    video: { id: l.video.id, name: l.video.name },
    videos: lessonParts_(l), docs: l.docs || [], send_brief: !!sendBrief };
}

function lessonParts_(l) {
  return (l.videos && l.videos.length ? l.videos : [l.video]).map(function (v) {
    return { id: v.id, name: v.name, md5: v.md5 || '' };
  });
}

function activeJobFor_(st, lessonId) {
  return Object.keys(st.jobs).some(function (j) {
    const job = st.jobs[j];
    return job.status === 'dispatched' && job.spec.lessons &&
      job.spec.lessons.some(function (x) { return x.lesson_id === lessonId; });
  });
}

/** Why these lessons can't be analyzed now ('' when they can). */
function blockedReason_(st, ids) {
  for (let i = 0; i < ids.length; i++) {
    const l = st.lessons[ids[i]];
    if (!l || !l.video) return 'فيه محاضرة من غير فيديو.';
    if (!l.ready) return 'الفيديو بتاع «' + esc_(l.title) + '» لسه بيترفع. هنبهك أول ما يخلص.';
    if (activeJobFor_(st, ids[i])) return '«' + esc_(l.title) + '» بتتحلل دلوقتي في تشغيلة تانية، استنى نتيجتها.';
  }
  return '';
}

/**
 * briefIds: lessons whose brief + full PDF should be sent.
 * compare: null, or one {baseline:[ids], others:[ids], topic:''}, or a list of them
 * Returns {ok, jobId, error}
 */
function startJob_(st, briefIds, compare, opts) {
  opts = opts || {};
  const all = [];
  (briefIds || []).forEach(function (id) { if (all.indexOf(id) < 0) all.push(id); });
  const compares = [].concat(compare || []);
  compares.forEach(function (c) {
    c.baseline.concat(c.others).forEach(function (id) { if (all.indexOf(id) < 0) all.push(id); });
  });
  if (!all.length && opts.type !== 'export_all' && opts.type !== 'map') return { ok: false, error: 'مفيش محاضرات متختارة.' };
  const blocked = blockedReason_(st, all);
  if (blocked) return { ok: false, error: blocked };
  const jobId = newId_('j');
  const spec = { job_id: jobId, type: opts.type || 'analyze', chat_id: st.owner_chat_id,
    results_folder_id: st.results_id, force: !!opts.force, store_pdf: st.settings.store_pdf !== false,
    lessons: all.map(function (id) { return lessonSpec_(st, id, (briefIds || []).indexOf(id) >= 0); }),
    compare: compares[0] || null };
  if (compares.length > 1) spec.compares = compares;
  if (opts.map) spec.map = opts.map;
  st.jobs[jobId] = { id: jobId, spec: spec, status: 'dispatched', created: new Date().toISOString() };
  all.forEach(function (id) {
    if (opts.force || ['analyzed', 'partial'].indexOf(st.lessons[id].status) < 0) st.lessons[id].status = 'queued';
    st.lessons[id].alerted = true;
  });
  try {
    dispatchWorkflow_(jobId);
  } catch (e) {
    st.jobs[jobId].status = 'failed';
    all.forEach(function (id) { if (st.lessons[id].status === 'queued') st.lessons[id].status = 'new'; });
    return { ok: false, error: 'مقدرتش أشغّل GitHub (' + esc_(String(e.message || e)) + '). راجع GITHUB_TOKEN و GITHUB_REPO.' };
  }
  return { ok: true, jobId: jobId, count: all.length };
}

// --------------- API for the pipeline (called from GitHub Actions) ---------------

function apiHandle_(body) {
  if (!safeEqual_(body.secret, prop_('PIPELINE_SECRET'))) return { ok: false, error: 'forbidden' };
  const cache = CacheService.getScriptCache();
  const n = Number(cache.get('api_calls') || 0) + 1;
  cache.put('api_calls', String(n), 600);
  if (n > 200) return { ok: false, error: 'rate limited' };

  if (body.action === 'token') {
    return { ok: true, token: ScriptApp.getOAuthToken(), expires_in: 2700 };
  }
  const st = loadState_();
  const job = st.jobs[body.job_id];
  if (!job) return { ok: false, error: 'unknown job' };
  if (body.action === 'job') {
    if (job.status !== 'dispatched') return { ok: false, error: 'job not active' };
    return { ok: true, job: job.spec };
  }
  if (body.action === 'done') {
    withState_(function (s) { applyDone_(s, body.job_id, body.result || {}); });
    return { ok: true };
  }
  if (body.action === 'fail') {
    withState_(function (s) {
      const j = s.jobs[body.job_id];
      if (!j) return;
      j.status = 'failed'; j.finished = new Date().toISOString(); j.error = String(body.code || '').slice(0, 200);
      (j.spec.lessons || []).forEach(function (x) {
        const l = s.lessons[x.lesson_id];
        if (l && l.status === 'queued') l.status = 'failed';
      });
    });
    return { ok: true };
  }
  return { ok: false, error: 'unknown action' };
}

function applyDone_(st, jobId, result) {
  const j = st.jobs[jobId];
  if (!j) return;
  j.status = 'done';
  j.finished = new Date().toISOString();
  j.summary = { providers: result.providers || {}, minutes: result.minutes, compare: result.compare || null };
  (result.lessons || []).forEach(function (r) {
    const l = st.lessons[r.lesson_id];
    if (!l) return;
    l.status = r.status === 'full' ? 'analyzed' : (r.status ? 'partial' : l.status);
    l.track = r.track || l.track;
    l.topics = (r.topics || []).slice(0, 15);
    l.tasks = r.tasks;
    // A part was added while this ran: what was analyzed is no longer the whole lesson.
    const ran = (j.spec.lessons || []).filter(function (x) { return x.lesson_id === r.lesson_id; })[0];
    if (l.video && ran && ran.videos && JSON.stringify(ran.videos) !== JSON.stringify(lessonParts_(l))) {
      l.status = 'new'; l.alerted = false;
    }
  });
  updateSheet_(st);
}

/** Reports jobs that never came back (runner crash, GitHub outage). */
function checkStuckJobs_(st) {
  const now = new Date();
  const stuck = [];
  Object.keys(st.jobs).forEach(function (id) {
    const j = st.jobs[id];
    if (j.status === 'dispatched' && (now - new Date(j.created)) / 3600000 > CFG.STUCK_HOURS) {
      j.status = 'failed'; j.error = 'stuck';
      (j.spec.lessons || []).forEach(function (x) {
        const l = st.lessons[x.lesson_id];
        if (l && l.status === 'queued') l.status = 'failed';
      });
      stuck.push(j);
    }
  });
  return stuck;
}

// ===== Bot.gs =====
/** Telegram bot: menus, choices with ☑️/⬜ buttons, and the flows agreed with Ahmed. */

const PAGE_ = 20;
let toast_ = ''; // short note shown on the tapped button (set while handling a callback)

function handleUpdate_(update) {
  const msg = update.message;
  const cb = update.callback_query;
  const chat = msg ? msg.chat : (cb && cb.message ? cb.message.chat : null);
  if (!chat) return;
  const chatId = chat.id;
  const st0 = loadState_();

  // Pairing: the first chat that sends "/start <PAIR_CODE>" becomes the only chat the bot answers.
  if (!st0.owner_chat_id) {
    const code = prop_('PAIR_CODE');
    if (msg && msg.text && code && safeEqual_(msg.text.trim(), '/start ' + code)) {
      withState_(function (st) { st.owner_chat_id = chatId; });
      PropertiesService.getScriptProperties().deleteProperty('PAIR_CODE');
      return withState_(function (st) { return onboarding_(st, chatId, null); });
    }
    return; // silent for anyone else
  }
  if (String(chatId) !== String(st0.owner_chat_id)) return; // only Ahmed

  if (cb) {
    toast_ = '';
    try {
      return withState_(function (st) { onCallback_(st, chatId, cb.message.message_id, cb.data || ''); });
    } finally {
      // Answer the tap (stops the spinner); a short note shows when the tap couldn't do anything.
      tg_('answerCallbackQuery', toast_ ? { callback_query_id: cb.id, text: toast_, show_alert: true }
        : { callback_query_id: cb.id });
    }
  }
  if (msg && msg.text) {
    return withState_(function (st) { onText_(st, chatId, msg.text.trim()); });
  }
}

// ---------------------------------------------------------------- text
function onText_(st, chatId, text) {
  if (/^\/(start|menu)\b/.test(text)) { st.session = null; return mainMenu_(st, chatId, null); }
  if (/^\/help\b/.test(text)) return send_(chatId, helpText_());
  const s = st.session || {};
  if (s.step === 'topic_text') return topicChosen_(st, chatId, text);
  if (s.step === 'add_folder') return addFolder_(st, chatId, text);
  return mainMenu_(st, chatId, null);
}

function helpText_() {
  return '<b>إزاي تستخدم البوت</b>\n' +
    '• /menu القائمة الرئيسية\n' +
    '• 📝 بريف: تختار محاضرات محاضرك، وبعدين تختار تقارنها مع مين.\n' +
    '• ⚖️ مقارنة على موضوع: تكتب الموضوع وأنا ألاقي المحاضرات اللي فيه عند الكل.\n' +
    '• كل محاضرة بتتحلل مرة واحدة بس، والمقارنات بتستخدم التحليل المحفوظ.\n' +
    '• العلامات: 🆕 جديدة، ✅ اتحللت، 🟡 اتحللت جزئيًا، ⚙️ بتتحلل، ⏳ لسه بتترفع، ❌ فشلت.';
}

// ---------------------------------------------------------------- menus
function mainMenu_(st, chatId, mid) {
  if (!st.my_lecturer) return onboarding_(st, chatId, mid);
  const lect = engName_(st, st.my_lecturer);
  const ment = st.my_mentor ? engName_(st, st.my_mentor) : 'مش محدد';
  const text = '📚 <b>أداة محاضرات روت</b>\nمحاضرك: <b>' + esc_(lect) + '</b> | المنتور: <b>' + esc_(ment) + '</b>\nتحب تعمل إيه؟';
  return edit_(chatId, mid, text, [
    [btn_('📝 بريف لمحاضرة', 'brief'), btn_('⚖️ مقارنة على موضوع', 'topic')],
    [btn_('👨‍🏫 المهندسين ومحاضراتهم', 'engs'), btn_('🗺 مين بيشرح إيه', 'map')],
    [btn_('⚙️ الإعدادات', 'set'), btn_('📦 تصدير الكل', 'exp')],
  ]);
}

function onboarding_(st, chatId, mid) {
  if (!Object.keys(st.engineers).length) {
    try { scanCatalog_(st); } catch (e) {
      return send_(chatId, '⚠️ مقدرتش أقرا فولدر Materials_C10 (' + esc_(e.message) + '). راجع خطوة الفولدر في الدليل.');
    }
  }
  const rows = Object.keys(st.engineers).map(function (id) { return [btn_(engName_(st, id), 'ml:' + id)]; });
  return edit_(chatId, mid, '👋 أهلًا! قبل ما نبدأ: <b>مين المحاضر بتاعك؟</b>', rows);
}

function onCallback_(st, chatId, mid, data) {
  const parts = data.split(':');
  const cmd = parts[0], arg = parts.slice(1).join(':');
  if (staleTap_(st, cmd, arg)) {
    toast_ = 'الزرار ده من قايمة قديمة، فرجعتك للقايمة الرئيسية.';
    return mainMenu_(st, chatId, mid);
  }
  switch (cmd) {
    case 'menu': st.session = null; return mainMenu_(st, chatId, mid);
    case 'map': return showMap_(st, chatId, mid);
    case 'engs': return showEngineers_(st, chatId, mid);
    case 'eng': return showEngineer_(st, chatId, mid, arg, 0);
    case 'engp': { const p = arg.split(':'); return showEngineer_(st, chatId, mid, p[0], Number(p[1])); }
    case 'les': return showLesson_(st, chatId, mid, arg);
    case 'lb': return runSimple_(st, chatId, [arg], null, {});
    case 'lf': return runSimple_(st, chatId, [arg], null, { force: true });
    case 'lc': return startCompareFor_(st, chatId, mid, [arg]);
    case 'brief': return startBrief_(st, chatId, mid, []);
    case 't': return toggle_(st, chatId, mid, arg);
    case 'pg': st.session.page = Number(arg); return renderPick_(st, chatId, mid);
    case 'done': return pickDone_(st, chatId, mid);
    case 'te': return toggleEng_(st, chatId, mid, arg);
    case 'nocmp': return runSimple_(st, chatId, st.session ? st.session.sel : [], null, {});
    case 'sugg': return showSuggestions_(st, chatId, mid);
    case 'chg': return changeMatch_(st, chatId, mid, arg);
    case 'pick': return pickMatch_(st, chatId, mid, arg);
    case 'go': return launchFromSession_(st, chatId, mid);
    case 'topic':
      st.session = { kind: 'topic', step: 'topic_text', sel: [] };
      return edit_(chatId, mid, '✍️ اكتب الموضوع اللي عايز تقارنه (مثلًا: VLOOKUP أو Pivot Tables أو Joins):', [[btn_('↩️ رجوع', 'menu')]]);
    case 'set': return settings_(st, chatId, mid);
    case 'setl': return edit_(chatId, mid, 'مين المحاضر بتاعك؟', engButtons_(st, 'ml:'));
    case 'setm': return edit_(chatId, mid, 'مين المنتور بتاعك؟', engButtons_(st, 'mm:').concat([[btn_('مفيش', 'mm:none')]]));
    case 'ml':
      st.my_lecturer = arg;
      st.engineers[arg].role = 'lecturer';
      if (!st.my_mentor) return edit_(chatId, mid, 'تمام ✅\nومين المنتور بتاعك؟', engButtons_(st, 'mm:').concat([[btn_('مفيش / بعدين', 'mm:none')]]));
      return mainMenu_(st, chatId, mid);
    case 'mm':
      st.my_mentor = arg === 'none' ? '' : arg;
      if (st.my_mentor) st.engineers[arg].role = 'mentor';
      return askRoles_(st, chatId, mid);
    case 'rl': {
      const e = st.engineers[arg];
      e.role = e.role === 'mentor' ? 'lecturer' : 'mentor';
      e.asked = true;
      return askRoles_(st, chatId, mid);
    }
    case 'roles': return askRoles_(st, chatId, mid);
    case 'rdone':
      Object.keys(st.engineers).forEach(function (id) { const e = st.engineers[id]; if (!e.role) e.role = 'lecturer'; e.asked = true; });
      updateSheet_(st);
      return mainMenu_(st, chatId, mid);
    case 'role': {
      const p = arg.split(':');
      if (st.engineers[p[0]]) { st.engineers[p[0]].role = p[1] === 'm' ? 'mentor' : 'lecturer'; st.engineers[p[0]].asked = true; }
      return edit_(chatId, mid, '✅ اتسجل: ' + esc_(engName_(st, p[0])) + ' ' + roleLabel_(st, p[0]), [[btn_('🏠 القائمة', 'menu')]]);
    }
    case 'add':
      st.session = { kind: 'add', step: 'add_folder' };
      return edit_(chatId, mid, '🔗 ابعتلي لينك الفولدر من جوجل درايف (فولدر مهندس، أو فولدر محاضرة فيه فيديو):', [[btn_('↩️ رجوع', 'set')]]);
    case 'pdf':
      st.settings.store_pdf = !st.settings.store_pdf;
      return settings_(st, chatId, mid);
    case 'scan': return scanNow_(st, chatId, mid);
    case 'exp':
      return edit_(chatId, mid, '📦 هجمعلك كل التحليلات المحفوظة والقاموس في ملف PDF واحد. أبدأ؟', [[btn_('✅ ابدأ', 'expgo'), btn_('↩️ رجوع', 'menu')]]);
    case 'expgo': {
      const r = startJob_(st, [], null, { type: 'export_all' });
      return edit_(chatId, mid, r.ok ? '⚙️ بدأت التصدير، هيوصلك الملف هنا.' : '⚠️ ' + r.error, [[btn_('🏠 القائمة', 'menu')]]);
    }
    default: return mainMenu_(st, chatId, mid);
  }
}

/** Buttons of an old message stay tappable after their choices are gone; true when this one can't work any more. */
function staleTap_(st, cmd, arg) {
  const s = st.session;
  const picking = s && s.sel && ['pick', 'engs', 'suggest'].indexOf(s.step) >= 0;
  switch (cmd) {
    case 't': case 'pg': case 'done': return !picking || !s.pool;
    case 'nocmp': return !picking;
    case 'te': return !picking || !s.engs || !st.engineers[arg];
    case 'sugg': return !picking || !s.engs;
    case 'go': return !picking || (s.kind === 'topic' ? s.sel.length < 2 : !s.match);
    case 'chg': return !picking || !s.match || !matchPair_(s, arg);
    case 'pick': return !picking || !s.match || !s.changing || (arg !== 'none' && !st.lessons[arg]);
    case 'ml': case 'rl': case 'eng': return !st.engineers[arg];
    case 'mm': return arg !== 'none' && !st.engineers[arg];
    case 'engp': case 'role': return !st.engineers[arg.split(':')[0]];
    default: return false;
  }
}

function engButtons_(st, prefix) {
  return Object.keys(st.engineers).map(function (id) { return [btn_(engName_(st, id), prefix + id)]; });
}

function askRoles_(st, chatId, mid) {
  const rows = Object.keys(st.engineers).filter(function (id) { return id !== st.my_lecturer; }).map(function (id) {
    const e = st.engineers[id];
    return [btn_((e.role === 'mentor' ? '☑️ ' : '⬜ ') + e.name, 'rl:' + id)];
  });
  rows.push([btn_('✅ تمام كده', 'rdone')]);
  return edit_(chatId, mid, 'علّم على <b>المنتورز</b> (الباقي هيتحسب محاضرين). تقدر تغيرها بعدين من الإعدادات:', rows);
}

function mapData_(st) {
  return { engineers: Object.keys(st.engineers).map(function (id) {
    const e = st.engineers[id];
    return { name: e.name, role: e.role || '', mine: id === st.my_lecturer || id === st.my_mentor,
      lessons: engLessons_(st, id).map(function (l) {
        return { title: l.title, date: l.date ? fmtDate_(l.date) : '', status: l.status || 'new', ready: !!l.ready,
          track: l.track || '', topics: (l.topics || []).slice(0, 5) };
      }) };
  }) };
}

/** The who-teaches-what map comes as a designed PDF (built on GitHub, like the briefs). */
function showMap_(st, chatId, mid) {
  const r = startJob_(st, [], null, { type: 'map', map: mapData_(st) });
  const sheet = st.sheet_id ? '\n📊 الشيت: https://docs.google.com/spreadsheets/d/' + st.sheet_id : '';
  return edit_(chatId, mid, r.ok ? '🗺 بجهزلك الخريطة كـ PDF، هتوصلك هنا خلال دقايق.' + sheet : '⚠️ ' + r.error,
    [[btn_('🏠 القائمة', 'menu')]]);
}

function showEngineers_(st, chatId, mid) {
  const rows = Object.keys(st.engineers).map(function (id) {
    return [btn_(engName_(st, id) + ' • ' + roleLabel_(st, id) + ' • ' + engLessons_(st, id).length, 'eng:' + id)];
  });
  rows.push([btn_('🔄 تحديث القائمة', 'scan'), btn_('🏠 القائمة', 'menu')]);
  return edit_(chatId, mid, '👨‍🏫 اختار مهندس:', rows);
}

function showEngineer_(st, chatId, mid, engId, page) {
  const ls = engLessons_(st, engId);
  const rows = ls.slice(page * PAGE_, (page + 1) * PAGE_).map(function (l) { return [btn_(lessonLine_(st, l), 'les:' + l.id)]; });
  const nav = [];
  if (page > 0) nav.push(btn_('⬅️ اللي قبل', 'engp:' + engId + ':' + (page - 1)));
  if ((page + 1) * PAGE_ < ls.length) nav.push(btn_('اللي بعد ➡️', 'engp:' + engId + ':' + (page + 1)));
  rows.push(nav);
  rows.push([btn_('↩️ المهندسين', 'engs'), btn_('🏠 القائمة', 'menu')]);
  return edit_(chatId, mid, '<b>' + esc_(engName_(st, engId)) + '</b> (' + roleLabel_(st, engId) + ')\n' +
    (ls.length ? 'اختار محاضرة:' : 'مفيش محاضرات فيها فيديو لسه.'), rows);
}

function showLesson_(st, chatId, mid, id) {
  const l = st.lessons[id];
  if (!l) return mainMenu_(st, chatId, mid);
  const lines = ['<b>' + esc_(l.title) + '</b>', esc_(engName_(st, l.eng)) + ' (' + roleLabel_(st, l.eng) + ')',
    lessonBadge_(l) + ' ' + (l.date ? fmtDate_(l.date) : '') + (l.track ? ' | ' + esc_(l.track) : '')];
  if (l.topics && l.topics.length) lines.push('المواضيع: ' + esc_(l.topics.slice(0, 8).join('، ')));
  if (!l.ready) lines.push('⏳ الفيديو لسه بيترفع أو حجمه بيتغير. هنبهك لما يخلص.');
  const rows = [[btn_('📝 بريف + PDF كامل', 'lb:' + id), btn_('⚖️ قارنها', 'lc:' + id)]];
  if (l.status === 'analyzed' || l.status === 'partial' || l.status === 'failed') rows.push([btn_('🔁 إعادة تحليل', 'lf:' + id)]);
  rows.push([btn_('↩️ رجوع', 'eng:' + l.eng), btn_('🏠 القائمة', 'menu')]);
  return edit_(chatId, mid, lines.join('\n'), rows);
}

// ---------------------------------------------------------------- brief + compare flow
function startBrief_(st, chatId, mid, preselected) {
  st.session = { kind: 'brief', step: 'pick', sel: preselected.slice(), page: 0, pool: 'mine' };
  return renderPick_(st, chatId, mid);
}

function pickPool_(st) {
  const s = st.session;
  if (s.pool === 'mine') return engLessons_(st, st.my_lecturer).concat(st.my_mentor ? engLessons_(st, st.my_mentor) : []);
  if (s.pool === 'list') return s.list.map(function (id) { return st.lessons[id]; }).filter(Boolean);
  return [];
}

function renderPick_(st, chatId, mid) {
  const s = st.session;
  const pool = pickPool_(st);
  const page = s.page || 0;
  const rows = pool.slice(page * PAGE_, (page + 1) * PAGE_).map(function (l) {
    const on = s.sel.indexOf(l.id) >= 0;
    const who = s.pool === 'mine' && l.eng === st.my_mentor ? ' [منتور]' : (s.pool === 'list' ? ' — ' + engName_(st, l.eng) : '');
    return [btn_((on ? '☑️ ' : '⬜ ') + lessonLine_(st, l) + who, 't:' + l.id)];
  });
  const nav = [];
  if (page > 0) nav.push(btn_('⬅️', 'pg:' + (page - 1)));
  if ((page + 1) * PAGE_ < pool.length) nav.push(btn_('➡️', 'pg:' + (page + 1)));
  rows.push(nav);
  rows.push([btn_('✅ تم (' + s.sel.length + ')', 'done'), btn_('❌ إلغاء', 'menu')]);
  const head = s.kind === 'topic'
    ? '⚖️ دي المحاضرات اللي فيها «' + esc_(s.topic) + '». علّم اللي عايز تقارنها:'
    : (s.alert ? '🆕 <b>فيه محاضرات جديدة اترفعت!</b>\nعلّم اللي عايز تحللها (محاضرك متعلّم جاهز):' : '📝 علّم محاضرات محاضرك/المنتور اللي عايز لها بريف:');
  return edit_(chatId, mid, head + (pool.length ? '' : '\n(مفيش محاضرات جاهزة)'), rows);
}

function toggle_(st, chatId, mid, id) {
  const s = st.session;
  if (!s) return mainMenu_(st, chatId, mid);
  const l = st.lessons[id];
  if (l && !l.ready) {
    toast_ = '⏳ فيديو «' + l.title + '» لسه بيترفع أو حجمه بيتغير. هنبهك أول ما يجهز.';
    return;
  }
  const i = s.sel.indexOf(id);
  if (i >= 0) s.sel.splice(i, 1); else s.sel.push(id);
  return renderPick_(st, chatId, mid);
}

function pickDone_(st, chatId, mid) {
  const s = st.session;
  if (!s || !s.sel.length) return edit_(chatId, mid, 'مختارتش حاجة.', [[btn_('🏠 القائمة', 'menu')]]);
  if (s.kind === 'topic') return confirmTopic_(st, chatId, mid);
  if (s.kind === 'alert-other') {
    // New lessons from other engineers were picked in the alert: just brief them.
    return runSimple_(st, chatId, s.sel, null, {});
  }
  s.step = 'engs';
  s.engs = [];
  return renderEngPick_(st, chatId, mid);
}

function renderEngPick_(st, chatId, mid) {
  const s = st.session;
  const mineEngs = {};
  s.sel.forEach(function (id) { mineEngs[st.lessons[id].eng] = 1; });
  const rows = Object.keys(st.engineers).filter(function (id) { return !mineEngs[id]; }).map(function (id) {
    const on = s.engs.indexOf(id) >= 0;
    return [btn_((on ? '☑️ ' : '⬜ ') + engName_(st, id) + ' (' + roleLabel_(st, id) + ')', 'te:' + id)];
  });
  rows.push([btn_('➡️ اقترح المحاضرات المقابلة', 'sugg')]);
  rows.push([btn_('⏭ بريف بس من غير مقارنة', 'nocmp')]);
  return edit_(chatId, mid, 'تقارنها مع مين؟ علّم مهندس أو أكتر:', rows);
}

function toggleEng_(st, chatId, mid, engId) {
  const s = st.session;
  const i = s.engs.indexOf(engId);
  if (i >= 0) s.engs.splice(i, 1); else s.engs.push(engId);
  return renderEngPick_(st, chatId, mid);
}

/** For each of my lessons x each chosen engineer: the best matching lesson (he can change it). */
function showSuggestions_(st, chatId, mid) {
  const s = st.session;
  if (!s.engs.length) return runSimple_(st, chatId, s.sel, null, {});
  s.match = s.match || {};
  s.sel.forEach(function (my) {
    s.engs.forEach(function (e) {
      const key = my + '|' + e;
      if (s.match[key] === undefined) {
        const m = suggestMatch_(st, st.lessons[my], e);
        s.match[key] = m ? m.lesson.id : '';
      }
    });
  });
  const lines = ['🔗 <b>المقابلات المقترحة</b> (على حسب اسم المحاضرة ومواضيعها):'];
  const rows = [];
  s.sel.forEach(function (my, i) {
    lines.push('\n<b>' + esc_(st.lessons[my].title) + '</b>');
    s.engs.forEach(function (e, j) {
      const mId = s.match[my + '|' + e];
      lines.push('  ↔ ' + esc_(engName_(st, e)) + ': ' + (mId ? esc_(st.lessons[mId].title) + (st.lessons[mId].ready ? '' : ' ⏳') : 'ملقتش محاضرة مقابلة'));
      rows.push([btn_('✏️ غيّر: ' + engName_(st, e) + ' ← ' + st.lessons[my].title, 'chg:' + i + '-' + j)]);
    });
  });
  rows.push([btn_('▶️ ابدأ التحليل والمقارنة', 'go')]);
  rows.push([btn_('❌ إلغاء', 'menu')]);
  s.step = 'suggest';
  return edit_(chatId, mid, lines.join('\n'), rows);
}

/** 'i-j' -> [my lesson, engineer]. Positions, because two Drive ids don't fit in Telegram's 64-byte button data. */
function matchPair_(s, pos) {
  const p = String(pos).split('-');
  const my = s.sel[Number(p[0])], e = (s.engs || [])[Number(p[1])];
  return my && e ? [my, e] : null;
}

function changeMatch_(st, chatId, mid, pos) {
  const s = st.session;
  const pair = matchPair_(s, pos);
  const e = pair[1];
  s.changing = pair.join('|');
  const rows = engLessons_(st, e).map(function (l) { return [btn_(lessonLine_(st, l), 'pick:' + l.id)]; });
  rows.push([btn_('🚫 من غير مقابل', 'pick:none')]);
  rows.push([btn_('↩️ رجوع', 'sugg')]);
  return edit_(chatId, mid, 'اختار المحاضرة المقابلة عند ' + esc_(engName_(st, e)) + ':', rows);
}

function pickMatch_(st, chatId, mid, id) {
  const s = st.session;
  s.match[s.changing] = id === 'none' ? '' : id;
  return showSuggestions_(st, chatId, mid);
}

function launchFromSession_(st, chatId, mid) {
  const s = st.session;
  if (!s) return mainMenu_(st, chatId, mid);
  const started = [], errors = [];
  if (s.kind === 'topic') {
    const base = s.sel.filter(function (id) { const l = st.lessons[id]; return l.eng === st.my_lecturer || l.eng === st.my_mentor; });
    const others = s.sel.filter(function (id) { return base.indexOf(id) < 0; });
    // All his own (or none his): there is still a comparison to make, with the first lesson as the baseline.
    const split = base.length && others.length;
    const b = split ? base : [s.sel[0]];
    const o = split ? others : s.sel.slice(1);
    const r = startJob_(st, b, { baseline: b, others: o, topic: s.topic }, {});
    (r.ok ? started : errors).push(r.ok ? r : r.error);
  } else {
    const items = s.sel.map(function (my) {
      const others = [];
      (s.engs || []).forEach(function (e) { const m = s.match[my + '|' + e]; if (m && others.indexOf(m) < 0) others.push(m); });
      return { my: my, others: others };
    }).filter(function (it) {
      const err = blockedReason_(st, [it.my].concat(it.others));
      if (err) errors.push(err);
      return !err;
    });
    groupShared_(items).forEach(function (g) {
      const compares = g.filter(function (it) { return it.others.length; }).map(function (it) {
        return { baseline: [it.my], others: it.others, topic: st.lessons[it.my].title };
      });
      const r = startJob_(st, g.map(function (it) { return it.my; }), compares, {});
      (r.ok ? started : errors).push(r.ok ? r : r.error);
    });
  }
  st.session = null;
  const lines = [];
  if (started.length) lines.push('⚙️ بدأت ' + started.length + ' تشغيلة. هبعتلك البريف والـ PDF هنا أول ما يخلصوا (المحاضرة الطويلة ممكن تاخد ساعة تقريبًا).');
  errors.forEach(function (e) { lines.push('⚠️ ' + e); });
  return edit_(chatId, mid, lines.join('\n'), [[btn_('🏠 القائمة', 'menu')]]);
}

/** Lessons compared with the same other lesson go in one job, so it is analyzed once and none is refused. */
function groupShared_(items) {
  const groups = [];
  items.forEach(function (it) {
    const ids = [it.my].concat(it.others);
    const merged = [it];
    for (let i = groups.length - 1; i >= 0; i--) {
      const touches = groups[i].some(function (x) {
        return [x.my].concat(x.others).some(function (id) { return ids.indexOf(id) >= 0; });
      });
      if (touches) merged.unshift.apply(merged, groups.splice(i, 1)[0]);
    }
    groups.push(merged);
  });
  return groups;
}

function runSimple_(st, chatId, ids, compare, opts) {
  const r = startJob_(st, ids, compare, opts);
  st.session = null;
  return send_(chatId, r.ok ? '⚙️ بدأت التحليل (' + r.count + ' محاضرة). هبعتلك النتيجة هنا.' : '⚠️ ' + r.error, [[btn_('🏠 القائمة', 'menu')]]);
}

function startCompareFor_(st, chatId, mid, ids) {
  st.session = { kind: 'brief', step: 'engs', sel: ids.slice(), engs: [], page: 0, pool: 'mine' };
  return renderEngPick_(st, chatId, mid);
}

// ---------------------------------------------------------------- topic flow
function topicChosen_(st, chatId, text) {
  const found = lessonsForTopic_(st, text);
  if (!found.length) {
    st.session = { kind: 'topic', step: 'topic_text', sel: [] };
    return send_(chatId, 'ملقتش محاضرات اسمها أو مواضيعها فيها «' + esc_(text) + '». جرب كلمة تانية (بالإنجليزي غالبًا أحسن):', [[btn_('🏠 القائمة', 'menu')]]);
  }
  const sel = found.filter(function (l) { return l.ready; }).map(function (l) { return l.id; });
  st.session = { kind: 'topic', step: 'pick', topic: text, pool: 'list', list: found.map(function (l) { return l.id; }), sel: sel, page: 0 };
  return renderPick_(st, chatId, null);
}

function confirmTopic_(st, chatId, mid) {
  const s = st.session;
  const mine = s.sel.filter(function (id) { const l = st.lessons[id]; return l.eng === st.my_lecturer || l.eng === st.my_mentor; });
  const lines = ['⚖️ <b>مقارنة: ' + esc_(s.topic) + '</b>', s.sel.length + ' محاضرة.'];
  if (s.sel.length < 2) {
    lines.push('⚠️ المقارنة محتاجة محاضرتين على الأقل. ارجع علّم محاضرة تانية.');
    return edit_(chatId, mid, lines.join('\n'), [[btn_('↩️ رجوع', 'pg:0'), btn_('❌ إلغاء', 'menu')]]);
  }
  lines.push(!mine.length ? '⚠️ محاضرك مشرحش الموضوع ده في المحاضرات المختارة، فهعتبر أول محاضرة هي الأساس.'
    : mine.length === s.sel.length ? 'كلها محاضرات محاضرك/المنتور، فهعتبر أول محاضرة هي الأساس.'
    : 'الأساس: محاضرات محاضرك/المنتور (' + mine.length + ').');
  return edit_(chatId, mid, lines.join('\n'), [[btn_('▶️ ابدأ', 'go'), btn_('❌ إلغاء', 'menu')]]);
}

// ---------------------------------------------------------------- settings
function settings_(st, chatId, mid) {
  return edit_(chatId, mid, '⚙️ <b>الإعدادات</b>\nحفظ الـ PDF في الدرايف: ' + (st.settings.store_pdf ? 'شغال' : 'مقفول') +
    '\nآخر تحديث للقائمة: ' + (st.last_scan ? Utilities.formatDate(new Date(st.last_scan), 'Africa/Cairo', 'd/M HH:mm') : 'لسه'), [
    [btn_('👨‍🏫 غيّر محاضرك', 'setl'), btn_('🧑‍💼 غيّر المنتور', 'setm')],
    [btn_('🏷 مين محاضر ومين منتور', 'roles')],
    [btn_('➕ ضيف فولدر', 'add'), btn_('🔄 حدّث القائمة', 'scan')],
    [btn_((st.settings.store_pdf ? '💾 وقف' : '💾 شغّل') + ' حفظ الـ PDF في الدرايف', 'pdf')],
    [btn_('🏠 القائمة', 'menu')],
  ]);
}

function addFolder_(st, chatId, text) {
  const id = parseDriveId_(text);
  if (!id) return send_(chatId, 'ده مش لينك فولدر درايف. ابعت لينك زي https://drive.google.com/drive/folders/…', [[btn_('↩️ رجوع', 'set')]]);
  let meta;
  try { meta = driveMeta_(id); } catch (e) {
    return send_(chatId, '⚠️ مقدرتش أفتح الفولدر ده من حسابك. اتأكد إنه متشارك مع إيميلك.', [[btn_('↩️ رجوع', 'set')]]);
  }
  if (meta.mimeType !== FOLDER_MIME_) return send_(chatId, 'ده ملف مش فولدر.', [[btn_('↩️ رجوع', 'set')]]);
  const kids = driveList_(id);
  const single = kids.some(isVideo_) && !kids.some(function (k) { return k.mimeType === FOLDER_MIME_ && !isTasksFolder_(k.name); });
  st.engineers[id] = { name: meta.name, role: null, extra: true, single: single, asked: false };
  st.session = null;
  scanCatalog_(st);
  updateSheet_(st);
  return send_(chatId, '✅ ضفت «' + esc_(meta.name) + '» وهيفضل في القائمة. ده محاضر ولا منتور؟',
    [[btn_('محاضر', 'role:' + id + ':l'), btn_('منتور', 'role:' + id + ':m')]]);
}

function scanNow_(st, chatId, mid) {
  edit_(chatId, mid, '🔄 بحدّث القائمة من الدرايف…', null);
  try {
    const r = scanCatalog_(st);
    updateSheet_(st);
    askNewEngineers_(st, chatId, r.newEngineers);
    return showEngineers_(st, chatId, null);
  } catch (e) {
    return send_(chatId, '⚠️ التحديث فشل: ' + esc_(e.message), [[btn_('🏠 القائمة', 'menu')]]);
  }
}

function askNewEngineers_(st, chatId, ids) {
  (ids || []).forEach(function (id) {
    const e = st.engineers[id];
    if (!e || e.asked || !st.my_lecturer) return;
    e.asked = true;
    send_(chatId, '📁 ظهر فولدر جديد: <b>' + esc_(e.name) + '</b>\nده محاضر ولا منتور؟',
      [[btn_('محاضر', 'role:' + id + ':l'), btn_('منتور', 'role:' + id + ':m')]]);
  });
}

/** Called by the timer: new lessons that finished uploading -> one message with ☑️ choices. Waits for his answer. */
function alertNewLessons_(st, readyIds) {
  if (!readyIds.length || !st.owner_chat_id || !st.my_lecturer) return;
  if (st.session && st.session.alert) {
    // He has not answered the last alert yet: add the new ones to it instead of a second message.
    readyIds.forEach(function (id) { if (st.session.list.indexOf(id) < 0) st.session.list.push(id); });
  } else {
    st.session = { kind: 'brief', step: 'pick', pool: 'list', list: readyIds.slice(), sel: [], page: 0, alert: true };
  }
  st.session.sel = st.session.list.filter(function (id) {
    const l = st.lessons[id];
    return l && (l.eng === st.my_lecturer || l.eng === st.my_mentor);
  });
  const anyMine = st.session.sel.length > 0;
  if (!anyMine) st.session.kind = 'alert-other';
  readyIds.forEach(function (id) { st.lessons[id].alerted = true; });
  renderPick_(st, st.owner_chat_id, null);
}

// ===== Main.gs =====
/**
 * Entry points.
 *   doPost  : Telegram webhook (?k=TG_PATH_SECRET) and the pipeline API (JSON body with secret)
 *   setupAll: run once from the editor after filling Script Properties (see the guide)
 *   timerScan, timerHeartbeat: installed by setupAll
 */

function doPost(e) {
  // Telegram webhook
  if (e && e.parameter && e.parameter.k !== undefined) {
    // HtmlService (not ContentService) makes Apps Script answer 200 instead of a 302 redirect,
    // which Telegram treats as a failure and keeps re-sending.
    const okPage = HtmlService.createHtmlOutput('ok');
    if (!safeEqual_(e.parameter.k, prop_('TG_PATH_SECRET'))) return okPage;
    try {
      const update = JSON.parse(e.postData.contents);
      const cache = CacheService.getScriptCache();
      const key = 'u' + update.update_id;
      if (cache.get(key)) return okPage; // Telegram retry of something already handled
      cache.put(key, '1', 21600);
      handleUpdate_(update);
    } catch (err) {
      console.error('update failed: ' + (err && err.stack || err));
    }
    return okPage;
  }
  // Pipeline API
  let out;
  try {
    out = apiHandle_(JSON.parse(e.postData.contents));
  } catch (err) {
    console.error('api failed: ' + err);
    out = { ok: false, error: 'bad request' };
  }
  return ContentService.createTextOutput(JSON.stringify(out)).setMimeType(ContentService.MimeType.JSON);
}

function doGet() {
  return ContentService.createTextOutput('ok');
}

/** Run once. Safe to run again: it keeps what already exists. */
function setupAll() {
  const props = PropertiesService.getScriptProperties();
  ['TELEGRAM_BOT_TOKEN', 'GITHUB_TOKEN', 'GITHUB_REPO', 'WEBAPP_URL'].forEach(function (k) {
    if (!prop_(k)) throw new Error('ناقص Script property: ' + k + ' (شوف الدليل)');
  });
  if (!prop_('PIPELINE_SECRET')) props.setProperty('PIPELINE_SECRET', randomSecret_(48));
  if (!prop_('TG_PATH_SECRET')) props.setProperty('TG_PATH_SECRET', randomSecret_(32));

  // Results folder + state + map sheet, all created by this script (so it only needs drive.file to write).
  let results = prop_('RESULTS_FOLDER');
  if (!results) {
    results = driveCreate_(CFG.RESULTS_NAME, FOLDER_MIME_, null).id;
    props.setProperty('RESULTS_FOLDER', results);
  }
  CacheService.getScriptCache().remove('state');
  withState_(function (st) {
    st.results_id = results;
    const m = parseDriveId_(prop_('MATERIALS_FOLDER'));
    if (m) st.materials_id = m;
    if (!st.materials_id) {
      const f = driveFindFolderByName_(CFG.MATERIALS_NAME);
      if (!f) throw new Error('ملقتش فولدر ' + CFG.MATERIALS_NAME + '. حط لينكه في MATERIALS_FOLDER.');
      st.materials_id = f.id;
    }
    if (!st.sheet_id) {
      st.sheet_id = driveCreate_(CFG.SHEET_NAME, 'application/vnd.google-apps.spreadsheet', results).id;
    }
    scanCatalog_(st);
    Object.keys(st.lessons).forEach(function (id) { st.lessons[id].alerted = true; }); // don't alert old lessons
    updateSheet_(st);
  });

  // Timers: check the Drive folder every 3 hours, heartbeat every Friday evening.
  ScriptApp.getProjectTriggers().forEach(function (t) { ScriptApp.deleteTrigger(t); });
  ScriptApp.newTrigger('timerScan').timeBased().everyHours(3).create();
  ScriptApp.newTrigger('timerHeartbeat').timeBased().onWeekDay(ScriptApp.WeekDay.FRIDAY).atHour(20).create();

  // Telegram webhook
  const r = tg_('setWebhook', { url: prop_('WEBAPP_URL') + '?k=' + prop_('TG_PATH_SECRET'),
    allowed_updates: ['message', 'callback_query'], drop_pending_updates: true });
  if (!r.ok) throw new Error('setWebhook failed: ' + (r.description || ''));

  let pair = prop_('PAIR_CODE');
  const st = loadState_();
  if (!st.owner_chat_id && !pair) { pair = String(Math.floor(100000 + Math.random() * 900000)); props.setProperty('PAIR_CODE', pair); }
  console.log('✅ setup done. Lessons found: ' + Object.keys(st.lessons).length);
  console.log('➡️ Copy PIPELINE_SECRET from Project Settings > Script properties into GitHub Secrets (RLT_PIPELINE_SECRET).');
  if (!st.owner_chat_id) console.log('➡️ Now send this to your bot in Telegram:  /start ' + pair);
}

function timerScan() {
  keepWatchOn_();
  withState_(function (st) {
    if (!st.materials_id) return;
    const r = scanCatalog_(st);
    updateSheet_(st);
    askNewEngineers_(st, st.owner_chat_id, r.newEngineers);
    alertNewLessons_(st, r.ready);
    checkStuckJobs_(st).forEach(function (j) {
      send_(st.owner_chat_id, '⚠️ تشغيلة متأخرة جدًا ومردتش (' + (j.spec.lessons || []).length + ' محاضرة). اتعلمت فاشلة؛ تقدر تعيدها من البوت.');
    });
  });
}

function timerHeartbeat() {
  const st = loadState_();
  if (!st.owner_chat_id) return;
  const ls = Object.keys(st.lessons).map(function (k) { return st.lessons[k]; }).filter(function (l) { return l.video; });
  const count = function (f) { return ls.filter(f).length; };
  const jobs = Object.keys(st.jobs).map(function (k) { return st.jobs[k]; });
  const week = jobs.filter(function (j) { return (new Date() - new Date(j.created)) < 7 * 86400000; });
  let gh = '';
  try {
    const run = lastWorkflowRun_();
    gh = run ? 'آخر تشغيلة على GitHub: ' + (run.conclusion || run.status) : 'مفيش تشغيلات على GitHub لسه';
  } catch (e) { gh = 'مقدرتش أوصل لـ GitHub'; }
  send_(st.owner_chat_id, '💓 <b>تقرير الأسبوع</b>\nالبوت شغال.\n' +
    '• المحاضرات: ' + ls.length + ' (اتحللت ' + count(function (l) { return l.status === 'analyzed'; }) +
    '، جديدة ' + count(function (l) { return l.status === 'new' && l.ready; }) +
    '، بتترفع ' + count(function (l) { return !l.ready; }) + ')\n' +
    '• تشغيلات الأسبوع: ' + week.length + ' (فشلت ' + week.filter(function (j) { return j.status === 'failed'; }).length + ')\n' +
    '• ' + gh + '\n• آخر تحديث للقائمة: ' + (st.last_scan ? Utilities.formatDate(new Date(st.last_scan), 'Africa/Cairo', 'd/M HH:mm') : 'لسه'),
    [[btn_('🏠 القائمة', 'menu')]]);
}

// ---------- Fallback if the webhook ever misbehaves: poll Telegram every minute instead ----------
function usePolling() {
  tg_('deleteWebhook', {});
  ScriptApp.newTrigger('pollOnce').timeBased().everyMinutes(1).create();
}

function pollOnce() {
  const props = PropertiesService.getScriptProperties();
  const offset = Number(props.getProperty('TG_OFFSET') || 0);
  const r = tg_('getUpdates', { offset: offset, timeout: 0, allowed_updates: ['message', 'callback_query'] });
  (r.result || []).forEach(function (u) {
    props.setProperty('TG_OFFSET', String(u.update_id + 1));
    try { handleUpdate_(u); } catch (e) { console.error(e); }
  });
}

/** Run from the editor if the bot doesn't answer: prints what is missing (no secret values). */
function checkSetup() {
  const need = ['TELEGRAM_BOT_TOKEN', 'GITHUB_TOKEN', 'GITHUB_REPO', 'WEBAPP_URL', 'PIPELINE_SECRET', 'TG_PATH_SECRET', 'RESULTS_FOLDER'];
  need.forEach(function (k) { console.log((prop_(k) ? '✅ ' : '❌ ') + k); });
  const me = tg_('getMe', {});
  console.log(me.ok ? '✅ Telegram bot: @' + me.result.username : '❌ Telegram token rejected');
  const hook = tg_('getWebhookInfo', {});
  if (hook.ok) {
    console.log('Webhook: ' + (hook.result.url ? 'set' : 'NOT set') + ', pending: ' + hook.result.pending_update_count +
      (hook.result.last_error_message ? ', last error: ' + hook.result.last_error_message : ''));
  }
  const repo = github_('/repos/' + prop_('GITHUB_REPO'));
  console.log(repo.code === 200 ? '✅ GitHub repo reachable' : '❌ GitHub repo: HTTP ' + repo.code);
  const wf = github_('/repos/' + prop_('GITHUB_REPO') + '/actions/workflows/' + CFG.WORKFLOW);
  console.log(wf.code === 200 ? '✅ workflow analyze.yml found' : '❌ workflow analyze.yml: HTTP ' + wf.code);
  const st = loadState_();
  console.log('Materials folder: ' + (st.materials_id ? 'set' : 'missing') + ', lessons: ' + Object.keys(st.lessons).length +
    ', paired with Telegram: ' + (st.owner_chat_id ? 'yes' : 'no'));
}

