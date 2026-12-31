"""Designed PDF reports (HTML + CSS rendered by WeasyPrint): right-to-left Arabic, colors, cards.

pdf.py calls these first and falls back to its plain reportlab layout if WeasyPrint is missing.
"""
from __future__ import annotations

import base64
import html
import io
import re
from typing import Any

from .brief import INCOMPLETE, label, pending_note, role_name
from .quality import problems
from .parts import blocks, split, split_range
from .util import fmt_ts

ROLE = {"lecturer": "محاضر", "mentor": "منتور"}
IMP = {"high": ("مهم جدًا", "hi"), "medium": ("مهم", "md"), "low": ("ثانوي", "lo")}
_LATIN_RUN = re.compile(r"([A-Za-z_=$#@<>{}\[\]()*/+\-.'\"!%&|\\0-9][A-Za-z0-9_=$#@<>{}\[\]()*/+\-.,:;'\"!%&|\\ ]*"
                        r"[A-Za-z0-9_)\]}\"'%?!])")

CSS = """
@font-face { font-family: 'Latin'; src: url('file:///usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'); unicode-range: U+0000-02AF, U+2000-206F, U+20A0-20CF; }
@font-face { font-family: 'Latin'; font-weight: bold; src: url('file:///usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'); unicode-range: U+0000-02AF, U+2000-206F, U+20A0-20CF; }
@page {
  size: A4; margin: 16mm 14mm 16mm 14mm;
  @bottom-center { content: counter(page); font: 8pt 'Noto Sans Arabic', 'DejaVu Sans'; color: #8a94a6; }
  @top-left { content: string(doctitle); font: 8pt 'Noto Sans Arabic', 'DejaVu Sans'; color: #64748b; }
  @top-right { content: string(docwho); font: bold 8pt 'Noto Sans Arabic', 'DejaVu Sans'; color: #1e3a8a; }
}
@page :first { @top-left { content: none; } @top-right { content: none; } }
html { direction: rtl; }
body { font-family: 'Latin', 'Noto Sans Arabic', 'Noto Naskh Arabic', 'DejaVu Sans', sans-serif; font-size: 10.6pt;
       line-height: 1.75; color: #1f2937; margin: 0; }
h1, h2, h3 { font-family: 'Latin', 'Noto Kufi Arabic', 'Noto Sans Arabic', 'DejaVu Sans', sans-serif; margin: 0; }
.doctitle { string-set: doctitle content(); }
.emo { font-family: 'Noto Color Emoji'; }
.fimg { height: 1.25em; vertical-align: middle; border-radius: 3px; }
.ltr, code, .t { direction: ltr; unicode-bidi: embed; display: inline-block; max-width: 100%; text-align: left; }
code { font-family: 'DejaVu Sans Mono', monospace; font-size: 9pt; background: #eef2ff; color: #3730a3;
       padding: 0 3px; border-radius: 3px; }
.t { font-family: 'DejaVu Sans', sans-serif; font-size: 8.6pt; font-weight: bold; white-space: nowrap; }

.cover { background: linear-gradient(135deg, #1e3a8a 0%, #2563eb 60%, #0ea5e9 100%); color: #fff;
         border-radius: 14px; padding: 16px 20px 14px; margin-bottom: 14px; }
.cover .kicker { font-size: 9pt; opacity: .85; letter-spacing: .3px; }
.cover .who { string-set: docwho content(); font-size: 14pt; font-weight: bold; margin: 0 0 9px; }
.cover .who .k { font-size: 10pt; font-weight: normal; opacity: .85; }
.cover h1 { font-size: 21pt; line-height: 1.45; margin: 2px 0 8px; }
.chips > span { display: inline-block; background: rgba(255,255,255,.18); border: 1px solid rgba(255,255,255,.35);
              border-radius: 20px; padding: 1px 10px; margin: 0 0 4px 6px; font-size: 9pt; }
.warn { background: #fff7ed; border: 1px solid #fdba74; color: #9a3412; border-radius: 8px; padding: 6px 10px;
        margin-bottom: 10px; font-size: 9.6pt; }

section { margin: 0 0 14px; }
h2 { font-size: 13.5pt; color: #1e3a8a; border-bottom: 2px solid #dbeafe; padding-bottom: 3px; margin-bottom: 8px; }
h2 .ic { display: inline-block; width: 22px; height: 22px; line-height: 22px; text-align: center; border-radius: 6px;
         background: #dbeafe; color: #1d4ed8; font-size: 10pt; margin-left: 6px; }

.summary { background: #eff6ff; border-right: 5px solid #2563eb; border-radius: 8px; padding: 9px 12px; font-size: 11.2pt; }

.take { counter-reset: tk; }
.take div { counter-increment: tk; position: relative; background: #f0fdf4; border: 1px solid #bbf7d0;
            border-radius: 8px; padding: 6px 38px 6px 10px; margin-bottom: 6px; break-inside: avoid; }
.take div::before { content: counter(tk); position: absolute; right: 9px; top: 7px; width: 20px; height: 20px;
                    line-height: 20px; text-align: center; border-radius: 50%; background: #16a34a; color: #fff;
                    font: bold 9pt 'DejaVu Sans'; }

table { width: 100%; border-collapse: collapse; font-size: 9.8pt; }
th { background: #1e3a8a; color: #fff; font-weight: bold; padding: 5px 8px; text-align: right; }
th:first-child { border-top-right-radius: 7px; } th:last-child { border-top-left-radius: 7px; }
td { padding: 5px 8px; border-bottom: 1px solid #e5e7eb; vertical-align: top; text-align: right; }
tr:nth-child(even) td { background: #f8fafc; }
tr { break-inside: avoid; }
.badge { display: inline-block; border-radius: 10px; padding: 0 8px; font-size: 8.4pt; font-weight: bold; white-space: nowrap; }
.badge.hi { background: #fee2e2; color: #b91c1c; } .badge.md { background: #fef3c7; color: #92400e; }
.badge.lo { background: #e5e7eb; color: #4b5563; }
.badge.ok { background: #dcfce7; color: #166534; }

.card { border: 1px solid #dbe3ef; border-radius: 10px; margin-bottom: 10px; break-inside: avoid; overflow: hidden; }
.card .hd { background: #f1f5f9; padding: 6px 12px; display: flex; justify-content: space-between; align-items: center; }
.card .hd h3 { font-size: 11.6pt; color: #0f172a; }
.card .time { background: #1d4ed8; color: #fff; border-radius: 12px; padding: 1px 9px; }
.card .bd { padding: 8px 12px; }
.card .lbl { font-weight: bold; color: #1d4ed8; }
.ex { background: #f5f3ff; border-right: 4px solid #7c3aed; border-radius: 6px; padding: 5px 10px; margin-top: 6px; }
.ex .lbl { color: #6d28d9; }
.tip { background: #fffbeb; border-right: 4px solid #f59e0b; border-radius: 6px; padding: 5px 10px; margin-top: 6px; }
.tip .lbl { color: #b45309; }
ul { margin: 4px 0 0; padding-right: 18px; } li { margin-bottom: 2px; }

.tasks div { background: #ecfdf5; border: 1px solid #6ee7b7; border-radius: 8px; padding: 6px 10px; margin-bottom: 6px;
             break-inside: avoid; }
.tasks .dl { color: #b91c1c; font-weight: bold; }
.muted { color: #6b7280; font-size: 9pt; }
.gap div { border-radius: 8px; padding: 5px 10px; margin-bottom: 5px; break-inside: avoid; }
.gap.screen div { background: #fdf4ff; border: 1px solid #f0abfc; }
.gap.said div { background: #f0f9ff; border: 1px solid #7dd3fc; }

.appendix h2 { color: #334155; border-color: #e2e8f0; }
.blk { break-inside: avoid-page; margin-bottom: 8px; }
.blk .t { color: #2563eb; }
.blk p { margin: 2px 0 4px; font-size: 9.6pt; color: #334155; }
.shot { text-align: center; margin: 4px 0 8px; }
.shot img { max-width: 100%; max-height: 92mm; border: 1px solid #cbd5e1; border-radius: 6px; }
.shot div { font-size: 8pt; color: #64748b; }

.verdict { display: flex; gap: 8px; }
.verdict div { flex: 1; background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 8px; padding: 6px 10px; }
.miss div { background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 6px 10px; margin-bottom: 6px;
            break-inside: avoid; }
"""


