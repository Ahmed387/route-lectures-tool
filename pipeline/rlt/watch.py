"""Runs without the bot asking: works from the bot's saved catalog (state.json in the results folder).

  newest : analyze the newest uploaded lecture, compare it with the matching lecture of every
           other engineer, and send the brief + comparison PDFs on Telegram.
  watch  : for the lectures he wants on his PC (his lecturer's, plus any Mentors / English section),
           keep pc_manifest.json in the results folder up to date. For his lecturer's lectures it also
           makes the brief PDF and the "difference" PDF (what the other engineers said that this
           lecture didn't, and the other way round). The PC script downloads the lecture files and
           these PDFs, then sends them on Telegram itself, so nothing is sent from here.

Only ids and counts are logged: the repository and its logs are public.
"""
from __future__ import annotations

import html
import math
import os
import re
import time
from typing import Any

from . import brief
from .bridge import Bridge
from .config import Config
from .drive import Drive
from .pipeline import run_job
from .quality import WEAK_MODELS, is_complete
from .telegram import Telegram
from .util import log

RESULTS_NAME = "Route_Lectures_Results"
MATCH_MIN = 0.25
RETRY_HOURS = 12  # a weak brief (the good models were busy) is made again, at most this often
RETRY_MAX = 5
DIFF_VERSION = 3  # raise it when the comparison itself changes: the difference PDFs are then made again
DEFAULT_DOWNLOAD = r"ibrahim|ابراهيم|إبراهيم|mentors?|منتور|المنتور|english|انجليزي|إنجليزي|الانجليزي|الإنجليزي"
DEFAULT_ANALYZE = r"ibrahim|ابراهيم|إبراهيم"

# ---------------------------------------------------------------- text matching (same as the bot's Util.gs)
_STOP = set(("the a an and or of to in on for with is are was were be this that it as at by from we you i "
             "session lecture part lesson eng engineer okay ok one two "
             "في من على الى إلى عن مع هو هي ده دي دا اللي الي ان أن إن او أو و ما مش لا يا كده بس يعني محاضرة سيشن جلسة").split())


def _norm(t: str) -> str:
    t = str(t or "").lower()
    t = re.sub(r"[\u0610-\u061A\u064B-\u065F\u0670\u0640]", "", t)
    t = re.sub(r"[إأآا]", "ا", t).replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    return re.sub(r"[_\-./\\]+", " ", t)


def tokens(t: str) -> list[str]:
    out = []
    for tok in re.findall(r"[a-z0-9]+|[\u0621-\u064A]+", _norm(t)):
        if tok in _STOP or len(tok) < 2:
            continue
        if tok.startswith("ال") and len(tok) > 4:
            tok = tok[2:]
        if re.fullmatch(r"[a-z]{4,}s", tok) and not tok.endswith("ss"):
            tok = tok[:-1]
        out.append(tok)
    return out


def similarity(a: str, b: str) -> float:
    ca: dict[str, int] = {}
    cb: dict[str, int] = {}
    for x in tokens(a):
        ca[x] = ca.get(x, 0) + 1
    for x in tokens(b):
        cb[x] = cb.get(x, 0) + 1
    if not ca or not cb:
        return 0.0
    dot = sum(v * cb.get(k, 0) for k, v in ca.items())
    cos = dot / (math.sqrt(sum(v * v for v in ca.values())) * math.sqrt(sum(v * v for v in cb.values())))
    inter = len(set(ca) & set(cb))
    jac = inter / (len(ca) + len(cb) - inter)
    return max(cos, jac)


# ---------------------------------------------------------------- catalog helpers
def _lessons(st: dict[str, Any]) -> list[dict[str, Any]]:
    return [l for l in (st.get("lessons") or {}).values() if l.get("video")]


def _eng_name(st: dict[str, Any], l: dict[str, Any]) -> str:
    return ((st.get("engineers") or {}).get(l.get("eng")) or {}).get("name", "")


def _name(l: dict[str, Any]) -> str:
    return l.get("name") or l.get("title") or ""


def _text(l: dict[str, Any]) -> str:
    return _name(l) + " " + " ".join(l.get("topics") or [])


def fill_topics(drive: Drive, results: str, st: dict[str, Any]) -> None:
    """The bot only learns the topics of lectures it asked for itself. For the others, take them from the
    stored analyses, so a lecture called "Session 3" can still be matched."""
    have = {f["name"] for f in drive.children(results)}
    for l in _lessons(st):
        name = f"analysis_{l['id']}.json"
        if l.get("topics") or name not in have:
            continue
        a = drive.read_json(results, name) or {}
        l["topics"] = ([t["name"] for t in a.get("topics") or [] if t.get("name")]
                       or [p["title"] for p in a.get("timeline") or [] if p.get("title")])[:15]


