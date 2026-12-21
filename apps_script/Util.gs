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
