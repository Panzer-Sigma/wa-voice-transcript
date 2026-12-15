"""Parakeet (transcribe.cpp GGUF) engine via a long-lived Node worker.

The worker (parakeet/worker.mjs) loads the model once; each voice note is one JSON line over
stdin/stdout. Parakeet takes no vocabulary hint, so English names said inside Portuguese
speech ("pelo e-message", "Vhatsap") are fixed afterwards by ``apply_vocabulary``.
"""

from __future__ import annotations

import difflib
import glob
import json
import logging
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Optional

_log = logging.getLogger(__name__)

_HERE = Path(__file__).resolve().parent
_WORKER = _HERE / "parakeet" / "worker.mjs"
MODEL_FILE = "parakeet-ultra-Q8_0.gguf"
# Where install.sh puts the model; same HERMES_HOME rule as install.sh.
_HERMES_HOME = Path(os.environ.get("HERMES_HOME") or (
    Path(os.environ["LOCALAPPDATA"]) / "hermes" if os.environ.get("LOCALAPPDATA") else Path.home() / ".hermes"))
DEFAULT_MODEL = str(_HERMES_HOME / "models" / "parakeet" / MODEL_FILE)

# Vocabulary fix-up: a 1-2 word window is rewritten to a vocabulary term when their letters-only
# forms are this similar. Terms shorter than _FUZZY_MIN_LEN only get their casing fixed, so short
# Portuguese words are never turned into "app"/"Uber".
_FUZZY_RATIO = 0.8
_FUZZY_MIN_LEN = 5
_WORD = re.compile(r"[\w'-]+", re.UNICODE)


def _letters(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def apply_vocabulary(text: str, vocabulary: list[str]) -> str:
    """Respell near-misses of vocabulary terms ("e-message" -> "iMessage")."""
    terms = [(t, _letters(t)) for t in vocabulary if _letters(t)]
    if not terms or not text:
        return text
    words = list(_WORD.finditer(text))

    def match(i: int, span: int):
        """Best (score, start, end, term) for words[i:i+span], or None."""
        if i + span > len(words):
            return None
        start, end = words[i].start(), words[i + span - 1].end()
        got = _letters(text[start:end])
        best = None
        for term, key in terms:
            if got == key:
                score = 1.0
            elif len(key) >= _FUZZY_MIN_LEN and abs(len(got) - len(key)) <= 2:
                score = difflib.SequenceMatcher(None, got, key).ratio()
            else:
                continue
            if score >= _FUZZY_RATIO and (best is None or score > best[0]):
                best = (score, start, end, term)
        return best

    replacements = []  # (start, end, term)
    i = 0
    while i < len(words):
        one = match(i, 1)
        if one:
            replacements.append(one[1:])
            i += 1
            continue
        # A split term ("whats app", "you tube"), but never by swallowing a neighbour that
        # already matches on its own better ("no Instagram" stays "no" + "Instagram").
        two = match(i, 2)
        nxt = match(i + 1, 1)
        if two and two[0] >= (nxt[0] if nxt else 0.0):
            replacements.append(two[1:])
            i += 2
        else:
            i += 1
    for start, end, term in reversed(replacements):
        text = text[:start] + term + text[end:]
    return text


def _find_tool(pattern: str, exe: str) -> Optional[str]:
    home = Path(os.environ.get("HERMES_HOME") or (Path(os.environ.get("LOCALAPPDATA", "")) / "hermes"))
    hits = sorted(glob.glob(str(home / "tools" / pattern)))
    return hits[-1] if hits else shutil.which(exe)


class ParakeetEngine:
    """Thread-safe client for the worker; restarts it once if it died."""

    def __init__(self, model_path: str = ""):
        self._model = model_path or DEFAULT_MODEL
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._next_id = 0

    def available(self) -> bool:
        return Path(self._model).is_file() and _WORKER.is_file()

    def _start(self) -> None:
        node = _find_tool("node-*/node.exe", "node")
        ffmpeg = _find_tool("ffmpeg-*/bin/ffmpeg.exe", "ffmpeg")
        if not node or not ffmpeg:
            raise RuntimeError(f"parakeet needs node and ffmpeg (node={node}, ffmpeg={ffmpeg})")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(
            [node, str(_WORKER), self._model, ffmpeg], cwd=str(_WORKER.parent),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1, creationflags=flags,
        )
        hello = json.loads(self._proc.stdout.readline() or "{}")
        if not hello.get("ready"):
            self._stop()
            raise RuntimeError(f"parakeet worker failed to load: {hello.get('error', 'no output')}")
        _log.info("wa-voice-transcriber: parakeet worker ready (%s)", self._model)

    def _stop(self) -> None:
        if self._proc is not None:
            try:
                self._proc.kill()
            except BaseException:
                pass
        self._proc = None

    def _ask(self, path: str) -> dict:
        if self._proc is None or self._proc.poll() is not None:
            self._start()
        self._next_id += 1
        self._proc.stdin.write(json.dumps({"id": self._next_id, "path": path}) + "\n")
        self._proc.stdin.flush()
        line = self._proc.stdout.readline()
        if not line:
            self._stop()
            raise RuntimeError("parakeet worker exited")
        return json.loads(line)

    def transcribe(self, path: str) -> tuple[Optional[str], Optional[str]]:
        with self._lock:
            try:
                reply = self._ask(path)
            except BaseException as exc:  # one restart, then give up (caller falls back to whisper)
                _log.warning("wa-voice-transcriber: parakeet retry after: %r", exc)
                self._stop()
                reply = self._ask(path)
        if not reply.get("ok"):
            return None, str(reply.get("error") or "parakeet error")
        text = str(reply.get("text") or "").strip()
        _log.info("wa-voice-transcriber: parakeet %sms", reply.get("ms"))
        return (text or None), (None if text else "empty transcript")
