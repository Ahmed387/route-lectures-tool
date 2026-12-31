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


def _real(eng, name, folder, date, *videos):
    return {"eng": eng, "name": name, "title": f"{name} ({folder})" if folder else name, "date": f"2026-12-{date}",
            "videos": [{"id": v, "name": v} for v in videos]}


def test_same_session_of_the_other_engineers_before_anyone_analyzed_it():
    """The catalog of 31 Dec: no topics yet, so only the number, the subject and the date tell."""
    st = _st(i1=_real("ib", "Session 1", "Excel", 24, "Why Excel 1"), i2=_real("ib", "Session 2", "Excel", 29, "Functions 1"),
             g1=_real("gh", "Session_01", "02-Excel", 24), g2=_real("gh", "Session_02", "02-Excel", 28),
             n1=_real("na", "Lec_1(Introduction to Excel UI & Basic Functions)", "Microsoft Excel", 24),
             n2=_real("na", "Lec_2(Excel Functions)", "Microsoft Excel", 29),
             h1=_real("ho", "[S1] Microsoft Excel - 25/12/2026", "", 25), h0=_real("ho", "[S0] Orientation Session - 18/12/2026", "", 18),
             s1=_real("sa", "Session-01", "C10-Sat&Tue 4:00PM", 26, "Part1- Why excel"),
             s2=_real("sa", "Session-02", "C10-Sat&Tue 4:00PM", 29, "Part1- Why Table", "Part2- Agg Functions"),
             a1=_real("ab", "Session_01", "Excel", 28),
             o1=_real("om", "1.1 - Introduction To Excel", "C10 - Sat & Tues / 01 - Excel", 23),
             o2=_real("om", "1.2 - Excel Basic Functions", "C10 - Sat & Tues / 01 - Excel", 27))
    got = {k: {o["id"] for o in watch.matches(st, st["lessons"][k])} for k in ("i1", "i2")}
    assert got["i1"] == {"g1", "n1", "h1", "s1", "a1", "o1"}
    assert got["i2"] == {"g2", "n2", "s2", "o2"}


def test_same_number_of_another_subject_or_month_is_not_the_same_lecture():
    st = _st(a=_real("a", "Session 2", "Excel", 29), b=_real("b", "Session 2", "SQL", 29), c=_real("c", "Session 2", "", "05"))
    assert not watch.matches(st, st["lessons"]["a"])
