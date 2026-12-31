"""Turn transcript + screen text into a lesson analysis (timeline, tasks, terms, gaps)."""
from __future__ import annotations

import json
import re
from typing import Any

from . import prompts
from .llm import AllFailed, Chain
from .media import Keyframe
from .quality import WEAK_MODELS
from .textutil import cosine, keywords, tokens
from .transcribe import Transcript
from .util import fmt_ts, log, parse_ts

TASK_WORDS = re.compile(
    r"\b(task|tasks|assignment|homework|deadline|submit|exercise|practice)\b|تاسك|واجب|مطلوب|تسليم|تمرين|سلم|هتعمل|اعمل",
    re.I)
TRACKS = {
    "Excel": ["excel", "vlookup", "xlookup", "pivot", "sheet", "اكسل", "اكسيل", "formula"],
    "SQL": ["sql", "select", "join", "query", "table", "database", "where"],
    "Power BI": ["power", "bi", "dax", "measure", "dashboard", "visual", "powerbi"],
    "Python": ["python", "pandas", "numpy", "dataframe", "jupyter", "matplotlib", "بايثون"],
    "Statistics": ["mean", "median", "variance", "statistics", "distribution", "احصاء"],
    "Tableau": ["tableau"],
    "Orientation": ["orientation", "diploma", "course", "roadmap", "اورينتيشن", "الدبلومه"],
}


def guess_track(text: str) -> str:
    toks = tokens(text)
    if not toks:
        return "Other"
    score = {k: sum(toks.count(w) for w in ws) for k, ws in TRACKS.items()}
    best = max(score, key=score.get)
    return best if score[best] >= 2 else "Other"


def _window_lines(tr: Transcript, a: float, b: float) -> str:
    return "\n".join(f"[{fmt_ts(s.start)}] {s.text}" for s in tr.segments if a <= s.start < b) or "(no speech)"


def _screen_lines(frames: list[Keyframe], a: float, b: float, limit: int = 2500) -> str:
    lines = [f"[{fmt_ts(f.t)}] {f.ocr[:400]}" for f in frames if a <= f.t < b and f.ocr]
    text = "\n".join(lines)
    return text[:limit] or "(no readable screen text)"


def _norm_point(p: dict[str, Any], a: float, b: float) -> dict[str, Any] | None:
    title = str(p.get("title") or p.get("name") or "").strip()
    if not title:
        return None
    s = parse_ts(p.get("start", a))
    e = parse_ts(p.get("end", b))
    s = min(max(s, a), b)
    e = min(max(e, s), b) if e else b
    subs = [str(x).strip() for x in (p.get("subpoints") or []) if str(x).strip()]
    imp = str(p.get("importance", "medium")).lower()
    if imp not in ("high", "medium", "low"):
        imp = "medium"
    return {"start": s, "end": e, "title": title, "subpoints": subs[:8], "importance": imp,
            "explain": str(p.get("explain") or "").strip(), "example": str(p.get("example") or "").strip()}


