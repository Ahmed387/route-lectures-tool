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
