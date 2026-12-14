"""OpenWA REST client. All OpenWA send-side details live here."""

from __future__ import annotations

import asyncio
import base64
from typing import Any
from urllib.parse import quote

import httpx
from loguru import logger

from kree.models import MediaFile

_USER_AGENT = "kree"  # explicit UA: Cloudflare in front of OpenWA rejects default library UAs
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)
_MEDIA_TIMEOUT = httpx.Timeout(120.0, connect=5.0)
MEDIA_DEADLINE_S = 120.0  # total per media transfer; httpx timeouts are per read/write
_MEDIA_HEADERS = {"Accept": "*/*", "Accept-Encoding": "identity"}
_BAD_PATH_SEGMENTS = frozenset({"", ".", ".."})  # quote() keeps dots; httpx resolves them
_VOICE_MIMETYPE = "audio/ogg; codecs=opus"
_SEND_ENDPOINTS = {
    "image": "send-image",
    "video": "send-video",
    "audio": "send-audio",
    "voice": "send-audio",
    "document": "send-document",
}


class OpenWAClient:
    """Sends make exactly one attempt; failures are logged, never retried."""

    def __init__(
        self,
        base_url: str,
        session_id: str,
        api_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._messages_path = f"/api/sessions/{quote(session_id, safe='')}/messages"
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"X-API-Key": api_key, "User-Agent": _USER_AGENT, "Accept": "application/json"},
            timeout=_TIMEOUT,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def send_text(self, chat_id: str, text: str, quoted_msg_id: str | None = None) -> bool:
        body: dict[str, object] = {"chatId": chat_id, "text": text}
        if quoted_msg_id:
            body["quotedMessageId"] = quoted_msg_id
        return await self._post(f"{self._messages_path}/send-text", body, chat_id, _TIMEOUT)

    async def send_media(
        self,
        kind: str,
        chat_id: str,
        file: MediaFile,
        caption: str | None = None,
        quoted_msg_id: str | None = None,
    ) -> bool:
        endpoint = _SEND_ENDPOINTS.get(kind)
        if endpoint is None:
            raise ValueError(f"unsupported media kind: {kind}")
        is_audio = kind in ("audio", "voice")
        body: dict[str, object] = {
            "chatId": chat_id,
            "base64": base64.b64encode(file.data).decode(),
            "mimetype": _VOICE_MIMETYPE if kind == "voice" else file.mimetype,
        }
        if file.filename:
            body["filename"] = file.filename
        if caption and not is_audio:
            body["caption"] = caption
        if quoted_msg_id:
            body["quotedMessageId"] = quoted_msg_id
        if is_audio:
            body["ptt"] = kind == "voice"
        return await self._post(
            f"{self._messages_path}/{endpoint}", body, chat_id, _MEDIA_TIMEOUT, MEDIA_DEADLINE_S
        )

    async def download_media(self, chat_id: str, msg_id: str, max_bytes: int) -> MediaFile | None:
        log = logger.bind(chat_id=chat_id, wa_msg_id=msg_id)
        if chat_id in _BAD_PATH_SEGMENTS or msg_id in _BAD_PATH_SEGMENTS:
            log.warning("openwa media download skipped: invalid id")
            return None
        path = f"{self._messages_path}/{quote(chat_id, safe='')}/{quote(msg_id, safe='')}/media"
        try:
            async with asyncio.timeout(MEDIA_DEADLINE_S):
                return await self._read_media(path, max_bytes, log)
        except TimeoutError:
            log.error("openwa media download failed: timeout")
            return None
        except httpx.HTTPError as exc:
            log.error("openwa media download failed: {}", type(exc).__name__)
            return None

    async def _read_media(self, path: str, max_bytes: int, log: Any) -> MediaFile | None:
        async with self._http.stream(
            "GET", path, headers=_MEDIA_HEADERS, timeout=_MEDIA_TIMEOUT
        ) as resp:
            if not resp.is_success:
                log.error("openwa media download failed: status={}", resp.status_code)
                return None
            chunks: list[bytes] = []
            size = 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    log.warning("openwa media download aborted: over {} bytes", max_bytes)
                    return None
                chunks.append(chunk)
            return MediaFile(b"".join(chunks), resp.headers.get("content-type", ""), None)

    async def _post(
        self,
        path: str,
        body: dict[str, object],
        chat_id: str,
        timeout: httpx.Timeout,  # noqa: ASYNC109 - httpx per-request timeout, not asyncio
        deadline: float | None = None,
    ) -> bool:
        try:
            async with asyncio.timeout(deadline):
                resp = await self._http.post(path, json=body, timeout=timeout)
        except TimeoutError:
            logger.bind(chat_id=chat_id).error("openwa send failed: timeout")
            return False
        except httpx.HTTPError as exc:
            logger.bind(chat_id=chat_id).error("openwa send failed: {}", type(exc).__name__)
            return False
        if resp.is_success:
            return True
        log = logger.bind(chat_id=chat_id)
        log.error("openwa send failed: status={}", resp.status_code)
        log.debug("openwa error body: {}", resp.text[:500])
        return False
