"""A weak brief (the good models were busy) is made again later, without bothering him if it's still weak."""
import time

import pytest

from rlt import watch
from rlt.config import Config

GOOD = {"status": "full", "sources": ["gemini"]}
WEAK = {"status": "partial", "sources": ["gemini", "ollama"]}
OLD = "2020-01-01T00:00:00Z"


class FakeDrive:
    def __init__(self, stored=None):
        self.files = {f"analysis_{k}.json": v for k, v in (stored or {}).items()}

    def read_json(self, folder, name):
        return self.files.get(name)

    def upload_json(self, folder, name, data):
        self.files[name] = data

    def upload(self, folder, name, data, mime):
        return name


@pytest.fixture
def run(monkeypatch, tmp_path):
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF")
    v = {"id": "v1", "md5": "m1"}
    st = {"owner_chat_id": 1, "engineers": {"e1": {"name": "Eng Ibrahim"}},
          "lessons": {"l1": {"id": "l1", "eng": "e1", "title": "Lookups", "ready": True, "video": v,
                             "videos": [v], "date": "2026-12-20"}}}

    def go(item, result, stored=None):
        drive = FakeDrive(stored)
        drive.files["pc_manifest.json"] = {"items": {"l1": {"sig": ["m1"], "diff_with": [], "extras_version": 1,
                                                            "extras": [{"id": "x"}], **item}}}
        calls = []

        def job(*a, out, **k):
            calls.append(1)
            out.update({"briefs": {"l1": str(pdf)}, "compares": [], "analyses": {"l1": result}})
        monkeypatch.setattr(watch, "run_job", job)
        monkeypatch.setattr(watch, "_open", lambda cfg: (None, drive, "r", st))
        watch.run_watch(Config())
        return len(calls), drive.files["pc_manifest.json"]["items"]["l1"]
    return go


def test_weak_is_replaced_by_a_good_one(run):
    n, it = run({"weak": True, "extras_at": OLD}, GOOD)
    assert n == 1 and it["extras_version"] == 2 and it["weak"] is False


def test_still_weak_is_not_sent_again(run):
    n, it = run({"weak": True, "extras_at": OLD, "retries": 1}, WEAK)
    assert n == 1 and it["extras_version"] == 1 and it["retries"] == 2


@pytest.mark.parametrize("item", [
    {"weak": False, "extras_at": OLD},
    {"weak": True, "extras_at": OLD, "retries": watch.RETRY_MAX},
    {"weak": True, "extras_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
])
def test_no_retry(run, item):
    assert run(item, GOOD)[0] == 0


@pytest.mark.parametrize("stored,calls", [(WEAK, 1), (GOOD, 0)])
def test_pdfs_made_before_the_flag_existed(run, stored, calls):
    assert run({"extras_at": OLD}, GOOD, {"l1": stored})[0] == calls


def test_note_doesnt_reassure_when_incomplete():
    note = watch.diff_note({"incomplete": ["l1"]}, {}, 1)
    assert "👌" not in note and "⚠️" in note
    assert "👌" in watch.diff_note({}, {}, 1)


@pytest.fixture
def three(monkeypatch, tmp_path):
    """His lecture + two matching ones, of which only `ready` get analyzed before the time is up."""
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF")

    def les(i, eng):
        v = {"id": "v" + i, "md5": "m" + i}
        return {"id": i, "eng": eng, "title": "Lookups", "ready": True, "video": v, "videos": [v], "date": "2026-12-20"}
    st = {"owner_chat_id": 1, "engineers": {"e1": {"name": "Eng Ibrahim"}, "e2": {"name": "B"}, "e3": {"name": "C"}},
          "lessons": {"l1": les("l1", "e1"), "l2": les("l2", "e2"), "l3": les("l3", "e3")}}
    drive = FakeDrive()
    monkeypatch.setattr(watch, "_open", lambda cfg: (None, drive, "r", st))

    def go(ready):
        def job(*a, out, deadline, **k):
            assert deadline
            out.update({"briefs": {"l1": str(pdf)}, "compares": [], "analyses": {x: GOOD for x in ["l1", *ready]}})
        monkeypatch.setattr(watch, "run_job", job)
        watch.run_watch(Config())
        return drive.files["pc_manifest.json"]["items"]["l1"]
    return go


def test_what_is_ready_is_stored_and_the_rest_joins_later(three):
    it = three(["l2"])
    assert it["diff_with"] == ["l2"] and it["extras"] and it["extras_version"] == 1
    assert three(["l2"])["extras_version"] == 1, "nothing new: not sent again"
    it = three(["l2", "l3"])
    assert it["diff_with"] == ["l2", "l3"] and it["extras_version"] == 2


def test_time_up_skips_the_other_lectures_but_not_his(monkeypatch, tmp_path):
    from rlt import pipeline
    ran = []

    def media(cfg, chain, lesson, videos, docs, wd, before=None):
        ran.append(lesson["lesson_id"])
        return {**GOOD, "lesson_id": lesson["lesson_id"]}, []
    monkeypatch.setattr(pipeline, "process_media", media)
    monkeypatch.setattr(pipeline, "_fetch_lesson_files", lambda *a: ([], []))
    monkeypatch.setattr(pipeline, "Drive", lambda *a: FakeDrive())
    monkeypatch.setattr(pipeline, "_merge_glossary", lambda *a: [])
    cfg = Config()
    cfg.workdir = str(tmp_path)
    bridge = type("B", (), {"token": None})()
    lessons = [{"lesson_id": i, "video": {"id": i}, "send_brief": False} for i in ("l1", "l2")]
    out = {}
    pipeline.run_job(cfg, "x", bridge, job={"chat_id": 1, "results_folder_id": "r", "lessons": lessons},
                     quiet=True, out=out, deadline=time.time() - 1)
    assert ran == ["l1"] and set(out["analyses"]) == {"l1"}
