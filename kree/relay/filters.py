"""Flow A filters (CLAUDE.md §4), applied in order."""

from __future__ import annotations

from dataclasses import dataclass

from kree.config import Settings
from kree.models import IncomingMessage


@dataclass(frozen=True, slots=True)
class Verdict:
    """``text`` is the text to forward when ``reason`` is None; otherwise the message is dropped."""

    text: str = ""
    reason: str | None = None

    @property
    def accepted(self) -> bool:
        return self.reason is None


def evaluate(msg: IncomingMessage, settings: Settings) -> Verdict:
    if not msg.is_message_event:
        return Verdict(reason="not a message event")
    if msg.chat_id not in settings.wa_group_ids:
        return Verdict(reason="chat not allowed")
    if msg.from_me:
        return Verdict(reason="fromMe")
    if settings.reply_prefix and msg.text.startswith(settings.reply_prefix):
        return Verdict(reason="reply prefix (loop guard)")
    if settings.wa_allowed_senders and msg.sender_id not in settings.wa_allowed_senders:
        return Verdict(reason="sender not allowed")
    text = msg.text
    if settings.trigger_prefix:
        if not text.startswith(settings.trigger_prefix):
            return Verdict(reason="no trigger prefix")
        text = text[len(settings.trigger_prefix) :]
    text = text.strip()
    if not text:
        if msg.is_relayable_media:
            return Verdict(text="")
        return Verdict(reason="unsupported media" if msg.kind != "text" else "empty text")
    return Verdict(text=text)