def _norm_list(items: Any, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []
    for it in items or []:
        if isinstance(it, str):
            it = {keys[0]: it}
        if not isinstance(it, dict):
            continue
        row = {k: str(it.get(k, "") or "").strip() for k in keys}
        if row[keys[0]]:
            out.append(row)
    return out


def _validate_chunk(d: Any) -> None:
    if not isinstance(d, dict) or not isinstance(d.get("points"), list):
        raise ValueError("chunk shape")


def _validate_reduce(d: Any) -> None:
    if not isinstance(d, dict) or not isinstance(d.get("topics"), list):
        raise ValueError("reduce shape")


# ---------- no-AI fallback (always works, lower quality) ----------

def extractive_chunk(tr: Transcript, frames: list[Keyframe], a: float, b: float) -> dict[str, Any]:
    segs = [s for s in tr.segments if a <= s.start < b]
    points = []
    step = 180.0
    t = a
    while t < b:
        win = [s for s in segs if t <= s.start < t + step]
        shots = [f for f in frames if t <= f.t < t + step and f.ocr]
        text = " ".join(s.text for s in win)
        if text or shots:
            head = shots[0].ocr.split("  ")[0][:80] if shots else ""
            kw = ", ".join(keywords(text + " " + " ".join(f.ocr for f in shots), 5))
            title = head or kw or "جزء من المحاضرة"
            subs = [s.text[:160] for s in win[:4]]
            points.append({"start": fmt_ts(t), "end": fmt_ts(min(b, t + step)), "title": title,
                           "subpoints": subs, "importance": "medium"})
        t += step
    tasks = [{"text": s.text[:240], "time": fmt_ts(s.start), "deadline": ""} for s in segs if TASK_WORDS.search(s.text)]
    screen_only = []
    for f in frames:
        if not (a <= f.t < b) or not f.ocr:
            continue
        near = " ".join(s.text for s in tr.segments if abs(s.start - f.t) <= 120)
        if near and cosine(near, f.ocr) < 0.08 and len(tokens(f.ocr)) >= 4:
            screen_only.append({"time": fmt_ts(f.t), "text": f.ocr[:200]})
    eng = [w for w in keywords(" ".join(f.ocr for f in frames if a <= f.t < b), 8) if re.fullmatch(r"[a-z]{3,}", w)]
    terms = [{"term": w, "meaning": ""} for w in eng[:5]]
    return {"points": points, "tasks": tasks, "terms": terms, "screen_only": screen_only[:6], "said_only": []}


def extractive_reduce(chunks: list[dict[str, Any]], all_text: str) -> dict[str, Any]:
    topics = []
    for c in chunks:
        for p in c["points"]:
            topics.append({"name": p["title"], "start": p["start"], "end": p["end"], "subpoints": p["subpoints"][:3]})
    return {"summary": "ملخص آلي بسيط (من غير ذكاء اصطناعي): " + "، ".join(keywords(all_text, 10)),
            "track": guess_track(all_text), "topics": topics, "key_takeaways": [], "tasks": [], "terms": []}


# ---------- main ----------

def _windows(start: float, end: float, size: int) -> list[tuple[float, float]]:
    dur = end - start
    n = max(1, int(dur // size) + (1 if dur % size > 5 else 0))
    return [(start + i * size, end if i == n - 1 else start + (i + 1) * size) for i in range(n)]


def analyze_lesson(chain: Chain, lesson: dict[str, Any], tr: Transcript, frames: list[Keyframe],
                   docs_text: str, total: float, chunk_seconds: int,
                   images_per_chunk: int = 4, parts: list[tuple[float, float]] | None = None,
                   done: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """parts: (start, end) of each video on the running clock; no window crosses from one video to the next.
    done: chunks of an unfinished analysis of the same videos; the good ones aren't asked for again."""
    ready = {(round(c["start"]), round(c["end"])): c for c in done or []
             if c.get("source") not in WEAK_MODELS | {"extractive"}}
    title = lesson.get("title", "")
    person = lesson.get("person", "")
    role = "محاضر" if lesson.get("role") == "lecturer" else "منتور"
    chunks: list[dict[str, Any]] = []
    used_ai = 0
    windows = [w for s, e in parts or [(0, total)] for w in _windows(s, e, chunk_seconds)]
    n = len(windows)
    for i, (a, b) in enumerate(windows):
        if (round(a), round(b)) in ready:
            chunks.append({**ready[(round(a), round(b))], "index": i})
            used_ai += 1
            log(f"chunk {i+1}/{n} kept from last time")
            continue
        docs = ""
        if i == 0 and docs_text:
            docs = "\nSlides / files of this lesson (excerpt):\n" + docs_text[:3000] + "\n"
        prompt = prompts.CHUNK.format(title=title, person=person, role=role, a=fmt_ts(a), b=fmt_ts(b),
                                      transcript=_window_lines(tr, a, b)[:14000],
                                      screen=_screen_lines(frames, a, b), docs=docs)
        win_frames = [f for f in frames if a <= f.t < b]
        step = max(1, len(win_frames) // max(1, images_per_chunk))
        images = [f.path for f in win_frames[::step]][:images_per_chunk]
        try:
            raw, prov = chain.ask_json(prompts.SYSTEM, prompt, images, validate=_validate_chunk)
            used_ai += 1
            src = prov
        except AllFailed:
            raw, src = extractive_chunk(tr, frames, a, b), "extractive"
        pts = [p for p in (_norm_point(x, a, b) for x in raw.get("points", []) if isinstance(x, dict)) if p]
        chunks.append({
            "index": i, "start": a, "end": b, "source": src,
            "points": [{**p, "start": fmt_ts(p["start"]), "end": fmt_ts(p["end"])} for p in pts],
            "tasks": _norm_list(raw.get("tasks"), ("text", "time", "deadline")),
            "terms": _norm_list(raw.get("terms"), ("term", "meaning")),
            "screen_only": _norm_list(raw.get("screen_only"), ("text", "time")),
            "said_only": _norm_list(raw.get("said_only"), ("text", "time")),
        })
        log(f"chunk {i+1}/{n} analyzed by {src}")

    all_text = " ".join(s.text for s in tr.segments) + " " + " ".join(f.ocr for f in frames) + " " + docs_text[:5000]
    compact = [{k: c[k] for k in ("start", "end", "points", "tasks", "terms")} for c in chunks]
    for c in compact:
        c["start"], c["end"] = fmt_ts(c["start"]), fmt_ts(c["end"])
    notes = json.dumps(compact, ensure_ascii=False)
    try:
        red, red_src = chain.ask_json(
            prompts.SYSTEM,
            prompts.REDUCE.format(duration=int(total // 60), title=title, person=person, role=role,
                                  docs=("Slides excerpt:\n" + docs_text[:4000]) if docs_text else "",
                                  notes=notes[:60000]),
            validate=_validate_reduce)
        used_ai += 1
    except AllFailed:
        red, red_src = extractive_reduce(chunks, all_text), "extractive"

    # Tasks / terms: take reduce's deduped lists, fall back to the union of chunk lists.
    tasks = _norm_list(red.get("tasks"), ("text", "time", "deadline")) or \
        [t for c in chunks for t in c["tasks"]]
    terms = _norm_list(red.get("terms"), ("term", "meaning")) or \
        [t for c in chunks for t in c["terms"]]
    seen = set()
    uniq_terms = []
    for t in terms:
        k = t["term"].lower()
        if k not in seen:
            seen.add(k)
            uniq_terms.append(t)
    topics = []
    for t in red.get("topics", []):
        if isinstance(t, dict) and (t.get("name") or t.get("title")):
            topics.append({"name": str(t.get("name") or t.get("title")),
                           "start": fmt_ts(parse_ts(t.get("start", 0))), "end": fmt_ts(parse_ts(t.get("end", 0))),
                           "subpoints": [str(x) for x in (t.get("subpoints") or [])][:8],
                           "explain": str(t.get("explain") or "").strip(),
                           "example": str(t.get("example") or "").strip(),
                           "tip": str(t.get("tip") or "").strip()})
    track = str(red.get("track") or "").strip() or guess_track(all_text)
    sources = sorted({c["source"] for c in chunks} | {red_src})
    status = "partial" if used_ai else "no_ai"
    if not tr.missing and not set(sources) & (WEAK_MODELS | {"extractive"}):
        status = "full"
    return {
        **({} if status == "full" else {"chunks": chunks}),  # the next try goes on from here
        "schema": 1,
        "lesson_id": lesson.get("lesson_id"),
        "title": title, "person": person, "role": lesson.get("role", ""), "date": lesson.get("date", ""),
        "is_mine": bool(lesson.get("is_mine")),
        "duration_sec": round(total),
        "status": status, "sources": sources,
        "audio_missing": [{"start": round(s), "end": round(e)} for s, e in tr.missing],
        "summary": str(red.get("summary", "")),
        "track": track,
        "topics": topics,
        "key_takeaways": [str(x) for x in red.get("key_takeaways", [])][:10],
        "timeline": [p for c in chunks for p in c["points"]],
        "tasks": tasks,
        "terms": uniq_terms,
        "screen_only": [x for c in chunks for x in c["screen_only"]],
        "said_only": [x for c in chunks for x in c["said_only"]],
        "keyframes": [{"t": round(f.t, 1), "ocr": f.ocr[:300]} for f in frames],
        "transcript": [{"start": round(s.start, 1), "end": round(s.end, 1), "text": s.text} for s in tr.segments],
        "docs_excerpt": docs_text[:4000],
    }
