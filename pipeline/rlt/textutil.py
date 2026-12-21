"""Arabic + English text normalization and simple similarity (no AI)."""
from __future__ import annotations

import math
import re
from collections import Counter

_AR_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_TOKEN = re.compile(r"[a-z0-9]+|[\u0621-\u064A]+")

STOP = set("""
the a an and or of to in on for with is are was were be this that these those it its as at by from we you i he she they
our your their can will just so then there here what which who how why when also not no yes do does did have has had
session lecture part lesson eng engineer okay ok right now let lets go going like one two
في من على الى إلى عن مع هو هي هم انا أنا احنا إحنا انت إنت ده دي دا اللي الي ان أن إن او أو و ما مش لا يا كده كدا
بقى بس يعني طيب تمام عشان علشان لما لو كل اي أي ايه إيه هنا هناك ثم بعد قبل كان كانت يكون محاضرة سيشن جلسة
""".split())


def normalize(text: str) -> str:
    t = (text or "").lower()
    t = _AR_DIACRITICS.sub("", t)
    t = re.sub("[إأآا]", "ا", t)
    t = t.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    t = re.sub(r"[_\-./\\]+", " ", t)
    return t


def tokens(text: str) -> list[str]:
    out = []
    for tok in _TOKEN.findall(normalize(text)):
        if tok in STOP or len(tok) < 2:
            continue
        if tok.startswith("ال") and len(tok) > 4:
            tok = tok[2:]
        if re.fullmatch(r"[a-z]{4,}s", tok) and not tok.endswith("ss"):
            tok = tok[:-1]  # lookups -> lookup
        out.append(tok)
    return out


def cosine(a: str, b: str) -> float:
    ca, cb = Counter(tokens(a)), Counter(tokens(b))
    if not ca or not cb:
        return 0.0
    dot = sum(ca[k] * cb[k] for k in ca.keys() & cb.keys())
    na = math.sqrt(sum(v * v for v in ca.values()))
    nb = math.sqrt(sum(v * v for v in cb.values()))
    return dot / (na * nb)


def jaccard(a: str, b: str) -> float:
    sa, sb = set(tokens(a)), set(tokens(b))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def keywords(text: str, n: int = 12) -> list[str]:
    c = Counter(tokens(text))
    return [w for w, _ in c.most_common(n)]


def best_match(query: str, options: list[str]) -> tuple[int, float]:
    best_i, best_s = -1, 0.0
    for i, opt in enumerate(options):
        s = max(cosine(query, opt), jaccard(query, opt))
        if s > best_s:
            best_i, best_s = i, s
    return best_i, best_s
