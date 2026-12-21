// Serves the bot (Apps Script code, run in Node) over HTTP together with a fake Drive and
// a fake Telegram, so the real Python pipeline can run against the real bot code.
// Usage: node serve_world.js lecA.mp4 lecA.pdf lecB.mp4 lecB.pdf   -> prints {"port":...}
'use strict';
const http = require('http');
const fs = require('fs');
const { makeWorld } = require('./gas_mock');

const [vidA, pdfA, vidB, pdfB] = process.argv.slice(2);
const W = makeWorld();
const root = W.addFile('Materials_C10', W.FOLDER, null);
const engA = W.addFile('Eng Test Alpha', W.FOLDER, root);
const engB = W.addFile('Eng Test Beta', W.FOLDER, root);
const lesA = W.addFile('Excel Lookups', W.FOLDER, engA);
const lesB = W.addFile('Lookups and XLOOKUP', W.FOLDER, engB);
W.addFile('Lookups.mp4', 'video/mp4', lesA, { data: fs.readFileSync(vidA) });
W.addFile('Lookups.pdf', 'application/pdf', lesA, { data: fs.readFileSync(pdfA) });
W.addFile('Lookups.mp4', 'video/mp4', lesB, { data: fs.readFileSync(vidB) });
W.addFile('Lookups.pdf', 'application/pdf', lesB, { data: fs.readFileSync(pdfB) });
Object.assign(W.props, { TELEGRAM_BOT_TOKEN: '1:BOT', GITHUB_TOKEN: 'ghp_x', GITHUB_REPO: 'a/b',
  WEBAPP_URL: 'http://placeholder/exec' });
const OWNER = 4242;
let uid = 1;
const tgUpdate = (u) => W.ctx.doPost({ parameter: { k: W.props.TG_PATH_SECRET },
  postData: { contents: JSON.stringify(Object.assign({ update_id: uid++ }, u)) } });
W.ctx.setupAll();
tgUpdate({ message: { chat: { id: OWNER }, text: '/start ' + W.props.PAIR_CODE } });
for (const d of ['ml:' + engA, 'mm:none', 'rdone']) tgUpdate({ callback_query: { id: 'c', data: d, message: { message_id: 1, chat: { id: OWNER } } } });
W.clockOffset += 30 * 60000;
W.ctx.timerScan();

const pending = {};
function meta(f) {
  const m = { id: f.id, name: f.name, mimeType: f.mimeType, createdTime: f.createdTime, modifiedTime: f.modifiedTime, parents: f.parents };
  if (f.mimeType !== W.FOLDER) { m.size = String(f.data.length); m.md5Checksum = 'md5'; }
  return m;
}
function send(res, code, body, ctype, headers) {
  const buf = Buffer.isBuffer(body) ? body : Buffer.from(typeof body === 'string' ? body : JSON.stringify(body));
  res.writeHead(code, Object.assign({ 'Content-Type': ctype || 'application/json', 'Content-Length': buf.length }, headers || {}));
  res.end(buf);
}
function multipart(buf, ctype) {
  const boundary = Buffer.from('--' + ctype.split('boundary=')[1]);
  const parts = [];
  let i = buf.indexOf(boundary);
  while (i >= 0) {
    const j = buf.indexOf(boundary, i + boundary.length);
    if (j < 0) break;
    const part = buf.slice(i + boundary.length + 2, j - 2);
    const sep = part.indexOf('\r\n\r\n');
    parts.push({ head: part.slice(0, sep).toString(), data: part.slice(sep + 4) });
    i = j;
  }
  return parts;
}