# ---------------------------------------------------------------- helpers

_FORMULA_START = re.compile(r"=\s*[A-Za-z][A-Za-z0-9_.]*\(")


def _balance(run: str) -> tuple[str, str]:
    """Drop closing brackets at the end of an English run that have no opener inside it."""
    tail = ""
    while run and run[-1] in ")]}" and run.count({")": "(", "]": "[", "}": "{"}[run[-1]]) < run.count(run[-1]):
        tail = run[-1] + tail
        run = run[:-1].rstrip()
    return run, tail


def _latin(text: str) -> str:
    def sub(m: re.Match) -> str:
        run, tail = _balance(m.group(1))
        if not run:
            return tail
        # A leading symbol (#N/A, $A$1, =SUM) can land on the wrong side in WeasyPrint's bidi; give it its own
        # box placed after the word, which the right-to-left line then shows on the word's left.
        lead = re.match(r"[#$=@]+", run)
        if lead and len(run) > lead.end():
            return f'<span class="ltr">{run[lead.end():]}</span><span class="ltr">{lead.group(0)}</span>' + tail
        return f'<span class="ltr">{run}</span>' + tail
    return _LATIN_RUN.sub(sub, text)


def _formula_img(text: str) -> str | None:
    """A formula with Arabic text inside (e.g. "مش موجود") drawn as a small picture, so its order stays right.

    WeasyPrint can't keep mixed-direction text inside one left-to-right box in order; Pillow's text layout can.
    """
    try:
        from PIL import Image, ImageDraw, ImageFont, features
        if not features.check("raqm"):
            return None
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 34)
        w = int(font.getlength(text, direction="ltr")) + 24
        im = Image.new("RGB", (w, 52), (238, 242, 255))
        ImageDraw.Draw(im).text((12, 6), text, font=font, fill=(55, 48, 163), direction="ltr")
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:  # noqa: BLE001
        return None


