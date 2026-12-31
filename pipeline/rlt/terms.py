"""Put the diploma's technical terms right in a transcript: "بيفوت تيبل" or "Pivot Tabel" -> "Pivot Table".

Two sources: GLOSSARY (terms and the ways speech models write them), and words read from the screen
around the same minute. A word is only touched when it is not a normal Arabic or English word, or when
it is one of the listed spellings, so ordinary speech stays as it was said.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import lru_cache

from .textutil import normalize
from .util import log

# term -> spellings that can only mean this term (Arabic ones as textutil.normalize writes them)
GLOSSARY: dict[str, str] = {
    # Excel
    "Excel": "اكسل|اكسيل|ايكسل|ايكسيل|excell",
    "Pivot Table": "بيفوت تيبل|بيفوت تابل|بيفوت تيبول|بايفوت تيبل|بفوت تيبل|بيفت تيبل|بيفوت طيبل|pivot tabel|"
                   "pivotal table|bevot table|bivot table",
    "Pivot Tables": "بيفوت تيبلز|بيفوت تابلز|بايفوت تيبلز",
    "Pivot Chart": "بيفوت شارت|بيفوت تشارت|بايفوت شارت",
    "Pivot": "بيفوت|بايفوت|بيڤوت|bivot|bevot",
    "VLOOKUP": "في لوك اب|فيلوك اب|في لوكاب|فيلوكاب|ڤي لوك اب|فى لوك اب|v look up|v lookup|vlook up|"
               "vlockup|v lockup|v lock up",
    "HLOOKUP": "اتش لوك اب|اتش لوكاب|ايتش لوك اب|ايتش لوكاب|h look up|h lookup|hlook up|h lockup",
    "XLOOKUP": "اكس لوك اب|اكس لوكاب|اكسلوكاب|ايكس لوك اب|ايكس لوكاب|x look up|x lookup|xlook up|x lockup",
    "Lookup": "لوكاب|لوك اب",
    "IFERROR": "اف ايرور|ايف ايرور",
    "COUNTIF": "كاونت اف|كاونت ايف|كونت اف|count if",
    "COUNTIFS": "كاونت افس|كاونت ايفس|count ifs",
    "SUMIF": "سم اف|سم ايف|sum if",
    "SUMIFS": "سم افس|سم ايفس|sum ifs",
    "Conditional Formatting": "كونديشنال فورماتنج|كونديشنال فورماتينج|كونديشن فورماتنج|كونديشنال فورمات|"
                              "condition formatting|conditional formating",
    "Data Validation": "داتا فاليديشن|داتا فالديشن|داتا فاليدشن",
    "Flash Fill": "فلاش فيل",
    "Text to Columns": "تكست تو كولومز|تكست تو كولمز|تكست تو كولوم|text to column",
    "Slicer": "سلايسر|سليسر",
    "Slicers": "سلايسرز",
    "Drop Down": "دروب داون",
    # Power BI
    "Power BI": "باور بي|باور باي|باور بي اي|باور بي ايه|باور بيه اي|باور بى اى|power pi|power b i|power bee eye",
    "Power Query": "باور كويري|باور كوري|باور كويرى|باور كيوري|باور كيويري|power curry|power querry|power quarry|"
                   "power curie|power cory|power qwerty",
    "Power Pivot": "باور بيفوت|باور بايفوت|power bivot",
    "DAX": "داكس|دي اي اكس|dacs|daks",
    "Dashboard": "داشبورد|داش بورد|دااشبورد|داشبورت|دياشبورد|دايشبورد|داشبور|dash board",
    "Dashboards": "داشبوردز|داش بوردز",
    "Data Model": "داتا موديل|داتا مودل",
    "Data Modeling": "داتا موديلنج|داتا موديلينج|داتا مودلنج",
    "Star Schema": "ستار سكيما|ستار سكيمه|ستار سكيم|star schemer|star schima",
    "Snowflake Schema": "سنوفليك سكيما|سنو فليك سكيما",
    "Fact Table": "فاكت تيبل|فاكت تابل",
    "Dimension Table": "دايمنشن تيبل|ديمنشن تيبل|دايمنشن تابل",
    "Relationship": "ريليشن شيب|ريليشنشيب",
    "Cardinality": "كارديناليتي|كاردناليتي",
    "Calculated Column": "كالكيوليتد كولوم|كالكوليتد كولوم|كالكليتد كولوم|كالكليتيد كولم|كالكيوليتد كولم|"
                         "كالكوليتد كولم|كالكيوليتيد كولم",
    "Query": "كويري|كويرى",
    "Merge Queries": "ميرج كويريز|merge quarries|merge curries",
    "Append Queries": "ابند كويريز|append quarries",
    "Unpivot": "ان بيفوت|انبيفوت|un pivot",
    # SQL
    "SQL": "سيكول|سيكوال|سيكويل|سكويل|اس كيو ال|اس كيو إل|s q l|sequal",
    "SQL Server": "سيكوال سيرفر|سيكويل سيرفر|اس كيو ال سيرفر|sequel server|sequal server",
    "Primary Key": "برايمري كي|برايمرى كي|برايمري كيي",
    "Foreign Key": "فورين كي|فورن كي|فورين كيي|foreign kee|foreign qi",
    "Group By": "جروب باي",
    "Order By": "اوردر باي",
    "Inner Join": "انر جوين|اينر جوين",
    "Left Join": "ليفت جوين",
    "Right Join": "رايت جوين",
    "Full Join": "فول جوين",
    "Subquery": "سب كويري|sub query",
    "Window Function": "ويندو فانكشن|ويندوز فانكشن",
    "Stored Procedure": "ستورد بروسيدجر|ستورد بروسيجر",
    # Python and statistics
    "Python": "بايثون|باي ثون|بايسون",
    "Pandas": "بانداز|باندس",
    "NumPy": "نمباي|نام باي|نمباى|num pie|numb pie|num pi",
    "Matplotlib": "مات بلوت ليب|ماتبلوتليب|mat plot lib|matplot lib",
    "Seaborn": "سيبورن|سي بورن",
    "Jupyter Notebook": "جوبيتر نوت بوك|جوبيتر نوتبوك|jupiter notebook",
    "DataFrame": "داتا فريم|data frame",
    "Standard Deviation": "ستاندرد ديفيشن|ستاندرد ديفييشن|ستاندرد دفيشن",
    "Outlier": "اوتلاير|اوت لاير",
    "Outliers": "اوتلايرز|اوت لايرز",
    "Data Cleaning": "داتا كلينينج|داتا كلينج|داتا كليننج",
    "Data Analysis": "داتا اناليسيس|داتا اناليسز|داتا انالسيس",
    "KPI": "كي بي اي|كى بى اى|كيه بي اي",
    "KPIs": "كي بي ايز|كي بي ايس",
    "ETL": "اي تي ال",
    # Column names and words of every example sheet
    "Revenue": "ريفينيو|ريفنيو|ريفينو",
    "Customer": "كستمر|كاستمر|كاستومر|كوستمر",
    "Customers": "كستمرز|كاستمرز|كاستومرز",
    "Quantity": "كوانتيتي|كوانتتي",
    "Category": "كاتيجوري|كاتجوري",
    "Product": "برودكت|برودوكت|بروضكت",
    "Products": "برودكتس|برودكتز",
    "Profit": "بروفيت|بروفت",
    "Average": "افريج|افيريج|افرج|افرييج",
    "Unique": "يونيك",
    "Equal": "اكوال|ايكول|ايكوال",
    "Minimum": "منموم|مينيمم|مينيموم",
    "Maximum": "ماكسيمم|ماكسيموم",
    "Blank": "بلنك|بلانك",
    "Name Box": "نيم بوكس|نيمبوكس",
    "Columns": "كولمز|كولومز",
    "Merge": "ميرج",
    "Error": "ايرور",
    "Sequence": "سيكونس|سيكوينس",
    "Control": "كنترول|كونترول|كنترو",
    "Shift Control": "شفت كنترول|شيفت كنترول|شفت كونترول|شيفت كونترول",  # "شفت" alone is "I saw"
    "Ribbon": "ريبون",
    "Range": "رينج",
    "Column": "كولم|كولوم",
    "Values": "فاليوز",
    "Invoice": "انفويس",
    "Cost": "كوست",
    "Access": "اكسس",
    "PowerPoint": "باوربوينت|باور بوينت",
    "ERP": "اي ار بي",
    "Automation": "اوتوميشن",
    "Integration": "انتجريشن",
    "Visualization": "فيجواليزيشن|فيزواليزيشن|فيجوالايزيشن",
    "Data Visualization": "داتا فيجواليزيشن|ديتا فيجواليزيشن|داتا فيزواليزيشن|ديتا فيزواليزيشن",
    "Version": "فريجون|فيرجن|فرجن|فيرجين",
    "Database": "ديتابيز|داتابيز|ديتا بيز|داتا بيز",
    "Analyst": "انالست|اناليست",
    "Analytics": "اناليتكس|اناليتيكس",
    "Technical": "تيكنيكل|تكنيكل|تكنيكال|تيكنيكال",
    "Decision": "ديسيجن|ديزيجن|ديسيشن",
    "Management": "مانجمنت|مانيجمنت",
    "Marketing": "ماركتينج|ماركتنج",
    "Header": "هيدر",
    "Headers": "هيدرز",
    "Function": "فانكشن|فنكشن|فونكشن",
    "Functions": "فانكشنز|فنكشنز|فونكشنز",
    "Formula": "فورميلا|فورميولا|فورمولا|فورميله|فورملا",
    "Requirements": "ريكويرمنتس|ريكوايرمنتس|ريكوايرمنت",
    "Stakeholders": "ستيك هولدرز|ستيكهولدرز",
    "Stakeholder": "ستيك هولدر|ستيكهولدر",
}
# Spellings that are also normal words: only when the term itself is on the screen around that time.
ON_SCREEN_ONLY: dict[str, str] = {
    "Measure": "ميجر|ميچر",
    "Measures": "ميجرز",
    "Tableau": "تابلو|تابلوه|tableaux|table oh",
    "Pandas": "باندا|pandas|panda",
    "Lookup": "lock up|lockup",
    "Schema": "سكيما|سكيمه|schemer",
    "SQL": "sequel",
    "VLOOKUP": "we look up",
    "IFERROR": "if error",
    "COUNTA": "كاونت ايه|كاونت اي",  # also "count what?"
    "Pivot Table": "pivot label|private table",
    "Power BI": "power by",
}
# "بيفوت" is also the verb "misses", so it is Pivot only after ال
NEEDS_AL = {"بيفوت", "بايفوت"}
SCREEN_WINDOW = 300  # seconds before and after a sentence whose screen text can help it
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*|[\u0610-\u061A\u0621-\u065F\u0670-\u06D3]+")
_AL = re.compile(r"^((?:و|ف)?(?:بال|كال|هال|ال|لل)|و|ف|ب|ل|ه)(.{3,})$")
_AR = {**dict.fromkeys("بپ", "P"), **dict.fromkeys("فڤ", "F"), **dict.fromkeys("تط", "T"),
       **dict.fromkeys("دض", "D"), **dict.fromkeys("كق", "K"), **dict.fromkeys("سصثزذظ", "S"),
       "ج": "G", "ش": "X", "چ": "X", "ر": "R", "ل": "L", "م": "M", "ن": "N"}
_EN = {**dict.fromkeys("pb", "P"), **dict.fromkeys("fv", "F"), **dict.fromkeys("kq", "K"),
       **dict.fromkeys("sz", "S"), **dict.fromkeys("gj", "G"),
       "t": "T", "d": "D", "r": "R", "l": "L", "m": "M", "n": "N", "x": "KS"}


def _table(d: dict[str, str]) -> dict[str, str]:
    return {" ".join(normalize(v).split()): term for term, vs in d.items() for v in (vs + "|" + term).split("|") if v}


_SURE, _SCREEN = _table(GLOSSARY), _table(ON_SCREEN_ONLY)
_LONGEST = max(len(k.split()) for k in {**_SURE, **_SCREEN})


@lru_cache(maxsize=50000)
def _common(word: str, lang: str) -> float:
    """How usual a word is (0 = never seen, 3 = once in a million words)."""
    from wordfreq import zipf_frequency
    return zipf_frequency(word, lang)


@lru_cache(maxsize=50000)
def _sound(word: str) -> str:
    """The consonants of an Arabic or English word, so "سلايسر" and "slicer" come out the same."""
    w = word.lower()
    if re.match("[a-z]", w):
        for a, b in (("tion", "xn"), ("sion", "xn"), ("ph", "f"), ("sh", "X"), ("ch", "X"), ("ck", "k")):
            w = w.replace(a, b if b != "xn" else "Xn")
        w = re.sub("c(?=[eiy])", "s", w).replace("c", "k")
        out = "".join(c if c == "X" else _EN.get(c, "") for c in w)
    else:
        out = "".join(_AR.get(c, "") for c in normalize(w))
    return re.sub(r"(.)\1+", r"\1", out)


def _screen_words(screen: list[tuple[float, str]], a: float, b: float) -> tuple[str, dict[str, str]]:
    """Text on the screen around a..b: all of it normalized, and its real English words by lower-case name."""
    near = [t for at, t in screen if a - SCREEN_WINDOW <= at <= b + SCREEN_WINDOW]
    seen: dict[str, int] = {}
    name: dict[str, str] = {}
    for t in near:
        for w in set(re.findall(r"[A-Za-z]{4,}", t)):
            seen[w.lower()] = seen.get(w.lower(), 0) + 1
            name.setdefault(w.lower(), w)
    # OCR makes noise: a word counts when it is a usual one, or was read the same way twice
    words = {w: name[w] for w, n in seen.items() if n > 1 or _common(w, "en") >= 3}
    return " " + " ".join(normalize(" ".join(near)).split()) + " ", words


# Letters no English word is written with, and the shapes of Egyptian verbs and joined pronouns
_NOT_LOAN = re.compile("[عغحخءصضظثذ]|^[يتن]|^ب[يتن]|(ني|وه|ها|هم|كم|كو|وا|نا|ات)$|^[بول][بو]|^و")


def _by_sound(word: str, screen: dict[str, str]) -> str:
    """The English word an unusual Arabic-letters word stands for, if exactly one on the screen sounds like it."""
    s = _sound(word)
    if len(s) < 4 or _NOT_LOAN.search(word) or _common(word, "ar") >= 2.0:
        return ""
    hits = {n for w, n in screen.items() if _sound(w) == s and _common(w, "en") >= 3
            and (w[0] in "aeiou") == (word[0] == "ا")}
    return hits.pop() if len(hits) == 1 else ""


def _by_letters(word: str, screen: dict[str, str]) -> str:
    """The word on the screen (or single-word term) that a misspelled English word is closest to."""
    w = word.lower()
    if len(w) < 5 or w in screen or _common(w, "en") >= 2.0:
        return ""
    options = {**{t.lower(): t for t in GLOSSARY if " " not in t and len(t) >= 6}, **screen}
    best = max(((SequenceMatcher(None, w, o).ratio(), n) for o, n in options.items()
                if len(o) >= 5 and o[0] == w[0] and o.rstrip("s") != w.rstrip("s")), default=(0, ""))
    return best[1] if best[0] >= 0.85 else ""


def fix_text(text: str, screen_text: str = "", screen: dict[str, str] | None = None) -> tuple[str, list[tuple[str, str]]]:
    """(corrected text, [(what was written, term)]). Changes of capital letters only are not listed."""
    screen = screen or {}
    words = [(m.start(), m.end(), normalize(m.group())) for m in _WORD.finditer(text)]
    out, fixes, pos, i = [], [], 0, 0
    while i < len(words):
        hit = None
        for n in range(min(_LONGEST, len(words) - i), 0, -1):
            span = words[i:i + n]
            if any(re.sub(r"[\s\-]", "", text[x[1]:y[0]]) for x, y in zip(span, span[1:])):
                continue  # a comma or a full stop in between: not one term
            key = " ".join(w for _, _, w in span)
            pre, rest = "", key
            for pre, rest in [("", key)] + ([m.groups()] if (m := _AL.match(key)) else []):
                if rest in NEEDS_AL and "ل" not in pre:
                    continue
                term = _SURE.get(rest)
                if not term and (t := _SCREEN.get(rest)) and f" {normalize(t)} " in screen_text:
                    term = t
                if not term and n == 1 and re.match("[a-z]", rest):
                    term = _by_letters(rest, screen)
                elif not term and n == 1:
                    term = _by_sound(rest, screen)
                if term:
                    hit = (n, pre, term)
                    break
            if hit:
                break
        if not hit:
            i += 1
            continue
        n, pre, term = hit
        a, b = words[i][0], words[i + n - 1][1]
        if text[a:b].lower() == term.lower() and term == term.capitalize():
            i += n  # already right, an ordinary word that needs no capital letter
            continue
        new = f"{pre} {term}" if pre else term
        if a and re.match("[A-Za-z]", new) and re.match("[\u0621-\u064A]", text[a - 1]):
            new = " " + new
        if normalize(new).split() != normalize(text[a:b]).split():
            fixes.append((text[a:b], new.strip()))
        out += [text[pos:a], new]
        pos, i = b, i + n
    return "".join(out) + text[pos:], fixes


def fix_transcript(segments: list, screen: list[tuple[float, str]]) -> list[dict]:
    """Correct the segments in place; returns what changed, as {"t", "from", "to"}."""
    changed: list[dict] = []
    for s in segments:
        try:
            text, words = _screen_words(screen, s.start, s.end)
            s.text, fixes = fix_text(s.text, text, words)
        except Exception as e:  # noqa: BLE001  (a helper step: the lecture goes on with the words as heard)
            log(f"terms: skipped ({type(e).__name__})")
            break
        changed += [{"t": round(s.start), "from": a, "to": b} for a, b in fixes]
    return changed
