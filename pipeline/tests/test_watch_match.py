"""Matching a lecture with the other engineers' ones, by name and by the topics of stored analyses."""
from rlt import watch


def _st(**lessons):
    return {"engineers": {}, "lessons": {k: {"id": k, "eng": k, "ready": True, "video": {"id": k}, **v}
                                         for k, v in lessons.items()}}


class FakeDrive:
    def __init__(self, analyses):
        self.a = {f"analysis_{k}.json": v for k, v in analyses.items()}

    def children(self, folder):
        return [{"name": n} for n in self.a]

    def read_json(self, folder, name):
        return self.a[name]


def test_stored_topics_match_a_lecture_with_a_general_name():
    st = _st(a={"name": "Session 3"}, b={"name": "Lookups"}, c={"name": "SQL Joins"})
    assert not watch.matches(st, st["lessons"]["a"])
    watch.fill_topics(FakeDrive({"a": {"topics": [{"name": "VLOOKUP"}, {"name": "Lookups in Excel"}]}}), "r", st)
    assert [o["id"] for o in watch.matches(st, st["lessons"]["a"])] == ["b"]


def test_topics_the_bot_already_has_are_kept():
    st = _st(a={"name": "Session 3", "topics": ["Pivot"]})
    watch.fill_topics(FakeDrive({"a": {"topics": [{"name": "Other"}]}}), "r", st)
    assert st["lessons"]["a"]["topics"] == ["Pivot"]


def test_many_topics_dont_hide_two_equal_names():
    st = _st(a={"name": "Lookups", "topics": [f"word{i} thing{i} item{i}" for i in range(15)]}, b={"name": "Lookups"})
    assert [o["id"] for o in watch.matches(st, st["lessons"]["a"])] == ["b"]