def spec(st: dict[str, Any], l: dict[str, Any], send_brief: bool) -> dict[str, Any]:
    e = (st.get("engineers") or {}).get(l.get("eng")) or {}
    parts = l.get("videos") or [l["video"]]
    return {"lesson_id": l["id"], "title": l.get("title", ""), "person": e.get("name", ""),
            "role": e.get("role") or "lecturer",
            "is_mine": l.get("eng") in (st.get("my_lecturer"), st.get("my_mentor")),
            "date": l.get("date", ""), "video": {"id": l["video"]["id"], "name": l["video"].get("name", "")},
            "videos": [{"id": v["id"], "name": v.get("name", ""), "md5": v.get("md5", "")} for v in parts],
            "docs": l.get("docs") or [], "send_brief": send_brief}


_NUMBER = re.compile(r"(?:\b|_)(?:session|lecture|lec|s|سيشن|محاضره)\s*0*(\d{1,2})\b|^\s*\d{1,2}\.0*(\d{1,2})\b")
_SUBJECTS = {"excel": r"excel|اكسل", "powerbi": r"power\s*bi", "sql": r"sql", "python": r"python|بايثون",
             "statistics": r"statistic|احصاء", "tableau": r"tableau"}


def _number(l: dict[str, Any]) -> int | None:
    """2 for "Session 2", "Session_02", "Lec_2(...)", "[S2] ..." and "1.2 - ..." (the 2nd of subject 1)."""
    for t in (_norm(_name(l)), _name(l)):  # _norm turns the dot of "1.2" into a space
        m = _NUMBER.search(t)
        if m:
            return int(m[1] or m[2])
    return None


def _subjects(l: dict[str, Any]) -> set[str]:
    videos = " ".join(v.get("name") or "" for v in l.get("videos") or [])
    for text in (_name(l) + " " + (l.get("title") or ""), videos):  # the title includes the folder: "Session 2 (Excel)"
        got = {k for k, rx in _SUBJECTS.items() if re.search(rx, _norm(text))}
        if got:
            return got
    return set()


def _days_apart(a: dict[str, Any], b: dict[str, Any]) -> float:
    try:
        x, y = (time.mktime(time.strptime(str(l["date"])[:10], "%Y-%m-%d")) for l in (a, b))
    except (KeyError, ValueError):
        return math.inf
    return abs(x - y) / 86400


def same_session(a: dict[str, Any], b: dict[str, Any]) -> float:
    """"Session 2" and "Session_02" say nothing about their topic, and a lecture nobody analyzed yet has no topics.
    The engineers teach the same plan together, so the same number, subject and weeks mean the same lecture."""
    if _number(a) is None or _number(a) != _number(b):
        return 0.0
    sa, sb = _subjects(a), _subjects(b)
    if sa and sb:
        return 0.6 if sa & sb and _days_apart(a, b) <= 21 else 0.0
    return 0.4 if _days_apart(a, b) <= 10 else 0.0


def matches(st: dict[str, Any], lesson: dict[str, Any], skip: re.Pattern | None = None) -> list[dict[str, Any]]:
    """The best matching ready lecture of every other engineer (like the bot's suggestion)."""
    best: dict[str, tuple[float, dict[str, Any]]] = {}
    for o in _lessons(st):
        if o.get("eng") == lesson.get("eng") or not o.get("ready"):
            continue
        if skip and skip.search(_eng_name(st, o)):
            continue
        # Names alone too: many topics on one side only would hide two equal names.
        s = max(similarity(_text(lesson), _text(o)), similarity(_name(lesson), _name(o)),
                same_session(lesson, o))
        if s >= MATCH_MIN and s > best.get(o["eng"], (0.0, {}))[0]:
            best[o["eng"]] = (s, o)
    return [o for _, o in sorted(best.values(), key=lambda x: -x[0])]


def _open(cfg: Config) -> tuple[Bridge, Drive, str, dict[str, Any]]:
    bridge = Bridge(cfg)
    drive = Drive(cfg.drive_api, bridge.token)
    folder = drive.find_folder(RESULTS_NAME)
    if not folder:
        raise RuntimeError("results folder not found")
    results = folder["id"]
    st = drive.read_json(results, "state.json")
    if not st:
        raise RuntimeError("bot state not found")
    fill_topics(drive, results, st)
    return bridge, drive, results, st


