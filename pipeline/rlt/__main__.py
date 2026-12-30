"""Command line.

  python -m rlt job JOB_ID                      run a job from the bot (used by GitHub Actions)
  python -m rlt newest                          analyze + compare the newest lecture, send it on Telegram
  python -m rlt watch                           prepare his lecturer's lectures (+ brief and difference PDFs) for his PC
  python -m rlt check                           ask each AI provider one small question: does its key work?
  python -m rlt local VIDEO --title T --person P [--role lecturer] [--docs a.pdf] --out DIR
  python -m rlt local-compare DIR/analysis_a.json --others DIR/analysis_b.json --out DIR [--topic T]
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import brief, config, pdf
from .compare import compare
from .llm import Chain, build, check_providers
from .pipeline import process_media, run_job


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="rlt")
    sub = ap.add_subparsers(dest="cmd", required=True)
    j = sub.add_parser("job")
    j.add_argument("job_id")
    sub.add_parser("newest")
    sub.add_parser("newest-pc")
    sub.add_parser("watch")
    sub.add_parser("check")
    loc = sub.add_parser("local")
    loc.add_argument("video")
    loc.add_argument("--title", required=True)
    loc.add_argument("--person", required=True)
    loc.add_argument("--role", default="lecturer")
    loc.add_argument("--lesson-id", default="")
    loc.add_argument("--docs", nargs="*", default=[])
    loc.add_argument("--out", required=True)
    lc = sub.add_parser("local-compare")
    lc.add_argument("baseline", nargs="+")
    lc.add_argument("--others", nargs="+", required=True)
    lc.add_argument("--topic", default="")
    lc.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    cfg = config.load()

    if args.cmd == "job":
        run_job(cfg, args.job_id)
        return 0
    if args.cmd == "check":
        return check_providers(build(cfg))
    if args.cmd in ("newest", "newest-pc", "watch"):
        from .watch import run_newest, run_watch
        return run_watch(cfg) if args.cmd == "watch" else run_newest(cfg, quiet=args.cmd == "newest-pc")
    os.makedirs(args.out, exist_ok=True)
    chain = Chain(cfg)
    if args.cmd == "local":
        lid = args.lesson_id or os.path.splitext(os.path.basename(args.video))[0]
        lesson = {"lesson_id": lid, "title": args.title, "person": args.person, "role": args.role}
        wd = os.path.join(args.out, f"work_{lid}")
        a, shots = process_media(cfg, chain, lesson, [args.video], args.docs, wd)
        with open(os.path.join(args.out, f"analysis_{lid}.json"), "w", encoding="utf-8") as fh:
            json.dump(a, fh, ensure_ascii=False, indent=1)
        with open(os.path.join(args.out, f"brief_{lid}.html.txt"), "w", encoding="utf-8") as fh:
            fh.write(brief.lesson_brief(a))
        pdf.lesson_pdf(a, shots, os.path.join(args.out, f"lecture_{lid}.pdf"), cfg.pdf_max_shots)
        print(json.dumps({"lesson": lid, "status": a["status"], "sources": a["sources"],
                          "providers": dict(chain.used)}))
        return 0
    if args.cmd == "local-compare":
        def load(p):
            with open(p, encoding="utf-8") as fh:
                return json.load(fh)
        base = [load(p) for p in args.baseline]
        others = [load(p) for p in args.others]
        c = compare(chain, base, others, args.topic)
        lessons = {a["lesson_id"]: a for a in base + others}
        with open(os.path.join(args.out, "compare.json"), "w", encoding="utf-8") as fh:
            json.dump(c, fh, ensure_ascii=False, indent=1)
        with open(os.path.join(args.out, "compare_brief.html.txt"), "w", encoding="utf-8") as fh:
            fh.write(brief.compare_brief(c, lessons))
        pdf.compare_pdf(c, lessons, os.path.join(args.out, "compare.pdf"))
        print(json.dumps({"source": c["source"], "missing": len(c["missing_from_mine"])}))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
