"""STT access. Local faster-whisper, called directly.

Verified signatures in ``tools/transcription_tools.py``:
  * ``transcribe_audio(file_path, model=None, source=None) -> dict``
    with ``success`` / ``transcript`` / ``error``.
  * ``_transcribe_local(file_path, model_name, *, language=None, prompt=None)``
  * ``_normalize_local_model(name)``, ``_load_stt_config()``

Deviation from the playbook: it proposed ``transcribe_audio(path)`` alone, which
routes through ``stt.provider``. A cloud provider would ship a contact's voice
note off the machine, and ``stt.language`` would force the wrong language. So the
local backend is called directly with an explicit language, and the dispatcher is
only a fallback.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Optional

_log = logging.getLogger(__name__)

# The first configured language is the primary one. Another language replaces it only when its
# mean avg_logprob is better by this much: near-ties (pt -1.055 vs en -1.054) were going to English.
PRIMARY_MARGIN = 0.3


def pick_preferred(results, primary: str):
    """Pick from (score, language, text, error) rows, favoring *primary* unless clearly beaten."""
    best = max(results, key=lambda r: r[0])
    primary_row = next((r for r in results if r[1] == primary), None)
    if primary_row is not None and best[0] - primary_row[0] < PRIMARY_MARGIN:
        return primary_row
    return best


class Transcriber:
    """Thin async wrapper around local faster-whisper, bounded by a semaphore."""

    def __init__(self, concurrency: int, language: str = "", vocabulary: str = "", model: str = "",
                 engine: str = "whisper", parakeet_model: str = ""):
        self._sem = asyncio.Semaphore(max(1, concurrency))
        self._language = (language or "").strip()
        self._vocabulary = (vocabulary or "").strip()
        self._model = (model or "").strip()
        self._parakeet = None
        if (engine or "").strip().lower() == "parakeet":
            from .parakeet_engine import ParakeetEngine

            self._parakeet = ParakeetEngine(parakeet_model)
        # Multi-language mode: "pt,en" means decode once per language and keep the
        # most confident result. Whisper decodes ONE language per pass, so a
        # comma-joined value is NOT a valid whisper code -- passing it through
        # would normalize to None and silently re-enable auto-detect, which is
        # exactly what forcing languages is meant to prevent.
        self._languages = [part.strip() for part in self._language.replace("+", ",").split(",") if part.strip()]

    # ---- scored single-language pass -----------------------------------
    def _run_one(self, path: str, language: str):
        """One forced-language decode returning (text, mean avg_logprob, error).

        Calls faster-whisper directly rather than ``_transcribe_local``, which
        returns only {success, transcript} and discards the ``avg_logprob`` the
        passes have to be compared on. The cached model is shared, so the second
        pass pays no model-load cost.
        """
        from tools.transcription_local import (
            _join_confident_segments,
            _normalize_local_model,
            _normalize_local_stt_language,
            build_local_transcribe_kwargs,
        )
        from tools.transcription_tools import _get_or_load_local_model, _load_stt_config

        stt_config = _load_stt_config()
        local_cfg = stt_config.get("local") or {}
        model_name = _normalize_local_model(self._model or local_cfg.get("model") or "base")
        model = _get_or_load_local_model(model_name, local_cfg)
        if model is None:
            return None, float("-inf"), "local whisper model failed to load"

        kwargs = build_local_transcribe_kwargs(stt_config)
        normalized = _normalize_local_stt_language(language, getattr(model, "supported_languages", None))
        if not normalized:
            return None, float("-inf"), f"unsupported whisper language {language!r}"
        kwargs["language"] = normalized
        if self._vocabulary:
            # Spell English app/brand names as written even inside Portuguese speech.
            kwargs["hotwords"] = self._vocabulary
            kwargs["initial_prompt"] = f"{self._vocabulary}."

        segments, _info = model.transcribe(path, **kwargs)
        segments = list(segments)
        text = _join_confident_segments(segments, local_cfg).strip()
        scores = [s.avg_logprob for s in segments if getattr(s, "avg_logprob", None) is not None]
        # No segments survived -> empty transcript; rank it last but keep any error distinct.
        score = (sum(scores) / len(scores)) if scores else float("-inf")
        return (text or None), score, (None if text else "empty transcript")

    # ---- sync core, run in a worker thread ------------------------------
    def _run(self, path: str) -> tuple[Optional[str], Optional[str]]:
        if self._parakeet is not None and self._parakeet.available():
            try:
                text, error = self._parakeet.transcribe(path)
                if text:
                    from .parakeet_engine import apply_vocabulary

                    vocab = [t.strip() for t in self._vocabulary.split(",") if t.strip()]
                    return apply_vocabulary(text, vocab), None
                _log.info("wa-voice-transcriber: parakeet gave nothing (%s), using whisper", error)
            except BaseException as exc:
                _log.warning("wa-voice-transcriber: parakeet failed, using whisper: %r", exc)
        return self._run_whisper(path)

    def _run_whisper(self, path: str) -> tuple[Optional[str], Optional[str]]:
        # Two or more forced languages: one decode each, best avg_logprob wins.
        # Never falls through to auto-detect.
        if self._languages:
            try:
                results = []
                for language in self._languages:
                    try:
                        text, score, error = self._run_one(path, language)
                    except BaseException as exc:  # one bad pass must not lose the other
                        text, score, error = None, float("-inf"), str(exc)
                    results.append((score, language, text, error))
                winners = [r for r in results if r[2]]
                if winners:
                    score, language, text, _ = pick_preferred(winners, self._languages[0])
                    _log.info("wa-voice-transcriber: picked lang=%s (avg_logprob=%.3f) from %s",
                              language, score, [(r[1], round(r[0], 3)) for r in results])
                    return text, None
                errors = "; ".join(f"{r[1]}: {r[3]}" for r in results if r[3])
                return None, errors or "no transcript from any language pass"
            except BaseException as exc:
                return None, str(exc)

        try:
            from tools.transcription_tools import (
                _load_stt_config,
                _normalize_local_model,
                _transcribe_local,
                transcribe_audio_local_fallback,
            )
        except BaseException as exc:
            return None, f"transcription module unavailable: {exc}"

        try:
            model = ((_load_stt_config().get("local") or {}).get("model") or "base")
            result = _transcribe_local(
                path, _normalize_local_model(model), language=self._language
            )
            if not result.get("success"):
                result = transcribe_audio_local_fallback(path)
        except BaseException as exc:
            return None, str(exc)

        if not result.get("success"):
            return None, str(result.get("error") or "unknown STT error")
        text = str(result.get("transcript") or "").strip()
        return (text or None), (None if text else "empty transcript")

    async def transcribe(self, path: Path) -> tuple[Optional[str], Optional[str]]:
        async with self._sem:
            return await asyncio.to_thread(self._run, str(path))

    def model_name(self) -> str:
        try:
            from tools.transcription_tools import _load_stt_config, _normalize_local_model

            return _normalize_local_model(
                (_load_stt_config().get("local") or {}).get("model") or "base"
            )
        except BaseException:
            return "unknown"
