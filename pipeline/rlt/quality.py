"""How complete a stored analysis really is, and how to say so in one place."""
from __future__ import annotations

from typing import Any

WEAK_MODELS = {"ollama"}  # the small model on the runner: works, but its briefs are poor


def problems(a: dict[str, Any]) -> list[str]:
    """Reasons (Egyptian Arabic) why this analysis is not complete; empty list = complete.

    Also catches analyses stored before `audio_missing` existed, through their engine names.
    """
    out = []
    sources = set(a.get("sources") or [])
    gaps = a.get("audio_missing") or []
    if gaps:
        mins = round(sum(g["end"] - g["start"] for g in gaps) / 60)
        out.append(f"فيه حوالي {max(1, mins)} دقيقة من الصوت متفرغتش")
    elif "none" in (a.get("asr_engines") or []):
        out.append("فيه أجزاء من الصوت متفرغتش")
    if a.get("status") == "no_ai":
        out.append("التحليل اتعمل من غير ذكاء اصطناعي (الخدمات كانت واقفة)")
    elif "extractive" in sources:
        out.append("جزء من التحليل اتعمل من غير ذكاء اصطناعي (الخدمات كانت مشغولة)")
    if sources & WEAK_MODELS:
        out.append("جزء من التحليل اتعمل بموديل صغير وضعيف")
    if not out and a.get("status") not in (None, "", "full"):
        out.append("التحليل مش كامل")
    return out


def is_complete(a: dict[str, Any]) -> bool:
    return a.get("status") == "full" and not problems(a)
