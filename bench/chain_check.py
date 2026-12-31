"""Temporary: the pipeline's own transcription step on ~10 min of public mixed clips, then one short clip per API."""
import subprocess, sys, time, resource
import numpy as np
sys.path[:0] = ["pipeline", "bench"]
from asr_bench import errs, norm, rows
from rlt import transcribe as T
from rlt.config import Config
from rlt.media import AudioChunk


def mp3(pcm, path):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "s16le", "-ar", "16000", "-ac", "1", "-i", "-", "-c:a",
                    "libmp3lame", "-b:a", "32k", path], input=(pcm * 32767).astype(np.int16).tobytes(), check=True)
    return AudioChunk(0, 0.0, len(pcm) / 16000, path)


data = rows("mixed", 80)
gap = np.zeros(16000, np.float32)
long = mp3(np.concatenate([p for x, _ in data for p in (x, gap)]), "/tmp/long.mp3")
short = mp3(data[1][0], "/tmp/short.mp3")
for order, ch, ref in [("cleo", long, " ".join(r for _, r in data)), ("groq-large", short, data[1][1]),
                       ("groq", short, data[1][1]), ("cloudflare", short, data[1][1])]:
    cfg = Config(); cfg.asr_order = order; cfg.asr_wait_total = 0
    t = time.time(); tr = T.transcribe(cfg, [ch]); dt = time.time() - t
    hyp = " ".join(s.text for s in tr.segments); r = norm(ref)
    print("CHAIN", order, tr.engines, "segments", len(tr.segments), "wer", round(100 * errs(r, norm(hyp)) / len(r), 1),
          "speed", round(ch.end / dt, 2), "audio", round(ch.end), "ram_gb", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 1), flush=True)
    for s in tr.segments[:3]:
        print("  ", round(s.start), round(s.end), s.text, flush=True)
