"""All settings come from environment variables (GitHub Secrets / workflow env).

Nothing here is course content, so it is safe in a public repo.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    v = _env(name, "1" if default else "0").lower()
    return v in ("1", "true", "yes", "on")


@dataclass
class Config:
    # Bridge to the Apps Script web app (gives Drive tokens, job specs; receives results)
    webapp_url: str = field(default_factory=lambda: _env("RLT_WEBAPP_URL"))
    pipeline_secret: str = field(default_factory=lambda: _env("RLT_PIPELINE_SECRET"))

    # Telegram (results go straight to his chat)
    telegram_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN"))
    telegram_api: str = field(default_factory=lambda: _env("RLT_TELEGRAM_API", "https://api.telegram.org"))

    # Google Drive REST base (overridable for tests)
    drive_api: str = field(default_factory=lambda: _env("RLT_DRIVE_API", "https://www.googleapis.com"))

    # LLM keys (any subset; missing ones are skipped)
    gemini_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    gemini_key_2: str = field(default_factory=lambda: _env("GEMINI_API_KEY_2"))
    groq_key: str = field(default_factory=lambda: _env("GROQ_API_KEY"))
    mistral_key: str = field(default_factory=lambda: _env("MISTRAL_API_KEY"))
    openrouter_key: str = field(default_factory=lambda: _env("OPENROUTER_API_KEY"))
    cf_account: str = field(default_factory=lambda: _env("CLOUDFLARE_ACCOUNT_ID"))
    cf_token: str = field(default_factory=lambda: _env("CLOUDFLARE_API_TOKEN"))

    # Strongest first (Artificial Analysis index, Dec 2026; Gemini also sees the screenshots).
    # Provider order, comma separated. "extractive" is the no-AI last resort.
    llm_order: str = field(default_factory=lambda: _env(
        "RLT_LLM_ORDER", "gemini,gemini2,openrouter,cloudflare,groq,mistral,ollama,extractive"))
    # Transcription order, strongest first (what each one is: transcribe.py)
    asr_order: str = field(default_factory=lambda: _env(
        "RLT_ASR_ORDER", "cohere,cleo,groq-large,groq,cloudflare,local"))

    # Model names (overridable without code changes)
    gemini_model: str = field(default_factory=lambda: _env("RLT_GEMINI_MODEL", "gemini-2.5-flash"))
    groq_model: str = field(default_factory=lambda: _env("RLT_GROQ_MODEL", "llama-3.3-70b-versatile"))
    groq_asr_model: str = field(default_factory=lambda: _env("RLT_GROQ_ASR_MODEL", "whisper-large-v3-turbo"))
    groq_asr_large_model: str = field(default_factory=lambda: _env("RLT_GROQ_ASR_LARGE_MODEL", "whisper-large-v3"))
    cf_asr_model: str = field(default_factory=lambda: _env("RLT_CF_ASR_MODEL", "@cf/openai/whisper-large-v3-turbo"))
    # Models that run on the runner itself: Hugging Face repo/file@revision
    cleo_model: str = field(default_factory=lambda: _env(
        "RLT_CLEO_MODEL", "reomar15/QwenCleo-ASR-transcribe-cpp-GGUF/QwenCleo-ASR-1.7B-Q8_0.gguf"
        "@08c66976a0496e1e3f1a88965eea123631e634fa"))
    cohere_asr_model: str = field(default_factory=lambda: _env(
        "RLT_COHERE_ASR_MODEL",
        "myflow-ai/cohere-transcribe-arabic-07-2026-gguf/cohere-transcribe-arabic-07-2026-Q5_K_M.gguf"
        "@f2734f312aa6a94ddeafeeb0aa950cb814da2389"))
    mistral_model: str = field(default_factory=lambda: _env("RLT_MISTRAL_MODEL", "mistral-small-latest"))
    openrouter_model: str = field(default_factory=lambda: _env(
        "RLT_OPENROUTER_MODEL", "z-ai/glm-5.3:free,nvidia/nemotron-3-ultra-550b-a55b:free,openrouter/free"))
    cf_model: str = field(default_factory=lambda: _env("RLT_CF_MODEL", "@cf/google/gemma-4-26b-a4b-it"))
    ollama_model: str = field(default_factory=lambda: _env("RLT_OLLAMA_MODEL", "qwen2.5:3b"))
    ollama_url: str = field(default_factory=lambda: _env("RLT_OLLAMA_URL", "http://127.0.0.1:11434"))
    allow_ollama_install: bool = field(default_factory=lambda: _bool("RLT_ALLOW_OLLAMA_INSTALL", False))
    whisper_model: str = field(default_factory=lambda: _env("RLT_WHISPER_MODEL", "small"))
    language: str = field(default_factory=lambda: _env("RLT_LANGUAGE", "ar"))

    # API base URLs (overridable so tests can point at local fakes)
    gemini_base: str = field(default_factory=lambda: _env("RLT_GEMINI_BASE", "https://generativelanguage.googleapis.com"))
    groq_base: str = field(default_factory=lambda: _env("RLT_GROQ_BASE", "https://api.groq.com/openai/v1"))
    mistral_base: str = field(default_factory=lambda: _env("RLT_MISTRAL_BASE", "https://api.mistral.ai/v1"))
    openrouter_base: str = field(default_factory=lambda: _env("RLT_OPENROUTER_BASE", "https://openrouter.ai/api/v1"))
    cf_base: str = field(default_factory=lambda: _env("RLT_CF_BASE", "https://api.cloudflare.com/client/v4"))

    # Media processing
    chunk_seconds: int = field(default_factory=lambda: _int("RLT_CHUNK_SECONDS", 600))
    max_keyframes: int = field(default_factory=lambda: _int("RLT_MAX_KEYFRAMES", 120))
    pdf_max_shots: int = field(default_factory=lambda: _int("RLT_PDF_MAX_SHOTS", 60))
    keyframe_min_gap: int = field(default_factory=lambda: _int("RLT_KEYFRAME_MIN_GAP", 8))
    keyframe_max_gap: int = field(default_factory=lambda: _int("RLT_KEYFRAME_MAX_GAP", 180))
    images_per_chunk: int = field(default_factory=lambda: _int("RLT_IMAGES_PER_CHUNK", 4))
    store_pdf_in_drive: bool = field(default_factory=lambda: _bool("RLT_STORE_PDF_IN_DRIVE", True))
    workdir: str = field(default_factory=lambda: _env("RLT_WORKDIR", "/tmp/rlt-work"))
    llm_pause: float = field(default_factory=lambda: float(_env("RLT_LLM_PAUSE", "4")))
    asr_wait_max: float = field(default_factory=lambda: float(_env("RLT_ASR_WAIT_MAX", "1500")))
    asr_wait_total: float = field(default_factory=lambda: float(_env("RLT_ASR_WAIT_TOTAL", "5400")))
    # Most time one lecture's transcription may take before only the quick APIs are left
    asr_max_seconds: float = field(default_factory=lambda: float(_env("RLT_ASR_MAX_SECONDS", "6600")))
    # Most time one run may spend waiting for busy good models before using the weak local one
    llm_wait_total: float = field(default_factory=lambda: float(_env("RLT_LLM_WAIT_TOTAL", "1800")))
    quota_wait: float = field(default_factory=lambda: float(_env("RLT_QUOTA_WAIT", "20")))


def load() -> Config:
    return Config()
