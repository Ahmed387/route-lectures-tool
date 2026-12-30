"""Local stand-ins for every outside service, so the whole job runs offline in tests.

One HTTP server pretends to be: the Apps Script web app (with Google's 302
redirect), Google Drive v3, the Telegram Bot API, and the AI providers.
Behaviour per provider is set with FakeState.llm_modes, e.g. {"gemini": 429}.
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


class FakeState:
    def __init__(self):
        self.files: dict[str, dict] = {}     # id -> {name, mimeType, parents, data(bytes)}
        self.jobs: dict[str, dict] = {}
        self.done: list[dict] = []
        self.failed: list[dict] = []
        self.telegram: list[dict] = []
        self.llm_calls: list[tuple[str, int]] = []
        self.llm_modes: dict[str, int] = {}
        self.asr_mode = 429
        self.secret = "test-secret"
        self.token = "tok-" + uuid.uuid4().hex
        self.bot = "123:TEST"
        self.lock = threading.Lock()
        self.pending: dict[str, dict] = {}

    def add(self, name, mime, parent=None, data=b"", fid=None):
        fid = fid or uuid.uuid4().hex[:20]
        self.files[fid] = {"id": fid, "name": name, "mimeType": mime, "parents": [parent] if parent else [],
                           "data": data}
        return fid

    def meta(self, f):
        m = {k: f[k] for k in ("id", "name", "mimeType", "parents")}
        if f["mimeType"] != "application/vnd.google-apps.folder":
            m["size"] = str(len(f["data"]))
            m["md5Checksum"] = "x"
        m["modifiedTime"] = "2026-12-20T10:00:00Z"
        return m


# ---------------- fake AI: builds plausible JSON from the prompt itself ----------------

def _fake_llm_answer(prompt: str) -> dict:
    if prompt.startswith("Analyze this part"):
        lines = re.findall(r"^\[(\d\d:\d\d)\] (.*)$", prompt, re.M)
        said, shown = [], []
        part = prompt.split("Screen text")[0]
        for ts, txt in re.findall(r"^\[(\d\d:\d\d)\] (.*)$", part, re.M):
            said.append((ts, txt))
        scr = prompt.split("Screen text", 1)[1] if "Screen text" in prompt else ""
        for ts, txt in re.findall(r"^\[(\d\d:\d\d)\] (.*)$", scr, re.M):
            shown.append((ts, txt))
        win = re.search(r"Window: (\d\d:\d\d) to (\d\d:\d\d)", prompt)
        a, b = win.group(1), win.group(2)
        points = []
        for i, (ts, txt) in enumerate(shown or said[:1]):
            end = shown[i + 1][0] if i + 1 < len(shown) else b
            subs = [t for s, t in said if ts <= s < end][:3]
            points.append({"start": ts, "end": end, "title": txt.split("=")[0][:60] or "شرح",
                           "subpoints": subs, "importance": "high" if "LOOKUP" in txt.upper() else "medium"})
        tasks = [{"text": t, "time": s, "deadline": ""} for s, t in shown if re.search(r"task|practice", t, re.I)]
        terms = [{"term": w, "meaning": "دالة في اكسل"} for w in
                 sorted(set(re.findall(r"\b([XV]LOOKUP|IFERROR)\b", " ".join(t for _, t in shown))))]
        return {"points": points, "tasks": tasks, "terms": terms, "screen_only": [], "said_only": []}
    if prompt.startswith("These are notes"):
        notes = json.loads(prompt.split("Notes (JSON per part):\n", 1)[1].split("\n\nReturn JSON")[0])
        topics, tasks, terms = [], [], []
        for n in notes:
            for p in n["points"]:
                topics.append({"name": p["title"], "start": p["start"], "end": p["end"], "subpoints": p["subpoints"]})
            tasks += n["tasks"]
            terms += n["terms"]
        return {"summary": "المحاضرة دي شرحت دوال البحث في اكسل.", "track": "Excel", "topics": topics,
                "key_takeaways": ["استخدم FALSE للمطابقة التامة"], "tasks": tasks, "terms": terms}
    if prompt.startswith("Compare lectures"):
        lectures = json.loads(prompt.split("Lectures (JSON):\n", 1)[1].split("\n\nReturn JSON")[0])
        base = [l for l in lectures if l["BASELINE"]]
        others = [l for l in lectures if not l["BASELINE"]]
        btitles = {p["title"].strip().lower() for l in base for p in l["timeline"]}
        missing = [{"point": p["title"], "from_lesson": l["lesson_id"], "start": p["start"], "end": p["end"],
                    "importance": "high"}
                   for l in others for p in l["timeline"] if p["title"].strip().lower() not in btitles]
        return {"same_track": True, "tracks": [], "missing_from_mine": missing, "only_in_mine": [],
                "explained_differently": [],
                "tasks": {"required": [{"text": t["text"], "lesson": l["lesson_id"]} for l in base for t in l["tasks"]],
                          "practice": [{"text": t["text"], "lesson": l["lesson_id"], "differs": True,
                                        "note": "تاسك مختلف"} for l in others for t in l["tasks"]]},
                "verdict": {"fuller": others[0]["lesson_id"] if others else base[0]["lesson_id"],
                            "clearer": base[0]["lesson_id"], "why": "(رد تجريبي من خدمة وهمية)"},
                "watch_list": [{"lesson": m["from_lesson"], "start": m["start"], "end": m["end"], "why": m["point"]}
                               for m in missing]}
    return {}


def make_handler(st: FakeState):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body=b"", ctype="application/json", headers=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return self.rfile.read(n) if n else b""

        def _auth(self):
            return self.headers.get("Authorization") == f"Bearer {st.token}"

        # ---------- GET ----------
        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if u.path == "/exec/echo":           # Apps Script redirect target
                return self._send(200, st.pending.pop(q["id"], {"ok": False}))
            if u.path.startswith("/drive/v3/files"):
                if not self._auth():
                    return self._send(401, {"error": "auth"})
                parts = u.path.split("/")
                if len(parts) == 4:  # list
                    g = re.match(r"name='(.+)' and mimeType='application/vnd.google-apps.folder'", q.get("q", ""))
                    if g:  # search his whole Drive for a folder by name
                        files = [st.meta(f) for f in st.files.values()
                                 if f["name"] == g.group(1) and f["mimeType"] == "application/vnd.google-apps.folder"]
                        return self._send(200, {"files": files})
                    m = re.match(r"'([^']+)' in parents and (?:name='(.+)' and )?trashed=false", q.get("q", ""))
                    parent, name = m.group(1), m.group(2)
                    files = [st.meta(f) for f in st.files.values()
                             if parent in f["parents"] and (name is None or f["name"] == name.replace("\\'", "'"))]
                    return self._send(200, {"files": files})
                fid = parts[4]
                f = st.files.get(fid)
                if not f:
                    return self._send(404, {"error": "nf"})
                if len(parts) == 6 and parts[5] == "export":
                    return self._send(200, f["data"], "application/pdf")
                if q.get("alt") == "media":
                    data = f["data"]
                    rng = self.headers.get("Range")
                    if rng:
                        start = int(rng.split("=")[1].split("-")[0])
                        return self._send(206, data[start:], "application/octet-stream")
                    return self._send(200, data, "application/octet-stream")
                return self._send(200, st.meta(f))
            return self._send(404, {"error": "?"})

        # ---------- POST / PATCH ----------
        def do_PATCH(self):
            self.do_POST()

        def do_POST(self):
            u = urlparse(self.path)
            raw = self._body()
            if u.path == "/exec":
                body = json.loads(raw)
                if body.get("secret") != st.secret:
                    out = {"ok": False, "error": "forbidden"}
                elif body["action"] == "token":
                    out = {"ok": True, "token": st.token, "expires_in": 3500}
                elif body["action"] == "job":
                    out = {"ok": True, "job": st.jobs[body["job_id"]]}
                elif body["action"] == "done":
                    st.done.append(body)
                    out = {"ok": True}
                elif body["action"] == "fail":
                    st.failed.append(body)
                    out = {"ok": True}
                else:
                    out = {"ok": False, "error": "unknown"}
                rid = uuid.uuid4().hex
                st.pending[rid] = out
                # Like Apps Script: answer with a redirect to the real result.
                return self._send(302, b"", headers={"Location": f"/exec/echo?id={rid}"})
            if u.path.startswith("/upload/drive/v3/files"):
                if not self._auth():
                    return self._send(401, {"error": "auth"})
                ctype = self.headers.get("Content-Type", "")
                boundary = ctype.split("boundary=")[1]
                pieces = raw.split(f"--{boundary}".encode())
                meta = json.loads(pieces[1].split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n", 1)[0])
                data = pieces[2].split(b"\r\n\r\n", 1)[1].rsplit(b"\r\n", 1)[0]
                parts = u.path.split("/")
                with st.lock:
                    if len(parts) == 6:  # PATCH existing
                        st.files[parts[5]]["data"] = data
                        fid = parts[5]
                    else:
                        fid = st.add(meta["name"], meta["mimeType"], meta["parents"][0], data)
                return self._send(200, {"id": fid})
            m = re.match(r"/bot([^/]+)/(\w+)", u.path)
            if m:
                if m.group(1) != st.bot:
                    return self._send(401, {"ok": False})
                ctype = self.headers.get("Content-Type", "")
                if "multipart" in ctype:
                    start = raw.find(b"%PDF")
                    end = raw.rfind(b"%%EOF")
                    cap = re.search(rb'name="caption"\r\n\r\n(.*?)\r\n--', raw, re.S)
                    fname = re.search(rb'name="document"; filename="(.*?)"', raw)
                    st.telegram.append({"method": m.group(2), "bytes": len(raw), "is_pdf": start >= 0,
                                        "pdf": raw[start:end + 5] if start >= 0 else b"",
                                        "file_name": fname.group(1).decode() if fname else "",
                                        "caption": cap.group(1).decode() if cap else ""})
                elif "json" in ctype:
                    st.telegram.append({"method": m.group(2), **json.loads(raw)})
                else:
                    form = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
                    st.telegram.append({"method": m.group(2), **form})
                return self._send(200, {"ok": True, "result": {}})
            # ---- AI providers ----
            if "generateContent" in u.path:
                name = "gemini"
            elif u.path.startswith("/groq/audio"):
                st.llm_calls.append(("groq-asr", st.asr_mode))
                return self._send(st.asr_mode, {"error": "rate"})
            elif u.path.startswith("/groq/"):
                name = "groq"
            elif u.path.startswith("/mistral/"):
                name = "mistral"
            elif u.path.startswith("/openrouter/"):
                name = "openrouter"
            else:
                return self._send(404, {"error": "?"})
            mode = st.llm_modes.get(name, 200)
            st.llm_calls.append((name, mode))
            if mode != 200:
                return self._send(mode, {"error": "simulated"})
            body = json.loads(raw)
            if name == "gemini":
                prompt = body["contents"][0]["parts"][0]["text"]
                ans = _fake_llm_answer(prompt)
                return self._send(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(ans, ensure_ascii=False)}]}}]})
            prompt = body["messages"][1]["content"]
            ans = _fake_llm_answer(prompt)
            return self._send(200, {"choices": [{"message": {"content": "```json\n" + json.dumps(ans, ensure_ascii=False) + "\n```"}}]})
    return H


def start(st: FakeState) -> tuple[ThreadingHTTPServer, str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def env_for(base: str, st: FakeState, extra: dict | None = None) -> dict:
    env = dict(os.environ)
    for k in list(env):
        if k.startswith("RLT_") or k.endswith("_API_KEY") or k.startswith("CLOUDFLARE_"):
            env.pop(k)
    env.update({
        "RLT_WEBAPP_URL": f"{base}/exec", "RLT_PIPELINE_SECRET": st.secret,
        "TELEGRAM_BOT_TOKEN": st.bot, "RLT_TELEGRAM_API": base, "RLT_DRIVE_API": base,
        "GEMINI_API_KEY": "fake-g", "GROQ_API_KEY": "fake-q", "MISTRAL_API_KEY": "fake-m",
        "RLT_GEMINI_BASE": base, "RLT_GROQ_BASE": f"{base}/groq", "RLT_MISTRAL_BASE": f"{base}/mistral",
        "RLT_OPENROUTER_BASE": f"{base}/openrouter",
        "RLT_LLM_ORDER": "gemini,groq,mistral,extractive", "RLT_ASR_ORDER": "groq,sphinx",
        "RLT_CHUNK_SECONDS": "20", "RLT_LLM_PAUSE": "0", "RLT_LLM_WAIT_TOTAL": "0", "RLT_ASR_WAIT_TOTAL": "0", "RLT_KEYFRAME_MIN_GAP": "3",
        "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
    })
    env.update(extra or {})
    return env
