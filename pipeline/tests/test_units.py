import json
import os

import pytest

from rlt import brief, compare, llm, pdf, telegram, textutil, util
from rlt.config import Config


def test_parse_and_format_times():
    assert util.parse_ts("01:15") == 75
    assert util.parse_ts("1:02:03") == 3723
    assert util.parse_ts("12m") == 720
    assert util.parse_ts(90) == 90
    assert util.fmt_ts(75) == "01:15"
    assert util.fmt_ts(3723) == "1:02:03"


def test_extract_json_from_messy_reply():
    assert util.extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert util.extract_json('Sure! here: {"a": {"b": "x}y"}} thanks') == {"a": {"b": "x}y"}}
    with pytest.raises(ValueError):
        util.extract_json("no json here")


def test_arabic_normalization_and_similarity():
    assert textutil.tokens("الإحصاء في VLOOKUP") == ["احصاء", "vlookup"]
    assert textutil.cosine("pivot table in excel", "Excel pivot tables") > 0.3
    i, s = textutil.best_match("Orientation", ["Session 2 SQL", "Orientation Session", "Python"])
    assert i == 1 and s > 0.5


def test_telegram_split_keeps_all_text():
    text = "\n".join(f"سطر رقم {i} " + "x" * 50 for i in range(300))
    parts = telegram.split_message(text, 1000)
    assert all(len(p) <= 1000 for p in parts)
    assert "".join(p.replace("\n", "") for p in parts) == text.replace("\n", "")


class FakeProvider(llm.Provider):
    def __init__(self, name, behaviour):
        self.name = name
        self.behaviour = behaviour
        self.calls = 0

    def ask(self, system, prompt, images=None):
        self.calls += 1
        b = self.behaviour
        if isinstance(b, Exception):
            raise b
        return b


def test_chain_falls_back_and_skips_dead_providers():
    cfg = Config()
    cfg.llm_pause = 0
    cfg.quota_wait = 0
    a = FakeProvider("a", llm.ProviderError("a auth 401", fatal=True))
    b = FakeProvider("b", "not json at all")
    c = FakeProvider("c", '{"ok": true}')
    ch = llm.Chain(cfg, [a, b, c])
    assert ch.ask_json("s", "p") == ({"ok": True}, "c")
    assert ch.ask_json("s", "p") == ({"ok": True}, "c")
    assert a.calls == 1          # fatal: never tried again
    assert "a" in ch.dead


def test_chain_all_fail_raises():
    cfg = Config()
    cfg.llm_pause = 0
    cfg.quota_wait = 0
    ch = llm.Chain(cfg, [FakeProvider("a", llm.ProviderError("a quota 429"))])
    with pytest.raises(llm.AllFailed):
        ch.ask_json("s", "p")


def _lesson(lid, titles, tasks=(), track="Excel", person="Eng X"):
    return {"lesson_id": lid, "title": "Lookups", "person": person, "role": "lecturer", "track": track,
            "timeline": [{"start": f"0{i}:00", "end": f"0{i}:59", "title": t, "subpoints": [], "importance": "medium"}
                         for i, t in enumerate(titles)],
            "tasks": [{"text": t, "time": "", "deadline": ""} for t in tasks], "topics": [], "summary": ""}


def test_extractive_compare_finds_missing_and_flags_tasks():
    mine = _lesson("m", ["VLOOKUP exact match", "Lookup functions intro"], ["build price lookup sheet"])
    other = _lesson("o", ["VLOOKUP exact match", "XLOOKUP default value", "IFERROR wrapping"],
                    ["compare vlookup and xlookup"], person="Eng Y")
    c = compare.extractive_compare([mine], [other])
    missing = [m["point"] for m in c["missing_from_mine"]]
    assert "XLOOKUP default value" in missing and "IFERROR wrapping" in missing
    assert "VLOOKUP exact match" not in missing
    assert c["tasks"]["required"][0]["text"] == "build price lookup sheet"
    assert c["tasks"]["practice"][0]["differs"] is True


