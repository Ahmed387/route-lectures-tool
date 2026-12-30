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
