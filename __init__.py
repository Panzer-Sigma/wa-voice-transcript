"""Wiring only."""

from __future__ import annotations

import logging
import threading

from . import settings as settings_mod
from .gate import TranscriptionGate
from .transcriber import Transcriber

logger = logging.getLogger("wa-voice-transcriber")


def register(ctx):
    # The gate registers FIRST and fast. Hermes drops every hook a plugin registers after its 10 s
    # load budget, and a dropped gate fails OPEN: WhatsApp DMs reach the agent. Anything slow
    # (subprocesses, heavy imports) belongs in _maintenance, off the load path.
    s = settings_mod.load(ctx)
    gate = TranscriptionGate(s, Transcriber(s.concurrency, s.language, s.vocabulary, s.model,
                                         s.engine, s.parakeet_model))
    # Bound async method → reliably detected as a coroutine function by
    # hermes_cli.plugins.ainvoke_hook.
    ctx.register_hook("pre_gateway_dispatch", gate.handle)
    logger.info(
        "wa-voice-transcriber registered (own=%s contacts=%s lang=%r source=%s)",
        s.include_own, s.include_contacts, s.language or "auto", s.source,
    )
    if s.source == "whatsrust":
        from .whatsrust_source import WhatsRustSource

        WhatsRustSource(s, gate._transcriber).start()
    threading.Thread(target=_maintenance, name="wavt-maintenance", daemon=True).start()


def _maintenance() -> None:
    """Bridge crash fix + desktop media fix. Never raises; never blocks plugin load."""
    try:
        from . import desktop_media
        from .bridge_patches import ensure_bridge_patches

        # Usually done before the adapter spawns the bridge (it waits on npm and pairing);
        # the patcher's postinstall hook covers any reinstall that races it.
        ensure_bridge_patches()
        logger.info("desktop media fix: %s", desktop_media.apply())
    except BaseException as exc:
        logger.warning("wa-voice-transcriber maintenance failed: %r", exc)
