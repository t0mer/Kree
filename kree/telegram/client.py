"""Telethon user client built from a StringSession (no session file, never prompts in ``run``)."""

from __future__ import annotations

import io
import mimetypes
import struct
from typing import Any
from urllib.parse import unquote, urlsplit

from loguru import logger
from telethon import TelegramClient
from telethon.sessions import StringSession

from kree.models import MediaFile

_PROXY_SCHEMES = {"socks5", "socks4", "http"}
_PHOTO_MAX_BYTES = 10 * 1024 * 1024  # Telegram rejects larger photos; send them as documents


class TelegramStartupError(RuntimeError):
    """The session is missing, invalid or unauthorized, or the bot cannot be resolved."""


def parse_proxy(url: str | None) -> dict[str, Any] | None:
    """``socks5://user:pass@host:1080`` → Telethon/python-socks proxy dict."""
    if not url:
        return None
    parts = urlsplit(url)
    scheme = (parts.scheme or "").lower()
    if scheme not in _PROXY_SCHEMES or not parts.hostname or not parts.port:
        raise ValueError("KREE_TG_PROXY must look like socks5://[user:pass@]host:port")
    proxy: dict[str, Any] = {"proxy_type": scheme, "addr": parts.hostname, "port": parts.port}
    if parts.username:
        proxy["username"] = unquote(parts.username)
    if parts.password:
        proxy["password"] = unquote(parts.password)
    proxy["rdns"] = True
    return proxy


def build_client(
    api_id: int, api_hash: str, session: str | None, proxy: str | None
) -> TelegramClient:
    try:
        string_session = StringSession(session or None)
    except (ValueError, struct.error) as exc:
        raise TelegramStartupError("KREE_TG_SESSION is not a valid Telethon StringSession") from exc
    return TelegramClient(
        string_session,
        api_id,
        api_hash,
        proxy=parse_proxy(proxy),
        flood_sleep_threshold=0,  # never sleep on FloodWait; it is raised and handled as a failure
        sequential_updates=True,  # bot messages reach WhatsApp in the order the bot sent them
    )


class TelegramSide:
    """Owns the Telethon client and the resolved bot entity."""

    def __init__(self, client: TelegramClient, bot_username: str) -> None:
        self.client = client
        self.bot_username = bot_username
        self.bot: Any = None
        self._authorized = False

    async def start(self) -> None:
        await self.client.connect()
        if not await self.client.is_user_authorized():
            await self.client.disconnect()
            raise TelegramStartupError(
                "KREE_TG_SESSION is not authorized; create one with `python -m kree login`"
            )
        self._authorized = True
        try:
            self.bot = await self.client.get_entity(self.bot_username)
        except (ValueError, TypeError) as exc:
            await self.client.disconnect()
            raise TelegramStartupError(f"cannot resolve bot @{self.bot_username}") from exc
        logger.info("telegram connected; bot @{} resolved (id {})", self.bot_username, self.bot.id)

    async def stop(self) -> None:
        if self.client.is_connected():
            await self.client.disconnect()

    async def wait_disconnected(self) -> None:
        """Return once Telethon has given up reconnecting."""
        await self.client.disconnected

    async def send_to_bot(self, text: str) -> int:
        """Send ``text`` to the bot right away and return the Telegram message id."""
        sent = await self.client.send_message(self.bot, text, parse_mode=None, link_preview=False)
        return sent.id

    async def send_file_to_bot(self, file: MediaFile, kind: str, caption: str) -> int:
        """Send ``file`` to the bot right away and return the Telegram message id."""
        base_mime = file.mimetype.split(";", 1)[0].strip()
        buf = io.BytesIO(file.data)
        buf.name = file.filename or "file" + (mimetypes.guess_extension(base_mime) or "")
        sent = await self.client.send_file(
            self.bot,
            buf,
            caption=caption or None,
            parse_mode=None,
            mime_type=base_mime,
            voice_note=kind == "voice",
            supports_streaming=kind == "video",
            force_document=kind == "document"
            or (kind == "image" and len(file.data) > _PHOTO_MAX_BYTES),
        )
        return sent.id

    def health(self) -> tuple[bool, str]:
        if not self.client.is_connected():
            return False, "telegram disconnected"
        if not self._authorized:
            return False, "telegram not authorized"
        if self.bot is None:
            return False, "bot not resolved"
        return True, "ok"
