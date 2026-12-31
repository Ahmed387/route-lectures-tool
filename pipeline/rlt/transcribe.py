"""Speech to text with timestamps, trying several free engines, strongest first.

cohere     : Cohere Transcribe Arabic on the runner's CPU. No key, no limit.
cleo       : QwenCleo-ASR on the runner's CPU: Egyptian Arabic mixed with English. No key, no limit.
groq-large : Whisper large-v3 through Groq's free API
groq       : Whisper large-v3-turbo through Groq's free API (its own limit, apart from groq-large)
cloudflare : Whisper large-v3-turbo through Cloudflare's free daily allowance (shared with the AI analysis)
local      : small Whisper on the runner's CPU (weak)
sphinx     : PocketSphinx, offline English only (used for tests / last resort)

An engine that reaches its limit is skipped until the limit ends, and the next one takes over.
"""
from __future__ import annotations

import base64
import os
import re
import time
from dataclasses import dataclass, field

import requests

from .config import Config
from .media import AudioChunk, wav_16k
from .util import log


@dataclass
class Segment:
    start: float
    end: float
    text: str


@dataclass
class Transcript:
    segments: list[Segment] = field(default_factory=list)
    engines: list[str] = field(default_factory=list)
    missing: list[tuple[float, float]] = field(default_factory=list)  # (start, end) of audio nobody could transcribe

    def text_between(self, a: float, b: float) -> str:
        return " ".join(s.text for s in self.segments if s.start < b and s.end > a)


class ASRError(RuntimeError):
    def __init__(self, msg: str, retry_after: float = 0.0):
        super().__init__(msg)
        self.retry_after = retry_after


def _retry_after(r: requests.Response) -> float:
    """Seconds Groq asks us to wait (header, or 'try again in 7m30.5s' in the message)."""
    try:
        return float(r.headers.get("retry-after", ""))
    except ValueError:
        pass
    m = re.search(r"try again in (?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?", r.text or "")
    if m and any(m.groups()):
        h, mi, se = (float(x) if x else 0.0 for x in m.groups())
        return h * 3600 + mi * 60 + se
    return 0.0


def _groq(cfg: Config, chunk: AudioChunk, model: str = "") -> list[Segment]:
    if not cfg.groq_key:
        raise ASRError("no key")
    with open(chunk.path, "rb") as fh:
        data = {"model": model or cfg.groq_asr_model, "response_format": "verbose_json", "temperature": "0"}
        if cfg.language and cfg.language != "auto":
            data["language"] = cfg.language
        r = requests.post(f"{cfg.groq_base}/audio/transcriptions",
                          headers={"Authorization": f"Bearer {cfg.groq_key}"},
                          data=data, files={"file": (os.path.basename(chunk.path), fh, "audio/mpeg")},
                          timeout=600)
    if r.status_code == 429:
        raise ASRError("groq http 429", retry_after=_retry_after(r) or 60.0)
    if r.status_code != 200:
        raise ASRError(f"groq http {r.status_code}")
    return _api_segments(r.json().get("segments"), chunk)


def _api_segments(segments: list | None, chunk: AudioChunk) -> list[Segment]:
    out = []
    for s in segments or []:
        t = (s.get("text") or "").strip()
        if t:
            out.append(Segment(chunk.start + float(s["start"]), chunk.start + float(s["end"]), t))
    return out


def _groq_large(cfg: Config, chunk: AudioChunk) -> list[Segment]:
    return _groq(cfg, chunk, cfg.groq_asr_large_model)


def _cloudflare(cfg: Config, chunk: AudioChunk) -> list[Segment]:
    if not (cfg.cf_account and cfg.cf_token):
        raise ASRError("no key")
    with open(chunk.path, "rb") as fh:
        body = {"audio": base64.b64encode(fh.read()).decode(), "vad_filter": True}
    if cfg.language and cfg.language != "auto":
        body["language"] = cfg.language
    r = requests.post(f"{cfg.cf_base}/accounts/{cfg.cf_account}/ai/run/{cfg.cf_asr_model}",
                      headers={"Authorization": f"Bearer {cfg.cf_token}"}, json=body, timeout=600)
    if r.status_code == 429:  # the daily allowance: no use trying again in this run
        raise ASRError("cloudflare http 429", retry_after=_retry_after(r) or 86400.0)
    if r.status_code != 200:
        raise ASRError(f"cloudflare http {r.status_code}")
    return _api_segments((r.json().get("result") or {}).get("segments"), chunk)


