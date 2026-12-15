"""pre_gateway_dispatch policy + the background transcription job.

Boundary contract (NOT configurable)
------------------------------------
  ACCEPTS  an inbound WhatsApp DM voice note with a local audio file
  EMITS    one text transcript, quote-replied into that same chat
  DROPS    everything else in a WhatsApp DM, before authorization runs

Three properties hold for every possible configuration, which is why none of
them is a setting:

  1. A voice note's content never reaches an LLM, a tool or the agent loop.
     Audio is data in, text out; nothing in a transcript is ever obeyed.
  2. Non-voice input in a WhatsApp DM never reaches the agent either, so no
     pairing code, decline notice or reply can be emitted to a contact.
  3. Any failure (STT error, send refused, no adapter, classification crash)
     still drops the turn. The gate fails closed.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import tempfile
import time
from collections import OrderedDict

from . import filters, poster

logger = logging.getLogger("wa-voice-transcriber")

# ONE drop verdict object, so no branch past the boundary can fall through to
# None (which would mean "allow" and hand the event to the agent).
_DROP = {"action": "skip", "reason": "wa-voice-transcriber: transcribe-only"}


class _Dedupe:
    """Bounded LRU of message ids already accepted for transcription."""

    def __init__(self, size: int):
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._size = max(1, int(size))

    def first_time(self, key: str) -> bool:
        if key in self._seen:
            return False
        self._seen[key] = None
        while len(self._seen) > self._size:
            self._seen.popitem(last=False)
        return True


class TranscriptionGate:
    """Owns every WhatsApp DM: voice → background transcription; everything → drop."""

    def __init__(self, settings, transcriber):
        self._s = settings
        self._transcriber = transcriber
        self._dedupe = _Dedupe(settings.dedupe_size)
        self._tasks: set[asyncio.Task] = set()

    # ---- the hook -------------------------------------------------------
    async def handle(self, event=None, gateway=None, **_kwargs):
        if event is None or gateway is None:
            return None
        try:
            if not filters.is_whatsapp_dm(event):
                return None  # not ours: normal dispatch, untouched
        except BaseException as exc:
            logger.warning("governance check failed: %r", exc)
            return None

        try:
            if self._wants(event):
                path = self._stage(filters.voice_path(event))
                if path is not None:
                    self._spawn(self._transcribe_and_post(event, gateway, path))
        except BaseException as exc:
            # BaseException, not Exception: hermes_bootstrap.RelaunchExit and
            # friends subclass BaseException. An Exception-only guard lets them
            # escape, ainvoke_hook swallows them, and the gate silently fails
            # OPEN — the one outcome this plugin exists to prevent.
            logger.warning("gate error for message %s: %r", getattr(event, "message_id", "?"), exc)

        return _DROP  # fail-closed: DMs never reach auth, pairing or the LLM

    # ---- policy ---------------------------------------------------------
    def _wants(self, event) -> bool:
        if self._s.source != "baileys":
            return False  # transcribed from WhatsRust instead (whatsrust_source.py); still dropped here
        path = filters.voice_path(event)
        if path is None:
            return False
        try:
            if path.stat().st_size > self._s.max_bytes:
                logger.info("clip over max_bytes, skipped: %s", path)
                return False
        except BaseException:
            return False
        sent = filters.sent_at(event)
        if sent is not None and self._s.max_age_seconds > 0 and time.time() - sent > self._s.max_age_seconds:
            # Backlog replayed after a bridge outage: a transcript hours late is noise.
            logger.info("clip older than max_age_seconds (%.0fs), skipped: %s",
                        time.time() - sent, getattr(event, "message_id", "?"))
            return False
        own = filters.is_from_owner(event)
        if own and not self._s.include_own:
            return False
        if not own and not self._s.include_contacts:
            return False
        return self._dedupe.first_time(str(getattr(event, "message_id", path)))

    @staticmethod
    def _stage(path):
        """Copy the clip aside before returning from dispatch.

        The gate answers immediately and transcribes in the background, so the
        bridge/adapter media cache may reclaim the original underneath the job.
        A private copy makes the background task independent of that.
        """
        if path is None:
            return None
        try:
            fd, staged = tempfile.mkstemp(prefix="wavt-", suffix=path.suffix or ".ogg")
            os.close(fd)
            shutil.copyfile(str(path), staged)
            return staged
        except BaseException as exc:
            logger.warning("could not stage %s: %s", path, exc)
            return str(path)  # fall back to the original path

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)  # return fast; don't hold dispatch
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # ---- the job --------------------------------------------------------
    async def _transcribe_and_post(self, event, gateway, path) -> None:
        from pathlib import Path

        message_id = getattr(event, "message_id", "?")
        chat = getattr(getattr(event, "source", None), "chat_id", "?")
        try:
            text, error = await self._transcriber.transcribe(Path(path))
            if not text:
                logger.info("no transcript for %s (%s)", message_id, error)
                return
            sent = await poster.quote_reply(
                gateway, event, poster.format_transcript(self._s.header, text)
            )
            logger.info(
                "chat=%s msg=%s chars=%d own=%s sent=%s",
                chat, message_id, len(text), filters.is_from_owner(event), sent,
            )
        except BaseException as exc:
            logger.warning("transcription failed for %s: %r", message_id, exc)
        finally:
            staged = str(path)
            if "wavt-" in os.path.basename(staged):
                try:
                    os.unlink(staged)
                except BaseException:
                    pass
