"""watch / newest: jobs built from the bot's saved catalog, run like GitHub Actions runs them."""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import threading

import fake_services as fs
from make_test_lectures import build
from test_e2e import FOLDER, PKG, needs_tools


def _world(tmp):
    vids = build(tmp)
    st = fs.FakeState()
    root = st.add("Materials_C10", FOLDER)
    results = st.add("Route_Lectures_Results", FOLDER)
    state = {"owner_chat_id": 777, "my_lecturer": None, "engineers": {}, "lessons": {}}
    for i, (key, person, title) in enumerate((("lecA", "Eng Ibrahim Test", "Lookups Session"),
                                              ("lecB", "Eng Test Beta", "Lookups Session"),
                                              ("lecB", "Mentors", "Lookups Practice"))):
        eng = st.add(person, FOLDER, root)
        les = st.add(title, FOLDER, eng)
        with open(vids[key], "rb") as fh:
            vid = st.add("Lookups.mp4", "video/mp4", les, fh.read())
        with open(os.path.join(tmp, f"{key}_slides.pdf"), "rb") as fh:
            doc = st.add("Lookups.pdf", "application/pdf", les, fh.read())
        state["engineers"][eng] = {"name": person, "role": "lecturer"}
        if i == 0:
            state["my_lecturer"] = eng
        v = {"id": vid, "name": "Lookups.mp4", "size": "1", "md5": ""}
        state["lessons"][les] = {"id": les, "eng": eng, "title": title, "name": title, "ready": True,
                                 "status": "new", "date": f"2026-12-2{i}T10:00:00Z", "video": v, "videos": [v],
                                 "docs": [{"id": doc, "name": "Lookups.pdf", "mimeType": "application/pdf"}],
                                 "topics": []}
    st.add("state.json", "application/json", results, json.dumps(state).encode())
    return st, results, state


def _run(base, st, cmd, workdir):
    env = fs.env_for(base, st, {"RLT_WORKDIR": workdir, "RLT_QUOTA_WAIT": "0"})
    return subprocess.run([sys.executable, "-m", "rlt", cmd], cwd=PKG, env=env,
                          capture_output=True, text=True, timeout=900)


def _json(st, parent, name):
    f = next(f for f in st.files.values() if f["name"] == name and parent in f["parents"])
    return json.loads(f["data"])


@needs_tools
def test_watch_then_newest(tmp_path):
    st, results, state = _world(str(tmp_path))
    srv, base = fs.start(st)
    try:
        p = _run(base, st, "watch", str(tmp_path / "w1"))
        assert p.returncode == 0, p.stderr[-3000:]
        assert not st.telegram, "watch sends nothing: the PC sends it with the download"
        man = _json(st, results, "pc_manifest.json")
        assert man["chat_id"] == 777
        by_eng = {it["engineer"]: it for it in man["items"].values()}
        assert set(by_eng) == {"Eng Ibrahim Test", "Mentors"}, "the other lecturer isn't downloaded"
        ib = by_eng["Eng Ibrahim Test"]
        assert ib["analyze"] and {x["kind"] for x in ib["extras"]} == {"brief", "diff"}
        assert all(x["name"].endswith(".pdf") and not x["name"].endswith(".pdf.pdf") for x in ib["extras"])
        assert "الفرق" in ib["note"] and ib["extras_version"] == 1
        assert len(ib["files"]) == 2  # video + slides
        assert not by_eng["Mentors"]["analyze"] and not by_eng["Mentors"]["extras"]
        for x in ib["extras"]:
            assert st.files[x["id"]]["data"][:4] == b"%PDF"
        # A second run has nothing new to do and keeps the same files.
        p = _run(base, st, "watch", str(tmp_path / "w2"))
        assert p.returncode == 0, p.stderr[-3000:]
        assert _json(st, results, "pc_manifest.json")["items"][ib["id"]]["extras_version"] == 1

        p = _run(base, st, "newest", str(tmp_path / "n1"))
        assert p.returncode == 0, p.stderr[-3000:]
        texts = " ".join(str(m.get("text", "")) for m in st.telegram)
        assert "آخر محاضرة نزلت" in texts
        assert sum(m["method"] == "sendDocument" for m in st.telegram) >= 1
        assert not st.done, "jobs the bot didn't start aren't reported to it"
        man = _json(st, results, "pc_manifest.json")
        newest = max(state["lessons"].values(), key=lambda l: l["date"])
        it = man["items"][newest["id"]]
        assert it["extras"] and it["telegram_sent_version"] == it["extras_version"], "newest lands on the PC too"
        assert it["path"] == ["Mentors", "Lookups Practice"]
        assert man["items"][ib["id"]]["path"] == ["Lookups Session"]
        _pc_sync(st, base, tmp_path, man, ib)
    finally:
        srv.shutdown()


