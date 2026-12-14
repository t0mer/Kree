"""FastAPI app: inbound webhook + /healthz, with Telethon running in the same event loop."""

from __future__ import annotations

import asyncio
import os
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Protocol

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from loguru import logger

from kree.config import Settings
from kree.models import MediaFile
from kree.openwa.client import OpenWAClient
from kree.openwa.webhook import create_router
from kree.relay.routing import Router
from kree.telegram import handlers
from kree.telegram.client import TelegramSide, TelegramStartupError, build_client


class Lifecycle(Protocol):
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def send_to_bot(self, text: str) -> int: ...
    async def send_file_to_bot(self, file: MediaFile, kind: str, caption: str) -> int: ...
    async def wait_disconnected(self) -> None: ...
    def health(self) -> tuple[bool, str]: ...


def create_app(
    settings: Settings,
    *,
    telegram: Lifecycle | None = None,
    openwa: OpenWAClient | None = None,
) -> FastAPI:
    if telegram is None:
        telegram = TelegramSide(
            build_client(
                settings.tg_api_id,
                settings.tg_api_hash.get_secret_value(),
                settings.tg_session.get_secret_value(),
                settings.tg_proxy.get_secret_value() if settings.tg_proxy else None,
            ),
            settings.tg_bot_username,
        )
    if openwa is None:
        openwa = OpenWAClient(
            settings.openwa_url,
            settings.openwa_instance_id,
            settings.openwa_api_key.get_secret_value(),
        )
    router = Router(settings.default_group_id)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if settings.webhook_secret is None:
            logger.warning("KREE_WEBHOOK_SECRET is not set: webhook accepts unauthenticated posts")
        try:
            await telegram.start()
        except TelegramStartupError as exc:
            logger.error("{}", exc)
            raise
        if isinstance(telegram, TelegramSide):
            handlers.register(telegram, settings=settings, router=router, openwa=openwa)
        logger.info("kree ready; webhook at {}", settings.webhook_path)

        async def exit_when_disconnected() -> None:
            await telegram.wait_disconnected()
            # Telethon gave up reconnecting: exit so the container restart policy restarts Kree.
            logger.error("telegram connection lost for good; shutting down")
            os.kill(os.getpid(), signal.SIGTERM)

        watcher = asyncio.create_task(exit_when_disconnected())
        try:
            yield
        finally:
            logger.info("shutting down")
            watcher.cancel()
            await telegram.stop()
            await openwa.aclose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(create_router(settings, telegram=telegram, openwa=openwa, router=router))

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> JSONResponse:
        ok, reason = telegram.health()
        return JSONResponse({"status": reason}, status_code=200 if ok else 503)

    return app
