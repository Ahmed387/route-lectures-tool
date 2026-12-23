"""End-to-end: a real job, run exactly like GitHub Actions runs it, against local fakes.

Checks: token from the bridge (through a 302 like Apps Script), Drive listing and
streaming download, ASR fallback (Groq 429 -> PocketSphinx), AI fallback
(Gemini 429 -> Groq 500 -> Mistral OK), stored analyses, comparison, PDFs and
Telegram messages, and that a second run reuses stored analyses.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

import fake_services as fs
from make_test_lectures import build

HERE = os.path.dirname(__file__)
PKG = os.path.join(HERE, "..")
FOLDER = "application/vnd.google-apps.folder"

needs_tools = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("espeak-ng")),
                                 reason="ffmpeg/espeak-ng missing")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    fx = str(tmp_path_factory.mktemp("fx"))
    vids = build(fx)
    st = fs.FakeState()
    root = st.add("Materials_C10", FOLDER)
    lessons = []
    for key, person in (("lecA", "Eng Test Alpha"), ("lecB", "Eng Test Beta")):
        eng = st.add(person, FOLDER, root)
        les = st.add("Lookups Session", FOLDER, eng)
        with open(vids[key], "rb") as fh:
            vid = st.add("Lookups.mp4", "video/mp4", les, fh.read())
        with open(os.path.join(fx, f"{key}_slides.pdf"), "rb") as fh:
            doc = st.add("Lookups.pdf", "application/pdf", les, fh.read())
        lessons.append({"lesson_id": les, "title": "Lookups Session", "person": person,
                        "role": "lecturer", "is_mine": key == "lecA", "date": "2026-12-19",
                        "video": {"id": vid, "name": "Lookups.mp4"},
                        "docs": [{"id": doc, "name": "Lookups.pdf", "mimeType": "application/pdf"}]})
    results = st.add("Route_Lectures_Results", FOLDER)
    st.jobs["J1"] = {"job_id": "J1", "type": "analyze", "chat_id": 777, "results_folder_id": results,
                     "lessons": lessons,
                     "compare": {"baseline": [lessons[0]["lesson_id"]], "others": [lessons[1]["lesson_id"]],
                                 "topic": "Lookup functions"}}
    st.jobs["J2"] = dict(st.jobs["J1"], job_id="J2")
    st.jobs["J3"] = {"job_id": "J3", "type": "export_all", "chat_id": 777, "results_folder_id": results}
    st.jobs["J9"] = {"job_id": "J9", "type": "map", "chat_id": 777, "results_folder_id": results,
                     "map": {"engineers": [
                         {"name": "Eng Hamdy", "role": "lecturer", "mine": True, "lessons": [
                             {"title": "Lookups Session", "date": "2026-12-19", "status": "analyzed", "ready": True,
                              "topics": ["VLOOKUP", "XLOOKUP المقارنة"], "track": "Excel"}]},
                         {"name": "Eng Omar", "role": "mentor", "mine": False, "lessons": [
                             {"title": "Pivot Tables", "date": "2026-12-20", "status": "new", "ready": False}]}]}}
    srv, base = fs.start(st)
    yield st, base, results, lessons
    srv.shutdown()


def run(base, st, job, extra=None, workdir="/tmp/rlt-e2e-work"):
    env = fs.env_for(base, st, {"RLT_WORKDIR": workdir, "RLT_QUOTA_WAIT": "0", **(extra or {})})
    return subprocess.run([sys.executable, "-m", "rlt", "job", job], cwd=PKG, env=env,
                          capture_output=True, text=True, timeout=900)


@needs_tools
def test_full_job_with_fallbacks(world):
    st, base, results, lessons = world
    st.llm_modes = {"gemini": 429, "groq": 500}
    p = run(base, st, "J1")
    assert p.returncode == 0, p.stderr[-3000:]
    # logs must not leak lecture content (public repo)
    assert "vlookup" not in p.stderr.lower() and "Eng Test" not in p.stderr
    names = {f["name"]: f for f in st.files.values() if results in f["parents"]}
    for l in lessons:
        a = json.loads(names[f"analysis_{l['lesson_id']}.json"]["data"])
        assert a["status"] == "full", a["sources"]
        assert a["sources"] == ["mistral"]
        assert a["asr_engines"] == ["sphinx"]
        assert a["timeline"] and a["transcript"] and a["keyframes"]
    c = json.loads(names["compare_J1.json"]["data"])
    missing = " ".join(m["point"] for m in c["missing_from_mine"]).upper()
    assert "XLOOKUP" in missing and "IFERROR" in missing
    assert "glossary.json" in names and "compare_J1.pdf" in names
    # fallback order really happened
    called = [n for n, _ in st.llm_calls]
    assert called.index("gemini") < called.index("groq") < called.index("mistral")
    assert ("groq-asr", 429) in st.llm_calls
    msgs = [m for m in st.telegram if m["method"] == "sendMessage"]
    docs = [m for m in st.telegram if m["method"] == "sendDocument"]
    assert all(m["chat_id"] == "777" for m in msgs)
    assert any("مقارنة" in m["text"] and "PDF" in m["text"] for m in msgs)
    assert len(docs) == 3 and all(d["is_pdf"] for d in docs)
    assert [d["file_name"] for d in docs] == ["Eng Test Alpha - Lookups Session.pdf", "Eng Test Beta - Lookups Session.pdf",
                                              "مقارنة - Lookup functions.pdf"]
    assert "Eng Test Alpha" in docs[0]["caption"] and "Lookups Session" in docs[0]["caption"]
    assert st.done and st.done[-1]["result"]["providers"] == {"mistral": len(called) - called.count("gemini")
                                                              - called.count("groq") - called.count("groq-asr")}


@needs_tools
def test_second_job_reuses_stored_analysis(world):
    st, base, results, lessons = world
    before = len(st.llm_calls)
    st.llm_modes = {}
    p = run(base, st, "J2")
    assert p.returncode == 0, p.stderr[-3000:]
    new = st.llm_calls[before:]
    assert len(new) == 1 and new[0][0] == "gemini"   # only the comparison call
    assert all(l["cached"] for l in st.done[-1]["result"]["lessons"])


@needs_tools
def test_stored_analysis_uses_current_names(world):
    """The folder or engineer was renamed after the analysis was stored: the brief shows the new names."""
    st, base, results, lessons = world
    st.llm_modes = {}
    st.jobs["J6"] = dict(st.jobs["J1"], job_id="J6", compare=None, lessons=[
        dict(lessons[0], title="Lookups Session (Sat & Tues)", person="Eng Renamed", send_brief=True)])
    n, calls = len(st.telegram), len(st.llm_calls)
    p = run(base, st, "J6")
    assert p.returncode == 0, p.stderr[-3000:]
    assert len(st.llm_calls) == calls  # still the stored analysis
    sent = st.telegram[n:]
    note = next(m["text"] for m in sent if m["method"] == "sendMessage")
    assert "Eng Renamed" in note and "Sat &amp; Tues" in note
    assert next(m for m in sent if m["method"] == "sendDocument")["file_name"] == \
        "Eng Renamed - Lookups Session (Sat & Tues).pdf"


@needs_tools
def test_one_job_with_two_comparisons(world):
    st, base, results, lessons = world
    st.llm_modes = {}
    a, b = lessons[0]["lesson_id"], lessons[1]["lesson_id"]
    st.jobs["J5"] = dict(st.jobs["J1"], job_id="J5", compare={"baseline": [a], "others": [b], "topic": "x"},
                         compares=[{"baseline": [a], "others": [b], "topic": "x"},
                                   {"baseline": [b], "others": [a], "topic": "y"}])
    p = run(base, st, "J5")
    assert p.returncode == 0, p.stderr[-3000:]
    names = {f["name"]: f for f in st.files.values() if results in f["parents"]}
    assert json.loads(names["compare_J5.json"]["data"])["baseline"] == [a]
    assert json.loads(names["compare_J5_2.json"]["data"])["baseline"] == [b]


@needs_tools
def test_all_ai_down_still_delivers_and_alerts(world):
    st, base, results, lessons = world
    st.llm_modes = {"gemini": 503, "groq": 503, "mistral": 503}
    st.jobs["J4"] = dict(st.jobs["J1"], job_id="J4", force=True,
                         lessons=[st.jobs["J1"]["lessons"][0]], compare=None)
    n = len(st.telegram)
    p = run(base, st, "J4")
    assert p.returncode == 0, p.stderr[-3000:]
    texts = [m.get("text", "") for m in st.telegram[n:]]
    assert any("كل خدمات الذكاء الاصطناعي فشلت" in t for t in texts)


@needs_tools
def test_export_all(world):
    st, base, results, lessons = world
    n = len(st.telegram)
    p = run(base, st, "J3")
    assert p.returncode == 0, p.stderr[-3000:]
    assert any(m["method"] == "sendDocument" for m in st.telegram[n:])
    assert any(d.get("job_id") == "J3" for d in st.done)  # reported back, so the bot won't call it stuck


@needs_tools
def test_map_pdf(world):
    st, base, results, lessons = world
    n = len(st.telegram)
    p = run(base, st, "J9")
    assert p.returncode == 0, p.stderr[-3000:]
    sent = st.telegram[n:]
    assert any(m["method"] == "sendDocument" for m in sent)
    assert any("مين بيشرح" in str(m) for m in sent)
    assert any(d.get("job_id") == "J9" for d in st.done)


def test_wrong_secret_is_refused(world):
    st, base, results, lessons = world
    done, tg = len(st.done), len(st.telegram)
    p = run(base, st, "J1", {"RLT_PIPELINE_SECRET": "wrong"})
    assert p.returncode != 0
    assert len(st.done) == done and len(st.telegram) == tg   # nothing ran, nothing was sent
