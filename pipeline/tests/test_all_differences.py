"""The difference PDF holds what every other lecturer added, and names who isn't compared yet."""
import json

from rlt import brief, compare, pdf, report, watch
from test_watch_retry import GOOD, OLD, FakeDrive


def lec(i, n=80):
    return {"lesson_id": f"id{i}", "person": f"P{i}", "title": "S1", "status": "full", "sources": ["gemini"], "topics": [], "tasks": [],
            "timeline": [{"start": "00:00", "end": "01:00", "title": f"عنوان {i}-{k} " + "كلام " * 12, "subpoints": ["شرح " * 20] * 4}
                         for k in range(n)]}


class AI:
    """Like the real models: in a long comparison it only speaks about the first other lecture."""
    def __init__(self):
        self.prompts = []

    def ask_json(self, system, prompt, images=None, validate=None):
        self.prompts.append(prompt)
        lectures = json.loads(prompt.split("Lectures (JSON):\n")[1].split("\n\nReturn JSON")[0])  # whole JSON, never cut
        who = lectures[1]["who"]
        self.seen = [x["who"] for x in lectures]
        return {"missing_from_mine": [{"point": f"نقطة {who} الخاصة {who}", "from_lesson": "LEC2", "start": "01:00", "end": "02:00", "importance": "low"},
                                      {"point": "الجداول المحورية وتجميع البيانات", "from_lesson": "LEC2", "start": "03:00", "end": "04:00", "importance": "high"}]}, "gemini"


def test_every_lecturer_is_in_the_result():
    ai = AI()
    a, others = lec(0), [lec(i) for i in range(1, 7)]
    c = compare.compare(ai, [a], others)
    assert max(map(len, ai.prompts)) < compare.PROMPT_CHARS + 5000
    first = json.loads(ai.prompts[0].split("Lectures (JSON):\n")[1].split("\n\nReturn JSON")[0])
    assert [x["who"] for x in first] == [f"P{i}" for i in range(7)] and all(x["timeline"] for x in first)
    miss = c["missing_from_mine"]
    assert {m["from_lesson"] for m in miss} == {f"id{i}" for i in range(1, 7)}
    shared = [m for m in miss if "المحورية" in m["point"]]
    assert len(shared) == 1 and miss[0] is shared[0], "said by all: once, and the important one first"
    assert shared[0]["also"] == [f"id{i}" for i in range(2, 7)]


def test_two_full_lectures_reach_the_ai_to_the_end():
    ai = AI()
    compare.compare(ai, [lec(0)], [lec(1)])
    assert "عنوان 0-79" in ai.prompts[0] and "عنوان 1-79" in ai.prompts[0]


def test_pending_lecturers_are_named_and_nothing_missing_is_not_claimed(tmp_path, monkeypatch):
    html = []
    monkeypatch.setattr(report, "_render", lambda body, title, path: html.append(body) or path)
    c = {"missing_from_mine": [], "baseline": [], "others": [], "pending": ["Eng Omar"]}
    report.compare_pdf(c, {}, str(tmp_path / "c.pdf"))
    assert "Eng Omar" in html[0] and "👌" not in html[0]
    monkeypatch.setattr(pdf, "_designed", lambda: None)  # the plain layout, when the designed one can't run
    assert pdf.compare_pdf({**c, "missing_from_mine": [{"point": "x", "from_lesson": "a", "also": ["b"]}]}, {}, str(tmp_path / "p.pdf"))
    note = watch.diff_note(c, {}, 1)
    assert "Eng Omar" in note and "👌" not in note
    assert brief.pending_note({}) == "" and brief.pending_note({"pending": []}) == ""


def test_run_job_says_who_is_pending(monkeypatch, tmp_path):
    import time
    from rlt import pipeline
    from rlt.config import Config
    monkeypatch.setattr(pipeline, "process_media", lambda cfg, ch, l, *a: ({**lec(0), "lesson_id": l["lesson_id"]}, []))
    monkeypatch.setattr(pipeline, "_fetch_lesson_files", lambda *a: ([], []))
    store = FakeDrive({"l2": {**lec(2), "lesson_id": "l2", "videos": ["l2"]}})
    monkeypatch.setattr(pipeline, "Drive", lambda *a: store)
    monkeypatch.setattr(pipeline, "same_videos", lambda *a: True)
    monkeypatch.setattr(pipeline, "Chain", lambda cfg: AI())
    monkeypatch.setattr(pipeline, "_merge_glossary", lambda *a: [])
    monkeypatch.setattr(pipeline.pdf, "compare_pdf", lambda c, a, p: open(p, "wb").close() or p)
    AI.used, AI.errors = {}, []
    cfg = Config()
    cfg.workdir = str(tmp_path)
    lessons = [{"lesson_id": i, "person": f"Eng {i}", "video": {"id": i}, "send_brief": False} for i in ("l1", "l2", "l3")]
    out = {}
    pipeline.run_job(cfg, "x", type("B", (), {"token": None})(), quiet=True, out=out, deadline=time.time() - 1,
                     job={"chat_id": 1, "results_folder_id": "r", "lessons": lessons, "compare": {"baseline": ["l1"], "others": ["l2", "l3"]}})
    assert out["compares"][0][1]["pending"] == ["Eng l3"]


def test_an_old_difference_pdf_is_made_again_once(monkeypatch, tmp_path):
    made = tmp_path / "a.pdf"
    made.write_bytes(b"%PDF")
    from rlt.config import Config

    def les(i, eng):
        v = {"id": "v" + i, "md5": "m" + i}
        return {"id": i, "eng": eng, "title": "Lookups", "ready": True, "video": v, "videos": [v], "date": "2026-12-20"}
    st = {"owner_chat_id": 1, "engineers": {"e1": {"name": "Eng Ibrahim"}, "e2": {"name": "B"}},
          "lessons": {"l1": les("l1", "e1"), "l2": les("l2", "e2")}}
    drive = FakeDrive()
    drive.files["pc_manifest.json"] = {"items": {"l1": {"sig": ["ml1"], "diff_with": ["l2"], "extras": [{"id": "x"}],
                                                        "extras_version": 1, "weak": False, "extras_at": OLD}}}
    monkeypatch.setattr(watch, "_open", lambda cfg: (None, drive, "r", st))
    calls = []

    def job(*a, out, **k):
        calls.append(1)
        out.update({"briefs": {"l1": str(made)}, "compares": [], "analyses": {"l1": GOOD, "l2": GOOD}})
    monkeypatch.setattr(watch, "run_job", job)
    watch.run_watch(Config())
    watch.run_watch(Config())
    assert len(calls) == 1 and drive.files["pc_manifest.json"]["items"]["l1"]["extras_version"] == 2
