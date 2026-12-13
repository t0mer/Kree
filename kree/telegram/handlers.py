"""Flow B: Instinct bot message → WhatsApp group, sent the moment the event fires."""

from __future__ import annotations

from typing import Any, Protocol

from loguru import logger
from telethon import events

from kree.config import Settings
from kree.relay.formatter import build_messages
from kree.relay.routing import Router
from kree.telegram.client import TelegramSide

IGNORE_SCAN_CHARS = 512


class TextSender(Protocol):
    async def send_text(
        self, chat_id: str, text: str, quoted_msg_id: str | None = None
    ) -> bool: ...


async def relay_bot_message(
    message: Any,
    *,
    settings: Settings,
    router: Router,
    openwa: TextSender,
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
    if not parts:
        reason = "media without caption (out of scope)" if message.media else "empty text"
        log.info("dropped bot message: {}", reason)
        return

    quote = router.quote_for(message.reply_to_msg_id)
    if quote:
        chat_id, quoted = quote
    else:
        chat_id, quoted = router.target_group, None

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


def register(tg: TelegramSide, *, settings: Settings, router: Router, openwa: TextSender) -> None:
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
