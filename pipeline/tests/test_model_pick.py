"""Model names get retired; the pipeline picks a current one from the provider's list."""
import types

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
