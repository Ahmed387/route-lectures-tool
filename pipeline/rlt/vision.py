"""OCR of keyframes (Arabic + English), and removal of near-duplicate slides."""
from __future__ import annotations

import shutil

from .media import Keyframe
from .textutil import jaccard
from .util import log


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def ocr_frames(frames: list[Keyframe], langs: str = "ara+eng") -> list[Keyframe]:
    if not ocr_available():
        log("tesseract missing: OCR skipped")
        return frames
    import pytesseract
    from PIL import Image, ImageOps

    for f in frames:
        try:
            img = Image.open(f.path)
            g = ImageOps.grayscale(img)
            if g.width < 1000:
                g = g.resize((g.width * 2, g.height * 2))
            f.ocr = " ".join(pytesseract.image_to_string(g, lang=langs).split())
        except Exception as e:  # noqa: BLE001
            log(f"ocr failed on one frame ({type(e).__name__})")
    return frames


def dedupe(frames: list[Keyframe], sim: float = 0.85) -> list[Keyframe]:
    """Drop a frame whose text is almost the same as the previous kept frame."""
    kept: list[Keyframe] = []
    for f in frames:
        if kept and f.ocr and kept[-1].ocr and jaccard(f.ocr, kept[-1].ocr) >= sim:
            continue
        kept.append(f)
    return kept
