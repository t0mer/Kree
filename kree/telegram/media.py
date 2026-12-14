"""Classify Telethon bot messages into the media kinds Kree relays to WhatsApp."""

from __future__ import annotations

from typing import Any

# Order matters: Telethon reports a voice note as a document too, a sticker as a
# document, a video note as a video, and so on. The first match wins.
_KIND_BY_ATTR: tuple[tuple[str, str | None], ...] = (
    ("sticker", None),
    ("voice", "voice"),
    ("audio", "audio"),
    ("photo", "image"),
    ("video_note", "video"),
    ("gif", "video"),
    ("video", "video"),
    ("document", "document"),
)


def classify(message: Any) -> str | None:
    """Return the WhatsApp media kind for a bot message, or ``None`` to relay it as text."""
    # Telethon surfaces a link preview's photo/document via `.photo`/`.document`;
    # a preview is not a file the bot sent.
    if getattr(message, "web_preview", None):
        return None
    for attr, kind in _KIND_BY_ATTR:
        if getattr(message, attr, None):
            return kind
    return None


def mimetype_for(kind: str, message: Any) -> str:
    """Mimetype to send to OpenWA for a classified bot message."""
    if kind == "image":
        return "image/jpeg"
    file = getattr(message, "file", None)
    mime = getattr(file, "mime_type", None)
    if mime:
        return mime
    return "video/mp4" if kind == "video" else "application/octet-stream"