const server = http.createServer((req, res) => {
  const chunks = [];
  req.on('data', (c) => chunks.push(c));
  req.on('end', () => {
    const raw = Buffer.concat(chunks);
    const url = new URL(req.url, 'http://x');
    const q = Object.fromEntries(url.searchParams);
    const p = url.pathname;
    try {
      if (p === '/exec' && req.method === 'POST') {
        const out = W.ctx.doPost({ parameter: {}, postData: { contents: raw.toString() } });
        const id = String(Math.random()).slice(2);
        pending[id] = out.content;
        return send(res, 302, '', 'text/html', { Location: '/exec/echo?id=' + id }); // like Apps Script
      }
      if (p === '/exec/echo') return send(res, 200, pending[q.id] || '{}');
      if (p === '/__secret') return send(res, 200, { secret: W.props.PIPELINE_SECRET });
      if (p === '/__press') { tgUpdate({ callback_query: { id: 'c', data: q.data, message: { message_id: 1, chat: { id: OWNER } } } }); return send(res, 200, { ok: true }); }
      if (p === '/__state') { W.cache.delete('state'); return send(res, 200, { state: W.ctx.loadState_(), github: W.github, tg: W.tg.map(t => ({ method: t.method, text: t.body && t.body.text, chat: t.body && t.body.chat_id, pdf: t.pdf })), sheets: W.sheets.slice(-1), files: Object.values(W.files).map(f => ({ id: f.id, name: f.name, parents: f.parents, size: f.data.length })) }); }
      const bot = p.match(/^\/bot([^/]+)\/(\w+)$/);
      if (bot) {
        if (bot[1] !== W.props.TELEGRAM_BOT_TOKEN) return send(res, 401, { ok: false });
        const ctype = req.headers['content-type'] || '';
        if (ctype.includes('multipart')) {
          const parts = multipart(raw, ctype);
          const file = parts.find(x => /filename=/.test(x.head));
          const chat = parts.find(x => /name="chat_id"/.test(x.head));
          W.tg.push({ method: bot[2], body: { chat_id: Number(chat.data.toString()) }, pdf: file.data.slice(0, 4).toString() === '%PDF', source: 'pipeline' });
        } else {
          const body = Object.fromEntries(new URLSearchParams(raw.toString()));
          body.chat_id = Number(body.chat_id);
          W.tg.push({ method: bot[2], body, source: 'pipeline' });
        }
        return send(res, 200, { ok: true, result: {} });
      }
      if ((req.headers.authorization || '') !== 'Bearer script-token') return send(res, 401, { error: 'auth' });
      if (p.startsWith('/upload/drive/v3/files')) {
        const parts = multipart(raw, req.headers['content-type']);
        const m = JSON.parse(parts[0].data.toString());
        const seg = p.split('/');
        if (seg.length === 6) { W.files[seg[5]].data = parts[1].data; return send(res, 200, { id: seg[5] }); }
        return send(res, 200, { id: W.addFile(m.name, m.mimeType, m.parents[0], { data: parts[1].data, byPipeline: true }) });
      }
      if (p === '/drive/v3/files') {
        let files = Object.values(W.files);
        let m = (q.q || '').match(/'([^']+)' in parents/);
        if (m) files = files.filter(f => f.parents.includes(m[1]));
        m = (q.q || '').match(/name='((?:[^'\\]|\\.)*)'/);
        if (m) files = files.filter(f => f.name === m[1].replace(/\\'/g, "'"));
        return send(res, 200, { files: files.map(meta) });
      }
      const seg = p.split('/');
      const f = W.files[seg[4]];
      if (!f) return send(res, 404, { error: 'nf' });
      if (seg[5] === 'export') return send(res, 200, f.data, 'application/pdf');
      if (q.alt === 'media') {
        const data = Buffer.isBuffer(f.data) ? f.data : Buffer.from(f.data);
        const r = req.headers.range;
        if (r) { const s = Number(r.split('=')[1].split('-')[0]); return send(res, 206, data.slice(s), 'application/octet-stream'); }
        return send(res, 200, data, 'application/octet-stream');
      }
      return send(res, 200, meta(f));
    } catch (e) {
      console.error(e);
      return send(res, 500, { error: String(e) });
    }
  });
});
server.listen(0, '127.0.0.1', () => {
  console.log(JSON.stringify({ port: server.address().port, owner: OWNER, lesA, lesB, engB }));
});
