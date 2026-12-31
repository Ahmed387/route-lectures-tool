"""Technical terms are corrected; ordinary speech is not touched."""
import types

import pytest

from rlt.terms import fix_text, fix_transcript


@pytest.mark.parametrize("said, want", [
    ("هنعمل بيفوت تيبل دلوقتي", "هنعمل Pivot Table دلوقتي"),
    ("البيفوت تيبل وبالباور كويري", "ال Pivot Table وبال Power Query"),
    ("الـPivot Tabel في الpower curry", "الـ Pivot Table في ال Power Query"),
    ("دالة الفي لوك اب", "دالة ال VLOOKUP"),
    ("نفتح باور بي آي ونكتب داكس", "نفتح Power BI ونكتب DAX"),
    ("اكتب sum if هنا", "اكتب SUMIF هنا"),
    ("نجيب الأفريج والمنموم وبروفيت", "نجيب ال Average وال Minimum و Profit"),
    # heard in the first lecture made with the Cohere and QwenCleo models
    ("الباور باي أوسع منه", "ال Power BI أوسع منه"),
    ("ما فتحش الباور بي قبل كده", "ما فتحش ال Power BI قبل كده"),
    ("وقلت له شفت كنترول سهم يمين", "وقلت له Shift Control سهم يمين"),
    ("اسمه كالكليتيد كولم", "اسمه Calculated Column"),
    ("بايثون وسيكول، فريجون جديد", "Python و SQL، Version جديد"),
])
def test_known_spellings(said, want):
    assert fix_text(said)[0] == want


@pytest.mark.parametrize("said", [
    "القطر بيفوت الساعة خمسة", "يا أستاذ بتزعقي ليه", "الناس بيكلموني كتير", "احنا بنعاني من الواسطة",
    "ده تابلو جميل", "ال major بتاعي computer science", "we look up the value if error", "خد بالك من الباندا",
    "بيفوت، تيبل", "فجاب لي كاونت ايه", "شفت المدى بتاع البيانات", "", "count the unique value",
])
def test_ordinary_speech_stays(said):
    assert fix_text(said) == (said, [])


def test_capital_letters_are_not_counted_as_fixes():
    assert fix_text("power bi و vlookup") == ("Power BI و VLOOKUP", [])


def test_words_on_the_screen_help_only_around_their_minute():
    seg = lambda t, text: types.SimpleNamespace(start=t, end=t + 10, text=text)  # noqa: E731
    segs = [seg(100, "نعمل ميجر جديد للدستربيوشن"), seg(5000, "نعمل ميجر جديد"), seg(110, "في ال Inventori")]
    screen = [(90.0, "New Measure Distribution"), (95.0, "Inventory Distribution")]
    fixes = fix_transcript(segs, screen)
    assert segs[0].text == "نعمل Measure جديد لل Distribution"
    assert segs[1].text == "نعمل ميجر جديد"
    assert segs[2].text == "في ال Inventory"
    assert [f["t"] for f in fixes] == [100, 100, 110] and fixes[0] == {"t": 100, "from": "ميجر", "to": "Measure"}


def test_an_error_keeps_the_words_as_heard(monkeypatch):
    from rlt import terms

    def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(terms, "fix_text", boom)
    seg = types.SimpleNamespace(start=1, end=2, text="بيفوت تيبل")
    assert terms.fix_transcript([seg], []) == [] and seg.text == "بيفوت تيبل"
