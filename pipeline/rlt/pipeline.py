"""Run one job from the bot: analyze lessons (once each), compare, deliver."""
from __future__ import annotations

import json
import math
import os
import shutil
import time
from typing import Any

from . import brief, media, pdf, vision
from .analyze import analyze_lesson
from .bridge import Bridge
from .compare import compare
from .config import Config
from .docs import any_text
from .drive import GOOGLE_DOC, GOOGLE_SLIDES, Drive
from .llm import Chain
from .parts import lesson_videos, same_videos, signature
from .quality import WEAK_MODELS, is_complete, problems
from .telegram import Telegram, esc
from .terms import fix_transcript
from .transcribe import Segment, Transcript, transcribe
from .util import log

DOC_EXT = {"application/pdf": ".pdf",
           "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
           "text/plain": ".txt"}


def process_media(cfg: Config, chain: Chain, lesson: dict[str, Any], videos: list[str], doc_paths: list[str],
                  workdir: str, before: dict[str, Any] | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Everything after the files are on local disk. Returns (analysis, screenshots).
    before: an unfinished analysis of the same videos; its transcript and good chunks are used again."""
    durations = [media.duration(v) for v in videos]
    names = [v.get("name", "") for v in lesson_videos(lesson)] if len(videos) > 1 else [""]
    parts: list[dict[str, Any]] = []
    chunks: list[media.AudioChunk] = []
    frames: list[media.Keyframe] = []
    for i, (video, dur) in enumerate(zip(videos, durations)):
        # Whole seconds, so a time written as mm:ss never falls back into the previous video.
        start = math.ceil(parts[-1]["end"]) if parts else 0
        parts.append({"name": names[i], "start": start, "end": start + dur})
        for ch in media.audio_chunks(video, os.path.join(workdir, "audio", str(i)), cfg.chunk_seconds):
            chunks.append(media.AudioChunk(len(chunks), start + ch.start, start + ch.end, ch.path))
        if media.has_video(video):
            limit = max(1, round(cfg.max_keyframes * dur / sum(durations)))
            times = media.keyframe_times(video, min_gap=cfg.keyframe_min_gap, max_gap=cfg.keyframe_max_gap, limit=limit)
            for f in media.grab_frames(video, times, os.path.join(workdir, "frames", str(i))):
                f.t += start
                frames.append(f)
    total = parts[-1]["end"]
    kept = _transcript(before)
    tr = kept or transcribe(cfg, chunks)
    frames = vision.dedupe(vision.ocr_frames(frames))
    if kept:
        term_fixes = before["term_fixes"]
        log("transcript kept from last time")
    else:
        term_fixes = fix_transcript(tr.segments, [(f.t, f.ocr) for f in frames])
        log(f"terms: {len(term_fixes)} corrected")
    docs_text = "\n".join(t for t in (any_text(p) for p in doc_paths) if t)
    a = analyze_lesson(chain, lesson, tr, frames, docs_text, total, cfg.chunk_seconds, cfg.images_per_chunk,
                       [(p["start"], p["end"]) for p in parts], done=before.get("chunks") if kept else None)
    if len(parts) > 1:
        a["parts"] = parts
    a["term_fixes"] = term_fixes[:300]
    a["asr_engines"] = sorted(set(tr.engines))
    shots = [{"t": f.t, "path": f.path} for f in frames]
    return a, shots


def _transcript(a: dict[str, Any] | None) -> Transcript | None:
    """The finished transcript of an unfinished analysis. Older ones, without the term corrections, are made again."""
    if not a or "term_fixes" not in a or a.get("audio_missing") or not a.get("transcript") or "none" in a.get("asr_engines", ["none"]):
        return None
    return Transcript([Segment(s["start"], s["end"], s["text"]) for s in a["transcript"]], list(a["asr_engines"]))


def _fetch_lesson_files(drive: Drive, lesson: dict[str, Any], workdir: str) -> tuple[list[str], list[str]]:
    videos = []
    for i, v in enumerate(lesson_videos(lesson)):
        meta = drive.meta(v["id"])
        if not meta.get("md5Checksum") and not meta.get("size"):
            raise RuntimeError("video_not_ready")
        ext = os.path.splitext(meta.get("name", ""))[1] or ".mp4"
        videos.append(drive.download(v["id"], os.path.join(workdir, f"video{i}{ext}"),
                                     int(meta["size"]) if meta.get("size") else None))
    docs = []
    for i, d in enumerate(lesson.get("docs", [])):
        mt = d.get("mimeType", "")
        try:
            if mt in (GOOGLE_SLIDES, GOOGLE_DOC):
                docs.append(drive.export(d["id"], "application/pdf", os.path.join(workdir, f"doc{i}.pdf")))
            elif mt in DOC_EXT or os.path.splitext(d.get("name", ""))[1].lower() in (".pdf", ".pptx", ".txt"):
                ext = DOC_EXT.get(mt) or os.path.splitext(d["name"])[1].lower()
                docs.append(drive.download(d["id"], os.path.join(workdir, f"doc{i}{ext}")))
        except Exception as e:  # noqa: BLE001
            log(f"doc {i} skipped ({type(e).__name__})")
    return videos, docs


def _merge_glossary(old: list[dict[str, Any]] | None, analyses: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = {g["term"].lower(): g for g in (old or []) if g.get("term")}
    for a in analyses:
        for t in a.get("terms", []):
            k = t["term"].lower()
            if k not in out or (not out[k].get("meaning") and t.get("meaning")):
                out[k] = {"term": t["term"], "meaning": t.get("meaning", ""), "first_seen": a.get("lesson_id")}
    return sorted(out.values(), key=lambda g: g["term"].lower())


class _NoReport:
    """A job the bot didn't start: get tokens from it, but don't report done/failed for an id it doesn't know."""
    def __init__(self, bridge: Bridge):
        self._b = bridge
        self.token = bridge.token

    def done(self, *a: Any) -> None:
        pass

    def fail(self, *a: Any) -> None:
        pass


class _Silent:
    """Stands in for Telegram when the results go to his PC instead (the PC sends them with the download)."""
    def send(self, *a: Any, **k: Any) -> None:
        pass

    def send_file(self, *a: Any, **k: Any) -> None:
        pass


def run_job(cfg: Config, job_id: str, bridge: Bridge | None = None, job: dict[str, Any] | None = None,
            quiet: bool = False, out: dict[str, Any] | None = None, deadline: float | None = None,
            strict: bool = False) -> dict[str, Any]:
    """job: given directly (watch/newest) instead of asked from the bot; then the bot isn't told about it.
    quiet: send nothing on Telegram. out: collects the PDFs made ({"briefs": {id: path}, "compares": [(path, c)], "analyses": {id: a}}).
    deadline: after this time no further lecture is started, except the first; the comparison uses what is ready.
    strict: the weak local model may only write the first lecture's brief. A lecture the good models didn't finish
    stays out of the comparison, and the next run goes on from where it stopped."""
    bridge = bridge or Bridge(cfg)
    from_bot = job is None
    if job is None:
        job = bridge.job(job_id)
    if not from_bot:
        bridge = _NoReport(bridge)
    out = out if out is not None else {}
    out.setdefault("briefs", {})
    out.setdefault("compares", [])
    analyses: dict[str, dict[str, Any]] = out.setdefault("analyses", {})
    tg = _Silent() if quiet else Telegram(cfg, job["chat_id"])
    drive = Drive(cfg.drive_api, bridge.token)
    results = job["results_folder_id"]
    chain = Chain(cfg)
    kind = job.get("type", "analyze")
    if "store_pdf" in job:  # the bot's setting wins over the repo variable
        cfg.store_pdf_in_drive = bool(job["store_pdf"])
    os.makedirs(cfg.workdir, exist_ok=True)
    started = time.time()
    summary: dict[str, Any] = {"lessons": [], "compare": None, "type": kind}
    try:
        if kind == "export_all":
            _export_all(cfg, drive, tg, results, summary)
            bridge.done(job_id, summary)  # without this the bot later reports the job as stuck
            return summary
        if kind == "map":
            m = job.get("map") or {}
            p = pdf.map_pdf(m, os.path.join(cfg.workdir, "map.pdf"))
            tg.send(brief.map_note(m))
            tg.send_file(p, "الخريطة: مين بيشرح إيه")
            bridge.done(job_id, summary)
            return summary

        for n, lesson in enumerate(job.get("lessons", []), 1):
            lid = lesson["lesson_id"]
            name = f"analysis_{lid}.json"
            stored = None if job.get("force") else drive.read_json(results, name)
            if stored and is_complete(stored) and same_videos(stored, lesson):
                # Folders can be renamed after the analysis: show the names the bot shows now.
                stored.update({k: lesson[k] for k in ("title", "person", "role", "date") if lesson.get(k)})
                analyses[lid] = stored
                log(f"lesson {n}: using stored analysis")
                if lesson.get("send_brief"):
                    tg.send(brief.lesson_note(stored))
                    wd0 = os.path.join(cfg.workdir, f"s{n}")
                    os.makedirs(wd0, exist_ok=True)
                    p = pdf.lesson_pdf(stored, [], os.path.join(wd0, f"{lid}.pdf"), cfg.pdf_max_shots)
                    tg.send_file(p, brief.caption(stored), brief.file_name(stored))
                    out["briefs"][lid] = p
                summary["lessons"].append(_lesson_summary(stored, cached=True))
                continue
            if deadline and n > 1 and time.time() > deadline:
                log(f"lesson {n}: left for the next run")
                continue
            tg.send(f"⏳ بحلل: <b>{esc(lesson.get('person'))} – {esc(lesson.get('title'))}</b> ({n}/{len(job['lessons'])})")
            wd = os.path.join(cfg.workdir, f"l{n}")
            shutil.rmtree(wd, ignore_errors=True)
            os.makedirs(wd)
            videos, docs = _fetch_lesson_files(drive, lesson, wd)
            chain.strict = strict and n > 1
            before = stored if stored and same_videos(stored, lesson) else None
            a, shots = process_media(cfg, chain, lesson, videos, docs, wd, before)
            a["videos"] = signature(lesson)
            for v in videos:
                os.remove(v)  # free runner disk; nothing is ever copied to his Drive
            drive.upload_json(results, name, a)
            summary["lessons"].append(_lesson_summary(a))
            if strict and n > 1 and set(a.get("sources") or []) & (WEAK_MODELS | {"extractive"}):
                log(f"lesson {n}: not finished, the next run goes on")
                shutil.rmtree(wd, ignore_errors=True)
                continue
            analyses[lid] = a
            if lesson.get("send_brief", True):
                p = pdf.lesson_pdf(a, shots, os.path.join(wd, f"{lid}.pdf"), cfg.pdf_max_shots)
                tg.send(brief.lesson_note(a))
                tg.send_file(p, brief.caption(a), brief.file_name(a))
                out["briefs"][lid] = p
                if cfg.store_pdf_in_drive:
                    with open(p, "rb") as fh:
                        drive.upload(results, f"lecture_{lid}.pdf", fh.read(), "application/pdf")
            shutil.rmtree(os.path.join(wd, "audio"), ignore_errors=True)

        chain.strict = strict
        specs = job.get("compares") or ([job["compare"]] if job.get("compare") else [])
        for i, cmp_spec in enumerate(specs):
            cname = f"compare_{job_id}" + (f"_{i + 1}" if i else "")
            base = [analyses[x] for x in cmp_spec.get("baseline", []) if x in analyses]
            others = [analyses[x] for x in cmp_spec.get("others", []) if x in analyses]
            if base and others:
                c = compare(chain, base, others, cmp_spec.get("topic", ""))
                own = [x for x in job.get("lessons", []) if x["lesson_id"] in cmp_spec.get("baseline", [])]
                if own and not any(x.get("is_mine") for x in own):
                    c["baseline_who"] = own[0].get("person") or "المحاضرة دي"  # not his own lecturer
                # Matching lectures that aren't analyzed yet: the PDF names them instead of looking final.
                people = {x["lesson_id"]: x.get("person") or x.get("title", "") for x in job.get("lessons", [])}
                c["pending"] = [people.get(x, "") for x in cmp_spec.get("others", []) if x not in analyses]
                c["job_id"] = job_id
                drive.upload_json(results, f"{cname}.json", c)
                p = pdf.compare_pdf(c, analyses, os.path.join(cfg.workdir, f"{cname}.pdf"))
                out["compares"].append((p, c))
                tg.send(brief.compare_note(c, analyses))
                topic = c.get("topic") or "، ".join(brief.label(x) for x in base + others)
                tg.send_file(p, f"المقارنة كاملة: {topic}", brief.safe_name(f"مقارنة - {topic}"))
                if cfg.store_pdf_in_drive:
                    with open(p, "rb") as fh:
                        drive.upload(results, f"{cname}.pdf", fh.read(), "application/pdf")
                summary["compare"] = {"source": c["source"], "missing": len(c["missing_from_mine"]),
                                      "same_track": c.get("same_track", True)}
            else:
                tg.send("⚠️ المقارنة محتاجة محاضرة من محاضرك ومحاضرة تانية على الأقل.")

        if analyses:
            old = drive.read_json(results, "glossary.json")
            drive.upload_json(results, "glossary.json", _merge_glossary(old, list(analyses.values())))

        if chain.used == {} and chain.errors:
            tg.send("🚨 <b>كل خدمات الذكاء الاصطناعي فشلت في التشغيلة دي.</b>\n"
                    "النتيجة اتعملت بطريقة مبسطة. اتأكد من المفاتيح أو جرب تاني بعد شوية من «⚙️ الإعدادات ← إعادة تحليل».")
        else:
            weak = [f"• {esc(brief.label(a))}: {'، و'.join(problems(a))}" for a in analyses.values() if not is_complete(a)]
            if weak:
                tg.send("⚠️ <b>تحليل مش كامل:</b>\n" + "\n".join(weak) + "\nتقدر تعيد تحليل المحاضرة بعدين.")
        summary["providers"] = dict(chain.used)
        summary["minutes"] = round((time.time() - started) / 60, 1)
        bridge.done(job_id, summary)
        return summary
    except Exception as e:
        code = type(e).__name__ + (f": {e}" if isinstance(e, RuntimeError) and len(str(e)) < 60 else "")
        log(f"job failed: {code}")
        tg.send(f"❌ التشغيلة وقفت ({esc(code)}). مفيش حاجة اتمسحت؛ تقدر تعيدها من البوت.")
        bridge.fail(job_id, code)
        raise


def _lesson_summary(a: dict[str, Any], cached: bool = False) -> dict[str, Any]:
    return {"lesson_id": a["lesson_id"], "status": a.get("status"), "track": a.get("track"),
            "topics": [t["name"] for t in a.get("topics", [])][:15] or [p["title"] for p in a.get("timeline", [])][:15],
            "tasks": len(a.get("tasks", [])), "cached": cached}


def _export_all(cfg: Config, drive: Drive, tg: Telegram, results: str, summary: dict[str, Any]) -> dict[str, Any]:
    analyses = []
    for f in drive.children(results):
        if f["name"].startswith("analysis_") and f["name"].endswith(".json"):
            a = drive.read_json(results, f["name"])
            if a:
                analyses.append(a)
    glossary = drive.read_json(results, "glossary.json") or []
    p = pdf.export_pdf(analyses, glossary, os.path.join(cfg.workdir, "export_all.pdf"))
    tg.send(f"📦 الأرشيف كله: {len(analyses)} محاضرة و{len(glossary)} مصطلح.")
    tg.send_file(p, "أرشيف الدبلومة")
    with open(p, "rb") as fh:
        drive.upload(results, "export_all.pdf", fh.read(), "application/pdf")
    summary["exported"] = len(analyses)
    return summary
