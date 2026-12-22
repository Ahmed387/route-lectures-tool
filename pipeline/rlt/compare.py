"""Compare stored lesson analyses. Baseline = the student's own lecturer/mentor."""
from __future__ import annotations

import difflib
import json
import re
from typing import Any

from . import prompts
from .llm import AllFailed, Chain
from .quality import is_complete
from .textutil import cosine
from .util import fmt_ts, parse_ts


def _compact(a: dict[str, Any], baseline: bool) -> dict[str, Any]:
    return {
        "lesson_id": a["lesson_id"], "who": a.get("person"), "role": a.get("role"),
        "BASELINE": baseline, "title": a.get("title"), "track": a.get("track"),
        "summary": a.get("summary", "")[:600],
        "topics": a.get("topics") or [{"name": p["title"], "start": p["start"], "end": p["end"],
                                        "subpoints": p["subpoints"][:3]} for p in a.get("timeline", [])],
        "timeline": [{"start": p["start"], "end": p["end"], "title": p["title"], "subpoints": p["subpoints"][:4]}
                     for p in a.get("timeline", [])][:60],
        "tasks": a.get("tasks", []),
    }


def _points(a: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"text": p["title"] + " " + " ".join(p["subpoints"]), "title": p["title"],
             "start": p["start"], "end": p["end"], "lesson": a["lesson_id"]} for p in a.get("timeline", [])]


def extractive_compare(base: list[dict[str, Any]], others: list[dict[str, Any]]) -> dict[str, Any]:
    bpts = [p for a in base for p in _points(a)]
    missing, only_mine = [], []
    for a in others:
        for p in _points(a):
            best = max((cosine(p["text"], q["text"]) for q in bpts), default=0.0)
            if best < 0.2:
                missing.append({"point": p["title"], "from_lesson": p["lesson"], "start": p["start"],
                                "end": p["end"], "importance": "medium"})
    opts = [p for a in others for p in _points(a)]
    for p in bpts:
        best = max((cosine(p["text"], q["text"]) for q in opts), default=0.0)
        if best < 0.2:
            only_mine.append({"point": p["title"], "lesson": p["lesson"], "start": p["start"], "end": p["end"]})
    required = [{"text": t["text"], "lesson": a["lesson_id"], "deadline": t.get("deadline", "")}
                for a in base for t in a.get("tasks", [])]
    practice = []
    for a in others:
        for t in a.get("tasks", []):
            sim = max((cosine(t["text"], r["text"]) for r in required), default=0.0)
            practice.append({"text": t["text"], "lesson": a["lesson_id"], "differs": sim < 0.3,
                             "note": "مختلف عن تاسكات محاضرك" if sim < 0.3 else "شبه تاسك محاضرك"})
    tracks: dict[str, list[str]] = {}
    for a in base + others:
        tracks.setdefault(a.get("track") or "Other", []).append(a["lesson_id"])
    allx = base + others
    fuller = max(allx, key=lambda a: sum(1 + len(p["subpoints"]) for p in a.get("timeline", [])))
    return {
        "same_track": len(tracks) == 1,
        "tracks": [{"track": k, "lessons": v, "summary": ""} for k, v in tracks.items()],
        "missing_from_mine": missing[:25], "only_in_mine": only_mine[:15], "explained_differently": [],
        "tasks": {"required": required, "practice": practice},
        "verdict": {"fuller": fuller["lesson_id"], "clearer": "",
                    "why": "اتحسبت بعدد النقط اللي اتشرحت بس، لأن الحكم على الوضوح محتاج ذكاء اصطناعي"},
        "watch_list": [{"lesson": m["from_lesson"], "start": m["start"], "end": m["end"], "why": m["point"]}
                       for m in missing[:8]],
    }


def _alias(i: int) -> str:
    return f"LEC{i + 1}"