def e(s: Any) -> str:
    """Escape, and keep formulas and English runs left-to-right inside Arabic text."""
    raw = str(s or "")
    if not re.search(r"[\u0600-\u06FF]", raw):
        text = html.escape(raw, quote=False)
        if not re.search(r"[A-Za-z]", raw):
            return text
        # All-English text in a right-to-left page: "01-Orientation" would show as "Orientation-01".
        return f'<span class="ltr">{text}</span>' if len(raw) <= 80 else f"\u200e{text}\u200e"
    out, i = [], 0
    for m in _FORMULA_START.finditer(raw):
        if m.start() < i:
            continue
        depth, j = 0, m.start()
        while j < len(raw):
            if raw[j] == "(":
                depth += 1
            elif raw[j] == ")":
                depth -= 1
                if depth == 0:
                    j += 1
                    break
            j += 1
        out.append(_latin(html.escape(raw[i:m.start()], quote=False)))
        formula = raw[m.start():j]
        img = _formula_img(formula) if re.search(r"[\u0600-\u06FF]", formula) else None
        out.append(f'<img class="fimg" src="{img}">' if img else f"<code>{html.escape(formula, quote=False)}</code>")
        i = j
    out.append(_latin(html.escape(raw[i:], quote=False)))
    return "".join(out)


def rng(a: Any, b: Any, lesson: dict[str, Any] | None = None) -> str:
    (n1, t1), (n2, t2) = split_range(lesson, a, b)
    if n1 != n2:
        return (f'<span>{_vid(n1)}<span class="t">{t1}</span><br>'
                f'لحد {_vid(n2)}<span class="t">{t2}</span></span>')
    return f'<span>{_vid(n1)}<span class="t">{t1} - {t2}</span></span>'


def clock(t: Any, lesson: dict[str, Any] | None = None) -> str:
    n, ts = split(lesson, t)
    return f"{_vid(n)}<span class='t'>{ts}</span>"