def _job(st: dict[str, Any], results: str, lesson: dict[str, Any], others: list[dict[str, Any]],
         job_id: str) -> dict[str, Any]:
    return {"job_id": job_id, "type": "analyze", "chat_id": st.get("owner_chat_id"), "results_folder_id": results,
            "store_pdf": False,
            "lessons": [spec(st, lesson, True)] + [spec(st, o, False) for o in others],
            "compare": {"baseline": [lesson["id"]], "others": [o["id"] for o in others],
                        "topic": lesson.get("name") or lesson.get("title", ""),
                        } if others else None}


# ---------------------------------------------------------------- newest
def run_newest(cfg: Config, quiet: bool = False) -> int:
    """quiet: only put the newest lecture's PDFs on the PC list (they were already sent on Telegram)."""
    bridge, drive, results, st = _open(cfg)
    ready = [l for l in _lessons(st) if l.get("ready")]
    if not ready:
        log("newest: no ready lecture")
        return 0
    if quiet:  # only for his PC, so only from what goes there
        want, _ = _patterns()
        ready = [l for l in ready if _for_pc(want, _eng_name(st, l), l.get("title", ""))]
        if not ready:
            log("newest: no ready lecture for the PC")
            return 0
    newest = max(ready, key=lambda l: str(l.get("date") or ""))
    others = matches(st, newest)
    log(f"newest: 1 lecture, {len(others)} matching lectures of other engineers")
    tg = Telegram(cfg, st.get("owner_chat_id"))
    who = html.escape(_eng_name(st, newest))
    if not quiet:
        tg.send(f"🆕 <b>آخر محاضرة نزلت:</b> {html.escape(newest.get('title', ''))} ({who})\n"
                + (f"بحللها وبقارنها بـ {len(others)} محاضرة مقابلة عند باقي المهندسين. البريف والمقارنة هيوصلوك هنا PDF."
                   if others else "ملقتش محاضرة مقابلة عند باقي المهندسين، فهبعتلك البريف بس."))
    out: dict[str, Any] = {}
    run_job(cfg, "newest-" + time.strftime("%Y%m%d%H%M"), bridge, job=_job(st, results, newest, others, "newest"),
            quiet=quiet, out=out)
    want, deep = _patterns()
    if not _for_pc(want, _eng_name(st, newest), newest.get("title", "")):
        return 0  # another lecturer's: analyzed and compared, but never put on his PC
    man = drive.read_json(results, "pc_manifest.json") or {}
    items: dict[str, Any] = man.get("items") or {}
    it = _item(items, st, newest, deep)
    _store_extras(drive, results, st, it, newest, out, others, sent=True)
    _save(drive, results, st, man, items)
    return 0


# ---------------------------------------------------------------- watch (files for his PC)
def diff_note(c: dict[str, Any], lessons: dict[str, dict[str, Any]], n_others: int) -> str:
    """Short Telegram text that goes with the downloaded lecture."""
    L = [f"📊 <b>الفرق مع {n_others} محاضرة مقابلة عند المهندسين التانيين</b>"]
    miss = c.get("missing_from_mine") or []
    if miss:
        L.append(f"❗ {len(miss)} نقطة قالوها ومتقالتش في المحاضرة دي، أهمها:")
        for m in miss[:5]:
            who = lessons.get(m.get("from_lesson") or "", {}).get("person", "")
            L.append(f"• {html.escape(str(m.get('point', '')))}" + (f" ({html.escape(who)})" if who else ""))
    elif c.get("incomplete") or c.get("pending"):
        L.append("ملقتش نقطة ناقصة في اللي اتحلل.")
    else:
        L.append("👌 مفيش نقطة مهمة قالوها ومتقالتش هنا.")
    if c.get("incomplete"):
        L.append("⚠️ " + brief.INCOMPLETE)
    if brief.pending_note(c):
        L.append("⏳ " + html.escape(brief.pending_note(c)))
    only = c.get("only_in_mine") or []
    if only:
        L.append(f"⭐ {len(only)} نقطة اتقالت في المحاضرة دي بس.")
    L.append("التفاصيل في ملف «الفرق» جنب المحاضرة.")
    return "\n".join(L)


