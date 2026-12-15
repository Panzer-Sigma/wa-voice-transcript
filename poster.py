"""Formatting + quote-reply delivery.

Verified: ``WhatsAppAdapter.send(chat_id, content, reply_to=None,
metadata=None)`` posts ``replyTo`` to the bridge's ``/send``, and
``buildTextSendPayload`` turns it into a native Baileys ``options.quoted`` —
a real WhatsApp quote. The bridge quotes from its own ``messageStore``, which
``remember``s EVERY inbound message including ``fromMe``/owner ones
(bridge.js:849), so quoting the owner's own notes works too.

Deviation from the playbook: it used ``gateway.adapters[platform]``. The real
accessor is ``gateway._delivery_adapter_for(source)``, which resolves the bot
that actually received the event (profiles / shared-bot satellites); the raw
dict is keyed by ``Platform`` enum and is the default profile's map only.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("wa-voice-transcriber")


def format_transcript(header: str, text: str) -> str:
    """Header + transcript, with the transcript made inert.

    A transcript is untrusted third-party speech. A leading ``/``, ``!`` or
    ``.`` would render as a slash command in the chat, so it gets a zero-width
    space. The event is dropped regardless, but the delivered text stays
    harmless too.
    """
    flat = " ".join(str(text).split())
    if flat[:1] in {"/", "!", "."}:
        flat = "\u200b" + flat
    header = (header or "").strip()
    return f"{header}\n{flat}" if header else flat


def _adapter(gateway, source):
    try:
        return gateway._delivery_adapter_for(source)
    except BaseException as exc:
        logger.warning("no delivery adapter: %s", exc)
    # Fallback for older/partial gateways: the platform-keyed map.
    try:
        return (getattr(gateway, "adapters", None) or {}).get(source.platform)
    except BaseException:
        return None


async def quote_reply(gateway, event, body: str) -> bool:
    """Send *body* as a quote-reply under *event*. True when accepted."""
    source = getattr(event, "source", None)
    adapter = _adapter(gateway, source) if source is not None else None
    if adapter is None:
        return False

    chat_id = getattr(source, "chat_id", None)
    reply_to = getattr(event, "message_id", None)
    try:
        result = await adapter.send(chat_id, body, reply_to=reply_to)
    except TypeError:
        # An adapter without reply_to support: plain send rather than no send.
        try:
            result = await adapter.send(chat_id, body)
        except BaseException as exc:
            logger.warning("send failed: %s", exc)
            return False
    except BaseException as exc:
        logger.warning("send failed: %s", exc)
        return False

    ok = bool(getattr(result, "success", True))
    if not ok:
        logger.warning("send refused: %s", getattr(result, "error", "?"))
    return ok
