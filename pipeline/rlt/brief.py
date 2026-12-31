"""Telegram text briefs (HTML)."""
from __future__ import annotations

import re
from typing import Any

from .parts import at, split, split_range, videos_list
from .quality import problems
from .telegram import esc
from .util import fmt_ts, parse_ts

ROLE = {"lecturer": "محاضر", "mentor": "منتور"}
def pending_note(c: dict[str, Any]) -> str:
    names = [x for x in c.get("pending") or [] if x]
    return f"لسه ما اتقارنش بـ: {'، '.join(names)}. هيتضافوا للملف ده لوحدهم أول ما محاضراتهم تتحلل." if names else ""


INCOMPLETE = "فيه محاضرة في المقارنة تحليلها مش كامل، فممكن يكون فيه نقط ناقصة مش ظاهرة هنا."


def status_line(a: dict[str, Any]) -> str:
    p = problems(a)
    return "⚠️ " + "، و".join(p) if p else "✅ تحليل كامل"


def mins(a: str, b: str, lesson: dict[str, Any] | None = None) -> str:
    """Minute range. ASCII '-' keeps the numbers in order inside right-to-left text.

    For a lesson recorded in several videos the times are inside the named video.
    """
    (n1, t1), (n2, t2) = split_range(lesson, a, b)
    if n1:
        return f"فيديو {n1}، {t1}-{t2}" if n1 == n2 else f"من فيديو {n1} عند {t1} لفيديو {n2} عند {t2}"
    sa, sb = parse_ts(a), parse_ts(b)
    if sb - sa < 120:
        return f"{fmt_ts(sa)}-{fmt_ts(sb)}"
    return f"د {int(sa // 60)}-{int(round(sb / 60))}"


def minute(a: dict[str, Any], t: Any) -> str:
    return at(a, t) if split(a, t)[0] else f"د {int(parse_ts(t) // 60)}"


def label(a: dict[str, Any]) -> str:
    return f"{a.get('person', '')} – {a.get('title', '')}"


def role_name(a: dict[str, Any]) -> str:
    return "المنتور" if a.get("role") == "mentor" else "المحاضر"


def safe_name(text: str) -> str:
    """A PDF file name people can read; no characters that phones or Windows refuse."""
    clean = " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", text).split()).strip(" .-")
    return (clean.encode()[:200].decode(errors="ignore").strip() or "lecture") + ".pdf"


def file_name(a: dict[str, Any]) -> str:
    return safe_name(f"{a.get('person') or ''} - {a.get('title') or ''}")


def caption(a: dict[str, Any]) -> str:
    return f"📘 المحاضرة: {a.get('title') or ''}\n👤 {role_name(a)}: {a.get('person') or ''}"