def test_different_tracks_are_reported_separately():
    a = _lesson("a", ["pivot tables"], track="Excel")
    b = _lesson("b", ["pandas dataframes"], track="Python")
    c = compare.extractive_compare([a], [b])
    assert c["same_track"] is False and len(c["tracks"]) == 2
    text = brief.compare_brief({**c, "baseline": ["a"], "others": ["b"], "topic": "x"}, {"a": a, "b": b})
    assert "مسارات مختلفة" in text


def test_pdf_with_arabic_renders(tmp_path):
    a = _lesson("m", ["شرح دالة VLOOKUP والمطابقة التامة " * 6])
    a.update({"summary": "المحاضرة دي شرحت دوال البحث في اكسل " * 10, "duration_sec": 600, "date": "2026-12-20",
              "transcript": [{"start": 0, "end": 5, "text": "النهارده هنشرح VLOOKUP " * 20}], "status": "full"})
    out = pdf.lesson_pdf(a, [], str(tmp_path / "x.pdf"))
    assert os.path.getsize(out) > 2000
    from pypdf import PdfReader
    assert len(PdfReader(out).pages) >= 2


def test_designed_pdf_keeps_formulas_and_short_note(tmp_path):
    from rlt import report
    assert "<code>=VLOOKUP(A2, T, 2, FALSE)</code>" in report.e("=VLOOKUP(A2, T, 2, FALSE) يعني")
    assert 'class="ltr">FALSE</span>' in report.e("اكتب FALSE هنا")
    a = {"title": "Lookups", "person": "Eng X", "role": "lecturer", "duration_sec": 3600, "status": "full",
         "summary": "ملخص بسيط", "timeline": [{"start": "00:00", "end": "05:00", "title": "مقدمة", "importance": "high"}],
         "topics": [{"name": "VLOOKUP", "start": "00:00", "end": "05:00", "explain": "شرح", "example": "=SUM(A1:A3)"}],
         "tasks": [{"text": "تاسك", "time": "04:00", "deadline": "السبت"}], "terms": [{"term": "Lookup", "meaning": "بحث"}]}
    out = pdf.lesson_pdf(a, [], str(tmp_path / "b.pdf"))
    assert os.path.getsize(out) > 5000
    note = brief.lesson_note(a)
    assert "PDF" in note and len(note) < 400


def test_lesson_pdf_says_which_lecture_and_lecturer_on_every_page(tmp_path):
    from pypdf import PdfReader
    a = _lesson("m", [f"Part {i}" for i in range(9)], person="Omar Rashed")
    a.update({"title": "Orientation", "duration_sec": 600, "status": "full", "date": "2026-12-20",
              "transcript": [{"start": i * 120, "end": i * 120 + 5, "text": "النهارده هنشرح " * 60} for i in range(9)]})
    pages = [p.extract_text() for p in PdfReader(pdf.lesson_pdf(a, [], str(tmp_path / "x.pdf"))).pages]
    assert len(pages) >= 3
    assert all("Omar Rashed" in t and "Orientation" in t for t in pages)


def test_file_name_is_readable_and_safe():
    a = {"person": "Eng Omar", "title": 'Lookups: "A/B" (C10 - Sat & Tues)'}
    assert brief.file_name(a) == "Eng Omar - Lookups A B (C10 - Sat & Tues).pdf"
    assert brief.file_name({"person": "م. نادر", "title": "الدوال"}) == "م. نادر - الدوال.pdf"
    assert brief.file_name({}) == "lecture.pdf"
    assert len(brief.file_name({"person": "x", "title": "ش" * 400}).encode()) <= 255


def test_messages_name_the_lecture_and_lecturer():
    a = _lesson("m", ["x"], person="Eng X")
    b = {**_lesson("o", ["y"], person="Eng Y"), "role": "mentor"}
    assert "المحاضرة: <b>Lookups</b>" in brief.lesson_note(a) and "المحاضر: <b>Eng X</b>" in brief.lesson_note(a)
    assert "المنتور: <b>Eng Y</b>" in brief.lesson_note(b)
    note = brief.compare_note({"baseline": ["m"], "others": ["o"]}, {"m": a, "o": b})
    assert "Eng X – Lookups" in note and "Eng Y – Lookups" in note
