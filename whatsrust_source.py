"""Voice notes from the WhatsRust daemon: its event stream in, a quoted transcript out.

WhatsRust (its own linked device, http://127.0.0.1:7270) saves every DM voice note to a file and
announces it on ``GET /api/events`` as an ``inbound`` event whose ``content.path`` names the file.
This module reads that stream, transcribes with the plugin's Transcriber and posts the transcript
through the Hermes Baileys bridge (``POST /send`` with ``replyTo``), quoting the voice note.

Receive and send use different devices on purpose. WhatsRust receives reliably, but the owner's
phone could not decrypt WhatsRust's own sends ("Waiting for this message"). The Baileys bridge
went deaf for inbound twice, yet its sends always displayed on the phone.

It replaces the Baileys bridge as the transcription source: the Baileys device went deaf twice
(connected, but WhatsApp stopped delivering to it) while WhatsRust kept receiving everything.

One consumer per machine: a loopback port works as the lock, so a test run or a second gateway
next to the live one never posts duplicate transcripts.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import poster

logger = logging.getLogger("wa-voice-transcriber")

BASE = os.environ.get("WAVT_WHATSRUST_URL", "http://127.0.0.1:7270").rstrip("/")
BAILEYS = os.environ.get("WAVT_BAILEYS_URL", "http://127.0.0.1:3000").rstrip("/")


def _baileys_headers() -> dict:
    home = Path(os.environ.get("HERMES_HOME") or Path(os.environ.get("LOCALAPPDATA", "")) / "hermes")
    try:
        token = (home / "whatsapp" / "session" / ".bridge-token").read_text().strip()
    except OSError:
        return {}
    return {"Authorization": f"Bearer {token}"}
LOCK_PORT = 47271
RETRY_MAX_S = 30


def _headers() -> dict:
    token = os.environ.get("WHATSRUST_API_TOKEN", "").strip()
    return {"Authorization": f"Bearer {token}"} if token else {}


def wanted(evt: dict, settings, now: float) -> str | None:
    """The clip path when this event is a DM voice note the settings ask for, else None."""
    content = evt.get("content") or {}
    if content.get("type") != "audio" or not content.get("is_voice") or evt.get("is_group"):
        return None
    path = content.get("path")
    if not path:
        return None
    own = bool(evt.get("is_from_me"))
    if (own and not settings.include_own) or (not own and not settings.include_contacts):
        return None
    sent = evt.get("timestamp")
    if settings.max_age_seconds and isinstance(sent, (int, float)) and now - sent > settings.max_age_seconds:
        logger.info("clip older than max_age_seconds (%.0fs), skipped: %s", now - sent, evt.get("id"))
        return None
    try:
        if Path(path).stat().st_size > settings.max_bytes:
            logger.info("clip over max_bytes, skipped: %s", path)
            return None
    except OSError:
        return None
    return path


class WhatsRustSource:
    def __init__(self, settings, transcriber):
        self._s = settings
        self._transcriber = transcriber
        self._jobs = ThreadPoolExecutor(max_workers=max(1, settings.concurrency), thread_name_prefix="wavt-job")
        self._seen: dict[str, None] = {}

    def start(self) -> bool:
        lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            lock.bind(("127.0.0.1", LOCK_PORT))
        except OSError:
            lock.close()
            logger.info("whatsrust source already running in another process; not starting")
            return False
        self._lock = lock  # held for the life of the process
        threading.Thread(target=self._run, name="wavt-whatsrust", daemon=True).start()
        return True

    def _run(self) -> None:
        delay = 1
        while True:
            try:
                self._stream()
                delay = 1
            except BaseException as exc:
                logger.warning("whatsrust event stream dropped: %r; retry in %ss", exc, delay)
            time.sleep(delay)
            delay = min(delay * 2, RETRY_MAX_S)

    def _stream(self) -> None:
        req = urllib.request.Request(f"{BASE}/api/events", headers={"Accept": "text/event-stream", **_headers()})
        with urllib.request.urlopen(req, timeout=90) as resp:  # heartbeats keep the read alive
            logger.info("whatsrust event stream connected (%s)", BASE)
            event, data = None, []
            for raw in resp:
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    data.append(line[5:].strip())
                elif not line:
                    if event == "inbound" and data:
                        self._on_inbound("\n".join(data))
                    event, data = None, []

    def _on_inbound(self, payload: str) -> None:
        try:
            evt = json.loads(payload)
        except ValueError:
            return
        path = wanted(evt, self._s, time.time())
        msg_id = str(evt.get("id") or "")
        if path is None or not msg_id or msg_id in self._seen:
            return
        self._seen[msg_id] = None
        while len(self._seen) > self._s.dedupe_size:
            self._seen.pop(next(iter(self._seen)))
        self._jobs.submit(self._transcribe_and_reply, evt, path)

    def _transcribe_and_reply(self, evt: dict, path: str) -> None:
        msg_id = evt.get("id")
        try:
            text, error = self._transcriber._run(path)
            if not text:
                logger.info("no transcript for %s (%s)", msg_id, error)
                return
            body = json.dumps({
                "chatId": evt["jid"],
                "replyTo": msg_id,
                "message": poster.format_transcript(self._s.header, text),
            }).encode()
            req = urllib.request.Request(f"{BAILEYS}/send", data=body, method="POST",
                                         headers={"Content-Type": "application/json", **_baileys_headers()})
            with urllib.request.urlopen(req, timeout=60) as resp:
                sent = 200 <= resp.status < 300
            logger.info("wa-voice-transcriber: chat=%s msg=%s chars=%d own=%s sent=%s via=whatsrust>baileys",
                        evt.get("jid"), msg_id, len(text), bool(evt.get("is_from_me")), sent)
        except BaseException as exc:
            logger.warning("transcription failed for %s: %r", msg_id, exc)
