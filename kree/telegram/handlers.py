"""Flow B: Instinct bot message → WhatsApp group, sent the moment the event fires."""

from __future__ import annotations

from typing import Any, Protocol

from loguru import logger
from telethon import events

from kree.config import Settings
from kree.models import MediaFile
from kree.relay.formatter import build_messages
from kree.relay.routing import Router
from kree.telegram.client import TelegramSide
from kree.telegram.media import classify, mimetype_for

IGNORE_SCAN_CHARS = 512
TG_TOO_LARGE_NOTICE = "⚠️ bot sent a file too large to relay ({name}, {mb} MB)"
TG_MEDIA_FAIL_NOTICE = "⚠️ could not relay media from Instinct"
WA_CAPTION_MAX = 1024
NO_CAPTION_KINDS = frozenset({"audio", "voice"})


class TextSender(Protocol):
    async def send_text(
        self, chat_id: str, text: str, quoted_msg_id: str | None = None
    ) -> bool: ...


class MediaSender(TextSender, Protocol):
    async def send_media(
        self,
        kind: str,
        chat_id: str,
        file: MediaFile,
        caption: str | None = None,
        quoted_msg_id: str | None = None,
    ) -> bool: ...


async def relay_bot_message(
    message: Any,
    *,
    settings: Settings,
    router: Router,
    openwa: MediaSender,
    edited: bool = False,
) -> None:
    tg_msg_id = message.id
    raw = message.message or ""
    log = logger.bind(tg_msg_id=tg_msg_id, direction="tg->wa", edited=edited)

    # Patterns target markers such as "^⏳"; scanning a bounded head keeps a bad regex
    # from stalling the event loop on a long bot message.
    head = raw[:IGNORE_SCAN_CHARS]
    if head and any(rx.search(head) for rx in settings.ignore_regexes):
        log.info("dropped bot message: matches ignore pattern")
        return

    parts = build_messages(
        raw,
        message.entities,
        message.reply_markup,
        settings.reply_prefix,
        settings.wa_max_chars,
    )
    kind = None if edited else classify(message)
    if kind is None and not parts:
        reason = "unsupported media" if message.media else "empty text"
        log.info("dropped bot message: {}", reason)
        return

    quote = router.quote_for(message.reply_to_msg_id)
    if quote:
        chat_id, quoted = quote
    else:
        chat_id, quoted = router.target_group, None

    if kind is None:
        await _send_parts(openwa, chat_id, parts, quoted, log)
    else:
        await _relay_media(message, kind, parts, chat_id, quoted, settings, openwa, log)


async def _relay_media(
    message: Any,
    kind: str,
    parts: list[str],
    chat_id: str,
    quoted: str | None,
    settings: Settings,
    openwa: MediaSender,
    log: Any,
) -> None:
    """Send one bot file: one download, one send; on failure a notice plus the caption as text."""
    log = log.bind(chat_id=chat_id, kind=kind)
    prefix = settings.reply_prefix
    file = message.file
    if (file.size or 0) > settings.media_max_bytes:
        notice = _too_large_notice(prefix, file.name or kind, file.size, log)
        await _send_parts(openwa, chat_id, [notice, *parts], quoted, log)
        return

    try:
        data = await message.download_media(file=bytes)
    except Exception as exc:  # expired reference, RPC/network error: no retry
        log.warning("media download failed: {}", type(exc).__name__)
        data = None
    if not data:
        log.info("media not relayed: download failed result=download_failed")
        notice = f"{prefix}{TG_MEDIA_FAIL_NOTICE}"
        await _send_parts(openwa, chat_id, [notice, *parts], quoted, log)
        return
    if len(data) > settings.media_max_bytes:  # size was unknown before the download
        notice = _too_large_notice(prefix, file.name or kind, len(data), log)
        await _send_parts(openwa, chat_id, [notice, *parts], quoted, log)
        return

    caption = None
    if parts and kind not in NO_CAPTION_KINDS and len(parts[0]) <= WA_CAPTION_MAX:
        caption = parts[0]
    media = MediaFile(data, mimetype_for(kind, message), file.name)
    ok = await openwa.send_media(kind, chat_id, media, caption, quoted)
    log.info(
        "relayed media bytes={} caption={} quoted={} result={}",
        len(data),
        caption is not None,
        bool(quoted),
        "ok" if ok else "failed",
    )
    if not ok:
        notice = f"{prefix}{TG_MEDIA_FAIL_NOTICE}"
        await _send_parts(openwa, chat_id, [notice, *parts], quoted, log)
        return
    await _send_parts(openwa, chat_id, parts[1:] if caption else parts, None, log)


def _too_large_notice(prefix: str, name: str, size: int, log: Any) -> str:
    log.info("media not relayed: too large bytes={} result=too_large", size)
    return f"{prefix}{TG_TOO_LARGE_NOTICE.format(name=name, mb=f'{size / 1048576:.1f}')}"


async def _send_parts(
    openwa: TextSender, chat_id: str, parts: list[str], quoted: str | None, log: Any
) -> None:
    for index, part in enumerate(parts):
        ok = await openwa.send_text(chat_id, part, quoted if index == 0 else None)
        log.bind(chat_id=chat_id).info(
            "relayed part {}/{} len={} quoted={} result={}",
            index + 1,
            len(parts),
            len(part),
            bool(quoted and index == 0),
            "ok" if ok else "failed",
        )
        log.debug("text: {}", part)


def register(tg: TelegramSide, *, settings: Settings, router: Router, openwa: MediaSender) -> None:
    """Attach Flow B handlers for messages (and, optionally, edits) from the bot."""

    async def on_new(event: events.NewMessage.Event) -> None:
        await relay_bot_message(event.message, settings=settings, router=router, openwa=openwa)

    tg.client.add_event_handler(on_new, events.NewMessage(chats=tg.bot, incoming=True))

    if settings.tg_forward_edits:

        async def on_edit(event: events.MessageEdited.Event) -> None:
            await relay_bot_message(
                event.message, settings=settings, router=router, openwa=openwa, edited=True
            )

        tg.client.add_event_handler(on_edit, events.MessageEdited(chats=tg.bot, incoming=True))
