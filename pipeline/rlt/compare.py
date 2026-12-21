"""Compare stored lesson analyses. Baseline = the student's own lecturer/mentor."""
from __future__ import annotations

import json
from typing import Any

from . import prompts
from .llm import AllFailed, Chain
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


def _validate(d: Any) -> None:
    if not isinstance(d, dict) or "missing_from_mine" not in d:
        raise ValueError("compare shape")


def compare(chain: Chain, base: list[dict[str, Any]], others: list[dict[str, Any]],
            topic: str = "") -> dict[str, Any]:
    lectures = [_compact(a, True) for a in base] + [_compact(a, False) for a in others]
    ids = {a["lesson_id"] for a in base + others}
    payload = json.dumps(lectures, ensure_ascii=False)[:90000]
    try:
        res, src = chain.ask_json(prompts.SYSTEM,
                                  prompts.COMPARE.format(topic=topic or "the whole lessons", lectures=payload),
                                  validate=_validate)
    except AllFailed:
        res, src = extractive_compare(base, others), "extractive"
    # Clean up: keep only known lesson ids and normalized times.
    def fix(rows, key):
        out = []
        for r in rows or []:
            if not isinstance(r, dict):
                continue
            if key and r.get(key) not in ids:
                continue
            for tk in ("start", "end"):
                if tk in r:
                    r[tk] = fmt_ts(parse_ts(r[tk]))
            out.append(r)
        return out
    res["missing_from_mine"] = fix(res.get("missing_from_mine"), "from_lesson")
    res["only_in_mine"] = fix(res.get("only_in_mine"), "lesson")
    res["watch_list"] = fix(res.get("watch_list"), "lesson")
    tasks = res.get("tasks") or {}
    res["tasks"] = {"required": fix(tasks.get("required"), ""), "practice": fix(tasks.get("practice"), "")}
    res.setdefault("explained_differently", [])
    res.setdefault("verdict", {})
    res.setdefault("tracks", [])
    res.setdefault("same_track", True)
    res["source"] = src
    res["topic"] = topic
    res["baseline"] = [a["lesson_id"] for a in base]
    res["others"] = [a["lesson_id"] for a in others]
    return res
