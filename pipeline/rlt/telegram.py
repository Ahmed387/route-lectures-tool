"""Send results to the user's own Telegram chat only."""
from __future__ import annotations

import html
import os

import requests

from .config import Config
from .util import log, retry

MAX_LEN = 4000


def esc(text: str) -> str:
    return html.escape(str(text or ""), quote=False)


def split_message(text: str, limit: int = MAX_LEN) -> list[str]:
    parts: list[str] = []
    cur = ""
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            parts.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        parts.append(cur)
    return parts


class Telegram:
    def __init__(self, cfg: Config, chat_id: int | str):
        self.cfg = cfg
        self.chat_id = chat_id

    def _url(self, method: str) -> str:
        return f"{self.cfg.telegram_api}/bot{self.cfg.telegram_token}/{method}"

    def enabled(self) -> bool:
        return bool(self.cfg.telegram_token and self.chat_id)

    def send(self, text: str, html_mode: bool = True) -> None:
        if not self.enabled():
            log("telegram disabled, message skipped")
            return
        for part in split_message(text):
            data = {"chat_id": self.chat_id, "text": part, "disable_web_page_preview": True}
            if html_mode:
                data["parse_mode"] = "HTML"

            def call():
                r = requests.post(self._url("sendMessage"), data=data, timeout=30)
                if r.status_code == 400 and html_mode:
                    # Broken markup: resend as plain text instead of losing the message.
                    d2 = dict(data)
                    d2.pop("parse_mode", None)
                    r = requests.post(self._url("sendMessage"), data=d2, timeout=30)
                r.raise_for_status()
            retry(call, what="telegram send")

    def send_file(self, path: str, caption: str = "", name: str = "") -> None:
        if not self.enabled():
            return
        size = os.path.getsize(path)
        if size > 49 * 1024 * 1024:
            self.send("⚠️ ملف الـ PDF أكبر من حد تليجرام (50 ميجا)، اتحفظ في الدرايف بس.")
            return

        def call():
            with open(path, "rb") as fh:
                r = requests.post(self._url("sendDocument"),
                                  data={"chat_id": self.chat_id, "caption": caption[:1000]},
                                  files={"document": (name or os.path.basename(path), fh, "application/pdf")},
                                  timeout=300)
            r.raise_for_status()
        retry(call, what="telegram file")
