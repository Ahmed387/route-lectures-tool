"""Lessons recorded as several videos: one analysis, times shown inside the right video."""
import json
import os
import subprocess

import pytest

import fake_services as fs
from rlt import brief, parts, report
from rlt.analyze import _windows
from test_e2e import FOLDER, needs_tools, run
from make_test_lectures import build

A = {"title": "T", "person": "P", "parts": [{"name": "one.mp4", "start": 0, "end": 599.4},
                                            {"name": "two.mp4", "start": 600, "end": 1200}]}


def test_times_are_shown_inside_the_right_video():
    assert parts.split(A, "09:59") == (1, "09:59")
    assert parts.split(A, "10:00") == (2, "00:00")
    assert parts.split({}, "10:00") == (0, "10:00")
    assert brief.mins("12:00", "15:00", A) == "فيديو 2، 02:00-05:00"
    assert brief.mins("08:00", "10:00", A) == "فيديو 1، 08:00-09:59"
    assert "فيديو 1" in brief.mins("08:00", "12:00", A) and "فيديو 2" in brief.mins("08:00", "12:00", A)
    assert brief.mins("12:00", "15:00") == "د 12-15"
    assert "فيديو 2" in report.rng("12:00", "15:00", A) and "02:00 - 05:00" in report.rng("12:00", "15:00", A)


def test_blocks_and_windows_never_mix_two_videos():
    for a, b in parts.blocks(A, 1200, 250):
        assert not a < 600 < b
    assert _windows(600, 1200, 400) == [(600, 1000), (1000, 1200)]
    assert _windows(0, 1203, 600) == [(0, 600), (600, 1203)]


def test_stored_analysis_is_reused_only_for_the_same_videos():
    one = {"video": {"id": "a"}, "videos": [{"id": "a", "md5": "x"}]}
    two = {"video": {"id": "a"}, "videos": [{"id": "a", "md5": "x"}, {"id": "b", "md5": "y"}]}
    assert parts.same_videos({}, one) and parts.same_videos({}, {"video": {"id": "a"}})
    assert not parts.same_videos({}, two)
    assert parts.same_videos({"videos": ["x", "y"]}, two)
    assert not parts.same_videos({"videos": ["x"]}, two)


@needs_tools
def test_lesson_in_two_videos(tmp_path):
    fx = str(tmp_path / "fx")
    vids = build(fx)
    st = fs.FakeState()
    les = st.add("Lookups Session", FOLDER, st.add("Eng Test Alpha", FOLDER))
    videos = []
    for i, key in enumerate(("lecA", "lecB")):
        with open(vids[key], "rb") as fh:
            videos.append({"id": st.add(f"Secretname{i}.mp4", "video/mp4", les, fh.read()),
                           "name": f"Secretname{i}.mp4", "md5": f"m{i}"})
    durs = [float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", vids[k]],
                                 capture_output=True, text=True).stdout) for k in ("lecA", "lecB")]
    results = st.add("Route_Lectures_Results", FOLDER)
    lesson = {"lesson_id": les, "title": "Lookups Session", "person": "Eng Test Alpha", "role": "lecturer",
              "is_mine": True, "date": "2026-12-19", "video": videos[0], "videos": videos, "docs": []}
    job = {"type": "analyze", "chat_id": 777, "results_folder_id": results, "compare": None}
    st.jobs["P1"] = dict(job, job_id="P1", lessons=[lesson])
    st.jobs["P2"] = dict(job, job_id="P2", lessons=[lesson])
    st.jobs["P3"] = dict(job, job_id="P3", lessons=[dict(lesson, videos=videos[:1])])
    srv, base = fs.start(st)
    try:
        wd = str(tmp_path / "work")
        p = run(base, st, "P1", workdir=wd)
        assert p.returncode == 0, p.stderr[-3000:]
        assert "Secretname" not in p.stderr + p.stdout
        a = json.loads(next(f for f in st.files.values() if f["name"] == f"analysis_{les}.json")["data"])
        second = a["parts"][1]["start"]
        assert a["status"] == "full" and durs[0] <= second < durs[0] + 1
        assert abs(a["duration_sec"] - sum(durs)) <= 2
        for key in ("transcript", "keyframes"):
            times = [x.get("start", x.get("t")) for x in a[key]]
            assert min(times) < second <= max(times) <= a["duration_sec"] + 1, key
        assert any("فيديو 2" in m.get("text", "") for m in st.telegram) or "فيديو 2" in brief.lesson_brief(a)
        assert not [f for _, _, fl in os.walk(wd) for f in fl if f.endswith(".mp4")], "videos are not kept"
        assert run(base, st, "P2", workdir=wd).returncode == 0
        assert st.done[-1]["result"]["lessons"][0]["cached"]
        assert run(base, st, "P3", workdir=wd).returncode == 0
        assert not st.done[-1]["result"]["lessons"][0]["cached"]
    finally:
        srv.shutdown()
