"""Run the offline end-to-end demo and save what the bot would send to Telegram.

Usage: python tests/demo_run.py OUTDIR
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import test_e2e as e2e  # noqa: E402
import fake_services as fs  # noqa: E402
from make_test_lectures import build  # noqa: E402


class _TPF:
    def __init__(self, d):
        self.d = d

    def mktemp(self, n):
        p = os.path.join(self.d, n)
        os.makedirs(p, exist_ok=True)
        return p


def main(out):
    os.makedirs(out, exist_ok=True)
    gen = e2e.world.__wrapped__(_TPF(out))
    st, base, results, lessons = next(gen)
    st.llm_modes = {"gemini": 429, "groq": 500}
    p = e2e.run(base, st, "J1")
    print("exit", p.returncode)
    print(p.stderr[-2500:])
    n = 0
    with open(os.path.join(out, "telegram_messages.txt"), "w", encoding="utf-8") as fh:
        for m in st.telegram:
            if m["method"] == "sendMessage":
                fh.write(m["text"] + "\n\n" + "=" * 40 + "\n\n")
            elif m.get("pdf"):
                n += 1
                with open(os.path.join(out, f"telegram_file_{n}.pdf"), "wb") as pf:
                    pf.write(m["pdf"])
    print("llm calls:", st.llm_calls)
    print("done:", json.dumps(st.done[-1]["result"], ensure_ascii=False)[:600] if st.done else None)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/rlt-demo")
