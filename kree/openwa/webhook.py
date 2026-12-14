"""Flow A: OpenWA webhook → Instinct bot. All OpenWA payload details live in ``parse``."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
from typing import TYPE_CHECKING, Any, Protocol

from fastapi import APIRouter, BackgroundTasks, Request, Response
from loguru import logger

from kree.config import Settings
from kree.models import IncomingMedia, IncomingMessage, MediaFile
from kree.relay.filters import evaluate
from kree.relay.routing import Router, SeenIds

if TYPE_CHECKING:
    from loguru import Logger

MESSAGE_EVENT = "message.received"
ERROR_NOTICE = "⚠️ could not reach Instinct"
FETCH_NOTICE = "⚠️ could not fetch media"
TOO_LARGE_NOTICE = "⚠️ file too large to relay ({mb} MB)"
MAX_BODY_BYTES = 2 * 1024 * 1024  # room for small inline media; larger media is downloaded


class BotSender(Protocol):
    async def send_to_bot(self, text: str) -> int: ...
    async def send_file_to_bot(self, file: MediaFile, kind: str, caption: str) -> int: ...


class WhatsAppPort(Protocol):
    async def send_text(
        self, chat_id: str, text: str, quoted_msg_id: str | None = None
    ) -> bool: ...
    async def download_media(
        self, chat_id: str, msg_id: str, max_bytes: int
    ) -> MediaFile | None: ...


def parse(payload: Any) -> IncomingMessage:
    """Map an OpenWA delivery (``{event, sessionId, data: {...}}``) to an IncomingMessage."""
    if not isinstance(payload, dict):
        payload = {}
    data = payload.get("data")
    if not isinstance(data, dict):
        data = {}
    chat_id = str(data.get("chatId") or data.get("from") or "")
    sender = data.get("author") or data.get("participant") or data.get("from") or ""
    body = data.get("body")
    kind = data.get("type")
    return IncomingMessage(
        is_message_event=payload.get("event") == MESSAGE_EVENT and bool(data.get("id")),
        msg_id=str(data.get("id") or ""),
        chat_id=chat_id,
        sender_id=str(sender),
        text=body if isinstance(body, str) else "",
        from_me=data.get("fromMe") is True,
        kind=kind if isinstance(kind, str) and kind else "text",
        media=_parse_media(data.get("media")),
    )


def _parse_media(raw: Any) -> IncomingMedia | None:
    if not isinstance(raw, dict):
        return None
    size = raw.get("sizeBytes")
    if isinstance(size, bool) or not isinstance(size, (int, str)):
        size = None
    elif isinstance(size, str):
        size = int(size) if size.isascii() and size.isdigit() and len(size) <= 18 else None
    mimetype = raw.get("mimetype")
    filename = raw.get("filename")
    inline = raw.get("data")
    return IncomingMedia(
        mimetype=mimetype if isinstance(mimetype, str) else "",
        filename=filename if isinstance(filename, str) else None,
        size_bytes=size,
        inline_b64=inline if isinstance(inline, str) and inline else None,
    )


def is_authorized(request: Request, raw_body: bytes, secret: str | None) -> bool:
    """Accept OpenWA's HMAC signature, or the secret as ``?token=`` / ``X-Kree-Token``."""
    if secret is None:
        return True
    key = secret.encode()
    signature = request.headers.get("x-openwa-signature")
    if signature:
        expected = "sha256=" + hmac.new(key, raw_body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(signature.strip().encode(), expected.encode()):
            return True
    token = request.query_params.get("token") or request.headers.get("x-kree-token")
    return token is not None and hmac.compare_digest(token.encode(), key)


async def read_capped(request: Request, limit: int = MAX_BODY_BYTES) -> bytes | None:
    """Read the body, or return None as soon as it exceeds ``limit`` (chunked bodies included)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        return None
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            return None
    return bytes(body)


def create_router(
    settings: Settings,
    *,
    telegram: BotSender,
    openwa: WhatsAppPort,
    router: Router,
    seen: SeenIds | None = None,
) -> APIRouter:
    api = APIRouter()
    seen = seen or SeenIds()
    secret = settings.webhook_secret.get_secret_value() if settings.webhook_secret else None
    cap = settings.media_max_bytes
    lane = asyncio.Lock()  # the single in-order lane: relays reach the bot in arrival order

    async def notify(chat_id: str, notice: str) -> None:
        await openwa.send_text(chat_id, f"{settings.reply_prefix}{notice}")

    async def fetch(msg: IncomingMessage, media: IncomingMedia) -> MediaFile | str:
        """Return the file, or the notice to post when it can't be relayed."""
        if media.size_bytes is not None and media.size_bytes > cap:
            return TOO_LARGE_NOTICE.format(mb=f"{media.size_bytes / 1048576:.1f}")
        if media.inline_b64 is not None:
            try:
                data = base64.b64decode(media.inline_b64, validate=True)
            except (binascii.Error, ValueError):
                return FETCH_NOTICE
            if len(data) > cap:
                return TOO_LARGE_NOTICE.format(mb=f"{len(data) / 1048576:.1f}")
            return MediaFile(data, media.mimetype, media.filename)
        file = await openwa.download_media(msg.chat_id, msg.msg_id, cap)
        if file is None:
            return FETCH_NOTICE
        return MediaFile(file.data, file.mimetype or media.mimetype, media.filename)

    async def relay(msg: IncomingMessage, text: str) -> None:
        async with lane:
            log = logger.bind(wa_msg_id=msg.msg_id, chat_id=msg.chat_id, direction="wa->tg")
            try:
                await _relay(msg, text, log)
            except Exception as exc:  # never raise into Starlette; the lane must keep going
                log.error("relay aborted: {}: {}", type(exc).__name__, exc)

    async def _relay(msg: IncomingMessage, text: str, log: Logger) -> None:
        file: MediaFile | None = None
        if msg.is_relayable_media and msg.media is not None:
            fetched = await fetch(msg, msg.media)
            if isinstance(fetched, str):
                log.warning("media not relayed kind={}: {}", msg.kind, fetched)
                await notify(msg.chat_id, fetched)
                if not text:
                    return
            else:
                file = fetched
        kind = msg.kind if file is not None else "text"
        size = len(file.data) if file is not None else len(text)
        try:
            if file is not None:
                tg_msg_id = await telegram.send_file_to_bot(file, msg.kind, text)
            else:
                tg_msg_id = await telegram.send_to_bot(text)
        except Exception as exc:  # disconnected, FloodWait, RPC error: no sleep, no retry
            log.error("relay failed kind={}: {}: {}", kind, type(exc).__name__, exc)
            await notify(msg.chat_id, ERROR_NOTICE)
            return

        router.record(tg_msg_id, msg.chat_id, msg.msg_id)
        log.bind(tg_msg_id=tg_msg_id).info("relayed kind={} len={} result=ok", kind, size)
        log.debug("text: {}", text)

    @api.post(settings.webhook_path, include_in_schema=False)
    async def openwa_webhook(request: Request, background: BackgroundTasks) -> Response:
        raw = await read_capped(request)
        if raw is None:
            logger.warning("webhook rejected: body too large")
            return Response(status_code=413)
        if not is_authorized(request, raw, secret):
            logger.warning("webhook rejected: bad secret")
            return Response(status_code=401)
        try:
            payload = json.loads(raw)
        except (ValueError, RecursionError):
            logger.warning("webhook dropped: body is not valid JSON")
            return Response(status_code=200)

        msg = parse(payload)
        log = logger.bind(wa_msg_id=msg.msg_id, chat_id=msg.chat_id, direction="wa->tg")
        verdict = evaluate(msg, settings)
        if not verdict.accepted:
            log.debug("dropped: {}", verdict.reason)
            return Response(status_code=200)
        if not seen.add(msg.msg_id):
            log.info("dropped: duplicate delivery")
            return Response(status_code=200)

        router.note_group(msg.chat_id)
        background.add_task(relay, msg, verdict.text)
        return Response(status_code=200)

    return api
