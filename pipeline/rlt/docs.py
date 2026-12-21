"""Text from slides / PDFs / task files that sit next to the video."""
from __future__ import annotations

import os

from .util import log


def pdf_text(path: str, max_pages: int = 200) -> str:
    from pypdf import PdfReader
    try:
        reader = PdfReader(path)
        pages = []
        for i, p in enumerate(reader.pages[:max_pages]):
            t = (p.extract_text() or "").strip()
            if t:
                pages.append(f"[صفحة {i+1}] {t}")
        return "\n".join(pages)
    except Exception as e:  # noqa: BLE001
        log(f"pdf read failed ({type(e).__name__})")
        return ""


def pptx_text(path: str) -> str:
    try:
        from pptx import Presentation
    except ImportError:
        return ""
    try:
        prs = Presentation(path)
    except Exception as e:  # noqa: BLE001
        log(f"pptx read failed ({type(e).__name__})")
        return ""
    out = []
    for i, slide in enumerate(prs.slides):
        bits = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                bits.append(shape.text_frame.text.strip())
        if bits:
            out.append(f"[شريحة {i+1}] " + " | ".join(bits))
    return "\n".join(out)


def any_text(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        return pdf_text(path)
    if ext == ".pptx":
        return pptx_text(path)
    if ext in (".txt", ".md", ".csv", ".py", ".sql"):
        with open(path, encoding="utf-8", errors="ignore") as fh:
            return fh.read()[:200_000]
    return ""
