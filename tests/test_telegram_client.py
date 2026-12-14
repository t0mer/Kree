import pytest

from kree.telegram.client import TelegramStartupError, build_client, parse_proxy


@pytest.mark.parametrize("bad", ["garbage", "1AAAA"])
def test_invalid_session_is_friendly(bad):
    with pytest.raises(TelegramStartupError, match="not a valid"):
        build_client(1, "h", bad, None)


def test_client_options():
    c = build_client(1, "h", None, None)
    assert c.flood_sleep_threshold == 0
    assert c._sequential_updates is True


def test_parse_proxy():
    assert parse_proxy("socks5://u:p%40ss@h:1080") == {
        "proxy_type": "socks5",
        "addr": "h",
        "port": 1080,
        "username": "u",
        "password": "p@ss",
        "rdns": True,
    }
    with pytest.raises(ValueError):
        parse_proxy("ftp://h:1")


def _side():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from kree.telegram.client import TelegramSide

    side = TelegramSide(
        SimpleNamespace(send_file=AsyncMock(return_value=SimpleNamespace(id=7))), "instinct"
    )
    side.bot = object()
    return side


async def test_voice_sent_as_voice_note():
    from kree.models import MediaFile

    side = _side()
    file = MediaFile(data=b"ogg", mimetype="audio/ogg; codecs=opus")
    assert await side.send_file_to_bot(file, "voice", "") == 7
    args, kwargs = side.client.send_file.call_args
    assert args[0] is side.bot
    assert args[1].name.endswith((".oga", ".ogg"))
    assert kwargs["voice_note"] is True
    assert kwargs["force_document"] is False
    assert kwargs["mime_type"] == "audio/ogg"


async def test_document_keeps_filename():
    from kree.models import MediaFile

    side = _side()
    file = MediaFile(data=b"%PDF", mimetype="application/pdf", filename="report.pdf")
    await side.send_file_to_bot(file, "document", "see this")
    args, kwargs = side.client.send_file.call_args
    assert args[1].name == "report.pdf"
    assert args[1].read() == b"%PDF"
    assert kwargs["force_document"] is True
    assert kwargs["caption"] == "see this"
    assert kwargs["parse_mode"] is None


async def test_large_image_sent_as_document():
    from kree.models import MediaFile

    side = _side()
    big = MediaFile(data=b"x" * (11 * 1024 * 1024), mimetype="image/jpeg")
    await side.send_file_to_bot(big, "image", "")
    assert side.client.send_file.call_args.kwargs["force_document"] is True
    small = MediaFile(data=b"x", mimetype="image/jpeg")
    await side.send_file_to_bot(small, "image", "")
    assert side.client.send_file.call_args.kwargs["force_document"] is False


async def test_video_streams_and_empty_caption_is_none():
    from kree.models import MediaFile

    side = _side()
    await side.send_file_to_bot(MediaFile(data=b"v", mimetype="video/mp4"), "video", "")
    kwargs = side.client.send_file.call_args.kwargs
    assert kwargs["caption"] is None
    assert kwargs["supports_streaming"] is True
    assert kwargs["voice_note"] is False
