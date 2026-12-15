"""Config loading — the single entry point for every tunable.

Hermes exposes per-plugin config through ``ctx.get_config`` (verified:
``hermes_cli/plugins_context.py`` reads
``plugins.entries.<id>.settings.<key>``), so that is the source of truth and
env vars are only a fallback for the same keys.

Settings may only ever NARROW which events are handled. None of them can let
anything reach the agent: that property lives in gate.py and is not
configurable.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

DEFAULTS: dict[str, Any] = {
    "header": "🎙️ *Transcrição:*",
    "include_own": True,          # transcribe voice notes the owner sends
    "include_contacts": True,     # transcribe voice notes contacts send
    "language": "pt,en",          # forced languages, no auto-detect: one whisper
                                  # pass per code; the FIRST code wins unless another
                                  # beats it by transcriber.PRIMARY_MARGIN.
                                  # "" = auto-detect; stt.language is NOT inherited
    # English names said inside Portuguese speech, spelled as written here
    # (fed to whisper as hotwords + initial prompt). Comma-separated.
    "vocabulary": "iMessage, WhatsApp, Instagram, Telegram, iPhone, Android, Google, "
                  "YouTube, Spotify, Netflix, Uber, ChatGPT, Claude, Hermes, email, link, app",
    "whisper_model": "",          # whisper model for this plugin; "" = inherit stt.local.model
    "engine": "whisper",          # "parakeet" = transcribe.cpp GGUF model (whisper is the fallback)
    "parakeet_model": "",         # "" = HERMES_HOME/models/parakeet/parakeet-ultra-Q8_0.gguf
    "concurrency": 1,             # parallel faster-whisper jobs
    "max_bytes": 20 * 1024 * 1024,
    "dedupe_size": 2000,
    "source": "whatsrust",        # where voice notes come from: "whatsrust" (daemon at :7270) or "baileys" (Hermes bridge)
    "max_age_seconds": 600,       # skip clips sent longer ago than this (backlog after an outage); 0 = no limit
}

_ENV = {
    "header": "WAVT_HEADER",
    "include_own": "WAVT_INCLUDE_OWN",
    "include_contacts": "WAVT_INCLUDE_CONTACTS",
    "language": "WAVT_LANGUAGE",
    "vocabulary": "WAVT_VOCABULARY",
    "whisper_model": "WAVT_MODEL",
    "engine": "WAVT_ENGINE",
    "parakeet_model": "WAVT_PARAKEET_MODEL",
    "concurrency": "WAVT_CONCURRENCY",
    "max_bytes": "WAVT_MAX_BYTES",
    "max_age_seconds": "WAVT_MAX_AGE_SECONDS",
    "source": "WAVT_SOURCE",
}

_TRUE = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    header: str
    include_own: bool
    include_contacts: bool
    language: str
    vocabulary: str
    model: str
    engine: str
    parakeet_model: str
    concurrency: int
    max_bytes: int
    dedupe_size: int
    max_age_seconds: int
    source: str


def _raw(ctx, key: str) -> Any:
    """Plugin config, then env, then the default."""
    default = DEFAULTS[key]
    try:
        value = ctx.get_config(key, None) if ctx is not None else None
    except BaseException:
        value = None
    if value is not None:
        return value
    env_name = _ENV.get(key)
    env_value = os.environ.get(env_name) if env_name else None
    return default if env_value is None else env_value


def _flag(ctx, key: str) -> bool:
    value = _raw(ctx, key)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in _TRUE


def _int(ctx, key: str) -> int:
    try:
        return int(_raw(ctx, key))
    except BaseException:
        return int(DEFAULTS[key])


def load(ctx=None) -> Settings:
    return Settings(
        header=str(_raw(ctx, "header")),
        include_own=_flag(ctx, "include_own"),
        include_contacts=_flag(ctx, "include_contacts"),
        language=str(_raw(ctx, "language") or "").strip(),
        vocabulary=str(_raw(ctx, "vocabulary") or "").strip(),
        model=str(_raw(ctx, "whisper_model") or "").strip(),
        engine=str(_raw(ctx, "engine") or "whisper").strip().lower(),
        parakeet_model=str(_raw(ctx, "parakeet_model") or "").strip(),
        concurrency=max(1, _int(ctx, "concurrency")),
        max_bytes=_int(ctx, "max_bytes"),
        dedupe_size=_int(ctx, "dedupe_size"),
        max_age_seconds=max(0, _int(ctx, "max_age_seconds")),
        source=str(_raw(ctx, "source") or "whatsrust").strip().lower(),
    )
