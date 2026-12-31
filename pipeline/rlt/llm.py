"""Free AI providers behind one call, tried in order until one answers.

Each provider must return valid JSON; a provider that keeps failing (no key,
quota, errors) is skipped for the rest of the run.
"""
from __future__ import annotations

import base64
import re
import shutil
import subprocess
import time
from collections import defaultdict
from typing import Any

import requests

from .config import Config
from .quality import WEAK_MODELS
from .util import extract_json, log


class ProviderError(RuntimeError):
    def __init__(self, msg: str, fatal: bool = False, temporary: bool = False):
        super().__init__(msg)
        self.fatal = fatal  # true = don't try this provider again this run
        self.temporary = temporary  # true = busy or over its per-minute limit; worth asking again later


class AllFailed(RuntimeError):
    pass


def _check(r: requests.Response, name: str) -> None:
    if r.status_code in (401, 403):
        raise ProviderError(f"{name} auth {r.status_code}", fatal=True)
    if r.status_code == 402:
        raise ProviderError(f"{name} needs payment 402", fatal=True)
    if r.status_code == 429:
        raise ProviderError(f"{name} quota 429", temporary=True)
    if r.status_code >= 500:
        raise ProviderError(f"{name} http {r.status_code}", temporary=True)
    if r.status_code >= 400:
        raise ProviderError(f"{name} http {r.status_code}")


def _version_key(name: str) -> tuple:
    nums = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)", name)[:2]] or [0.0]
    stable = not re.search(r"preview|exp|beta", name)
    return (stable, nums)


def pick_gemini(names: list[str]) -> str | None:
    """Newest stable 'flash' text model from Google's own list (models get retired, so don't hard-code)."""
    bad = re.compile(r"lite|image|tts|audio|live|embed|vision|thinking|learnlm|gemma|8b|native")
    good = [n for n in names if "flash" in n and not bad.search(n)]
    return max(good, key=_version_key) if good else None


def pick_chat(names: list[str]) -> str | None:
    """A strong general chat model from an OpenAI-style /models list."""
    bad = re.compile(r"whisper|guard|tts|embed|vision|audio|playai|distil|instant|-8b|compound|prompt|safe")
    ok = [n for n in names if not bad.search(n.lower())]
    prefs = ["gpt-oss-120b", "llama-4-maverick", "llama-3.3-70b", "qwen3", "kimi", "deepseek", "llama-4-scout",
             "mistral-medium", "mistral-small", "70b", "glm", "gemma-4", "nemotron"]
    for p in prefs:
        hit = sorted([n for n in ok if p in n.lower()], key=_version_key, reverse=True)
        if hit:
            return hit[0]
    sized = [(float(m.group(1)), n) for n in ok for m in [re.search(r"(\d+)b\b", n.lower())] if m]
    return max(sized)[1] if sized else (ok[0] if ok else None)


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
        self._looked = False

    def _post(self, body):
        return requests.post(f"{self.base}/v1beta/models/{self.model}:generateContent",
                             headers={"x-goog-api-key": self.key, "Content-Type": "application/json"},
                             json=body, timeout=300)

    def _rediscover(self) -> bool:
        """The configured model was retired: pick the current one from Google's list (once per run)."""
        if self._looked:
            return False
        self._looked = True
        try:
            r = requests.get(f"{self.base}/v1beta/models", params={"pageSize": 200},
                             headers={"x-goog-api-key": self.key}, timeout=30)
            names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
        except Exception:  # noqa: BLE001
            return False
        new = pick_gemini(names)
        if new and new != self.model:
            log(f"llm {self.name}: model {self.model} not found, using {new}")
            self.model = new
            return True
        return False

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
        r = self._post(body)
        if r.status_code == 404 and self._rediscover():
            r = self._post(body)
        _check(r, self.name)
        data = r.json()
        try:
            return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError) as e:
            raise ProviderError(f"{self.name} empty reply") from e


