"""ffmpeg work: duration, 10-minute audio chunks, keyframes on screen change."""
from __future__ import annotations

import glob
import json
import os
import subprocess
from dataclasses import dataclass

import numpy as np

from .util import log


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, **kw)


def duration(path: str) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path]).stdout
    return float(json.loads(out)["format"]["duration"])


def has_video(path: str) -> bool:
    out = run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=codec_type",
               "-of", "json", path]).stdout
    return bool(json.loads(out).get("streams"))


@dataclass
class AudioChunk:
    index: int
    start: float
    end: float
    path: str


def audio_chunks(video: str, outdir: str, chunk_seconds: int) -> list[AudioChunk]:
    """Mono 16 kHz MP3 pieces (small enough for Whisper APIs: ~2.4 MB per 10 min)."""
    os.makedirs(outdir, exist_ok=True)
    total = duration(video)
    run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", video, "-vn", "-ac", "1", "-ar", "16000",
         "-c:a", "libmp3lame", "-b:a", "32k", "-f", "segment", "-segment_time", str(chunk_seconds),
         "-reset_timestamps", "1", os.path.join(outdir, "chunk_%03d.mp3")])
    files = sorted(glob.glob(os.path.join(outdir, "chunk_*.mp3")))
    chunks = []
    for i, f in enumerate(files):
        start = i * chunk_seconds
        chunks.append(AudioChunk(i, float(start), float(min(total, start + chunk_seconds)), f))
    log(f"audio: {len(chunks)} chunks, {total/60:.0f} min")
    return chunks


def wav_16k(src: str, dest: str) -> str:
    run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", src, "-ac", "1", "-ar", "16000", "-f", "wav", dest])
    return dest


@dataclass
class Keyframe:
    t: float
    path: str
    ocr: str = ""


def keyframe_times(video: str, sample_every: float = 2.0, threshold: float = 0.015,
                   min_gap: float = 8.0, max_gap: float = 180.0, limit: int = 120) -> list[float]:
    """Find moments where the screen changes (new slide, new code, new sheet).

    Decodes a small grey version of the video at one frame per `sample_every`
    seconds and compares each frame to the last kept one.
    """
    w, h = 160, 90
    proc = subprocess.Popen(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", video, "-vf",
         f"fps=1/{sample_every},scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
        stdout=subprocess.PIPE)
    assert proc.stdout is not None
    size = w * h
    times: list[float] = []
    last = None
    last_t = -1e9
    i = 0
    while True:
        buf = proc.stdout.read(size)
        if len(buf) < size:
            break
        t = i * sample_every
        i += 1
        frame = np.frombuffer(buf, dtype=np.uint8).astype(np.int16)
        if frame.std() < 2:  # black / blank screen
            continue
        if last is None:
            times.append(t)
            last, last_t = frame, t
            continue
        # share of pixels that changed clearly (ignores compression noise)
        diff = float((np.abs(frame - last) > 30).mean())
        if (diff > threshold and t - last_t >= min_gap) or t - last_t >= max_gap:
            times.append(t)
            last, last_t = frame, t
    proc.wait()
    # A sampled frame stands for the moment just after the change; grab a bit later
    # so the new screen is fully on (slides often fade in).
    total = duration(video)
    times = [t if k == 0 else min(t + sample_every * 0.75, max(0.0, total - 0.5)) for k, t in enumerate(times)]
    if len(times) > limit:
        # keep an even spread
        idx = np.linspace(0, len(times) - 1, limit).round().astype(int)
        times = [times[j] for j in sorted(set(idx.tolist()))]
    return times


def grab_frames(video: str, times: list[float], outdir: str, width: int = 1280) -> list[Keyframe]:
    os.makedirs(outdir, exist_ok=True)
    out = []
    for k, t in enumerate(times):
        dest = os.path.join(outdir, f"kf_{k:04d}_{int(t)}.jpg")
        try:
            run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1",
                 "-vf", f"scale='min({width},iw)':-2", "-q:v", "4", dest])
        except subprocess.CalledProcessError:
            continue
        if os.path.exists(dest):
            out.append(Keyframe(t, dest))
    log(f"keyframes: {len(out)}")
    return out
