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