def _vid(n: int) -> str:
    return f"<b class='vid'>فيديو {n}</b> " if n else ""


def badge(imp: str) -> str:
    label, cls = IMP.get(imp or "medium", IMP["medium"])
    return f'<span class="badge {cls}">{label}</span>'


def _img_data(path: str) -> str | None:
    try:
        from PIL import Image
        with Image.open(path) as im:
            im = im.convert("RGB")
            if im.width > 1100:
                im = im.resize((1100, int(im.height * 1100 / im.width)))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=62)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:  # noqa: BLE001
        return None


_ISO = re.compile(r'(<(span class="(?:ltr|t)"|code)[^>]*>)([^<]*)(</(?:span|code)>)', re.S)


def _isolate(body: str) -> str:
    """Wrap left-to-right islands in Unicode isolate marks: WeasyPrint ignores CSS unicode-bidi on inline text."""
    def fix(m: re.Match) -> str:
        inner = m.group(3)
        return m.group(1) + "\u200e" + inner + "\u200e" + m.group(4)
    return _ISO.sub(fix, body)


_EMOJI = re.compile("([\U0001F000-\U0001FAFF\u2600-\u27BF\u2B50\u23E9-\u23FF\u231A\u231B][\uFE0F]?)")


def _render(body: str, title: str, path: str) -> str:
    from weasyprint import HTML
    body = _EMOJI.sub(r'<span class="emo">\1</span>', _isolate(body))
    doc = (f'<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
           f"<style>{CSS}</style></head><body>{body}</body></html>")
    HTML(string=doc).write_pdf(path)
    return path


def _cover(kicker: str, title: str, chips: list[str], who: str = "") -> str:
    ch = "".join(f"<span>{c}</span>" for c in chips if c)
    return (f'<div class="cover"><div class="kicker">{e(kicker)}</div>'
            f'<h1 class="doctitle">{e(title)}</h1>{who}<div class="chips">{ch}</div></div>')


def _h2(icon: str, text: str) -> str:
    return f'<h2><span class="ic">{icon}</span>{e(text)}</h2>'


def _topic_cards(a: dict[str, Any]) -> str:
    """Prefer the merged topics (with simple explanations); fall back to the minute-by-minute points."""
    items = a.get("topics") or []
    if not any(t.get("explain") for t in items):
        items = [{"name": p.get("title"), **p} for p in a.get("timeline", [])]
    out = []
    for t in items:
        name = t.get("name") or t.get("title") or ""
        body = ""
        if t.get("explain"):
            body += f"<div>{e(t['explain'])}</div>"
        subs = t.get("subpoints") or []
        if subs:
            body += ("<div class='lbl' style='margin-top:4px'>اتفرج على:</div><ul>" +
                     "".join(f"<li>{e(x)}</li>" for x in subs[:6]) + "</ul>")
        if t.get("example"):
            body += f"<div class='ex'><span class='lbl'>مثال: </span>{e(t['example'])}</div>"
        if t.get("tip"):
            body += f"<div class='tip'><span class='lbl'>خلي بالك: </span>{e(t['tip'])}</div>"
        out.append(f"<div class='card'><div class='hd'><h3>{e(name)}</h3>{rng(t.get('start', 0), t.get('end', 0), a)}</div>"
                   f"<div class='bd'>{body or '<span class=muted>مفيش تفاصيل زيادة.</span>'}</div></div>")
    return "".join(out)


# ---------------------------------------------------------------- lesson

