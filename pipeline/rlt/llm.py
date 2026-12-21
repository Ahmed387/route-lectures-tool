"""Free AI providers behind one call, tried in order until one answers.

Each provider must return valid JSON; a provider that keeps failing (no key,
quota, errors) is skipped for the rest of the run.
"""
from __future__ import annotations

import base64
import shutil
import subprocess
import time
from collections import defaultdict
from typing import Any

import requests

from .config import Config
from .util import extract_json, log


class ProviderError(RuntimeError):
    def __init__(self, msg: str, fatal: bool = False):
        super().__init__(msg)
        self.fatal = fatal  # true = don't try this provider again this run


class AllFailed(RuntimeError):
    pass


def _check(r: requests.Response, name: str) -> None:
    if r.status_code in (401, 403):
        raise ProviderError(f"{name} auth {r.status_code}", fatal=True)
    if r.status_code == 429:
        raise ProviderError(f"{name} quota 429")
    if r.status_code >= 400:
        raise ProviderError(f"{name} http {r.status_code}")


class Provider:
    name = "base"
    vision = False

    def available(self) -> bool:
        return True

    def ask(self, system: str, prompt: str, images: list[str] | None = None) -> str:
        raise NotImplementedError


class Gemini(Provider):
    vision = True

    def __init__(self, name: str, key: str, model: str, base: str):
        self.name, self.key, self.model, self.base = name, key, model, base.rstrip("/")

    def available(self) -> bool:
        return bool(self.key)

    def ask(self, system, prompt, images=None):
        parts: list[dict[str, Any]] = [{"text": prompt}]
        for p in images or []:
            with open(p, "rb") as fh:
                parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(fh.read()).decode()}})
        body = {"system_instruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}}
        r = requests.post(f"{self.base}/v1beta/models/{self.model}:generateContent",
                          headers={"x-goog-api-key": self.key, "Content-Type": "application/json"},
                          json=body, timeout=300)
        _check(r, self.name)
        data = r.json()
        try:
            return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError) as e:
            raise ProviderError(f"{self.name} empty reply") from e


class OpenAICompat(Provider):
    def __init__(self, name: str, base: str, key: str, model: str, json_mode: bool = True,
                 extra: dict[str, str] | None = None):
        self.name, self.base, self.key, self.model = name, base.rstrip("/"), key, model
        self.json_mode, self.extra = json_mode, extra or {}

    def available(self) -> bool:
        return bool(self.key)

    def ask(self, system, prompt, images=None):
        body: dict[str, Any] = {"model": self.model, "temperature": 0.2,
                                "messages": [{"role": "system", "content": system},
                                             {"role": "user", "content": prompt}]}
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json", **self.extra}
        r = requests.post(f"{self.base}/chat/completions", headers=headers, json=body, timeout=300)
        _check(r, self.name)
        try:
            return r.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as e:
            raise ProviderError(f"{self.name} empty reply") from e


class Cloudflare(Provider):
    name = "cloudflare"

    def __init__(self, base: str, account: str, token: str, model: str):
        self.base, self.account, self.token, self.model = base.rstrip("/"), account, token, model

    def available(self) -> bool:
        return bool(self.account and self.token)

    def ask(self, system, prompt, images=None):
        r = requests.post(f"{self.base}/accounts/{self.account}/ai/run/{self.model}",
                          headers={"Authorization": f"Bearer {self.token}"},
                          json={"messages": [{"role": "system", "content": system},
                                             {"role": "user", "content": prompt}], "max_tokens": 4096},
                          timeout=300)
        _check(r, self.name)
        res = r.json().get("result", {})
        out = res.get("response")
        if isinstance(out, (dict, list)):
            import json
            return json.dumps(out, ensure_ascii=False)
        if not out:
            raise ProviderError("cloudflare empty reply")
        return out


