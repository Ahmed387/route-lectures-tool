"""Speech to text with timestamps, trying several engines in order.

groq   : Whisper large-v3-turbo through Groq's free API (fast, good Arabic)
local  : faster-whisper on the runner's CPU (no key needed, slower)
sphinx : PocketSphinx, offline English only (used for tests / last resort)
"""
from __future__ import annotations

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


def _groq(cfg: Config, chunk: AudioChunk) -> list[Segment]:
    if not cfg.groq_key:
        raise ASRError("no key")
    with open(chunk.path, "rb") as fh:
        data = {"model": cfg.groq_asr_model, "response_format": "verbose_json", "temperature": "0"}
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
    out = []
    for s in r.json().get("segments", []):
        t = (s.get("text") or "").strip()
        if t:
            out.append(Segment(chunk.start + float(s["start"]), chunk.start + float(s["end"]), t))
    return out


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
    # Decode with ffmpeg ourselves: newer PyAV releases broke faster-whisper's own decoder (TypeError).
    import numpy as np
    import subprocess
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", chunk.path, "-ac", "1", "-ar", "16000",
                          "-f", "s16le", "-"], check=True, capture_output=True).stdout
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    segs, _info = _LOCAL_MODEL.transcribe(audio, language=lang, vad_filter=True, beam_size=1)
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


ENGINES = {"groq": _groq, "local": _local, "sphinx": _sphinx}


def transcribe(cfg: Config, chunks: list[AudioChunk]) -> Transcript:
    order = [e.strip() for e in cfg.asr_order.split(",") if e.strip() in ENGINES]
    tr = Transcript()
    disabled: set[str] = set()
    waited = 0.0
    for ch in chunks:
        got = None
        for name in order:
            if name in disabled:
                continue
            for _attempt in range(3):
                try:
                    got = ENGINES[name](cfg, ch)
                    tr.engines.append(name)
                    break
                except ASRError as e:
                    msg = str(e)
                    log(f"asr {name} unavailable on chunk {ch.index}: {msg}")
                    if msg in ("no key",) or "not installed" in msg:
                        disabled.add(name)
                    # Groq's free plan limits audio per hour: wait it out (better quality than the CPU fallback),
                    # within a total budget so the run still ends in time.
                    if e.retry_after and e.retry_after <= cfg.asr_wait_max and waited + e.retry_after <= cfg.asr_wait_total:
                        log(f"asr {name}: waiting {int(e.retry_after)}s for the rate limit")
                        time.sleep(e.retry_after + 2)
                        waited += e.retry_after
                        continue
                    break
                except Exception as e:  # noqa: BLE001
                    log(f"asr {name} failed on chunk {ch.index}: {type(e).__name__}: {str(e)[:160]}")
                    break
            if got is not None:
                break
        if got is None:
            log(f"asr: chunk {ch.index} has no transcript")
            tr.engines.append("none")
            tr.missing.append((ch.start, ch.end))
            continue
        tr.segments.extend(got)
    tr.segments.sort(key=lambda s: s.start)
    return tr
