"""Whole system, offline: the real bot code (Apps Script, run in Node) + the real Python pipeline.

Ahmed's taps are simulated in the bot; GitHub's dispatch is caught and the pipeline is then run
with that job id, exactly as the workflow would. Drive and Telegram are fakes served next to the bot.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

import pytest

import fake_services as fs
from make_test_lectures import build

HERE = os.path.dirname(__file__)
PKG = os.path.join(HERE, "..")
NODE_SERVER = os.path.join(HERE, "..", "..", "apps_script", "tests", "serve_world.js")

pytestmark = pytest.mark.skipif(not (shutil.which("node") and shutil.which("ffmpeg") and shutil.which("espeak-ng")),
                                reason="node/ffmpeg/espeak-ng missing")


def get(base, path):
    with urllib.request.urlopen(base + path, timeout=60) as r:
        return json.loads(r.read())


def test_bot_and_pipeline_together(tmp_path):
    fx = str(tmp_path / "fx")
    build(fx)
    node = subprocess.Popen(["node", NODE_SERVER, f"{fx}/lecA.mp4", f"{fx}/lecA_slides.pdf",
                             f"{fx}/lecB.mp4", f"{fx}/lecB_slides.pdf"], stdout=subprocess.PIPE, text=True)
    try:
        info = json.loads(node.stdout.readline())
        bot = f"http://127.0.0.1:{info['port']}"
        # Ahmed: 📝 brief -> tick his lesson -> done -> tick Eng Test Beta -> suggestions -> start
        for data in ["brief", "t:" + info["lesA"], "done", "te:" + info["engB"], "sugg", "go"]:
            get(bot, "/__press?data=" + data)
        s = get(bot, "/__state")
        job_id = s["github"][-1]["body"]["inputs"]["job_id"]
        spec = s["state"]["jobs"][job_id]["spec"]
        assert spec["compare"]["others"] == [info["lesB"]], "matching lesson was suggested automatically"

        llm = fs.FakeState()
        srv, llm_base = fs.start(llm)
        llm.llm_modes = {"gemini": 429}
        env = fs.env_for(llm_base, llm, {
            "RLT_WEBAPP_URL": bot + "/exec", "RLT_PIPELINE_SECRET": _secret(bot),
            "TELEGRAM_BOT_TOKEN": "1:BOT", "RLT_TELEGRAM_API": bot, "RLT_DRIVE_API": bot,
            "RLT_WORKDIR": str(tmp_path / "work"), "RLT_QUOTA_WAIT": "0"})
        p = subprocess.run([sys.executable, "-m", "rlt", "job", job_id], cwd=PKG, env=env,
                           capture_output=True, text=True, timeout=900)
        srv.shutdown()
        assert p.returncode == 0, p.stderr[-3000:]

        s = get(bot, "/__state")
        st = s["state"]
        assert st["jobs"][job_id]["status"] == "done"
        assert st["lessons"][info["lesA"]]["status"] == "analyzed"
        assert st["lessons"][info["lesB"]]["status"] == "analyzed"
        assert st["lessons"][info["lesA"]]["topics"], "topics came back to the bot"
        results = st["results_id"]
        names = {f["name"] for f in s["files"] if results in f["parents"]}
        assert {f"analysis_{info['lesA']}.json", f"analysis_{info['lesB']}.json",
                f"compare_{job_id}.json", "glossary.json", "state.json"} <= names
        pipe = [t for t in s["tg"] if t["method"] in ("sendMessage", "sendDocument") and t.get("chat") == info["owner"]]
        assert any("مقارنة" in (t.get("text") or "") and "PDF" in (t.get("text") or "") for t in pipe)
        assert sum(1 for t in pipe if t["method"] == "sendDocument" and t.get("pdf")) == 2  # his lecture + comparison
        assert any(r[2] == "Excel Lookups" and r[4] == "اتحللت" for r in s["sheets"][-1])
        # no video ever written to Drive by the tool
        assert not any(f["name"].endswith(".mp4") and results in f["parents"] for f in s["files"])
    finally:
        node.kill()


def _secret(bot):
    # The test reads the generated secret the way Ahmed copies it from Script properties.
    return get(bot, "/__secret")["secret"]
