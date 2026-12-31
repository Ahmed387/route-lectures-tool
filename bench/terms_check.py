"""Temporary: correct sentences from public sets go through the term fixer; almost nothing should change."""
import time, sys, collections, requests
sys.path.insert(0, "pipeline")
from rlt.terms import fix_text, _screen_words, GLOSSARY
API = "https://datasets-server.huggingface.co/rows"
SCREEN = " ".join(GLOSSARY) + """ File Home Insert Data Review View Filter Sort Table Sheet Customer Product Sales Revenue Order Date Region
 Total Profit Category Store Country City Employee Salary Department Average Count Max Min Measure Column Format Report Visual Tableau
 Project Manager Meeting Session Track Course Task Assignment Quiz Analysis Business Marketing Finance Design Python Code Print List Import"""
text, words = _screen_words([(0, SCREEN)], 0, 0)
for ds, col, n in [("Tarek737/MasriSwitch-Bench", "text", 1200), ("Perle-ai/ASR_Code_Switch", "transcript", 1200),
                   ("MohamedRashad/arabic-english-code-switching", "sentence", 1500), ("MightyStudent/Egyptian-ASR-MGB-3", "sentence", 1000),
                   ("MohamedRashad/fleurs-ar-eg", "transcription", 400)]:
    split = "test" if col in ("text", "transcription") else "train"
    tot = bad = wc = 0; c = collections.Counter()
    for off in range(0, n, 100):
        r = {}
        for k in range(5):
            try:
                r = requests.get(API, params={"dataset": ds, "config": "default", "split": split, "offset": off, "length": 100}, timeout=120).json(); break
            except Exception:
                time.sleep(3 * k + 2)
        for x in r.get("rows", []):
            row = x["row"]
            if "language_pair" in row and "Egypt" not in row["language_pair"]:
                continue
            t = row[col]; tot += 1; wc += len(t.split())
            f = fix_text(t, text, words)[1]
            bad += bool(f); c.update(f)
            for a, b in f:
                print("FIX", ds.split("/")[1][:8], "|", a, "->", b, "|", t[:110].replace("\n", " "))
    print("SUM", ds, "sentences", tot, "words", wc, "changed", bad, "fixes", sum(c.values()), flush=True)
