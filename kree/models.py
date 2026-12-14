"""Transport-neutral message models."""

from __future__ import annotations

from dataclasses import dataclass

MEDIA_KINDS: frozenset[str] = frozenset({"image", "video", "audio", "voice", "document"})


@dataclass(frozen=True, slots=True)
class IncomingMedia:
    """Media metadata from a webhook; ``inline_b64`` is set only when OpenWA inlined the bytes."""

    mimetype: str
    filename: str | None
    size_bytes: int | None
    inline_b64: str | None


@dataclass(frozen=True, slots=True)
class MediaFile:
    """Media bytes in flight, in either direction."""

    data: bytes
    mimetype: str
    filename: str | None = None


@dataclass(frozen=True, slots=True)
class IncomingMessage:
    """A WhatsApp message as parsed from an OpenWA webhook delivery."""

    is_message_event: bool
    msg_id: str
    chat_id: str
    sender_id: str
    text: str
    from_me: bool
    kind: str = "text"
    media: IncomingMedia | None = None

    @property
    def is_relayable_media(self) -> bool:
        return self.kind in MEDIA_KINDS and self.media is not None
