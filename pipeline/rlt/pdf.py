"""PDF reports with correct Arabic shaping and right-to-left line wrapping."""
from __future__ import annotations

import os
import re
from typing import Any

from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, Image as RLImage, PageBreak, SimpleDocTemplate, Spacer

from .brief import label, mins, pending_note, role_name
from .quality import problems
from .parts import at, blocks, videos_list
from .util import fmt_ts, parse_ts

_AR = re.compile(r"[\u0600-\u06FF]")
FONT_DIRS = ["/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", os.path.dirname(__file__)]
_registered = False


def _fonts() -> None:
    global _registered
    if _registered:
        return
    for d in FONT_DIRS:
        reg, bold = os.path.join(d, "DejaVuSans.ttf"), os.path.join(d, "DejaVuSans-Bold.ttf")
        if os.path.exists(reg):
            pdfmetrics.registerFont(TTFont("Body", reg))
            pdfmetrics.registerFont(TTFont("BodyBold", bold if os.path.exists(bold) else reg))
            _registered = True
            return
    raise RuntimeError("DejaVu fonts not found (apt install fonts-dejavu-core)")


def _shape(s: str) -> str:
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(s), base_dir="R")


class Para(Flowable):
    """Paragraph that wraps on the logical text, then reorders each line for display."""

    def __init__(self, text: str, size: float = 10.5, bold: bool = False, color=(0, 0, 0), indent: float = 0,
                 space_after: float = 3, rtl: bool | None = None):
        super().__init__()
        self.text = " ".join(str(text or "").split())
        self.size, self.bold, self.color, self.indent, self.space_after = size, bold, color, indent, space_after
        self.font = "BodyBold" if bold else "Body"
        self.rtl = bool(_AR.search(self.text)) if rtl is None else rtl
        self.lines: list[str] = []

    def _width(self, s: str) -> float:
        import arabic_reshaper
        return pdfmetrics.stringWidth(arabic_reshaper.reshape(s) if self.rtl else s, self.font, self.size)

    def wrap(self, aw, ah):
        maxw = aw - self.indent
        self.lines = []
        cur = ""
        for word in self.text.split(" "):
            trial = f"{cur} {word}" if cur else word
            if self._width(trial) <= maxw or not cur:
                cur = trial
            else:
                self.lines.append(cur)
                cur = word
        if cur:
            self.lines.append(cur)
        self.lead = self.size * 1.55
        self.width = aw
        self.height = self.lead * len(self.lines) + self.space_after
        return aw, self.height

    def split(self, aw, ah):
        self.wrap(aw, ah)
        if self.height <= ah:
            return [self]
        n = max(1, int((ah - self.space_after) // self.lead))
        if n >= len(self.lines) or ah < self.lead:
            return []
        first = Para("", self.size, self.bold, self.color, self.indent, 0, self.rtl)
        first.text = " ".join(self.lines[:n])
        rest = Para("", self.size, self.bold, self.color, self.indent, self.space_after, self.rtl)
        rest.text = " ".join(self.lines[n:])
        first.rtl = rest.rtl = self.rtl
        return [first, rest]

    def draw(self):
        c = self.canv
        c.setFont(self.font, self.size)
        c.setFillColorRGB(*self.color)
        y = self.height - self.space_after - self.size
        for line in self.lines:
            if self.rtl:
                c.drawRightString(self.width - self.indent, y, _shape(line))
            else:
                c.drawString(self.indent, y, line)
            y -= self.lead


def H(text: str) -> Para:
    return Para(text, 15, True, (0.1, 0.2, 0.45), space_after=6, rtl=True)


def H2(text: str) -> Para:
    return Para(text, 12.5, True, (0.15, 0.15, 0.15), space_after=4, rtl=True)


def P(text: str, **kw) -> Para:
    return Para(text, **kw)


def B(text: str, level: int = 0) -> Para:
    return Para(("• " if level == 0 else "◦ ") + text, 10.5, indent=0 if level == 0 else 6 * mm, rtl=True)


def _img(path: str, maxw: float, maxh: float = 95 * mm) -> RLImage | None:
    try:
        with Image.open(path) as im:
            w, h = im.size
            if w > 1100:
                im = im.convert("RGB").resize((1100, int(h * 1100 / w)))
                small = path + ".pdf.jpg"
                im.save(small, "JPEG", quality=60)
                path, (w, h) = small, im.size
    except Exception:  # noqa: BLE001
        return None
    scale = min(maxw / w, maxh / h)
    return RLImage(path, width=w * scale, height=h * scale)


def _doc(path: str, title: str) -> SimpleDocTemplate:
    _fonts()
    return SimpleDocTemplate(path, pagesize=A4, title=title, rightMargin=16 * mm, leftMargin=16 * mm,
                             topMargin=15 * mm, bottomMargin=15 * mm)


def _footer(canvas, doc):
    canvas.setFont("Body", 8)
    canvas.setFillColorRGB(0.5, 0.5, 0.5)
    canvas.drawCentredString(A4[0] / 2, 8 * mm, str(doc.page))


def _designed():
    """The designed HTML/CSS layout (WeasyPrint); None if it isn't installed."""
    try:
        import weasyprint  # noqa: F401
        from . import report
        return report
    except Exception:  # noqa: BLE001
        return None


def lesson_pdf(a: dict[str, Any], shots: list[dict[str, Any]], path: str, max_shots: int = 60) -> str:
    """Full lecture: summary, timeline, tasks, then the whole transcript with screenshots in place."""
    r = _designed()
    if r:
        return r.lesson_pdf(a, shots, path, max_shots)
    doc = _doc(path, a.get("title", "lecture"))
    W = A4[0] - 32 * mm
    s: list[Any] = []
    dur = int(a.get("duration_sec", 0) // 60)
    s += [H(f"المحاضرة: {a.get('title', '')}"), H2(f"{role_name(a)}: {a.get('person', '')}"),
          P(f"{a.get('date', '')[:10]} | "
            f"{dur} دقيقة | {a.get('track', '')}", color=(0.35, 0.35, 0.35))]
    if problems(a):
        s.append(P("تنبيه: " + "، و".join(problems(a)) + "، فممكن يكون أقل دقة.", color=(0.7, 0.3, 0)))
    s += [B(x) for x in videos_list(a)]
    if a.get("summary"):
        s += [Spacer(1, 4), H2("الخلاصة"), P(a["summary"])]
    if a.get("key_takeaways"):
        s += [H2("أهم الحاجات")] + [B(x) for x in a["key_takeaways"]]
    s += [Spacer(1, 4), H2("الخط الزمني")]
    for p in a.get("timeline", []):
        s.append(B(f"{mins(p['start'], p['end'], a)}: {p['title']}"))
        s += [B(x, 1) for x in p.get("subpoints", [])]
    if a.get("tasks"):
        s += [Spacer(1, 4), H2("التاسكات")]
        s += [B(t["text"] + (f" (التسليم: {t['deadline']})" if t.get("deadline") else "") +
                (f" — عند {at(a, t['time'])}" if t.get("time") else "")) for t in a["tasks"]]
    if a.get("screen_only"):
        s += [Spacer(1, 4), H2("اتعرض على الشاشة ومتشرحش بالكلام")]
        s += [B(f"{at(a, x.get('time', 0))}: {x['text']}") for x in a["screen_only"]]
    if a.get("said_only"):
        s += [Spacer(1, 4), H2("اتشرح بالكلام بس")]
        s += [B(f"{at(a, x.get('time', 0))}: {x['text']}") for x in a["said_only"]]
    if a.get("terms"):
        s += [Spacer(1, 4), H2("مصطلحات")]
        s += [B(f"{t['term']}" + (f": {t['meaning']}" if t.get("meaning") else "")) for t in a["terms"]]

    # Full transcript, in 2-minute blocks, with the screenshots where they happened.
    s += [PageBreak(), H("المحاضرة بالكامل (كلام + لقطات شاشة)")]
    if len(shots) > max_shots:
        step = len(shots) / max_shots
        shots = [shots[int(i * step)] for i in range(max_shots)]
    shots = sorted(shots, key=lambda x: x["t"])
    segs = a.get("transcript", [])
    total = max([x["end"] for x in segs] + [x["t"] for x in shots] + [a.get("duration_sec", 0)])
    si = 0
    for t, t_end in blocks(a, total, 120.0):
        text = " ".join(x["text"] for x in segs if t <= x["start"] < t_end)
        here = []
        while si < len(shots) and shots[si]["t"] < t_end:
            here.append(shots[si])
            si += 1
        if text or here:
            s.append(Para(f"[{mins(t, t_end, a) if a.get('parts') else fmt_ts(t) + '-' + fmt_ts(min(total, t_end))}]", 9.5, True, (0.1, 0.35, 0.6)))
            if text:
                s.append(P(text))
            for sh in here:
                im = _img(sh["path"], W)
                if im:
                    s += [Spacer(1, 3), im, Para(f"لقطة {at(a, sh['t'])}", 8.5, color=(0.4, 0.4, 0.4))]
    doc.build(s, onFirstPage=_footer, onLaterPages=_footer)
    return path


def compare_pdf(c: dict[str, Any], lessons: dict[str, dict[str, Any]], path: str) -> str:
    r = _designed()
    if r:
        return r.compare_pdf(c, lessons, path)
    def lab(lid):
        return label(lessons[lid]) if lid in lessons else "محاضرة مش محددة"
    doc = _doc(path, "comparison")
    s: list[Any] = [H("مقارنة: " + (c.get("topic") or "المحاضرات المختارة")),
                    P("محاضرك: " + "، ".join(lab(x) for x in c.get("baseline", []))),
                    P("قصاده: " + "، ".join(lab(x) for x in c.get("others", [])))]
    if c.get("source") == "extractive":
        s.append(P("تنبيه: المقارنة دي اتعملت من غير ذكاء اصطناعي، فهي تقريبية.", color=(0.7, 0.3, 0)))
    if pending_note(c):
        s.append(P("تنبيه: " + pending_note(c), color=(0.7, 0.3, 0)))
    if not c.get("same_track", True):
        s += [Spacer(1, 4), H2("مسارات مختلفة (كل مسار لوحده)")]
        for t in c.get("tracks", []):
            s.append(B(f"{t.get('track')}: " + "، ".join(lab(x) for x in t.get("lessons", [])) +
                       (f" — {t['summary']}" if t.get("summary") else "")))
    s += [Spacer(1, 4), H2("اللي محاضرك مقالوش والباقيين قالوه")]
    for m in c.get("missing_from_mine", []) or [
            {"point": "ملقتش حاجة ناقصة في اللي اتحلل" if c.get("incomplete") or c.get("pending") else "مفيش حاجة مهمة ناقصة", "from_lesson": ""}]:
        extra = f" — {lab(m['from_lesson'])}، {mins(m.get('start', '0'), m.get('end', '0'), lessons.get(m['from_lesson']))}" if m.get("from_lesson") else ""
        if m.get("also"):
            extra += "، وقالها كمان: " + "، ".join(lab(x) for x in m["also"])
        s.append(B(f"{m.get('point')}{extra}"))
    for key, title in (("only_in_mine", "محاضرك شرحه وهما لأ"),):
        if c.get(key):
            s += [Spacer(1, 4), H2(title)] + [B(f"{m.get('point')} ({mins(m.get('start', '0'), m.get('end', '0'), lessons.get(m.get('lesson')))})")
                                              for m in c[key]]
    if c.get("explained_differently"):
        s += [Spacer(1, 4), H2("اتشرح بطريقة مختلفة")]
        s += [B(f"{m.get('point')}: {m.get('difference')}") for m in c["explained_differently"]]
    tasks = c.get("tasks", {})
    s += [Spacer(1, 4), H2("التاسكات المطلوبة منك")]
    s += [B(t.get("text", "")) for t in tasks.get("required", [])] or [B("مفيش")]
    if tasks.get("practice"):
        s += [H2("تاسكات للتدريب من الباقيين")]
        s += [B(f"{t.get('text')} — {lab(t.get('lesson'))}" + (" (مختلف عن المطلوب منك)" if t.get("differs") else ""))
              for t in tasks["practice"]]
    v = c.get("verdict") or {}
    if v:
        s += [Spacer(1, 4), H2("الحكم")]
        if v.get("fuller"):
            s.append(B("الأشمل: " + lab(v["fuller"])))
        if v.get("clearer"):
            s.append(B("الأبسط والأوضح: " + lab(v["clearer"])))
        if v.get("why"):
            s.append(B("ليه: " + v["why"]))
    if c.get("watch_list"):
        s += [Spacer(1, 4), H2("اتفرج على دول")]
        s += [B(f"{lab(w.get('lesson'))}، {mins(w.get('start', '0'), w.get('end', '0'), lessons.get(w.get('lesson')))}: {w.get('why')}")
              for w in c["watch_list"]]
    # Each lesson's timeline side by side (one after another) for reference.
    for lid in c.get("baseline", []) + c.get("others", []):
        a = lessons.get(lid)
        if not a:
            continue
        s += [Spacer(1, 6), H2("الخط الزمني: " + label(a))]
        for p in a.get("timeline", []):
            s.append(B(f"{mins(p['start'], p['end'], a)}: {p['title']}"))
    doc.build(s, onFirstPage=_footer, onLaterPages=_footer)
    return path


def export_pdf(analyses: list[dict[str, Any]], glossary: list[dict[str, Any]], path: str) -> str:
    r = _designed()
    if r:
        return r.export_pdf(analyses, glossary, path)
    doc = _doc(path, "export")
    s: list[Any] = [H("أرشيف محاضرات الدبلومة"), P(f"عدد المحاضرات: {len(analyses)}")]
    for a in sorted(analyses, key=lambda x: (x.get("person", ""), x.get("date", ""))):
        s += [Spacer(1, 6), H2(label(a)), P(a.get("summary", ""))]
        for p in a.get("timeline", []):
            s.append(B(f"{mins(p['start'], p['end'], a)}: {p['title']}"))
        for t in a.get("tasks", []):
            s.append(B("تاسك: " + t["text"]))
    if glossary:
        s += [PageBreak(), H("قاموس المصطلحات")]
        s += [B(f"{g['term']}: {g.get('meaning', '')}") for g in glossary]
    doc.build(s, onFirstPage=_footer, onLaterPages=_footer)
    return path


def map_pdf(m: dict[str, Any], path: str) -> str:
    """Who teaches what (one section per engineer)."""
    r = _designed()
    if r:
        return r.map_pdf(m, path)
    doc = _doc(path, "map")
    s: list[Any] = [H("مين بيشرح إيه")]
    for x in m.get("engineers", []):
        s += [Spacer(1, 6), H2(f"{x.get('name', '')} ({x.get('role') or '-'})")]
        for l in x.get("lessons", []):
            s.append(B(f"{l.get('date', '')} {l.get('title', '')}: {'، '.join((l.get('topics') or [])[:5])}"))
    doc.build(s, onFirstPage=_footer, onLaterPages=_footer)
    return path
