"""Compare stored lesson analyses. Baseline = the student's own lecturer/mentor."""
from __future__ import annotations

import difflib
import json
import re
from typing import Any

from . import prompts
from .llm import AllFailed, Chain
from .quality import WEAK_MODELS, is_complete
from .textutil import cosine
from .util import fmt_ts, parse_ts


PROMPT_CHARS = 90000  # what the models get at once
SAME_POINT = 0.6  # two lecturers' missing points this similar are one point


def _compact(a: dict[str, Any], baseline: bool, subs: int = 4) -> dict[str, Any]:
    return {
        "lesson_id": a["lesson_id"], "who": a.get("person"), "role": a.get("role"),
        "BASELINE": baseline, "title": a.get("title"), "track": a.get("track"),
        "summary": a.get("summary", "")[:600],
        "topics": a.get("topics") or [{"name": p["title"], "start": p["start"], "end": p["end"],
                                        "subpoints": p["subpoints"][:min(subs, 3)]} for p in a.get("timeline", [])],
        "timeline": [{"start": p["start"], "end": p["end"], "title": p["title"], "subpoints": p["subpoints"][:subs]}
                     for p in a.get("timeline", [])],
        "tasks": a.get("tasks", []),
    }


def _payload(base: list[dict[str, Any]], others: list[dict[str, Any]]) -> str:
    """All the lectures, always whole JSON. Too long: every lecture gets shorter, so none of them is cut off."""
    text = ""
    for subs, step in ((4, 1), (3, 1), (2, 1), (1, 1), (0, 1), (0, 2), (0, 4), (0, 8)):
        lectures = [_compact(a, i < len(base), subs) for i, a in enumerate(base + others)]
        for i, lec in enumerate(lectures):
            lec["lesson_id"] = _alias(i)
            if subs < 4:  # the timeline already says it
                lec["topics"] = [{k: v for k, v in t.items() if k != "subpoints"} if isinstance(t, dict) else t
                                 for t in lec["topics"]][::step]
            lec["timeline"] = lec["timeline"][::step]
        text = json.dumps(lectures, ensure_ascii=False)
        if len(text) <= PROMPT_CHARS:
            break
    return text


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


def _compare(chain: Chain, base: list[dict[str, Any]], others: list[dict[str, Any]],
            topic: str = "") -> dict[str, Any]:
    allx = base + others
    resolve = _resolver(allx)
    other_ids = [a["lesson_id"] for a in others]
    names = {_alias(i): f"{a.get('person', '')} – {a.get('title', '')}" for i, a in enumerate(allx)}
    payload = _payload(base, others)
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


def _merge(rows: list[dict[str, Any]], more: list[dict[str, Any]], key: str) -> None:
    """Adds the points that aren't there yet; one that is there gets the other lecturer's name too."""
    for r in more:
        same = next((x for x in rows if cosine(x.get("point", ""), r.get("point", "")) >= SAME_POINT), None)
        if same is None:
            rows.append(r)
        elif r.get(key) and r[key] != same.get(key) and r[key] not in same.setdefault("also", []):
            same["also"].append(r[key])


def compare(chain: Chain, base: list[dict[str, Any]], others: list[dict[str, Any]],
            topic: str = "") -> dict[str, Any]:
    """All the lectures together for the overall picture, then each other lecturer alone against the baseline:
    in one long comparison the models pick a few lecturers and say nothing about the rest."""
    res = _compare(chain, base, others, topic)
    if len(others) < 2:
        return res
    for o in others:
        one = _compare(chain, base, [o], topic)
        _merge(res["missing_from_mine"], one["missing_from_mine"], "from_lesson")
        who = o.get("person") or o.get("title") or ""
        new = [{**d, "point": f"{d.get('point', '')} ({who})"} for d in one["explained_differently"]
               if not any(cosine(d.get("point", ""), x.get("point", "")) >= SAME_POINT for x in res["explained_differently"])]
        res["explained_differently"] += new
        have = {(t.get("lesson"), t.get("text")) for t in res["tasks"]["practice"]}
        if not any(t.get("lesson") == o["lesson_id"] for t in res["tasks"]["practice"]):
            res["tasks"]["practice"] += [t for t in one["tasks"]["practice"] if (t.get("lesson"), t.get("text")) not in have]
        if one["source"] in WEAK_MODELS | {"extractive"} and res["source"] != "extractive":
            res["source"] = one["source"]  # the weakest part decides if it's made again
    rank = {"high": 0, "medium": 1, "low": 2}
    res["missing_from_mine"].sort(key=lambda m: rank.get(str(m.get("importance")), 1))
    return res
