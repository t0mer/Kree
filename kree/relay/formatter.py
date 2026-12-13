"""Telegram message → WhatsApp text: markup conversion, button labels, chunking."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from telethon import helpers
from telethon.tl import types

# Telegram entity → (open, close) WhatsApp markers. Anything else is rendered as plain text.
_MARKERS: dict[type, tuple[str, str]] = {
    types.MessageEntityBold: ("*", "*"),
    types.MessageEntityItalic: ("_", "_"),
    types.MessageEntityStrike: ("~", "~"),
    types.MessageEntityCode: ("`", "`"),
}


def _wrap_markers(entity: Any, inner: str) -> tuple[str, str] | None:
    if isinstance(entity, types.MessageEntityPre):
        return "```\n" if "\n" in inner else "```", "\n```" if "\n" in inner else "```"
    if isinstance(entity, types.MessageEntityTextUrl):
        url = entity.url
        if inner.strip() == url:
            return None
        return "", f" ({url})"
    for cls, markers in _MARKERS.items():
        if isinstance(entity, cls):
            return markers
    return None


def to_whatsapp(text: str, entities: Sequence[Any] | None) -> str:
    """Render raw Telegram text + entities as WhatsApp-formatted text.

    Entity offsets are in UTF-16 code units, so work on the surrogate-expanded string.
    """
    if not text:
        return ""
    if not entities:
        return text
    s = helpers.add_surrogate(text)
    # (position, sort key, marker). Closers sort before openers at the same position;
    # inner closers (later start) close first, outer openers (later end) open first.
    inserts: list[tuple[int, tuple[int, int, int], str]] = []
    for index, ent in enumerate(entities):
        start, end = ent.offset, ent.offset + ent.length
        if start >= end or end > len(s):
            continue
        inner = helpers.del_surrogate(s[start:end])
        markers = _wrap_markers(ent, inner)
        if not markers:
            continue
        opener, closer = markers
        if opener in {"*", "_", "~", "`"}:
            # WhatsApp needs markers glued to non-space characters.
            lead = len(inner) - len(inner.lstrip())
            trail = len(inner) - len(inner.rstrip())
            if lead + trail >= len(inner):
                continue
            start += len(helpers.add_surrogate(inner[:lead]))
            end -= len(helpers.add_surrogate(inner[len(inner) - trail :])) if trail else 0
        if opener:
            inserts.append((start, (1, -end, index), opener))
        if closer:
            inserts.append((end, (0, -start, -index), closer))
    inserts.sort(key=lambda i: (i[0], i[1]))
    out, last = [], 0
    for pos, _, marker in inserts:
        out.append(s[last:pos])
        out.append(marker)
        last = pos
    out.append(s[last:])
    return helpers.del_surrogate("".join(out))


def button_labels(reply_markup: Any) -> str | None:
    """Return ``Options: [A] [B]`` for inline/reply keyboards, else None."""
    rows = getattr(reply_markup, "rows", None)
    if not rows:
        return None
    labels = [b.text for row in rows for b in getattr(row, "buttons", []) if getattr(b, "text", "")]
    if not labels:
        return None
    return "Options: " + " ".join(f"[{label}]" for label in labels)


def _hard_split(text: str, limit: int) -> list[str]:
    """Split at the last space within ``limit`` when there is one, else mid-word."""
    parts: list[str] = []
    while len(text) > limit:
        cut = text.rfind(" ", 1, limit + 1)
        if cut <= 0:
            cut = limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip(" ")
    if text:
        parts.append(text)
    return parts


FENCE = "```"


def _balance_fences(parts: list[str]) -> list[str]:
    """Close a code block cut by a split and reopen it in the next part."""
    out: list[str] = []
    carry = False
    for part in parts:
        if carry:
            part = f"{FENCE}\n{part}"
        carry = part.count(FENCE) % 2 == 1
        out.append(f"{part}\n{FENCE}" if carry else part)
    return out


def chunk(text: str, limit: int) -> list[str]:
    """Split text into parts of at most ``limit`` chars, preferring paragraph then line breaks."""
    if len(text) <= limit:
        return [text]
    parts: list[str] = []
    current = ""
    for sep in ("\n\n", "\n"):
        if sep in text:
            break
    else:
        return _hard_split(text, limit)
    for piece in text.split(sep):
        candidate = f"{current}{sep}{piece}" if current else piece
        if len(candidate) <= limit:
            current = candidate
            continue
        if current:
            parts.append(current)
        if len(piece) <= limit:
            current = piece
        else:
            sub = chunk(piece, limit)
            parts.extend(sub[:-1])
            current = sub[-1]
    if current:
        parts.append(current)
    return [p for p in parts if p.strip()]


def build_messages(
    text: str,
    entities: Sequence[Any] | None,
    reply_markup: Any,
    prefix: str,
    max_chars: int,
) -> list[str]:
    """Full Flow B formatting: markup, buttons, chunking, and the reply prefix on every part."""
    body = to_whatsapp(text, entities).strip()
    options = button_labels(reply_markup)
    if options:
        body = f"{body}\n\n{options}" if body else options
    if not body:
        return []
    # Leave room for a closing + reopening fence when a code block is split.
    limit = max(1, max_chars - len(prefix) - 2 * (len(FENCE) + 1))
    return [f"{prefix}{part}" for part in _balance_fences(chunk(body, limit))]