def _pcm(path: str):
    """16 kHz mono float samples, decoded with ffmpeg: newer PyAV releases broke faster-whisper's own decoder."""
    import subprocess

    import numpy as np
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", "16000",
                          "-f", "s16le", "-"], check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


MAX_PIECE = 20  # seconds: short enough to find the place in the video, long enough for the models to hear context
MAX_SILENCE = 2  # seconds of silence kept inside a piece; longer ones are skipped


def _speech_pieces(audio) -> list[tuple[int, int]]:
    """Where people talk, as (start, end) samples: pieces end at pauses, and long silences are skipped.

    The CPU models give no times of their own, so a piece's place in the lecture is its text's time.
    """
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    spans = get_speech_timestamps(audio, VadOptions(threshold=0.35, max_speech_duration_s=MAX_PIECE,
                                                    min_silence_duration_ms=400, speech_pad_ms=200))
    out: list[tuple[int, int]] = []
    for sp in spans:
        a, b = int(sp["start"]), int(sp["end"])
        if out and a - out[-1][1] < MAX_SILENCE * 16000 and b - out[-1][0] <= MAX_PIECE * 16000:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


_GGUF: dict[str, object] = {}


def _gguf_session(spec: str):
    """Download (once) and open a model written as repo/name/file@revision."""
    if spec not in _GGUF:
        try:
            import transcribe_cpp
            from huggingface_hub import hf_hub_download
        except ImportError as e:
            raise ASRError("transcribe-cpp not installed") from e
        path, _, rev = spec.partition("@")
        repo, _, name = path.rpartition("/")
        try:
            model = transcribe_cpp.Model(hf_hub_download(repo, name, revision=rev or None))
            _GGUF[spec] = (model, model.session())
        except Exception as e:  # noqa: BLE001
            _GGUF[spec] = None  # do not try the download again for every chunk
            log(f"asr model {name} did not load: {type(e).__name__}: {str(e)[:160]}")
    if _GGUF[spec] is None:
        raise ASRError("model not installed")
    return _GGUF[spec][1]


def _free_models() -> None:
    """Give the runner its memory back: the AI step may start a model of its own."""
    global _LOCAL_MODEL
    for pair in _GGUF.values():
        for x in reversed(pair or ()):
            x.close()
    _GGUF.clear()
    _LOCAL_MODEL = None


def _gguf(cfg: Config, chunk: AudioChunk, spec: str) -> list[Segment]:
    session = _gguf_session(spec)
    from transcribe_cpp import OutputTruncated
    audio = _pcm(chunk.path)
    lang = None if cfg.language in ("", "auto") else cfg.language
    out = []
    pieces = _speech_pieces(audio)
    for a, b in pieces:
        try:
            text = session.run(audio[a:b], language=lang).text
        except OutputTruncated as e:  # the model started repeating itself: keep what it wrote before that
            text = e.partial_result.text if e.partial_result else ""
        text = _no_loops(text)
        if text:
            out.append(Segment(chunk.start + a / 16000, chunk.start + b / 16000, text))
    if pieces and not out:
        raise ASRError("no text for a chunk with speech")
    return out


def _no_loops(text: str) -> str:
    """Speech models sometimes get stuck: keep three copies at most of a phrase repeated in a row."""
    return re.sub(r"(?<!\S)(\S+(?:\s+\S+){0,7}?)(?:\s+\1(?!\S)){3,}", r"\1 \1 \1", text).strip()


def _cleo(cfg: Config, chunk: AudioChunk) -> list[Segment]:
    return _gguf(cfg, chunk, cfg.cleo_model)


def _cohere(cfg: Config, chunk: AudioChunk) -> list[Segment]:
    return _gguf(cfg, chunk, cfg.cohere_asr_model)


_LOCAL_MODEL = None


def _local(cfg: Config, chunk: AudioChunk) -> list[Segment]:
    global _LOCAL_MODEL
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise ASRError("faster-whisper not installed") from e
    if _LOCAL_MODEL is None:
        _LOCAL_MODEL = WhisperModel(cfg.whisper_model, device="cpu", compute_type="int8")
    lang = None if cfg.language in ("", "auto") else cfg.language
    segs, _info = _LOCAL_MODEL.transcribe(_pcm(chunk.path), language=lang, vad_filter=True, beam_size=1)
    return [Segment(chunk.start + s.start, chunk.start + s.end, s.text.strip()) for s in segs if s.text.strip()]


