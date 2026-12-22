"""Lessons recorded as several videos.

The analysis uses one running clock over all the videos. What the student reads is
"video 2, 05:10", because that is what they can open and seek to.
"""
from __future__ import annotations

from typing import Any

from .util import fmt_ts, parse_ts


def lesson_videos(lesson: dict[str, Any]) -> list[dict[str, Any]]:
    """Videos of a job's lesson in order (jobs from older bot versions carry only one)."""
    return lesson.get("videos") or [lesson["video"]]


def signature(lesson: dict[str, Any]) -> list[str]:
    return [v.get("md5") or v["id"] for v in lesson_videos(lesson)]


def same_videos(stored: dict[str, Any], lesson: dict[str, Any]) -> bool:
    """Was this stored analysis made from exactly these videos?

    Analyses stored before `videos` existed covered one video only.
    """
    want = signature(lesson)
    return stored["videos"] == want if stored.get("videos") else len(want) == 1


def _part(parts: list[dict[str, Any]], t: float) -> int:
    return max((i for i, p in enumerate(parts) if p["start"] <= t), default=0)


def split(a: dict[str, Any] | None, t: Any) -> tuple[int, str]:
    """(video number, time inside that video); number 0 when the lesson is one video."""
    sec = parse_ts(t)
    parts = (a or {}).get("parts") or []
    if len(parts) < 2:
        return 0, fmt_ts(sec)
    i = _part(parts, sec)
    return i + 1, fmt_ts(sec - parts[i]["start"])


def split_range(a: dict[str, Any] | None, start: Any, end: Any) -> tuple[tuple[int, str], tuple[int, str]]:
    first, last = split(a, start), split(a, end)
    s, e = parse_ts(start), parse_ts(end)
    if last[0] != first[0] and e > s:
        # Ending exactly where the next video starts means the end of this one.
        parts = a["parts"]  # type: ignore[index]
        i = _part(parts, e - 1)
        last = i + 1, fmt_ts(min(e, parts[i]["end"]) - parts[i]["start"])
    return first, last


def at(a: dict[str, Any] | None, t: Any) -> str:
    n, ts = split(a, t)
    return f"فيديو {n} عند {ts}" if n else ts


def blocks(a: dict[str, Any], total: float, size: float) -> list[tuple[float, float]]:
    """Fixed-size windows over the lesson that never mix two videos."""
    parts = a.get("parts") or []
    starts = [p["start"] for p in parts] or [0.0]
    out = []
    for i, s in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else total + 0.001
        t = s
        while t < end:
            out.append((t, min(end, t + size)))
            t += size
    return out


def videos_list(a: dict[str, Any]) -> list[str]:
    """One line per video, for lessons recorded in more than one."""
    parts = a.get("parts") or []
    return [f"فيديو {i + 1}: {p.get('name') or ''} ({fmt_ts(p['end'] - p['start'])})"
            for i, p in enumerate(parts)] if len(parts) > 1 else []
