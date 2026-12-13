"""Transport-neutral message models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class IncomingMessage:
    """A WhatsApp message as parsed from an OpenWA webhook delivery."""

    is_message_event: bool
    msg_id: str
    chat_id: str
    sender_id: str
    text: str
    from_me: bool
