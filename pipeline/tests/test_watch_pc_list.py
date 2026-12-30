"""Only his lecturer's lectures (and the Mentors / English sections) go on his PC."""
import pytest

from rlt import watch
from rlt.config import Config


class FakeDrive:
    def __init__(self, items):
        self.man = {"items": items}

    def read_json(self, folder, name):
        return self.man if name == "pc_manifest.json" else None

    def upload_json(self, folder, name, data):
        self.man = data

    def upload(self, folder, name, data, mime):
        return name


@pytest.fixture
def world(monkeypatch):
    def les(i, eng, date):
        v = {"id": "v" + i, "md5": "m" + i}
        return {"id": i, "eng": eng, "title": "Lecture " + i, "ready": True, "video": v, "videos": [v], "date": date}
    st = {"owner_chat_id": 1, "engineers": {"e1": {"name": "Eng Ibrahim"}, "e2": {"name": "Eng Omar"}},
          "lessons": {"a": les("a", "e1", "2026-12-20"), "b": les("b", "e2", "2026-12-30")}}
    drive = FakeDrive({"b": {"id": "b", "engineer": "Eng Omar", "title": "Lecture b", "extras_version": 3}})
    ran = []

    def job(*a, job, out, **k):
        ran.append(job["lessons"][0]["lesson_id"])
        out.update({"briefs": {}, "compares": [], "analyses": {}})
    monkeypatch.setattr(watch, "run_job", job)
    monkeypatch.setattr(watch, "_open", lambda cfg: (None, drive, "r", st))
    monkeypatch.setattr(watch.Telegram, "send", lambda *a, **k: None)
    return drive, ran


def test_watch_drops_another_lecturers_lecture_listed_before(world):
    drive, _ = world
    watch.run_watch(Config())
    assert set(drive.man["items"]) == {"a"}


def test_newest_of_another_lecturer_stays_off_the_pc(world):
    drive, ran = world
    drive.man = {"items": {}}
    watch.run_newest(Config())
    assert ran == ["b"] and drive.man["items"] == {}


def test_newest_pc_takes_the_newest_of_what_goes_on_the_pc(world):
    drive, ran = world
    watch.run_newest(Config(), quiet=True)
    assert ran == ["a"] and set(drive.man["items"]) == {"a"}