_SPHINX = None


def _sphinx(cfg: Config, chunk: AudioChunk) -> list[Segment]:
    global _SPHINX
    try:
        from pocketsphinx import Decoder
    except ImportError as e:
        raise ASRError("pocketsphinx not installed") from e
    if _SPHINX is None:
        _SPHINX = Decoder(samprate=16000)
    wav = chunk.path + ".wav"
    wav_16k(chunk.path, wav)
    with open(wav, "rb") as fh:
        raw = fh.read()[44:]
    d = _SPHINX
    d.start_utt()
    d.process_raw(raw, full_utt=True)
    d.end_utt()
    words = []
    for seg in d.seg():
        w = seg.word
        if w.startswith("<") or w.startswith("[") or w in ("<s>", "</s>", "<sil>"):
            continue
        words.append((seg.start_frame / 100.0, seg.end_frame / 100.0, w.split("(")[0]))
    out: list[Segment] = []
    cur: list[tuple[float, float, str]] = []
    for w in words:
        if cur and (w[0] - cur[-1][1] > 0.6 or len(cur) >= 25):
            out.append(Segment(chunk.start + cur[0][0], chunk.start + cur[-1][1], " ".join(x[2] for x in cur)))
            cur = []
        cur.append(w)
    if cur:
        out.append(Segment(chunk.start + cur[0][0], chunk.start + cur[-1][1], " ".join(x[2] for x in cur)))
    return out


ENGINES = {"cleo": _cleo, "cohere": _cohere, "groq-large": _groq_large, "groq": _groq, "cloudflare": _cloudflare,
           "local": _local, "sphinx": _sphinx}
WEAK = {"local", "sphinx"}  # only after waiting for a better engine's limit to end
ON_CPU = {"cohere", "cleo", "local", "sphinx"}


def transcribe(cfg: Config, chunks: list[AudioChunk]) -> Transcript:
    try:
        return _transcribe(cfg, chunks)
    finally:
        _free_models()


def _transcribe(cfg: Config, chunks: list[AudioChunk]) -> Transcript:
    order = [e.strip() for e in cfg.asr_order.split(",") if e.strip() in ENGINES]
    strong, weak = [e for e in order if e not in WEAK], [e for e in order if e in WEAK]
    tr = Transcript()
    disabled: set[str] = set()
    limited: dict[str, float] = {}  # engine -> when its limit ends
    waited = 0.0
    began = time.monotonic()

    def late() -> bool:
        """Past this lecture's time: only the quick APIs from here on, so the run still ends with its PDFs."""
        return time.monotonic() - began > cfg.asr_max_seconds

    def attempt(names: list[str], ch: AudioChunk) -> tuple[str, list[Segment]] | None:
        for name in names:
            if name in disabled or limited.get(name, 0.0) > time.time() or (name in ON_CPU and late()):
                continue
            limited.pop(name, None)
            try:
                return name, ENGINES[name](cfg, ch)
            except ASRError as e:
                log(f"asr {name} unavailable on chunk {ch.index}: {e}")
                if str(e) == "no key" or "not installed" in str(e):
                    disabled.add(name)
                elif e.retry_after:
                    limited[name] = time.time() + e.retry_after
            except Exception as e:  # noqa: BLE001
                log(f"asr {name} failed on chunk {ch.index}: {type(e).__name__}: {str(e)[:160]}")
        return None

    for ch in chunks:
        got = attempt(strong, ch)
        # Every good engine is at its limit: wait for the first one to come back (better than the weak
        # engines), within a total budget so the run still ends in time.
        for _ in range(2):
            if got or not limited or late():
                break
            name = min(limited, key=limited.get)
            pause = max(limited[name] - time.time(), 0.0)
            if pause > cfg.asr_wait_max or waited + pause > cfg.asr_wait_total:
                break
            log(f"asr {name}: waiting {int(pause)}s for the rate limit")
            time.sleep(pause + 2)
            waited += pause
            del limited[name]
            got = attempt(strong, ch)
        got = got or attempt(weak, ch)
        if got is None:
            log(f"asr: chunk {ch.index} has no transcript")
            tr.engines.append("none")
            tr.missing.append((ch.start, ch.end))
            continue
        tr.engines.append(got[0])
        tr.segments.extend(got[1])
    tr.segments.sort(key=lambda s: s.start)
    return tr