def drive_path(st: dict[str, Any], l: dict[str, Any], deep: re.Pattern) -> list[str]:
    """Folder names to mirror on his PC: the section (Mentors, English...) unless it's his lecturer's
    own folder, then the folders the lesson sits in, then the lesson folder itself."""
    eng = _eng_name(st, l)
    name = l.get("name") or l.get("title") or "lecture"
    title = l.get("title") or ""
    group = title[len(name) + 2:-1] if title.startswith(name + " (") and title.endswith(")") else ""
    segs = [] if deep.search(eng) else [eng]
    segs += [g.strip() for g in group.split(" / ") if g.strip()]
    return segs + [name]


def _item(items: dict[str, Any], st: dict[str, Any], l: dict[str, Any], deep: re.Pattern) -> dict[str, Any]:
    it = items.setdefault(l["id"], {})
    sig = [v.get("md5") or v["id"] for v in (l.get("videos") or [l["video"]])]
    if it.get("sig") != sig:
        it.update({"sig": sig, "extras": [], "extras_version": int(it.get("extras_version") or 0), "diff_with": None})
    eng = _eng_name(st, l)
    it.update({"id": l["id"], "engineer": eng, "title": l.get("title", ""), "date": l.get("date", ""),
               "ready": bool(l.get("ready")), "files": _files(l), "path": drive_path(st, l, deep),
               "analyze": bool(it.get("analyze")) or bool(deep.search(eng))})
    return it


def _store_extras(drive: Drive, results: str, st: dict[str, Any], it: dict[str, Any], l: dict[str, Any],
                  out: dict[str, Any], others: list[dict[str, Any]], sent: bool) -> None:
    """Puts the brief and difference PDFs where the PC script finds them."""
    title = l.get("title", "")
    extras = []
    bp = out["briefs"].get(l["id"])
    if bp:
        with open(bp, "rb") as fh:
            fid = drive.upload(results, f"pc_brief_{l['id']}.pdf", fh.read(), "application/pdf")
        extras.append({"id": fid, "name": brief.safe_name(f"بريف - {title}"), "kind": "brief"})
    note = "ملقتش محاضرة مقابلة عند المهندسين التانيين لسه، فمفيش ملف فرق."
    if out["compares"]:
        cp, c = out["compares"][0]
        with open(cp, "rb") as fh:
            fid = drive.upload(results, f"pc_diff_{l['id']}.pdf", fh.read(), "application/pdf")
        extras.append({"id": fid, "name": brief.safe_name(f"الفرق - {title}"), "kind": "diff"})
        people = {o["id"]: {"person": _eng_name(st, o)} for o in others}
        note = diff_note(c, people, len(others))
    it.update({"extras": extras, "note": note, "diff_with": sorted(o["id"] for o in others),
               "extras_version": int(it.get("extras_version") or 0) + 1, "analyze": True, "diff_v": DIFF_VERSION,
               # newest: the PDFs already went to Telegram, so the PC only says what it downloaded
               "telegram_sent_version": (int(it.get("extras_version") or 0) + 1) if sent else it.get("telegram_sent_version"),
               "extras_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "weak": _is_weak(out), "retries": 0})


def _is_weak(out: dict[str, Any]) -> bool:
    return (not all(is_complete(a) for a in out["analyses"].values())
            or any(c.get("source") in WEAK_MODELS | {"extractive"} for _, c in out["compares"]))


def _retry_due(drive: Drive, results: str, it: dict[str, Any]) -> bool:
    """Were this lecture's PDFs made from a weak analysis, and is it time to try again?"""
    if "weak" not in it:  # made before this was recorded: look at the stored analyses
        stored = [drive.read_json(results, f"analysis_{x}.json") for x in [it["id"], *(it.get("diff_with") or [])]]
        it["weak"] = not all(a and is_complete(a) for a in stored)
    if not it["weak"] or int(it.get("retries") or 0) >= RETRY_MAX:
        return False
    limit = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - RETRY_HOURS * 3600))
    return str(it.get("extras_at") or "") <= limit