class OpenAICompat(Provider):
    """model may be a comma separated list (OpenRouter tries them in order).
    free_only: when the model is gone, replace it only with one that costs nothing."""

    def __init__(self, name: str, base: str, key: str, model: str, json_mode: bool = True,
                 extra: dict[str, str] | None = None, free_only: bool = False):
        self.name, self.base, self.key, self.model = name, base.rstrip("/"), key, model
        self.free_only = free_only
        self.answered = ""  # the model that gave the last reply
        self.json_mode, self.extra = json_mode, extra or {}
        self._looked = False

    def _rediscover(self, headers) -> bool:
        if self._looked:
            return False
        self._looked = True
        try:
            r = requests.get(f"{self.base}/models", headers=headers, timeout=30)
            names = [m["id"] for m in r.json().get("data", [])]
        except Exception:  # noqa: BLE001
            return False
        if self.free_only:
            names = [n for n in names if n.endswith(":free")]
        new = pick_chat(names)
        if new and new != self.model:
            log(f"llm {self.name}: model {self.model} not found, using {new}")
            self.model = new
            return True
        return False

    def available(self) -> bool:
        return bool(self.key)

    def ask(self, system, prompt, images=None):
        models = [m.strip() for m in self.model.split(",")]
        body: dict[str, Any] = {**({"models": models} if len(models) > 1 else {"model": models[0]}),
                                "temperature": 0.2,
                                "messages": [{"role": "system", "content": system},
                                             {"role": "user", "content": prompt}]}
        if self.json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.key}", "Content-Type": "application/json", **self.extra}
        r = requests.post(f"{self.base}/chat/completions", headers=headers, json=body, timeout=300)
        gone = r.status_code in (400, 404) and (self.free_only or "model" in r.text.lower())
        if gone and self._rediscover(headers):
            body.pop("models", None)
            body["model"] = self.model
            r = requests.post(f"{self.base}/chat/completions", headers=headers, json=body, timeout=300)
        _check(r, self.name)
        try:
            self.answered = r.json().get("model", "")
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
                                             {"role": "user", "content": prompt}], "max_tokens": 8192},
                          timeout=300)
        _check(r, self.name)
        res = r.json().get("result", {})
        out = res.get("response")
        if not out and res.get("choices"):  # newer models answer in the OpenAI shape
            out = (res["choices"][0].get("message") or {}).get("content")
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
                                   extra={"X-Title": "route-lectures-tool"}, free_only=True),
        "cloudflare": Cloudflare(cfg.cf_base, cfg.cf_account, cfg.cf_token, cfg.cf_model),
        "ollama": Ollama(cfg.ollama_url, cfg.ollama_model, cfg.allow_ollama_install),
    }
    out = []
    for name in [n.strip() for n in cfg.llm_order.split(",")]:
        if name in table:
            out.append(table[name])
    return out


def check_providers(providers: list[Provider]) -> int:
    """Ask every configured online provider one tiny question. 0 = none is broken (busy is not broken)."""
    bad = 0
    for p in providers:
        if p.name in WEAK_MODELS:
            continue
        if not p.available():
            print(f"{p.name}: no key")
            continue
        try:
            data = extract_json(p.ask("Reply with JSON only.",
                                      'اشرح في جملة واحدة يعني إيه جدول في Excel. الرد: {"answer": "..."}'))
            if not data:
                raise ValueError("empty")
            print(f"{p.name}: ok ({getattr(p, 'answered', '') or getattr(p, 'model', '')})")
        except (ProviderError, ValueError, KeyError, TypeError, requests.RequestException) as e:
            if getattr(e, "temporary", False):
                print(f"{p.name}: busy now ({e})")
                continue
            bad += 1
            print(f"{p.name}: FAILED ({e if isinstance(e, ProviderError) else type(e).__name__})")
    return 1 if bad else 0


class Chain:
    def __init__(self, cfg: Config, providers: list[Provider] | None = None):
        self.cfg = cfg
        self.providers = providers if providers is not None else build(cfg)
        self.dead: set[str] = set()
        self.fails: dict[str, int] = defaultdict(int)
        self.used: dict[str, int] = defaultdict(int)
        self.errors: list[str] = []
        self._last_call: dict[str, float] = {}
        self._waited = 0.0
        self.strict = False  # True: rather no answer than one from the weak local model

    def live(self) -> list[Provider]:
        return [p for p in self.providers if p.name not in self.dead and p.available()]

    def ask_json(self, system: str, prompt: str, images: list[str] | None = None,
                 validate=None) -> tuple[Any, str]:
        """Good providers first. If all of them are only busy, wait and ask again (bounded for the
        whole run) before settling for the weak local model."""
        good = [p for p in self.providers if p.name not in WEAK_MODELS]
        weak = [p for p in self.providers if p.name in WEAK_MODELS]
        pause = 60.0
        while True:
            got, busy = self._try(good, system, prompt, images, validate)
            if got:
                return got
            pause = min(pause, self.cfg.llm_wait_total - self._waited)
            if not busy or pause <= 0:
                break
            log(f"llm: all good models are busy, waiting {pause:.0f}s")
            time.sleep(pause)
            self._waited += pause
            pause = min(pause * 2, 300.0)
        got, _ = self._try([] if self.strict else weak, system, prompt, images, validate)
        if got:
            return got
        raise AllFailed("; ".join(self.errors[-8:]))

    def _try(self, providers, system, prompt, images, validate) -> tuple[tuple[Any, str] | None, bool]:
        """One pass over these providers: (answer or None, whether any of them was just busy)."""
        busy = False
        for p in providers:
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
                    return (data, p.name), busy
                except ProviderError as e:
                    self.errors.append(str(e))
                    log(f"llm {p.name}: {e}")
                    if not e.temporary:
                        self.fails[p.name] += 1
                    if e.fatal:
                        self.dead.add(p.name)
                        break
                    if "429" in str(e) and attempt == 0:
                        time.sleep(self.cfg.quota_wait)
                        continue
                    busy = busy or e.temporary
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
        return None, busy
