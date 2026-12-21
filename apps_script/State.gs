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
