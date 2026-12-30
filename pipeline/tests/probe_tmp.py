import os, time, requests
from concurrent.futures import ThreadPoolExecutor
H = {"Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"]}
B = "https://openrouter.ai/api/v1"
P = ('حول كلام المحاضر ده لنقاط JSON بالعربي المصري بالشكل {"points":[{"time":"mm:ss","text":"..."}]} وبس: '
     '[00:10] يا جماعة النهارده هنشرح ال VLOOKUP، بتدور على قيمة في أول عمود وترجعلك القيمة اللي قصادها. '
     '[01:05] لازم آخر باراميتر يبقى FALSE عشان exact match. [02:00] التاسك تعملوا شيت مبيعات وتسلموه يوم الخميس.')
def one(m):
    t = time.time()
    try:
        r = requests.post(B + "/chat/completions", headers=H, timeout=80, json={"model": m, "temperature": .2, "messages": [{"role": "user", "content": P}]})
        j = r.json()
        out = (j.get("choices") or [{}])[0].get("message", {}).get("content") if r.ok else str(j.get("error"))[:350]
    except Exception as e:
        return f"## {m} | {type(e).__name__}"
    return f"## {m} | {r.status_code} | {time.time()-t:.0f}s | " + " ".join(str(out).split())[:600]
ids = [m["id"] for m in requests.get(B + "/models", timeout=30).json()["data"] if m["id"].endswith(":free")]
print("## FREE", ids)
want = [m for m in ids if any(k in m for k in ("glm", "gemma", "ultra", "super", "flint", "intellect", "particle", "qwen", "deepseek", "llama", "mistral"))]
with ThreadPoolExecutor(5) as ex:
    for x in ex.map(one, want[:12]):
        print(x)
G = {"x-goog-api-key": os.environ["GEMINI_API_KEY"]}
GB = "https://generativelanguage.googleapis.com/v1beta/models"
names = [m["name"].split("/")[-1] for m in requests.get(GB, params={"pageSize": 200}, headers=G, timeout=30).json().get("models", [])]
print("## GEMINI", [n for n in names if "flash" in n or "gemma" in n])
def g(n):
    r = requests.post(f"{GB}/{n}:generateContent", headers=G, timeout=60, json={"contents": [{"parts": [{"text": P}]}]})
    return f"## {n} | {r.status_code} | " + (" ".join(r.text.split())[:250] if not r.ok else "ok")
import re
c = [n for n in names if re.fullmatch(r"gemini-\d[\d.]*-flash(-lite)?|gemma-4.*it", n)]
for n in c[-7:]:
    try: print(g(n))
    except Exception as e: print("##", n, type(e).__name__)