def _save(drive: Drive, results: str, st: dict[str, Any], man: dict[str, Any], items: dict[str, Any]) -> None:
    # Another run (watch / newest-pc) may have written the list meanwhile: keep what it added.
    latest = (drive.read_json(results, "pc_manifest.json") or {}).get("items") or {}
    for k, other in latest.items():
        mine = items.get(k)
        if mine is None or int(other.get("extras_version") or 0) > int(mine.get("extras_version") or 0):
            items[k] = other
    want, _ = _patterns()
    for k in [k for k, it in items.items() if not _for_pc(want, it.get("engineer", ""), it.get("title", ""))]:
        del items[k]  # listed by an older version
    man.update({"items": items, "chat_id": st.get("owner_chat_id"),
                "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    drive.upload_json(results, "pc_manifest.json", man)


def _files(l: dict[str, Any]) -> list[dict[str, Any]]:
    out = [{"id": v["id"], "name": v.get("name", ""), "size": str(v.get("size", "")), "md5": v.get("md5", "")}
           for v in (l.get("videos") or [l["video"]])]
    out += [{"id": d["id"], "name": d.get("name", ""), "mimeType": d.get("mimeType", "")} for d in l.get("docs") or []]
    return out


def _patterns() -> tuple[re.Pattern, re.Pattern]:
    return (re.compile(os.environ.get("RLT_PC_DOWNLOAD") or DEFAULT_DOWNLOAD, re.I),
            re.compile(os.environ.get("RLT_PC_ANALYZE") or DEFAULT_ANALYZE, re.I))


def _for_pc(want: re.Pattern, engineer: str, title: str) -> bool:
    return bool(want.search(engineer) or want.search(title))


def run_watch(cfg: Config) -> int:
    bridge, drive, results, st = _open(cfg)
    want, deep = _patterns()
    max_new = int(os.environ.get("RLT_WATCH_MAX") or 3)
    budget = float(os.environ.get("RLT_WATCH_MINUTES") or 140) * 60
    started = time.time()

    man = drive.read_json(results, "pc_manifest.json") or {}
    items: dict[str, Any] = man.get("items") or {}
    targets = []
    for l in _lessons(st):
        eng = _eng_name(st, l)
        if not _for_pc(want, eng, l.get("title", "")):
            continue
        it = _item(items, st, l, deep)
        if l.get("ready") and deep.search(eng):
            targets.append(l)
    # Lectures that disappeared from the catalog stay listed (he may already have them), marked gone.
    live = {l["id"] for l in _lessons(st)}
    for k, it in items.items():
        it["gone"] = k not in live
    _save(drive, results, st, man, items)  # the PC can start downloading the lectures while the PDFs are made

    new, again, quick = [], [], []
    for l in sorted(targets, key=lambda x: str(x.get("date") or ""), reverse=True):
        it = items[l["id"]]
        others = matches(st, l, skip=want)  # compare with the other lecturers, not with the mentors' section
        if not it.get("extras") or it.get("diff_with") != sorted(o["id"] for o in others):
            new.append((l, others, False))
        elif others and int(it.get("diff_v") or 1) < DIFF_VERSION:
            quick.append((l, others, False))  # everything is analyzed: only the comparison is made again
        elif _retry_due(drive, results, it):
            again.append((l, others, True))

    new.sort(key=lambda x: bool(items[x[0]["id"]].get("extras")))  # no PDFs at all: first
    done = 0
    for l, others, retry in quick + new + again:  # lectures without PDFs come before better versions of old ones
        it = items[l["id"]]
        if done >= max_new or time.time() - started > budget:
            log("watch: more lectures left for the next run")
            break
        log(f"watch: lecture {done + 1}: {len(others)} matching lectures")
        out: dict[str, Any] = {}
        run_job(cfg, "watch", bridge, job=_job(st, results, l, others, "watch"), quiet=True, out=out,
                deadline=started + budget, strict=True)  # GitHub stops the job at 330 minutes, and one lecture can take 160
        others = [o for o in others if o["id"] in out["analyses"]]  # the rest join on a later run
        if it.get("extras") and not retry and int(it.get("diff_v") or 1) == DIFF_VERSION and it.get("diff_with") == sorted(o["id"] for o in others):
            log("watch: nothing new to compare with yet")
        elif retry and _is_weak(out):  # no better than what he has: don't send it to him again
            it.update({"retries": int(it.get("retries") or 0) + 1,
                       "extras_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        elif any(c.get("source") in WEAK_MODELS | {"extractive"} for _, c in out["compares"]):
            # No good model was free for the comparison: never replace a PDF with a poor one, try on the next run.
            log("watch: the comparison waits for the good models")
            if not it.get("extras"):
                out["compares"] = []
                _store_extras(drive, results, st, it, l, out, [], sent=False)
                it.update({"diff_with": None, "note": "البريف جاهز. ملف «الفرق» هيتعمل أول ما الموديلات القوية تفضى."})
        else:
            _store_extras(drive, results, st, it, l, out, others, sent=False)
        done += 1
        _save(drive, results, st, man, items)  # the PC can start on it right away

    _save(drive, results, st, man, items)
    log(f"watch: {len(items)} lectures listed for the PC, {done} analyzed now")
    return 0
