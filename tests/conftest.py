from __future__ import annotations

from typing import Any

import pytest

from kree.config import Settings
from kree.models import MediaFile

GROUP = "120363000000000000@g.us"
OTHER_GROUP = "120363999999999999@g.us"
SECRET = "s3cret-token-value"


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "openwa_url": "http://openwa:2785",
        "openwa_instance_id": "00000000-0000-4000-8000-000000000001",
        "openwa_api_key": "owa_k1_" + "0" * 64,
        "webhook_secret": SECRET,
        "wa_group_ids": GROUP,
        "tg_api_id": 12345,
        "tg_api_hash": "hash",
        "tg_session": "session-string",
        "tg_bot_username": "instinct_telegram_bot",
        "trigger_prefix": "!i ",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    for key in list(os.environ):
        if key.upper().startswith("KREE_"):
            monkeypatch.delenv(key)


class FakeOpenWA:
    def __init__(self, ok: bool = True) -> None:
        self.sent: list[tuple[str, str, str | None]] = []
        self.ok = ok
        self.downloads: list[tuple[str, str, int]] = []
        self.media: list[tuple[str, str, MediaFile, str | None, str | None]] = []
        self.download_result: MediaFile | None = MediaFile(b"img", "image/jpeg")

    async def send_text(self, chat_id: str, text: str, quoted_msg_id: str | None = None) -> bool:
        self.sent.append((chat_id, text, quoted_msg_id))
        return self.ok

    async def download_media(self, chat_id: str, msg_id: str, max_bytes: int) -> MediaFile | None:
        self.downloads.append((chat_id, msg_id, max_bytes))
        return self.download_result

    async def send_media(
        self,
        kind: str,
        chat_id: str,
        file: MediaFile,
        caption: str | None = None,
        quoted_msg_id: str | None = None,
    ) -> bool:
        self.media.append((kind, chat_id, file, caption, quoted_msg_id))
        return self.ok

    async def aclose(self) -> None:
        pass


class FakeTelegram:
    def __init__(self, fail: Exception | None = None, healthy: bool = True) -> None:
        self.sent: list[object] = []
        self.fail = fail
        self.healthy = healthy
        self.started = False
        self.stopped = False
        self._next_id = 100
        import asyncio

        self.lost = asyncio.Event()

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    async def wait_disconnected(self) -> None:
        await self.lost.wait()

    async def send_to_bot(self, text: str) -> int:
        if self.fail:
            raise self.fail
        self.sent.append(text)
        self._next_id += 1
        return self._next_id

    async def send_file_to_bot(self, file, kind: str, caption: str) -> int:
        if self.fail:
            raise self.fail
        self.sent.append(("file", kind, caption, file))
        self._next_id += 1
        return self._next_id

    def health(self) -> tuple[bool, str]:
        return (True, "ok") if self.healthy else (False, "telegram disconnected")