def _resolver(allx: list[dict[str, Any]]):
    """Maps whatever the AI wrote as a lesson id to a real id, or "" when it can't be known.

    Models get short names (LEC1, LEC2) because they garble 33-character Drive ids.
    """
    ids = [a["lesson_id"] for a in allx]
    known = {i.lower(): i for i in ids} | {_alias(n).lower(): i for n, i in enumerate(ids)}

    def resolve(x: Any) -> str:
        s = str(x or "").strip().lower()
        if s in known:
            return known[s]
        near = difflib.get_close_matches(s, [i.lower() for i in ids], n=1, cutoff=0.8) if len(s) >= 15 else []
        return known[near[0]] if near else ""
    return resolve


def _validate(d: Any) -> None:
    if not isinstance(d, dict) or "missing_from_mine" not in d:
        raise ValueError("compare shape")


def compare(chain: Chain, base: list[dict[str, Any]], others: list[dict[str, Any]],
            topic: str = "") -> dict[str, Any]:
    lectures = [_compact(a, True) for a in base] + [_compact(a, False) for a in others]
    allx = base + others
    for i, lec in enumerate(lectures):
        lec["lesson_id"] = _alias(i)
    resolve = _resolver(allx)
    other_ids = [a["lesson_id"] for a in others]
    names = {_alias(i): f"{a.get('person', '')} – {a.get('title', '')}" for i, a in enumerate(allx)}
    payload = json.dumps(lectures, ensure_ascii=False)[:90000]
    try:
        res, src = chain.ask_json(prompts.SYSTEM,
                                  prompts.COMPARE.format(topic=topic or "the whole lessons", lectures=payload),
                                  validate=_validate)
    except AllFailed:
        res, src = extractive_compare(base, others), "extractive"
    # Clean up: real lesson ids and normalized times. A point is never dropped because of a bad id.
    def say(x: Any) -> str:
        """The AI may mention LEC2 inside a sentence; show the lecturer instead."""
        return re.sub(r"\bLEC\d+\b", lambda m: names.get(m.group(0), m.group(0)), str(x or ""))

    def fix(rows: Any, key: str, text: str, only: list[str] | None = None) -> list[dict[str, Any]]:
        out = []
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, str):
                r = {text: r}
            if not isinstance(r, dict):
                continue
            for k in ("point", "text", "why", "note", "difference"):
                if k in r:
                    r[k] = say(r[k])
            if key:
                lid = resolve(r.get(key))
                if only is not None and lid not in only:
                    lid = only[0] if len(only) == 1 else ""
                r[key] = lid
            for tk in ("start", "end"):
                if tk in r:
                    r[tk] = fmt_ts(parse_ts(r[tk]))
            out.append(r)
        return out
    res["missing_from_mine"] = fix(res.get("missing_from_mine"), "from_lesson", "point", other_ids)
    res["only_in_mine"] = fix(res.get("only_in_mine"), "lesson", "point")
    # "Watch this" is useless without knowing which video.
    res["watch_list"] = [w for w in fix(res.get("watch_list"), "lesson", "why") if w["lesson"]]
    res["explained_differently"] = fix(res.get("explained_differently"), "", "point")
    tasks = res.get("tasks") if isinstance(res.get("tasks"), dict) else {}
    res["tasks"] = {"required": fix(tasks.get("required"), "lesson", "text"),
                    "practice": fix(tasks.get("practice"), "lesson", "text", other_ids)}
    v = res.get("verdict") if isinstance(res.get("verdict"), dict) else {}
    res["verdict"] = {"fuller": resolve(v.get("fuller")), "clearer": resolve(v.get("clearer")), "why": say(v.get("why"))}
    res["tracks"] = [{**t, "summary": say(t.get("summary")),
                      "lessons": [x for x in map(resolve, t.get("lessons") or []) if x]}
                     for t in res.get("tracks") or [] if isinstance(t, dict)]
    res.setdefault("same_track", True)
    res["source"] = src
    res["topic"] = topic
    res["baseline"] = [a["lesson_id"] for a in base]
    res["others"] = other_ids
    res["incomplete"] = [a["lesson_id"] for a in allx if not is_complete(a)]
    return res