PWSH = shutil.which("pwsh") or ("/tmp/pwsh/pwsh" if os.path.exists("/tmp/pwsh/pwsh") else None)
SYNC = os.path.join(PKG, "..", "pc", "RouteLecturesSync.ps1")


def _pc_sync(st, base, tmp_path, man, ib):
    """The PC script, run with PowerShell against the same fakes (Wi-Fi and secrets faked in its config)."""
    if not PWSH:
        return
    home, root = tmp_path / "pc", tmp_path / "Course"
    home.mkdir()
    (root / "lookups").mkdir(parents=True)           # his own subject folder, other letter case
    cfg = {"webapp_url": f"{base}/exec", "root": str(root), "drive_api": f"{base}/drive/v3/files",
           "telegram_api": base, "test_wifi": {"on": False},
           "test_secrets": {"pipeline": st.secret, "telegram": st.bot}}

    def run():
        (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        env = dict(os.environ, RLT_PC_HOME=str(home), NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
        p = subprocess.run([PWSH, "-NoProfile", "-File", SYNC], env=env, capture_output=True, text=True, timeout=300)
        log = (home / "sync.log").read_text(encoding="utf-8") if (home / "sync.log").exists() else ""
        assert p.returncode == 0 and "stopped" not in log, p.stdout + p.stderr + log

    n = len(st.telegram)
    run()
    assert len(st.telegram) == n and not any(root.rglob("*.mp4")), "no Wi-Fi: nothing happens"

    # He already has the Mentors video somewhere: it isn't downloaded again, the rest goes beside it.
    mentors = next(it for it in man["items"].values() if it["engineer"] == "Mentors")
    vid = st.files[mentors["files"][0]["id"]]
    mine = root / "my stuff"
    mine.mkdir()
    (mine / "Lookups.mp4").write_bytes(vid["data"])

    cfg["test_wifi"]["on"] = True
    run()
    lessons = root / "lookups" / "Lookups Session"
    assert (lessons / "Lookups.mp4").read_bytes()[:8] == st.files[ib["files"][0]["id"]]["data"][:8]
    assert (lessons / "Lookups.pdf").exists()
    pdfs = sorted(x.name for x in lessons.glob("*.pdf"))
    assert any(x.startswith("بريف") for x in pdfs) and not any(x.startswith("الفرق") for x in pdfs), pdfs
    assert [x.name.startswith("الفرق") for x in (lessons / "الفرق").iterdir()] == [True], "in its own folder"
    assert len(list(root.rglob("Lookups.mp4"))) == 2, "the video he already had wasn't downloaded again"
    assert any(x.name.startswith("بريف") for x in mine.glob("*.pdf")), "brief lands beside the copy he has"
    sent = st.telegram[n:]
    texts = [m.get("text", "") for m in sent if m["method"] == "sendMessage"]
    assert any("تم تحميل" in t and "Lookups Session" in t and str(lessons) in t for t in texts), texts
    assert any("الفرق" in t for t in texts)
    docs = [m for m in sent if m["method"] == "sendDocument"]
    assert len(docs) == 2 and all(m["is_pdf"] for m in docs), "his lecturer's brief + difference; the newest's were already sent"
    assert not list(root.rglob("*.part"))

    # A lecture he already had gets the folder too, before its difference PDF is ready.
    shutil.rmtree(lessons / "الفرق")
    n = len(st.telegram)
    run()
    assert len(st.telegram) == n, "a second run has nothing new to say"
    assert (lessons / "الفرق").is_dir()

    done = home / "done.json"
    before = json.loads(done.read_text(encoding="utf-8-sig"))
    # He deleted a lecture's folder: its remade PDFs don't bring it back, and the other lectures still work.
    shutil.rmtree(lessons)
    man_file = next(f for f in st.files.values() if f["name"] == "pc_manifest.json")
    newer = json.loads(man_file["data"])
    for x in newer["items"].values():
        x["extras_version"] += 1
    man_file["data"] = json.dumps(newer).encode()
    # Another program holds done.json for 3 seconds meanwhile: the run waits for it instead of stopping.
    held = open(done, "rb")
    fcntl.flock(held, fcntl.LOCK_EX)
    threading.Timer(3, held.close).start()
    run()
    assert not lessons.exists(), "a deleted lecture stays deleted"
    after = json.loads(done.read_text(encoding="utf-8-sig"))
    assert after[mentors["id"]]["extras_version"] == before[mentors["id"]]["extras_version"] + 1
    assert "failed" not in (home / "sync.log").read_text(encoding="utf-8")
