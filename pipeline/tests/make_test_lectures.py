"""Build two short fake "lectures" (slides + spoken English) for end-to-end tests.

Usage: python make_test_lectures.py OUTDIR
Needs ffmpeg and espeak-ng. Everything is generated, so no real course content is used.
"""
from __future__ import annotations

import os
import subprocess
import sys

import arabic_reshaper
from bidi.algorithm import get_display
from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

LECTURES = {
    "lecA": {
        "title": "Excel Lookups", "person": "Eng Test Alpha",
        "slides": [
            ("Lookup functions", "دوال البحث في اكسل", "We will learn lookup functions in Excel today."),
            ("VLOOKUP", "=VLOOKUP(A2, Table, 2, FALSE)",
             "The vlookup function searches the first column of a table and returns a value from another column."),
            ("Exact match", "FALSE = exact match",
             "Always use false at the end to get an exact match, otherwise the result can be wrong."),
            ("Your task", "Task: build a price lookup sheet",
             "Your task is to build a price lookup sheet with vlookup and submit it before Thursday."),
        ]},
    "lecB": {
        "title": "Excel Lookups and XLOOKUP", "person": "Eng Test Beta",
        "slides": [
            ("Lookup functions", "دوال البحث", "Today we cover lookup functions in Excel."),
            ("VLOOKUP", "=VLOOKUP(A2, Table, 2, FALSE)",
             "The vlookup function searches the first column and returns a value from another column."),
            ("XLOOKUP", "=XLOOKUP(A2, Ids, Prices, \"Not found\")",
             "The xlookup function can search any column and it can return a default value when nothing is found."),
            ("IFERROR", "=IFERROR(VLOOKUP(...), 0)",
             "Wrap the lookup in iferror to hide errors and show zero instead."),
            ("Practice", "Practice: compare VLOOKUP vs XLOOKUP",
             "For practice, compare vlookup and xlookup on the same data set."),
        ]},
}


def slide(path: str, head: str, body: str) -> None:
    img = Image.new("RGB", (1280, 720), (250, 250, 252))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1280, 110], fill=(30, 70, 140))
    fh = ImageFont.truetype(FONT_B, 56, layout_engine=ImageFont.Layout.BASIC)
    fb = ImageFont.truetype(FONT, 48, layout_engine=ImageFont.Layout.BASIC)
    d.text((60, 25), head, font=fh, fill="white")
    txt = get_display(arabic_reshaper.reshape(body)) if any("\u0600" <= c <= "\u06ff" for c in body) else body
    d.text((60, 320), txt, font=fb, fill=(20, 20, 20))
    img.save(path)


def build(outdir: str) -> dict[str, str]:
    os.makedirs(outdir, exist_ok=True)
    made = {}
    for key, lec in LECTURES.items():
        parts = []
        for i, (head, body, speech) in enumerate(lec["slides"]):
            png = os.path.join(outdir, f"{key}_{i}.png")
            wav = os.path.join(outdir, f"{key}_{i}.wav")
            seg = os.path.join(outdir, f"{key}_{i}.mp4")
            slide(png, head, body)
            subprocess.run(["espeak-ng", "-v", "en-us", "-s", "125", "-w", wav, speech + " . . ."], check=True)
            subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-loop", "1", "-i", png, "-i", wav,
                            "-af", "apad=pad_dur=4", "-shortest", "-r", "5", "-c:v", "libx264", "-crf", "16", "-tune", "stillimage",
                            "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "16000", seg], check=True)
            parts.append(seg)
        lst = os.path.join(outdir, f"{key}.txt")
        with open(lst, "w") as fh:
            fh.writelines(f"file '{p}'\n" for p in parts)
        out = os.path.join(outdir, f"{key}.mp4")
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
                        "-c", "copy", out], check=True)
        # A small slides PDF next to the video, like the real lesson folders.
        pdfp = os.path.join(outdir, f"{key}_slides.pdf")
        imgs = [Image.open(os.path.join(outdir, f"{key}_{i}.png")).convert("RGB") for i in range(len(lec["slides"]))]
        imgs[0].save(pdfp, save_all=True, append_images=imgs[1:])
        made[key] = out
    return made


if __name__ == "__main__":
    print(build(sys.argv[1] if len(sys.argv) > 1 else "fixtures"))
