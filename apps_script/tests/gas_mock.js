// Minimal stand-ins for the Apps Script services the bot uses, so its code runs in Node.
'use strict';
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

function makeWorld() {
  const W = {
    props: {}, cache: new Map(), triggers: [], clockOffset: 0,
    tg: [], github: [], sheets: [], files: {}, nextMsgId: 100,
    githubCode: 204, watchState: 'active',
  };
  const RealDate = Date;
  class FakeDate extends RealDate {
    constructor(...a) { if (a.length) super(...a); else super(RealDate.now() + W.clockOffset); }
    static now() { return RealDate.now() + W.clockOffset; }
  }

  const FOLDER = 'application/vnd.google-apps.folder';
  W.addFile = function (name, mime, parent, extra) {
    const id = '1' + crypto.randomBytes(16).toString('hex'); // 33 characters, like real Drive ids
    W.files[id] = Object.assign({ id, name, mimeType: mime, parents: parent ? [parent] : [], data: '',
      createdTime: new RealDate().toISOString(), modifiedTime: new RealDate().toISOString() }, extra || {});
    return id;
  };
  W.FOLDER = FOLDER;

  function resp(code, body) {
    const text = typeof body === 'string' ? body : JSON.stringify(body);
    return { getResponseCode: () => code, getContentText: () => text };
  }
  function meta(f) {
    const m = { id: f.id, name: f.name, mimeType: f.mimeType, createdTime: f.createdTime, modifiedTime: f.modifiedTime };
    if (f.mimeType !== FOLDER) { m.size = String(f.size != null ? f.size : f.data.length); if (f.md5 !== false) m.md5Checksum = f.md5Checksum || 'md5'; }
    return m;
  }

  function driveFetch(u, opts) {
    const url = new URL(u);
    const auth = (opts.headers || {}).Authorization;
    if (auth !== 'Bearer script-token') return resp(401, { error: 'auth' });
    const q = Object.fromEntries(url.searchParams);
    const method = (opts.method || 'get').toLowerCase();
    let p = url.pathname;
    if (p.startsWith('/upload/drive/v3/files')) {
      const ctype = opts.contentType;
      const boundary = ctype.split('boundary=')[1];
      const pieces = opts.payload.split('--' + boundary);
      const metaJ = JSON.parse(pieces[1].split('\r\n\r\n')[1].trim());
      const data = pieces[2].split('\r\n\r\n').slice(1).join('\r\n\r\n').replace(/\r\n$/, '');
      const parts = p.split('/');
      if (parts.length === 6) { W.files[parts[5]].data = data; return resp(200, { id: parts[5] }); }
      const id = W.addFile(metaJ.name, metaJ.mimeType, metaJ.parents[0], { data, byScript: true });
      return resp(200, { id });
    }
    if (p === '/drive/v3/files' && method === 'post') {
      const m = JSON.parse(opts.payload);
      const id = W.addFile(m.name, m.mimeType, (m.parents || [])[0], { byScript: true });
      return resp(200, { id });
    }
    if (p === '/drive/v3/files') {
      const query = q.q || '';
      let files = Object.values(W.files).filter(f => !f.trashed);
      let m = query.match(/'([^']+)' in parents/);
      if (m) files = files.filter(f => f.parents.includes(m[1]));
      m = query.match(/name='((?:[^'\\]|\\.)*)'/);
      if (m) files = files.filter(f => f.name === m[1].replace(/\\'/g, "'"));
      if (query.includes("mimeType='" + FOLDER + "'")) files = files.filter(f => f.mimeType === FOLDER);
      return resp(200, { files: files.map(meta) });
    }
    const id = p.split('/')[4];
    const f = W.files[id];
    if (!f) return resp(404, { error: 'nf' });
    if (q.alt === 'media') return resp(200, f.data);
    return resp(200, meta(f));
  }

  const UrlFetchApp = {
    fetch(u, opts) {
      opts = opts || {};
      if (u.startsWith('https://api.telegram.org/bot')) {
        const m = u.match(/bot([^/]+)\/(\w+)$/);
        const body = opts.payload ? JSON.parse(opts.payload) : {};
        W.tg.push({ method: m[2], token: m[1], body });
        return resp(200, { ok: true, result: { message_id: W.nextMsgId++ } });
      }
      if (u.startsWith('https://www.googleapis.com/')) return driveFetch(u, opts);
      if (u.startsWith('https://sheets.googleapis.com/')) {
        if (opts.payload) W.sheets.push(JSON.parse(opts.payload).values);
        return resp(200, {});
      }
      if (u.startsWith('https://api.github.com/')) {
        W.github.push({ url: u, method: opts.method, body: opts.payload ? JSON.parse(opts.payload) : null,
          auth: opts.headers.Authorization });
        if (u.includes('/runs')) return resp(200, { workflow_runs: [{ status: 'completed', conclusion: 'success' }] });
        if (u.endsWith('/workflows/watch.yml')) return resp(200, { state: W.watchState });
        return resp(W.githubCode, '');
      }
      throw new Error('unexpected fetch ' + u);
    },
  };

  const triggerBuilder = (name) => {
    const t = { handler: name };
    const b = {
      timeBased: () => b, everyHours: (n) => { t.everyHours = n; return b; },
      everyMinutes: (n) => { t.everyMinutes = n; return b; },
      onWeekDay: (d) => { t.weekDay = d; return b; }, atHour: (h) => { t.hour = h; return b; },
      create: () => { W.triggers.push(t); return t; },
    };
    return b;
  };

  const ctx = {
    console: { log: (...a) => (W.logs = (W.logs || []).concat(a.join(' '))), warn: () => {}, error: (...a) => (W.errors = (W.errors || []).concat(a.join(' '))) },
    Date: FakeDate, JSON, Math, Set, Object, Array, String, Number, RegExp, Error, encodeURIComponent,
    PropertiesService: { getScriptProperties: () => ({
      getProperty: (k) => (k in W.props ? W.props[k] : null),
      setProperty: (k, v) => { W.props[k] = String(v); },
      deleteProperty: (k) => { delete W.props[k]; },
    }) },
    CacheService: { getScriptCache: () => ({
      get: (k) => (W.cache.has(k) ? W.cache.get(k) : null),
      put: (k, v) => { W.cache.set(k, v); }, remove: (k) => { W.cache.delete(k); },
    }) },
    LockService: { getScriptLock: () => ({ waitLock: () => {}, releaseLock: () => {} }) },
    ScriptApp: {
      getOAuthToken: () => 'script-token', getProjectTriggers: () => W.triggers.slice(),
      deleteTrigger: (t) => { W.triggers = W.triggers.filter(x => x !== t); },
      newTrigger: triggerBuilder, WeekDay: { FRIDAY: 'FRIDAY' },
    },
    HtmlService: { createHtmlOutput: (s) => ({ html: s }) },
    ContentService: { createTextOutput: (s) => ({ content: s, setMimeType() { return this; } }), MimeType: { JSON: 'json' } },
    Utilities: {
      getUuid: () => crypto.randomUUID(),
      formatDate: (d, tz, fmt) => d.toISOString().slice(0, 16),
      sleep: () => {},
    },
    UrlFetchApp,
  };
  vm.createContext(ctx);
  const dir = path.join(__dirname, '..');
  const files = ['Config.gs', 'Util.gs', 'Api.gs', 'State.gs', 'Catalog.gs', 'Jobs.gs', 'Bot.gs', 'Main.gs'];
  let src = files.map(f => fs.readFileSync(path.join(dir, f), 'utf8')).join('\n;\n');
  // Expose top-level const declarations to the test.
  src += '\n;this.CFG = CFG;';
  vm.runInContext(src, ctx, { filename: 'apps_script_bundle.js' });
  W.ctx = ctx;
  return W;
}

module.exports = { makeWorld };
