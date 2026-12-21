"""Small helpers. Logging never prints lecture content: the repo's logs are public."""
from __future__ import annotations

import json
import re
import sys
import time
from typing import Any, Callable


def log(msg: str) -> None:
    # Only short status lines. Never pass transcript, names of files or results here.
    print(f"[rlt] {msg}", file=sys.stderr, flush=True)


def mask(value: str) -> None:
    """Ask GitHub Actions to hide a secret value from logs."""
    if value:
        print(f"::add-mask::{value}", flush=True)


def fmt_ts(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def fmt_min(seconds: float) -> str:
    """Minute label used in briefs, e.g. 'د 12'."""
    return str(int(seconds // 60))


def parse_ts(value: Any) -> float:
    """Accepts 75, '75', '01:15', '1:02:03', '12m'."""
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().lower().replace("د", "").strip()
    if not s:
        return 0.0
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*m(?:in)?", s)
    if m:
        return float(m.group(1)) * 60
    parts = s.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        digits = re.findall(r"\d+(?:\.\d+)?", s)
        return float(digits[0]) * 60 if digits else 0.0
    total = 0.0
    for n in nums:
        total = total * 60 + n
    return total


def retry(fn: Callable[[], Any], tries: int = 4, base: float = 2.0, what: str = "call") -> Any:
    last: Exception | None = None
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            last = e
            if i < tries - 1:
                wait = base * (2 ** i)
                log(f"{what} failed ({type(e).__name__}), retry in {wait:.0f}s")
                time.sleep(wait)
    assert last is not None
    raise last


def extract_json(text: str) -> Any:
    """Pull the first JSON object/array out of a model reply."""
    if text is None:
        raise ValueError("empty reply")
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    start = min([i for i in (t.find("{"), t.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise ValueError("no JSON in reply")
    opener = t[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(t)):
        c = t[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if depth == 0:
                return json.loads(t[start:i + 1])
    raise ValueError("unterminated JSON in reply")
