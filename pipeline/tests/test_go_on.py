"""When the free limits run out: nothing good is lost, and the weak model never writes a comparison."""
import pytest

from rlt import analyze, media, pipeline, vision, watch
from rlt.config import Config
from rlt.llm import AllFailed, Chain
from rlt.transcribe import Segment, Transcript
from test_watch_retry import GOOD, FakeDrive


class Limited:
    """A good model that answers `left` times and is then out of its limit."""
    def __init__(self, left):
        self.left, self.used, self.errors, self.asked, self.strict = left, {"gemini": 1}, [], 0, False

    def ask_json(self, system, prompt, images=None, validate=None):
        self.asked += 1
        if self.left <= 0:
            raise AllFailed("429")
        self.left -= 1
        return {"points": [{"start": "00:10", "end": "01:00", "title": f"T{self.asked}"}],
                "topics": [{"name": "T", "start": "00:10", "end": "01:00"}], "summary": "s", "missing_from_mine": []}, "gemini"


@pytest.fixture
def go(monkeypatch, tmp_path):
    drive = FakeDrive({"l1": {**GOOD, "lesson_id": "l1", "person": "Ibrahim", "timeline": [], "videos": ["l1"]}})
    heard = []
    monkeypatch.setattr(pipeline, "Drive", lambda *a: drive)
    monkeypatch.setattr(pipeline, "_fetch_lesson_files", lambda dr, l, wd: ([str(tmp_path / "v")], []))
    monkeypatch.setattr(pipeline, "_merge_glossary", lambda *a: [])
    monkeypatch.setattr(media, "duration", lambda v: 1800.0)
    monkeypatch.setattr(media, "audio_chunks", lambda *a: [])
    monkeypatch.setattr(media, "has_video", lambda v: False)
    monkeypatch.setattr(vision, "ocr_frames", lambda f: f)
    monkeypatch.setattr(pipeline, "transcribe", lambda *a: heard.append(1) or Transcript([Segment(1, 5, "كلام")], ["cohere"]))
    monkeypatch.setattr(pipeline.pdf, "compare_pdf", lambda c, a, p: open(p, "wb").close() or p)
    cfg = Config()
    cfg.workdir, cfg.chunk_seconds = str(tmp_path / "w"), 600
    lessons = [{"lesson_id": i, "person": i, "video": {"id": i}, "send_brief": False} for i in ("l1", "l2")]

    def run(left):
        (tmp_path / "v").write_bytes(b"x")
        chain = Limited(left)
        monkeypatch.setattr(pipeline, "Chain", lambda cfg: chain)
        out = {}
        pipeline.run_job(cfg, "x", type("B", (), {"token": None})(), quiet=True, out=out, strict=True,
                         job={"chat_id": 1, "results_folder_id": "r", "lessons": lessons,
                              "compare": {"baseline": ["l1"], "others": ["l2"]}})
        return out, chain, drive.files["analysis_l2.json"]
    run.heard = heard
    return run


def test_the_next_run_goes_on_where_the_limit_ended(go):
    out, _, a = go(2)  # 2 of 3 chunks
    assert "l2" not in out["analyses"] and not out["compares"] and a["status"] == "partial"
    assert [c["source"] for c in a["chunks"]] == ["gemini", "gemini", "extractive"]
    out, chain, a = go(99)
    assert len(go.heard) == 1, "not transcribed again"
    assert chain.asked == 3, "the last chunk, the summary and the comparison"
    assert a["status"] == "full" and "chunks" not in a and len(a["timeline"]) == 3
    assert out["compares"][0][1]["pending"] == []


def test_strict_never_asks_the_weak_model():
    class P:
        name, vision, asked = "ollama", False, 0

        def available(self):
            return True

        def ask(self, *a):
            P.asked += 1
            return '{"a": 1}'
    c = Chain(Config(), [P()])
    c.strict = True
    with pytest.raises(AllFailed):
        c.ask_json("s", "p")
    assert P.asked == 0
    c.strict = False
    assert c.ask_json("s", "p")[1] == "ollama"


@pytest.mark.parametrize("had", [True, False])
def test_a_poor_comparison_never_reaches_him(monkeypatch, tmp_path, had):
    made = tmp_path / "a.pdf"
    made.write_bytes(b"%PDF")

    def les(i, eng):
        v = {"id": "v" + i, "md5": "m" + i}
        return {"id": i, "eng": eng, "title": "Lookups", "ready": True, "video": v, "videos": [v], "date": "2026-12-20"}
    st = {"owner_chat_id": 1, "engineers": {"e1": {"name": "Eng Ibrahim"}, "e2": {"name": "B"}},
          "lessons": {"l1": les("l1", "e1"), "l2": les("l2", "e2")}}
    drive = FakeDrive()
    if had:
        drive.files["pc_manifest.json"] = {"items": {"l1": {"sig": ["ml1"], "diff_with": ["l2"], "extras": [{"id": "good"}], "extras_version": 1}}}
    monkeypatch.setattr(watch, "_open", lambda cfg: (None, drive, "r", st))
    src = ["extractive"]

    def job(*a, out, **k):
        out.update({"briefs": {"l1": str(made)}, "compares": [(str(made), {"source": src[0]})], "analyses": {"l1": GOOD, "l2": GOOD}})
    monkeypatch.setattr(watch, "run_job", job)
    watch.run_watch(Config())
    it = drive.files["pc_manifest.json"]["items"]["l1"]
    assert it["extras"] == [{"id": "good"}] if had else [x["kind"] for x in it["extras"]] == ["brief"]
    src[0] = "gemini"
    watch.run_watch(Config())
    assert [x["kind"] for x in drive.files["pc_manifest.json"]["items"]["l1"]["extras"]] == ["brief", "diff"]
