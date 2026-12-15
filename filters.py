"""Pure predicates on a MessageEvent. No I/O beyond stat-ing a media path.

Verified against the installed source (step 2 of the playbook):
  * ``gateway/platforms/event.py`` — MessageEvent fields and MessageType.VOICE /
    .AUDIO. Importing this leaf module is safe; ``gateway.run`` is NOT (it runs
    hermes_bootstrap and raises RelaunchExit).
  * WhatsApp ``ptt`` maps to MessageType.VOICE, plain audio to .AUDIO
    (``_MEDIA_NEEDLES`` in plugins/platforms/whatsapp/adapter.py).
  * ``media_urls`` already holds absolute local cache paths at
    pre_gateway_dispatch time (``_collect_bridge_media`` downloads before the
    event is built), so no media-cache helper is needed.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

_FALLBACK_MIMES = {"", "unknown", "application/octet-stream"}


def _voice_types():
    try:
        from gateway.platforms.event import MessageType

        return {MessageType.VOICE, MessageType.AUDIO}
    except BaseException:
        return set()


def platform_name(source) -> str:
    platform = getattr(source, "platform", None)
    return str(getattr(platform, "value", platform) or "")


def is_whatsapp_dm(event) -> bool:
    source = getattr(event, "source", None)
    if source is None:
        return False
    return platform_name(source) == "whatsapp" and str(
        getattr(source, "chat_type", "") or ""
    ) == "dm"


def is_from_owner(event) -> bool:
    """True for a clip recorded on the owner's own phone.

    The adapter sets ``metadata["whatsapp_from_owner"]`` from the bridge's
    ``fromOwner`` flag, which needs WHATSAPP_FORWARD_OWNER_MESSAGES=true.
    """
    meta = getattr(event, "metadata", None) or {}
    if meta.get("whatsapp_from_owner"):
        return True
    raw = getattr(event, "raw_message", None)
    if isinstance(raw, dict):
        return bool(raw.get("fromOwner") or raw.get("fromMe"))
    return False


def sent_at(event) -> Optional[float]:
    """WhatsApp send time (epoch seconds) from the bridge's ``timestamp`` field, or None.

    The bridge forwards Baileys' ``messageTimestamp``, which may arrive as a number,
    a numeric string, or a serialized Long (``{"low": ..., "high": ...}``).
    """
    raw = getattr(event, "raw_message", None)
    value = raw.get("timestamp") if isinstance(raw, dict) else None
    if isinstance(value, dict):
        value = (int(value.get("high") or 0) << 32) + (int(value.get("low") or 0) & 0xFFFFFFFF)
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return None
    return ts if ts > 0 else None


def is_voice_message(event) -> bool:
    """Whether the event's own type says 'voice note'."""
    mtype = getattr(event, "message_type", None)
    if mtype in _voice_types():
        return True
    return str(getattr(mtype, "value", mtype) or "").lower() in {"voice", "audio"}


def voice_path(event) -> Optional[Path]:
    """Local path of the voice note, or None if this isn't a usable audio message.

    Only the FIRST audio attachment is taken: a quoted reply folds the quoted
    message's media into ``media_urls`` too, and transcribing that would
    re-transcribe an older clip.
    """
    if not is_voice_message(event):
        return None
    mimes = getattr(event, "media_types", None) or []
    for index, url in enumerate(getattr(event, "media_urls", None) or []):
        mime = str(mimes[index] if index < len(mimes) else "").lower()
        audible = mime.startswith("audio") or mime in _FALLBACK_MIMES
        if not audible or not isinstance(url, str):
            continue
        if os.path.isabs(url) and Path(url).is_file():
            return Path(url)
    return None
