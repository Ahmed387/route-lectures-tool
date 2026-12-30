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