class Ollama(Provider):
    """Small model running on the GitHub runner itself (last AI option)."""
    name = "ollama"

    def __init__(self, url: str, model: str, allow_install: bool):
        self.url, self.model, self.allow_install = url.rstrip("/"), model, allow_install
        self._ready = False

    def _up(self) -> bool:
        try:
            return requests.get(f"{self.url}/api/tags", timeout=3).status_code == 200
        except requests.RequestException:
            return False

    def available(self) -> bool:
        return self._up() or (self.allow_install and shutil.which("curl") is not None)

    def _prepare(self) -> None:
        if self._ready:
            return
        if not self._up():
            if not self.allow_install:
                raise ProviderError("ollama not running", fatal=True)
            log("installing local model (one time, few minutes)")
            subprocess.run("curl -fsSL https://ollama.com/install.sh | sh", shell=True, check=True,
                           capture_output=True)
            subprocess.Popen(["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(30):
                if self._up():
                    break
                time.sleep(2)
        subprocess.run(["ollama", "pull", self.model], check=True, capture_output=True)
        self._ready = True

    def ask(self, system, prompt, images=None):
        try:
            self._prepare()
        except subprocess.CalledProcessError as e:
            raise ProviderError("ollama setup failed", fatal=True) from e
        r = requests.post(f"{self.url}/api/chat", json={
            "model": self.model, "stream": False, "format": "json",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]},
            timeout=1800)
        _check(r, self.name)
        return r.json().get("message", {}).get("content", "")


def build(cfg: Config) -> list[Provider]:
    table: dict[str, Provider] = {
        "gemini": Gemini("gemini", cfg.gemini_key, cfg.gemini_model, cfg.gemini_base),
        "gemini2": Gemini("gemini2", cfg.gemini_key_2, cfg.gemini_model, cfg.gemini_base),
        "groq": OpenAICompat("groq", cfg.groq_base, cfg.groq_key, cfg.groq_model),
        "mistral": OpenAICompat("mistral", cfg.mistral_base, cfg.mistral_key, cfg.mistral_model),
        "openrouter": OpenAICompat("openrouter", cfg.openrouter_base, cfg.openrouter_key, cfg.openrouter_model,
                                   json_mode=False,
                                   extra={"X-Title": "route-lectures-tool"}),
        "cloudflare": Cloudflare(cfg.cf_base, cfg.cf_account, cfg.cf_token, cfg.cf_model),
        "ollama": Ollama(cfg.ollama_url, cfg.ollama_model, cfg.allow_ollama_install),
    }
    out = []
    for name in [n.strip() for n in cfg.llm_order.split(",")]:
        if name in table:
            out.append(table[name])
    return out


class Chain:
    def __init__(self, cfg: Config, providers: list[Provider] | None = None):
        self.cfg = cfg
        self.providers = providers if providers is not None else build(cfg)
        self.dead: set[str] = set()
        self.fails: dict[str, int] = defaultdict(int)
        self.used: dict[str, int] = defaultdict(int)
        self.errors: list[str] = []
        self._last_call: dict[str, float] = {}

    def live(self) -> list[Provider]:
        return [p for p in self.providers if p.name not in self.dead and p.available()]

    def ask_json(self, system: str, prompt: str, images: list[str] | None = None,
                 validate=None) -> tuple[Any, str]:
        for p in self.providers:
            if p.name in self.dead:
                continue
            if not p.available():
                self.dead.add(p.name)
                continue
            wait = self.cfg.llm_pause - (time.time() - self._last_call.get(p.name, 0))
            if wait > 0:
                time.sleep(wait)
            for attempt in range(2):
                try:
                    self._last_call[p.name] = time.time()
                    raw = p.ask(system, prompt, images if p.vision else None)
                    data = extract_json(raw)
                    if validate is not None:
                        validate(data)
                    self.used[p.name] += 1
                    return data, p.name
                except ProviderError as e:
                    self.errors.append(str(e))
                    log(f"llm {p.name}: {e}")
                    self.fails[p.name] += 1
                    if e.fatal:
                        self.dead.add(p.name)
                        break
                    if "429" in str(e) and attempt == 0:
                        time.sleep(self.cfg.quota_wait)
                        continue
                    break
                except (ValueError, KeyError, TypeError) as e:
                    self.errors.append(f"{p.name} bad json")
                    log(f"llm {p.name}: bad reply ({type(e).__name__})")
                    self.fails[p.name] += 1
                    break
                except requests.RequestException as e:
                    self.errors.append(f"{p.name} network")
                    log(f"llm {p.name}: network ({type(e).__name__})")
                    self.fails[p.name] += 1
                    break
            if self.fails[p.name] >= 4:
                self.dead.add(p.name)
        raise AllFailed("; ".join(self.errors[-8:]))
