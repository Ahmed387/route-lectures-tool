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
