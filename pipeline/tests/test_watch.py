"""watch / newest: jobs built from the bot's saved catalog, run like GitHub Actions runs them."""
import json
import os
import subprocess
import sys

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
    finally:
        srv.shutdown()
