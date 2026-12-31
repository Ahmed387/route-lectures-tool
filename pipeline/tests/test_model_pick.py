"""Model names get retired; the pipeline picks a current one from the provider's list."""
import types

import pytest

from rlt.llm import pick_chat, pick_gemini
from rlt.transcribe import _retry_after


def test_pick_gemini_newest_stable_flash():
    names = ["models/gemini-2.5-flash", "models/gemini-3.0-flash", "models/gemini-3.0-flash-lite",
             "models/gemini-3.0-flash-image", "models/gemini-3.0-pro", "models/embedding-001"]
    assert pick_gemini(names).endswith("gemini-3.0-flash")
    assert pick_gemini(["models/embedding-001"]) is None


def test_pick_chat_prefers_big_open_models():
    names = ["whisper-large-v3", "llama-3.1-8b-instant", "openai/gpt-oss-120b", "llama-3.3-70b-versatile"]
    assert pick_chat(names) == "openai/gpt-oss-120b"
    assert pick_chat(["llama-3.1-8b-instant", "llama-3.3-70b-versatile"]) == "llama-3.3-70b-versatile"


def _resp(headers=None, text=""):
    return types.SimpleNamespace(headers=headers or {}, text=text)


def test_retry_after_header_and_message():
    assert _retry_after(_resp({"retry-after": "42"})) == 42
    assert _retry_after(_resp(text="Please try again in 7m30.5s. Need more?")) == 450.5
    assert _retry_after(_resp(text="Please try again in 1h2m")) == 3720
    assert _retry_after(_resp(text="no hint")) == 0.0


def test_transcribe_waits_out_groq_rate_limit(monkeypatch):
    from rlt import transcribe as T
    from rlt.config import Config

    calls, slept = [], []

    def flaky(cfg, ch):
        calls.append(ch.index)
        if len(calls) == 1:
            raise T.ASRError("groq http 429", retry_after=30)
        return [T.Segment(0, 1, "اهلا")]

    monkeypatch.setitem(T.ENGINES, "groq", flaky)
    monkeypatch.setattr(T.time, "sleep", lambda s: slept.append(s))
    cfg = Config()
    cfg.asr_order, cfg.asr_wait_max, cfg.asr_wait_total = "groq", 100, 100
    tr = T.transcribe(cfg, [types.SimpleNamespace(index=0, path="x", start=0)])
    assert [s.text for s in tr.segments] == ["اهلا"] and slept and calls == [0, 0]


def _chunks(n):
    return [types.SimpleNamespace(index=i, path="x", start=i * 600.0, end=i * 600.0 + 600) for i in range(n)]


def _engines(monkeypatch, order, **fns):
    """Fake engines; returns (cfg, calls). Each fn gets the chunk and returns text or raises."""
    from rlt import transcribe as T
    from rlt.config import Config
    calls = []
    for name, fn in fns.items():
        def run(cfg, ch, name=name, fn=fn):
            calls.append((name, ch.index))
            return [T.Segment(ch.start, ch.end, fn(ch))]
        monkeypatch.setitem(T.ENGINES, name, run)
    cfg = Config()
    cfg.asr_order, cfg.asr_wait_max, cfg.asr_wait_total = order, 100, 100
    return cfg, calls


def _raise(e):
    raise e


def test_limited_engine_hands_over_without_waiting(monkeypatch):
    from rlt import transcribe as T
    slept = []
    monkeypatch.setattr(T.time, "sleep", slept.append)
    cfg, calls = _engines(monkeypatch, "groq,cloudflare",
                          groq=lambda ch: _raise(T.ASRError("groq http 429", retry_after=50)),
                          cloudflare=lambda ch: "ok")
    tr = T.transcribe(cfg, _chunks(3))
    assert tr.engines == ["cloudflare"] * 3 and not slept and not tr.missing
    assert calls.count(("groq", 0)) == 1 and ("groq", 1) not in calls  # skipped while limited


