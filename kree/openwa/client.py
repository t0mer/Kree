"""OpenWA REST client. All OpenWA send-side details live here."""

from __future__ import annotations

from urllib.parse import quote

import httpx
from loguru import logger

_USER_AGENT = "kree"  # explicit UA: Cloudflare in front of OpenWA rejects default library UAs
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)


class OpenWAClient:
    """``send_text`` makes exactly one attempt; failures are logged, never retried."""

    def __init__(
        self,
        base_url: str,
        session_id: str,
        api_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._send_path = f"/api/sessions/{quote(session_id, safe='')}/messages/send-text"
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"X-API-Key": api_key, "User-Agent": _USER_AGENT, "Accept": "application/json"},
            timeout=_TIMEOUT,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def send_text(self, chat_id: str, text: str, quoted_msg_id: str | None = None) -> bool:
        body: dict[str, str] = {"chatId": chat_id, "text": text}
        if quoted_msg_id:
            body["quotedMessageId"] = quoted_msg_id
        try:
            resp = await self._http.post(self._send_path, json=body)
        except httpx.HTTPError as exc:
            logger.bind(chat_id=chat_id).error("openwa send failed: {}", type(exc).__name__)
            return False
        if resp.is_success:
            return True
        log = logger.bind(chat_id=chat_id)
        log.error("openwa send failed: status={}", resp.status_code)
        log.debug("openwa error body: {}", resp.text[:500])
        return False
