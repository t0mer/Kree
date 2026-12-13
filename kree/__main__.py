"""CLI: ``python -m kree run`` (default) and ``python -m kree login``."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from loguru import logger

from kree.config import ConfigError, LoginSettings, Settings, load


def _setup_logging(level: str) -> None:
    logger.remove()
    logger.add(
        sys.stderr,
        level=level,
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<7} | {message} | {extra}",
        backtrace=False,
        diagnose=False,  # never dump local variables (they hold secrets)
    )


def _run() -> int:
    import uvicorn

    from kree.app import create_app
    from kree.telegram.client import TelegramStartupError

    settings = load(Settings)
    _setup_logging(settings.log_level)
    try:
        app = create_app(settings)
    except (TelegramStartupError, ValueError) as exc:
        logger.error("{}", exc)
        return 1
    config = uvicorn.Config(
        app,
        host="0.0.0.0",  # container-only service
        port=settings.http_port,
        log_level=settings.log_level.lower() if settings.log_level != "SUCCESS" else "info",
        access_log=False,  # the webhook URL may carry ?token=<secret>
        lifespan="on",
    )
    # A Telegram startup failure makes uvicorn exit with status 3 (fail fast, never prompt).
    uvicorn.Server(config).run()
    return 0


async def _login(settings: LoginSettings) -> str:
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    from kree.telegram.client import parse_proxy

    client = TelegramClient(
        StringSession(),
        settings.tg_api_id,
        settings.tg_api_hash.get_secret_value(),
        proxy=parse_proxy(settings.tg_proxy.get_secret_value() if settings.tg_proxy else None),
        flood_sleep_threshold=0,
    )
    phone = settings.tg_phone or (lambda: input("Phone number (international format): "))
    password = (
        settings.tg_2fa_password.get_secret_value()
        if settings.tg_2fa_password
        else (lambda: getpass.getpass("2FA password: "))
    )
    await client.start(phone=phone, password=password)
    try:
        return client.session.save()
    finally:
        await client.disconnect()


def _login_cmd() -> int:
    settings = load(LoginSettings)
    _setup_logging("WARNING")
    session = asyncio.run(_login(settings))
    print("\nKREE_TG_SESSION (keep it secret: it is a full login to your account):\n")
    print(session)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kree", description="WhatsApp group ⇄ Telegram bot relay")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "login"])
    args = parser.parse_args(argv)
    try:
        return _run() if args.command == "run" else _login_cmd()
    except ConfigError as exc:
        print(f"kree: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
