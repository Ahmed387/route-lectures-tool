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
    const children = driveList_(r.id);
    let lessonFolders = children.filter(function (f) { return f.mimeType === FOLDER_MIME_ && !isTasksFolder_(f.name); });
    const tasksFolders = children.filter(function (f) { return f.mimeType === FOLDER_MIME_ && isTasksFolder_(f.name); });
    if (r.single || (!lessonFolders.length && children.some(isVideo_))) {
      lessonFolders = [{ id: r.id, name: r.name, createdTime: '' , self: true }];
    }
    let taskFiles = [];
    tasksFolders.forEach(function (tf) { taskFiles = taskFiles.concat(driveList_(tf.id).filter(isDoc_)); });
    lessonFolders.forEach(function (lf) {
      const files = lf.self ? children : driveList_(lf.id);
      const vids = files.filter(isVideo_).sort(function (a, b) { return Number(b.size || 0) - Number(a.size || 0); });
      const docs = files.filter(isDoc_);
      // Task files whose name looks like this lesson go with it.
      taskFiles.forEach(function (t) {
        if (similarity_(t.name, lf.name) >= 0.4) docs.push(t);
      });
      updateLesson_(st, r.id, lf, vids[0] || null, docs, now);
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

function updateLesson_(st, engId, folder, video, docs, now) {
  let l = st.lessons[folder.id];
  if (!l) {
    l = st.lessons[folder.id] = { id: folder.id, eng: engId, title: folder.name, status: 'new', alerted: false,
      ready: false, seenSize: '', stableSince: '', topics: [], track: '' };
  }
  l.title = folder.name;
  l.eng = engId;
  l.docs = docs.map(function (d) { return { id: d.id, name: d.name, mimeType: d.mimeType }; });
  if (!video) { l.video = null; l.ready = false; return; }
  l.video = { id: video.id, name: video.name, size: video.size || '', md5: video.md5Checksum || '' };
  l.date = video.createdTime || folder.createdTime || l.date || '';
  if (l.seenSize !== String(video.size || '')) {
    l.seenSize = String(video.size || '');
    l.stableSince = now.toISOString();
    if (l.status !== 'new' && l.status !== 'queued') {
      // The video was replaced: allow a fresh analysis.
      l.status = 'new'; l.alerted = false;
    }
  }
  // Stable = Drive says the file hasn't changed for STABLE_MINUTES (old uploads are ready at once),
  // or we've seen the same size for that long (covers files whose modifiedTime is missing or odd).
  const stableFor = (now - new Date(l.stableSince)) / 60000;
  const untouchedFor = video.modifiedTime ? (now - new Date(video.modifiedTime)) / 60000 : 0;
  l.ready = !!(video.md5Checksum && Number(video.size || 0) > 0 &&
    (untouchedFor >= CFG.STABLE_MINUTES || stableFor >= CFG.STABLE_MINUTES));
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
  const text = lesson.title + ' ' + (lesson.topics || []).join(' ');
  let best = null, score = 0;
  engLessons_(st, otherEngId).forEach(function (o) {
    const s = similarity_(text, o.title + ' ' + (o.topics || []).join(' '));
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