def lesson_html(a: dict[str, Any], shots: list[dict[str, Any]], max_shots: int = 60, appendix: bool = True) -> str:
    dur = int(a.get("duration_sec", 0) // 60)
    h, m = divmod(dur, 60)
    chips = [f"⏱ {h}:{m:02d} ساعة" if h else f"⏱ {m} دقيقة",
             f"📚 {e(a.get('track'))}" if a.get("track") else "",
             f"📅 <span class='ltr'>{e(str(a.get('date', ''))[:10])}</span>" if a.get("date") else ""]
    who = (f"<div class='who'><span class='k'>{role_name(a)}: </span>{e(a['person'])}</div>" if a.get("person") else "")
    s = [_cover("بريف محاضرة", a.get("title", ""), chips, who)]
    p = problems(a)
    if p:
        s.append(f"<div class='warn'>⚠️ {'، و'.join(p)}، فممكن يكون أقل دقة. تقدر تعيد التحليل من البوت.</div>")
    vids = a.get("parts") or []
    if len(vids) > 1:
        s.append(f"<section>{_h2('🎬', 'المحاضرة متسجلة في كذا فيديو')}" + "".join(
            f"<div>{_vid(i + 1)}<span class='t'>{fmt_ts(p['end'] - p['start'])}</span> "
            f"<span class='ltr'>{html.escape(p.get('name') or '')}</span></div>" for i, p in enumerate(vids)) + "</section>")
    if a.get("summary"):
        s.append(f"<section>{_h2('💡', 'المحاضرة دي باختصار')}<div class='summary'>{e(a['summary'])}</div></section>")
    if a.get("key_takeaways"):
        s.append(f"<section>{_h2('⭐', 'أهم حاجات تطلع بيها')}<div class='take'>" +
                 "".join(f"<div>{e(x)}</div>" for x in a["key_takeaways"][:7]) + "</div></section>")
    tl = a.get("timeline", [])
    if tl:
        rows = "".join(f"<tr><td>{rng(p['start'], p['end'], a)}</td><td>{e(p.get('title'))}</td><td>{badge(p.get('importance'))}</td></tr>"
                       for p in tl)
        s.append(f"<section>{_h2('🕒', 'الخط الزمني: اتفرج على إيه وفين')}<table><thead><tr><th style='width:22%'>الوقت</th>"
                 f"<th>الجزء</th><th style='width:15%'>الأهمية</th></tr></thead><tbody>{rows}</tbody></table></section>")
    cards = _topic_cards(a)
    if cards:
        s.append(f"<section>{_h2('📖', 'الشرح المبسط لكل جزء')}{cards}</section>")
    if a.get("tasks"):
        s.append(f"<section class='tasks'>{_h2('📝', 'التاسكات المطلوبة')}" +
                 "".join(f"<div>{e(t.get('text'))}"
                         + (f" <span class='dl'>• التسليم: {e(t['deadline'])}</span>" if t.get("deadline") else "")
                         + (f" <span class='muted'>(اتقال عند {clock(t['time'], a)})</span>" if t.get("time") else "")
                         + "</div>" for t in a["tasks"]) + "</section>")
    if a.get("screen_only"):
        s.append(f"<section class='gap screen'>{_h2('👀', 'اتعرض على الشاشة ومتشرحش بالكلام')}" +
                 "".join(f"<div>{clock(x.get('time', 0), a)} {e(x.get('text'))}</div>"
                         for x in a["screen_only"][:10]) + "</section>")
    if a.get("said_only"):
        s.append(f"<section class='gap said'>{_h2('🎧', 'اتشرح بالكلام بس (مفيش حاجة على الشاشة)')}" +
                 "".join(f"<div>{clock(x.get('time', 0), a)} {e(x.get('text'))}</div>"
                         for x in a["said_only"][:10]) + "</section>")
    if a.get("terms"):
        rows = "".join(f"<tr><td><code>{html.escape(str(t.get('term', '')))}</code></td><td>{e(t.get('meaning'))}</td></tr>"
                       for t in a["terms"])
        s.append(f"<section>{_h2('📚', 'المصطلحات ومعناها ببساطة')}<table><thead><tr><th style='width:30%'>المصطلح</th>"
                 f"<th>معناه</th></tr></thead><tbody>{rows}</tbody></table></section>")

    if appendix and (a.get("transcript") or shots):
        s.append("<div style='break-before: page'></div><section class='appendix'>" +
                 _h2('🎬', 'المحاضرة كاملة: الكلام ولقطات الشاشة') + _appendix(a, shots, max_shots) + "</section>")
    return "".join(s)


def _appendix(a: dict[str, Any], shots: list[dict[str, Any]], max_shots: int) -> str:
    if len(shots) > max_shots:
        step = len(shots) / max_shots
        shots = [shots[int(i * step)] for i in range(max_shots)]
    shots = sorted(shots, key=lambda x: x["t"])
    segs = a.get("transcript", [])
    total = max([x["end"] for x in segs] + [x["t"] for x in shots] + [a.get("duration_sec", 0)])
    out, si = [], 0
    for t, t_end in blocks(a, total, 120.0):
        text = " ".join(x["text"] for x in segs if t <= x["start"] < t_end)
        here = []
        while si < len(shots) and shots[si]["t"] < t_end:
            here.append(shots[si])
            si += 1
        if text or here:
            part = f"<div class='blk'>{rng(t, min(total, t_end), a)}"
            if text:
                part += f"<p>{e(text)}</p>"
            part += "</div>"
            for sh in here:
                src = _img_data(sh["path"])
                if src:
                    part += f"<div class='shot'><img src='{src}'><div>لقطة عند {clock(sh['t'], a)}</div></div>"
            out.append(part)
    return "".join(out)


def lesson_pdf(a: dict[str, Any], shots: list[dict[str, Any]], path: str, max_shots: int = 60) -> str:
    return _render(lesson_html(a, shots, max_shots), label(a), path)


# ---------------------------------------------------------------- comparison

def compare_pdf(c: dict[str, Any], lessons: dict[str, dict[str, Any]], path: str) -> str:
    who = c.get("baseline_who") or "محاضرك"
    def lab(lid: Any) -> str:
        x = lessons.get(lid)
        return e(f"{x.get('person', '')} – {x.get('title', '')}") if x else "محاضرة مش محددة"

    s = [_cover("مقارنة محاضرات", "مقارنة: " + (c.get("topic") or "المحاضرات المختارة"),
                [("محاضرك" if who == "محاضرك" else "الأساسية") + ": " + "، ".join(lab(x) for x in c.get("baseline", [])),
                 "قصاده: " + "، ".join(lab(x) for x in c.get("others", []))])]
    if c.get("source") == "extractive":
        s.append("<div class='warn'>⚠️ المقارنة دي اتعملت من غير ذكاء اصطناعي، فهي تقريبية.</div>")
    if c.get("incomplete"):
        s.append(f"<div class='warn'>⚠️ {INCOMPLETE}</div>")
    if pending_note(c):
        s.append(f"<div class='warn'>⏳ {e(pending_note(c))}</div>")
    v = c.get("verdict") or {}
    if any(v.values()):
        s.append(f"<section>{_h2('🏁', 'الخلاصة')}<div class='verdict'>"
                 + (f"<div><b>الأشمل</b><br>{lab(v['fuller'])}</div>" if v.get("fuller") else "")
                 + (f"<div><b>الأبسط والأوضح</b><br>{lab(v['clearer'])}</div>" if v.get("clearer") else "")
                 + "</div>" + (f"<div class='summary' style='margin-top:8px'>{e(v['why'])}</div>" if v.get("why") else "")
                 + "</section>")
    if not c.get("same_track", True):
        s.append(f"<section>{_h2('🔀', 'مسارات مختلفة (كل مسار لوحده)')}" +
                 "".join(f"<div class='card'><div class='hd'><h3>{e(t.get('track'))}</h3></div><div class='bd'>"
                         f"{'، '.join(lab(x) for x in t.get('lessons', []))}<br>{e(t.get('summary'))}</div></div>"
                         for t in c.get("tracks", [])) + "</section>")
    miss = c.get("missing_from_mine", [])
    s.append(f"<section class='miss'>{_h2('❗', f'اللي {who} مقالوش والباقيين قالوه')}" +
             ("".join(f"<div>{badge(m.get('importance'))} {e(m.get('point'))}"
                      + (f"<div class='muted'>{lab(m['from_lesson'])} • {rng(m.get('start', 0), m.get('end', 0), lessons.get(m['from_lesson']))}"
                         + ("<br>وقالها كمان: " + "، ".join(lab(x) for x in m["also"]) if m.get("also") else "") + "</div>"
                         if m.get("from_lesson") else "<div class='muted'>المحاضرة مش محددة</div>") + "</div>" for m in miss)
              or ("<div>ملقتش حاجة ناقصة في اللي اتحلل</div>" if c.get("incomplete") or c.get("pending")
                  else "<div>مفيش حاجة مهمة ناقصة 👌</div>")) + "</section>")
    if c.get("only_in_mine"):
        s.append(f"<section class='tasks'>{_h2('✅', f'{who} شرحه وهما لأ')}" +
                 "".join(f"<div>{e(m.get('point'))} {rng(m.get('start', 0), m.get('end', 0), lessons.get(m.get('lesson')))}</div>" for m in c["only_in_mine"])
                 + "</section>")
    if c.get("explained_differently"):
        rows = "".join(f"<tr><td>{e(m.get('point'))}</td><td>{e(m.get('difference'))}</td></tr>" for m in c["explained_differently"])
        s.append(f"<section>{_h2('🔍', 'اتشرح بطريقة مختلفة')}<table><thead><tr><th style='width:35%'>النقطة</th>"
                 f"<th>الفرق</th></tr></thead><tbody>{rows}</tbody></table></section>")
    tasks = c.get("tasks", {})
    s.append(f"<section class='tasks'>{_h2('📝', 'التاسكات المطلوبة منك')}" +
             ("".join(f"<div>{e(t.get('text'))}" + (f" <span class='dl'>• التسليم: {e(t['deadline'])}</span>" if t.get("deadline") else "")
                      + "</div>" for t in tasks.get("required", [])) or "<div>مفيش</div>") + "</section>")
    if tasks.get("practice"):
        s.append(f"<section class='gap said'>{_h2('🏋️', 'تاسكات للتدريب من الباقيين')}" +
                 "".join(f"<div>{e(t.get('text'))} <span class='muted'>— {lab(t.get('lesson'))}"
                         + (" (مختلف عن المطلوب منك)" if t.get("differs") else "") + "</span></div>"
                         for t in tasks["practice"]) + "</section>")
    if c.get("watch_list"):
        rows = "".join(f"<tr><td>{lab(w.get('lesson'))}</td><td>{rng(w.get('start', 0), w.get('end', 0), lessons.get(w.get('lesson')))}</td><td>{e(w.get('why'))}</td></tr>"
                       for w in c["watch_list"])
        s.append(f"<section>{_h2('🎯', 'اتفرج على دول')}<table><thead><tr><th>المحاضرة</th><th style='width:20%'>الوقت</th>"
                 f"<th>ليه</th></tr></thead><tbody>{rows}</tbody></table></section>")
    for lid in c.get("baseline", []) + c.get("others", []):
        a = lessons.get(lid)
        if not a or not a.get("timeline"):
            continue
        rows = "".join(f"<tr><td>{rng(p['start'], p['end'], a)}</td><td>{e(p.get('title'))}</td></tr>" for p in a["timeline"])
        s.append(f"<section>{_h2('🕒', 'الخط الزمني: ' + a.get('person', '') + ' – ' + a.get('title', ''))}"
                 f"<table><thead><tr><th style='width:22%'>الوقت</th><th>الجزء</th></tr></thead><tbody>{rows}</tbody></table></section>")
    return _render("".join(s), "comparison", path)


# ---------------------------------------------------------------- export

def export_pdf(analyses: list[dict[str, Any]], glossary: list[dict[str, Any]], path: str) -> str:
    s = [_cover("الأرشيف", "أرشيف محاضرات الدبلومة", [f"{len(analyses)} محاضرة", f"{len(glossary)} مصطلح"])]
    for a in sorted(analyses, key=lambda x: (x.get("person", ""), x.get("date", ""))):
        rows = "".join(f"<tr><td>{rng(p['start'], p['end'], a)}</td><td>{e(p.get('title'))}</td></tr>" for p in a.get("timeline", []))
        s.append(f"<section style='break-inside: avoid-page'>{_h2('📘', a.get('person', '') + ' – ' + a.get('title', ''))}"
                 + (f"<div class='summary'>{e(a.get('summary'))}</div>" if a.get("summary") else "")
                 + (f"<table style='margin-top:6px'><tbody>{rows}</tbody></table>" if rows else "")
                 + "".join(f"<div class='tasks'><div>📝 {e(t.get('text'))}</div></div>" for t in a.get("tasks", []))
                 + "</section>")
    if glossary:
        rows = "".join(f"<tr><td><code>{html.escape(str(g.get('term', '')))}</code></td><td>{e(g.get('meaning'))}</td></tr>" for g in glossary)
        s.append(f"<div style='break-before: page'></div><section>{_h2('📚', 'قاموس المصطلحات')}"
                 f"<table><thead><tr><th style='width:30%'>المصطلح</th><th>معناه</th></tr></thead><tbody>{rows}</tbody></table></section>")
    return _render("".join(s), "export", path)


# ---------------------------------------------------------------- who-teaches-what map

STATUS = {"analyzed": ("اتحللت", "ok"), "partial": ("تحليل جزئي", "md"), "queued": ("بتتحلل", "md"),
          "failed": ("فشلت", "hi"), "new": ("جديدة", "lo"), "uploading": ("لسه بتترفع", "lo")}


def map_pdf(m: dict[str, Any], path: str) -> str:
    """Who teaches what: one card per engineer, his lessons with date, status and main topics."""
    engs = m.get("engineers", [])
    lessons = sum(len(x.get("lessons", [])) for x in engs)
    done = sum(1 for x in engs for l in x.get("lessons", []) if l.get("status") in ("analyzed", "partial"))
    s = [_cover("الخريطة", "مين بيشرح إيه في الدبلومة",
                [f"{len(engs)} مهندس", f"{lessons} محاضرة", f"{done} اتحللت"])]
    mine = [x for x in engs if x.get("mine")]
    if mine:
        s.append("<div class='summary'>⭐ مرجعك: " + "، ".join(
            f"<b>{e(x.get('name'))}</b> ({ROLE.get(x.get('role'), 'لسه متحددش')})" for x in mine)
            + ". المقارنات بتتعمل على محاضراتهم.</div>")
    for x in sorted(engs, key=lambda x: (not x.get("mine"), x.get("role") != "lecturer", x.get("name", ""))):
        rows = []
        for l in x.get("lessons", []):
            st = l.get("status") if l.get("ready", True) else "uploading"
            label, cls = STATUS.get(st or "new", STATUS["new"])
            topics = "، ".join(e(t) for t in (l.get("topics") or [])[:5]) or "<span class='muted'>لسه مش معروفة</span>"
            track = f"<div class='muted'>{e(l.get('track'))}</div>" if l.get("track") else ""
            rows.append(f"<tr><td><span class='t'>{e(l.get('date', ''))}</span></td><td><b>{e(l.get('title'))}</b>{track}</td>"
                        f"<td><span class='badge {cls}'>{label}</span></td><td>{topics}</td></tr>")
        role = ROLE.get(x.get("role"), "لسه متحددش") + (" ⭐" if x.get("mine") else "")
        body = (f"<table><thead><tr><th style='width:13%'>التاريخ</th><th style='width:30%'>المحاضرة</th>"
                f"<th style='width:13%'>الحالة</th><th>أهم المواضيع</th></tr></thead><tbody>{''.join(rows)}</tbody></table>"
                if rows else "<div class='muted'>مفيش محاضرات فيها فيديو لسه.</div>")
        nm = x.get("name") or "?"
        nm = f"<span class='ltr'>{html.escape(nm)}</span>" if not re.search(r"[\u0600-\u06FF]", nm) else e(nm)
        s.append(f"<div class='card' style='break-inside:auto'><div class='hd'><h3>{nm}</h3>"
                 f"<span class='time'>{role} · {len(x.get('lessons', []))} محاضرة</span></div><div class='bd'>{body}</div></div>")
    s.append("<div class='muted'>✅ اتحللت · 🟡 تحليل جزئي · ⚙️ بتتحلل · 🆕 جديدة. "
             "اطلب بريف أي محاضرة من البوت، والتفاصيل الكاملة في شيت الخريطة في الدرايف.</div>")
    return _render("".join(s), "map", path)