def test_goes_back_to_the_stronger_engine_when_its_limit_ends(monkeypatch):
    from rlt import transcribe as T
    now = [1000.0]
    monkeypatch.setattr(T.time, "time", lambda: now[0])

    def groq(ch):
        if ch.index == 0:
            raise T.ASRError("groq http 429", retry_after=50)
        return "strong"

    def second(ch):
        now[0] += 60
        return "second"

    cfg, _ = _engines(monkeypatch, "groq,cloudflare", groq=groq, cloudflare=second)
    assert T.transcribe(cfg, _chunks(2)).engines == ["cloudflare", "groq"]


def test_weak_engine_only_when_the_wait_is_too_long(monkeypatch):
    from rlt import transcribe as T
    slept = []
    monkeypatch.setattr(T.time, "sleep", slept.append)
    cfg, _ = _engines(monkeypatch, "groq,local",
                      groq=lambda ch: _raise(T.ASRError("groq http 429", retry_after=5000)), local=lambda ch: "weak")
    assert T.transcribe(cfg, _chunks(1)).engines == ["local"] and not slept


def test_repeated_phrases_are_cut():
    from rlt.transcribe import _no_loops
    assert _no_loops("تمام " * 40 + "نبدأ") == "تمام تمام تمام نبدأ"
    assert _no_loops("ال Pivot Table " * 10) == "ال Pivot Table ال Pivot Table ال Pivot Table"
    assert _no_loops("لا لا مش كده، اعمل filter") == "لا لا مش كده، اعمل filter"


def test_cpu_model_gives_times_from_the_pauses(monkeypatch):
    np = pytest.importorskip("numpy")
    from rlt import transcribe as T
    from rlt.config import Config
    monkeypatch.setitem(__import__("sys").modules, "transcribe_cpp",
                        types.SimpleNamespace(OutputTruncated=type("OT", (Exception,), {})))
    monkeypatch.setattr(T, "_pcm", lambda p: np.zeros(16000 * 60, np.float32))
    monkeypatch.setattr(T, "_speech_pieces", lambda a: [(16000, 48000), (160000, 320000)])
    monkeypatch.setattr(T, "_gguf_session", lambda spec: types.SimpleNamespace(
        run=lambda pcm, language: types.SimpleNamespace(text=f"{len(pcm) // 16000} ثواني")))
    segs = T._cleo(Config(), _chunks(2)[1])
    assert [(s.start, s.end, s.text) for s in segs] == [(601.0, 603.0, "2 ثواني"), (610.0, 620.0, "10 ثواني")]


def test_cpu_engines_stop_at_the_lecture_time_limit(monkeypatch):
    """A slow engine must not push the run past GitHub's limit: what is left is marked as missing."""
    from rlt import transcribe as T
    now = [0.0]
    monkeypatch.setattr(T.time, "monotonic", lambda: now[0])

    def slow(ch):
        now[0] += 60
        return "ok"

    cfg, _ = _engines(monkeypatch, "cohere,groq,local", cohere=slow, local=slow,
                      groq=lambda ch: "api" if ch.index == 2 else _raise(T.ASRError("groq http 500")))
    cfg.asr_max_seconds = 100
    tr = T.transcribe(cfg, _chunks(4))
    assert tr.engines == ["cohere", "cohere", "groq", "none"] and tr.missing == [(1800.0, 2400.0)]


def test_cpu_model_with_no_text_hands_over_and_memory_is_freed(monkeypatch):
    np = pytest.importorskip("numpy")
    from rlt import transcribe as T
    monkeypatch.setitem(__import__("sys").modules, "transcribe_cpp",
                        types.SimpleNamespace(OutputTruncated=type("OT", (Exception,), {})))
    closed = []
    part = lambda n: types.SimpleNamespace(close=lambda: closed.append(n),  # noqa: E731
                                           run=lambda pcm, language: types.SimpleNamespace(text=" "))
    cfg, _ = _engines(monkeypatch, "cohere,groq", groq=lambda ch: "api")
    monkeypatch.setitem(T._GGUF, cfg.cohere_asr_model, (part("model"), part("session")))
    monkeypatch.setattr(T, "_pcm", lambda p: np.zeros(16000, np.float32))
    monkeypatch.setattr(T, "_speech_pieces", lambda a: [(0, 16000)])
    assert T.transcribe(cfg, _chunks(1)).engines == ["groq"]
    assert closed == ["session", "model"] and not T._GGUF
