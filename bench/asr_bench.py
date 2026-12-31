"""Temporary: compare free speech-to-text models on public clips, on GitHub's free runner."""
import json, re, subprocess, sys, time, unicodedata
import numpy as np, requests

SETS = {
    "mixed": ("MohamedRashad/arabic-english-code-switching", None, None),
    "egyptian": ("MightyStudent/Egyptian-ASR-MGB-3", None, None),
    "perle": ("Perle-ai/ASR_Code_Switch", None, None),
    "msa": ("MohamedRashad/fleurs-ar-eg", None, None),
    "english": ("hf-internal-testing/librispeech_asr_dummy", None, "validation"),
}
API = "https://datasets-server.huggingface.co"


def spoken(n):
    """MasriSwitch-Bench has text only, so nobody trained on this audio: read it with Egyptian voices."""
    import asyncio, edge_tts
    r = requests.get(f"{API}/rows", params={"dataset": "Tarek737/MasriSwitch-Bench", "config": "default",
                                            "split": "test", "offset": 0, "length": 100}, timeout=120).json()["rows"]
    pick = [x["row"] for x in r if re.search("[a-zA-Z]{3}", x["row"]["text"])][:n]
    out = []
    for i, row in enumerate(pick):
        f = f"/tmp/tts{i}.mp3"
        asyncio.run(edge_tts.Communicate(row["text"], ["ar-EG-SalmaNeural", "ar-EG-ShakirNeural"][i % 2]).save(f))
        pcm = subprocess.run(["ffmpeg", "-v", "error", "-i", f, "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                             capture_output=True, check=True).stdout
        out.append((np.frombuffer(pcm, np.int16).astype(np.float32) / 32768, row["text"]))
    return out


def rows(name, n):
    if name == "spoken":
        return spoken(n)
    ds, conf, split = SETS[name]
    s = requests.get(f"{API}/splits", params={"dataset": ds}, timeout=60).json()
    opts = [x for x in s.get("splits", []) if (conf is None or x["config"] == conf)]
    if not opts:
        raise RuntimeError(str(s)[:200])
    pick = next((x for x in opts if x["split"] == (split or "test")), opts[-1])
    q = {"dataset": ds, "config": pick["config"], "split": pick["split"], "offset": 20, "length": n}
    if name == "perle":
        seen = {}
        for off in range(0, 1200, 100):
            for x in requests.get(f"{API}/rows", params={**q, "offset": off, "length": 100}, timeout=120).json().get("rows", []):
                seen.setdefault(x["row"]["language_pair"], []).append(x)
        print("PAIRS", {k: len(v) for k, v in seen.items()}, flush=True)
        r = {"rows": next(v for k, v in sorted(seen.items(), key=lambda kv: "egypt" not in kv[0].lower())
                          if "egypt" in k.lower() or "arab" in k.lower())[:n]}
    else:
        r = requests.get(f"{API}/rows", params=q, timeout=120).json()
    if "rows" not in r:
        raise RuntimeError(str(r)[:200])
    print("SET", name, pick["config"], pick["split"], list(r["rows"][0]["row"]), flush=True)
    out = []
    for x in r["rows"]:
        row = x["row"]
        au = next(v for v in row.values() if isinstance(v, list) and v and isinstance(v[0], dict) and "src" in v[0])
        ref = next(row[k] for k in ("sentence", "transcription", "text", "transcript", "raw_transcription") if row.get(k))
        raw = requests.get(au[0]["src"], timeout=120).content
        pcm = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", "16000", "-f",
                              "s16le", "-"], input=raw, capture_output=True, check=True).stdout
        out.append((np.frombuffer(pcm, np.int16).astype(np.float32) / 32768, ref))
    return out


def norm(t):
    t = unicodedata.normalize("NFKC", t).lower()
    t = re.sub(r"[\u064b-\u0652\u0670\u0640]", "", t)
    t = re.sub("[أإآٱ]", "ا", t).replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    t = re.sub(r"[^\w\s]|_", " ", t)
    t = re.sub(r"(?<=[\u0600-\u06ff])(?=[a-z])|(?<=[a-z])(?=[\u0600-\u06ff])", " ", t)  # "الtask" = "ال task"
    return re.sub(r"(?<!\S)ال(?!\S)", " ", t).split()


def errs(a, b):
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        p, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (x != y))
    return d[-1]


def engine(name):
    kind, *a = name.split("|")
    if kind == "fw":
        from faster_whisper import WhisperModel
        m = WhisperModel(a[0], device="cpu", compute_type="int8")
        return lambda x, lang: " ".join(s.text for s in m.transcribe(x, language=lang, vad_filter=True, beam_size=1)[0])
    import transcribe_cpp
    from huggingface_hub import hf_hub_download
    from huggingface_hub import list_repo_files, repo_info
    print("SHA", repo_info(a[0]).sha)
    files = [f for f in list_repo_files(a[0]) if f.endswith(".gguf")]
    print("FILES", files, flush=True)
    m = transcribe_cpp.Model(hf_hub_download(a[0], next(f for f in files if a[1] in f)))
    ses = m.session()
    print("CAPS", m.capabilities, flush=True)
    return lambda x, lang: ses.run(x, language=lang).text


def main():
    eng, n = engine(sys.argv[1]), int(sys.argv[2])
    allpcm = []
    for name in (sys.argv[3:] or SETS):
        try:
            data = rows(name, n)
        except Exception as e:
            print("SKIP", name, type(e).__name__, str(e)[:300], flush=True)
            continue
        E = W = 0
        sec = spent = 0.0
        for i, (x, ref) in enumerate(data):
            t = time.time()
            try:
                hyp = eng(x, "ar")  # lectures are always sent as Arabic, English parts included
            except Exception as e:
                print("ERR", type(e).__name__, str(e)[:200]); hyp = ""
            spent += time.time() - t; sec += len(x) / 16000
            r, h = norm(ref), norm(hyp)
            E += errs(r, h); W += len(r)
            if i < 4:
                print("  REF", ref, "\n  HYP", hyp, flush=True)
        print("RESULT", json.dumps({"model": sys.argv[1], "set": name, "clips": len(data), "audio_s": round(sec),
                                    "wer": round(100 * E / max(W, 1), 1), "speed_x": round(sec / spent, 2)}), flush=True)


if __name__ == "__main__":
    main()
