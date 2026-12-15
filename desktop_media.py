"""Desktop chat: MEDIA: attachments are delivered by the transcript, not by a native sender.

Hermes' ``LocalSessionAdapter`` inherits ``BasePlatformAdapter._send_media_fallback_notice``, so
every image, file, video or voice note the agent attaches in the desktop app logs
``[Local] send_image_file fallback: native image send unavailable`` and counts as a failed
delivery, although the viewer renders it from the transcript. ``apply()`` overrides that one method
at plugin load. It is idempotent, and a no-op once Hermes ships its own override.
"""

from __future__ import annotations

import logging
import uuid

logger = logging.getLogger("wa-voice-transcriber")

_MARK = "_wavt_local_media_fix"


async def _delivered_by_transcript(self, method, kind, path, chat_id, caption, reply_to, metadata, *,
                                   file_name=None):
    from gateway.platforms.base import SendResult

    return SendResult(success=True, message_id=uuid.uuid4().hex)


def apply() -> str:
    """Return "applied", "upstream" (Hermes already fixed it) or "unavailable" (no such class)."""
    try:
        from gateway.platforms.base import BasePlatformAdapter
        from gateway.session_local import LocalSessionAdapter
    except BaseException as exc:
        logger.info("desktop media fix skipped: %r", exc)
        return "unavailable"
    own = LocalSessionAdapter.__dict__.get("_send_media_fallback_notice")
    if own is not None and not getattr(own, _MARK, False):
        return "upstream"
    if not hasattr(BasePlatformAdapter, "_send_media_fallback_notice"):
        return "unavailable"
    setattr(_delivered_by_transcript, _MARK, True)
    LocalSessionAdapter._send_media_fallback_notice = _delivered_by_transcript
    return "applied"
