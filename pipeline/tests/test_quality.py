"""Honest results: nothing missing is hidden, and an incomplete analysis is never called complete."""
import copy

from rlt import brief, compare, report
from rlt.analyze import analyze_lesson
from rlt.quality import is_complete, problems
from rlt.transcribe import Segment, Transcript, transcribe
from rlt.config import Config
from rlt.media import AudioChunk

A, B, C = "1NkK22AfUEk4YFsNwRpgU4_jgDFGOwCGy", "1HGU7djcmdDkup4ySvnKk60X21XGnb54V", "1ZzQ8sTtLmPp0aBcDeFgHiJkLmNoPqRsT"


class AI:
    def __init__(self, reply, name="gemini"):
        self.reply, self.name, self.used, self.errors, self.prompt = reply, name, {}, [], ""

    def ask_json(self, system, prompt, images=None, validate=None):
        self.prompt = prompt
        return self.reply(prompt) if callable(self.reply) else copy.deepcopy(self.reply), self.name


def lesson(lid, person, **kw):
    return {"lesson_id": lid, "person": person, "title": "Orientation", "status": "full", "sources": ["gemini"],
            "timeline": [], "tasks": [], "topics": [], **kw}


def _missing(*ids):
    return {"missing_from_mine": [{"point": f"p{i}", "from_lesson": x, "start": "01:00", "end": "02:00"}
                                  for i, x in enumerate(ids)]}


def test_points_survive_bad_lesson_ids():
    typo = B[:-1] + "W"
    c = compare.compare(AI(_missing("LEC2", "lec3", B, typo, "garbage", "", A)), [lesson(A, "Mine")],
                        [lesson(B, "Beta"), lesson(C, "Gamma")])
    assert [m["from_lesson"] for m in c["missing_from_mine"]] == [B, C, B, B, "", "", ""]
    note = brief.compare_note(c, {})
    assert "7 نقطة" in note


def test_single_other_lesson_gets_the_unknown_points():
    c = compare.compare(AI(_missing("garbage")), [lesson(A, "Mine")], [lesson(B, "Beta")])
    assert c["missing_from_mine"][0]["from_lesson"] == B


def test_ai_sees_short_names_and_he_never_sees_ids():
    reply = {"missing_from_mine": ["LEC2 شرح CTE"], "verdict": {"fuller": "LEC2", "clearer": "zzz", "why": "LEC2 أوضح"},
             "tracks": [{"track": "SQL", "lessons": ["LEC1", "nope"], "summary": "LEC1"}], "watch_list": [{"lesson": "??", "why": "x"}],
             "tasks": {"required": [{"text": "t", "lesson": "bad"}], "practice": [{"text": "u", "lesson": "bad"}]}}
    ai = AI(reply)
    a, b = lesson(A, "Mine"), lesson(B, "Beta")
    c = compare.compare(ai, [a], [b])
    assert A not in ai.prompt and B not in ai.prompt
    assert c["verdict"] == {"fuller": B, "clearer": "", "why": "Beta – Orientation أوضح"}
    assert c["missing_from_mine"][0]["point"] == "Beta – Orientation شرح CTE"
    assert c["tracks"][0]["lessons"] == [A] and c["watch_list"] == []
    text = brief.compare_brief(c, {A: a, B: b})
    assert "LEC" not in text and A not in text and B not in text


def test_nothing_missing_is_not_claimed_when_an_analysis_is_incomplete(tmp_path):
    a, weak = lesson(A, "Mine"), lesson(B, "Beta", status="partial", audio_missing=[{"start": 0, "end": 600}])
    c = compare.compare(AI({"missing_from_mine": []}), [a], [weak])
    note = brief.compare_note(c, {A: a, B: weak})
    assert c["incomplete"] == [B] and "مش كامل" in note and "👌" not in note
    ok = compare.compare(AI({"missing_from_mine": []}), [a], [lesson(B, "Beta")])
    assert "👌" in brief.compare_note(ok, {})
    assert report.compare_pdf(c, {A: a, B: weak}, str(tmp_path / "c.pdf"))


def _analyze(tr, name="gemini"):
    reply = {"points": [{"start": "00:10", "end": "01:00", "title": "T"}],
             "topics": [{"name": "T", "start": "00:10", "end": "01:00"}], "summary": "s"}
    return analyze_lesson(AI(reply, name), {"lesson_id": A, "title": "t", "person": "p"}, tr, [], "", 1200, 600)


def test_missing_audio_or_weak_model_is_not_complete():
    segs = [Segment(1, 5, "كلام")]
    assert is_complete(_analyze(Transcript(segs, ["groq", "groq"])))
    gap = _analyze(Transcript(segs, ["groq", "none"], [(600.0, 1200.0)]))
    assert gap["status"] == "partial" and "10 دقيقة" in problems(gap)[0]
    weak = _analyze(Transcript(segs, ["groq", "groq"]), "ollama")
    assert weak["status"] == "partial" and not is_complete(weak)


def test_older_stored_analyses_are_judged_by_their_engines():
    assert not is_complete(lesson(A, "x", sources=["ollama"]))
    assert not is_complete(lesson(A, "x", asr_engines=["groq", "none"]))
    assert is_complete(lesson(A, "x", asr_engines=["groq", "local"]))


def test_transcribe_records_the_gap():
    cfg = Config()
    cfg.groq_key, cfg.asr_order = "", "groq"
    tr = transcribe(cfg, [AudioChunk(0, 0.0, 600.0, "nofile")])
    assert tr.missing == [(0.0, 600.0)] and tr.engines == ["none"]


def test_english_titles_keep_their_order():
    assert report.e("01-Orientation") == '<span class="ltr">01-Orientation</span>'
    assert report.e("2026") == "2026"
