"""Talks to the Apps Script web app (the bot).

The web app hands out short-lived Google tokens for his Drive, gives the job
details (so nothing about the course appears in the public workflow inputs),
and records results in the Google Sheet map.
"""
from __future__ import annotations

import time
from typing import Any

import requests

from .config import Config
from .util import log, mask, retry


class BridgeError(RuntimeError):
    pass


class Bridge:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._token = ""
        self._token_until = 0.0

    def _post(self, payload: dict[str, Any], timeout: int = 60) -> dict[str, Any]:
        if not self.cfg.webapp_url:
            raise BridgeError("RLT_WEBAPP_URL missing")
        body = dict(payload)
        body["secret"] = self.cfg.pipeline_secret

        def call():
            # Apps Script answers POST with a redirect to the result; requests follows it.
            r = requests.post(self.cfg.webapp_url, json=body, timeout=timeout, allow_redirects=True)
            r.raise_for_status()
            data = r.json()
            if not data.get("ok"):
                raise BridgeError(str(data.get("error", "bridge refused")))
            return data
        return retry(call, what=f"bridge {payload.get('action')}")

    def token(self) -> str:
        if self._token and time.time() < self._token_until - 300:
            return self._token
        data = self._post({"action": "token"})
        self._token = data["token"]
        mask(self._token)
        self._token_until = time.time() + int(data.get("expires_in", 3000))
        return self._token

    def job(self, job_id: str) -> dict[str, Any]:
        return self._post({"action": "job", "job_id": job_id})["job"]

    def done(self, job_id: str, result: dict[str, Any]) -> None:
        try:
            self._post({"action": "done", "job_id": job_id, "result": result}, timeout=120)
        except Exception as e:  # noqa: BLE001
            log(f"bridge done failed: {type(e).__name__}")

    def fail(self, job_id: str, code: str) -> None:
        try:
            self._post({"action": "fail", "job_id": job_id, "code": code[:200]})
        except Exception as e:  # noqa: BLE001
            log(f"bridge fail-report failed: {type(e).__name__}")