def lesson_brief(a: dict[str, Any]) -> str:
    dur = a.get("duration_sec", 0)
    h, m = divmod(int(dur // 60), 60)
    L = [f"📘 <b>{esc(a.get('title'))}</b>",
         f"👤 {esc(a.get('person'))} ({ROLE.get(a.get('role'), a.get('role', ''))}) | ⏱ {h}:{m:02d} | {esc(a.get('track'))}",
         status_line(a), ""]
    if videos_list(a):
        L += ["<b>المحاضرة متسجلة في كذا فيديو</b>"] + [f"• {esc(x)}" for x in videos_list(a)] + [""]
    if a.get("summary"):
        L += ["<b>الخلاصة</b>", esc(a["summary"]), ""]
    L.append("<b>الخط الزمني (اتفرج على إيه وفين)</b>")
    for p in a.get("timeline", []):
        star = "⭐ " if p.get("importance") == "high" else ""
        L.append(f"• <b>{mins(p['start'], p['end'], a)}</b>: {star}{esc(p['title'])}")
        for s in p.get("subpoints", [])[:4]:
            L.append(f"   ◦ {esc(s)}")
    if a.get("tasks"):
        L += ["", "<b>📝 التاسكات</b>"]
        for t in a["tasks"]:
            dl = f" (التسليم: {esc(t['deadline'])})" if t.get("deadline") else ""
            L.append(f"• {esc(t['text'])}{dl} — {minute(a, t.get('time', 0))}")
    if a.get("screen_only"):
        L += ["", "<b>👀 اتعرض على الشاشة ومتشرحش بالكلام</b>"]
        L += [f"• {minute(a, x.get('time', 0))}: {esc(x['text'])}" for x in a["screen_only"][:8]]
    if a.get("said_only"):
        L += ["", "<b>🎧 اتشرح بالكلام بس (مفيش حاجة على الشاشة)</b>"]
        L += [f"• {minute(a, x.get('time', 0))}: {esc(x['text'])}" for x in a["said_only"][:8]]
    if a.get("terms"):
        L += ["", "<b>📚 مصطلحات</b>"]
        L += [f"• <code>{esc(t['term'])}</code> {('— ' + esc(t['meaning'])) if t.get('meaning') else ''}"
              for t in a["terms"][:12]]
    return "\n".join(L)


def compare_brief(c: dict[str, Any], lessons: dict[str, dict[str, Any]]) -> str:
    who = c.get("baseline_who") or "محاضرك"
    def lab(lid: str) -> str:
        a = lessons.get(lid)
        return esc(label(a)) if a else "محاضرة مش محددة"
    topic = c.get("topic") or "المحاضرات المختارة"
    L = [f"⚖️ <b>مقارنة: {esc(topic)}</b>",
         ("محاضرك" if who == "محاضرك" else "الأساسية") + ": " + "، ".join(lab(x) for x in c.get("baseline", [])),
         "قصاده: " + "، ".join(lab(x) for x in c.get("others", [])), ""]
    if c.get("source") == "extractive":
        L += ["⚠️ المقارنة دي اتعملت من غير ذكاء اصطناعي، فهي تقريبية.", ""]
    if not c.get("same_track", True):
        L += ["ℹ️ <b>المحاضرات دي بتشرح مسارات مختلفة</b>، فكل مسار متلخص لوحده:"]
        for t in c.get("tracks", []):
            L.append(f"• <b>{esc(t.get('track'))}</b>: {', '.join(lab(x) for x in t.get('lessons', []))}"
                     + (f" — {esc(t['summary'])}" if t.get("summary") else ""))
        L.append("")
    L.append(f"<b>❗ اللي {esc(who)} مقالوش والباقيين قالوه</b>")
    if c.get("missing_from_mine"):
        for m in c["missing_from_mine"]:
            star = "⭐ " if m.get("importance") == "high" else ""
            L.append(f"• {star}{esc(m.get('point'))}\n   ↳ {lab(m.get('from_lesson'))}، {mins(m.get('start', '0'), m.get('end', '0'), lessons.get(m.get('from_lesson')))}")
    else:
        L.append("• ملقتش حاجة ناقصة في اللي اتحلل" if c.get("incomplete") else "• مفيش حاجة مهمة ناقصة 👌")
    if c.get("only_in_mine"):
        L += ["", f"<b>➕ {esc(who)} شرحه وهما لأ</b>"]
        L += [f"• {esc(m.get('point'))}" for m in c["only_in_mine"][:8]]
    if c.get("explained_differently"):
        L += ["", "<b>🔀 اتشرح بطريقة مختلفة</b>"]
        L += [f"• {esc(m.get('point'))}: {esc(m.get('difference'))}" for m in c["explained_differently"][:8]]
    tasks = c.get("tasks", {})
    if tasks.get("required") or tasks.get("practice"):
        L += ["", "<b>📝 التاسكات المطلوبة منك (من محاضرك)</b>"]
        L += [f"• {esc(t.get('text'))}" + (f" (التسليم: {esc(t['deadline'])})" if t.get("deadline") else "")
              for t in tasks.get("required", [])] or ["• مفيش"]
        if tasks.get("practice"):
            L += ["<b>🏋️ للتدريب بس (من الباقيين)</b>"]
            for t in tasks["practice"]:
                flag = " ⚠️ مختلف عن المطلوب منك" if t.get("differs") else ""
                L.append(f"• {esc(t.get('text'))} — {lab(t.get('lesson'))}{flag}")
    v = c.get("verdict") or {}
    if v:
        L += ["", "<b>🏁 الحكم</b>"]
        if v.get("fuller"):
            L.append(f"• الأشمل: {lab(v['fuller'])}")
        if v.get("clearer"):
            L.append(f"• الأبسط والأوضح: {lab(v['clearer'])}")
        if v.get("why"):
            L.append(f"• ليه: {esc(v['why'])}")
    if c.get("watch_list"):
        L += ["", "<b>▶️ اتفرج على دول</b>"]
        L += [f"• {lab(w.get('lesson'))}، {mins(w.get('start', '0'), w.get('end', '0'), lessons.get(w.get('lesson')))}: {esc(w.get('why'))}"
              for w in c["watch_list"][:8]]
    return "\n".join(L)


def lesson_note(a: dict[str, Any]) -> str:
    """Short Telegram line that goes with the lecture PDF (the PDF holds the whole brief)."""
    dur = a.get("duration_sec", 0)
    h, m = divmod(int(dur // 60), 60)
    L = [f"📘 المحاضرة: <b>{esc(a.get('title'))}</b>",
         f"👤 {role_name(a)}: <b>{esc(a.get('person'))}</b>",
         f"⏱ {h}:{m:02d}"
         + (f" | {esc(a.get('track'))}" if a.get("track") else "")]
    if problems(a):
        L.append(status_line(a))
    n_tasks = len(a.get("tasks") or [])
    L.append("البريف كامل بالشرح المبسط والخط الزمني في الـ PDF 👇"
             + (f"\n📝 فيه {n_tasks} تاسك مطلوب." if n_tasks else ""))
    return "\n".join(L)


def compare_note(c: dict[str, Any], lessons: dict[str, dict[str, Any]]) -> str:
    who = c.get("baseline_who") or "محاضرك"
    topic = c.get("topic") or "المحاضرات المختارة"
    miss = len(c.get("missing_from_mine") or [])
    def labs(ids: Any) -> str:
        return "، ".join(esc(label(lessons[x])) for x in ids or [] if x in lessons)

    L = [f"⚖️ <b>مقارنة: {esc(topic)}</b>",
         f"👤 {'محاضرك' if who == 'محاضرك' else 'الأساسية'}: {labs(c.get('baseline'))}",
         f"🆚 قصاده: {labs(c.get('others'))}",
         ("❗ فيه " + str(miss) + f" نقطة {esc(who)} مقالهاش") if miss
         else "ملقتش حاجة ناقصة في اللي اتحلل" if c.get("incomplete") else f"👌 مفيش حاجة مهمة ناقصة عند {esc(who)}"]
    if c.get("incomplete"):
        L.append("⚠️ " + INCOMPLETE)
    if c.get("source") == "extractive":
        L.append("⚠️ المقارنة دي اتعملت من غير ذكاء اصطناعي، فهي تقريبية.")
    L.append("التفاصيل كلها في الـ PDF 👇")
    return "\n".join(L)


def map_note(m: dict[str, Any]) -> str:
    engs = m.get("engineers", [])
    n = sum(len(x.get("lessons", [])) for x in engs)
    return f"🗺 <b>مين بيشرح إيه</b>: {len(engs)} مهندس و{n} محاضرة. التفاصيل في الـ PDF."
