import asyncio
import base64
import json

import httpx
import pytest

from kree.models import MediaFile
from kree.openwa.client import OpenWAClient


async def test_send_text_request_shape():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(201, json={"messageId": "x", "timestamp": 1})

    c = OpenWAClient("http://openwa:2785/", "sess-1", "KEY", transport=httpx.MockTransport(handler))
    assert await c.send_text("g@g.us", "hi", "q-1")
    req = calls[0]
    assert req.method == "POST"
    assert str(req.url) == "http://openwa:2785/api/sessions/sess-1/messages/send-text"
    assert req.headers["X-API-Key"] == "KEY"
    assert json.loads(req.content) == {"chatId": "g@g.us", "text": "hi", "quotedMessageId": "q-1"}
    await c.aclose()


async def test_single_attempt_on_failure():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500, text="boom")

    c = OpenWAClient("http://o", "s", "k", transport=httpx.MockTransport(handler))
    assert await c.send_text("g@g.us", "hi") is False
    assert len(calls) == 1
    assert "quotedMessageId" not in json.loads(calls[0].content)


async def test_network_error_returns_false():
    def handler(request):
        raise httpx.ConnectError("refused")

    c = OpenWAClient("http://o", "s", "k", transport=httpx.MockTransport(handler))
    assert await c.send_text("g@g.us", "hi") is False


async def test_download_media_ok():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"PNG", headers={"Content-Type": "image/png"})

    c = OpenWAClient("http://o", "sid", "KEY", transport=httpx.MockTransport(handler))
    got = await c.download_media("120363000000000000@g.us", "false_x@lid", 100)
    assert got == MediaFile(b"PNG", "image/png", None)
    assert seen[0].url.raw_path.decode().split("?")[0] == (
        "/api/sessions/sid/messages/120363000000000000%40g.us/false_x%40lid/media"
    )
    assert seen[0].headers["X-API-Key"] == "KEY"
    await c.aclose()


async def test_download_media_404_returns_none():
    c = OpenWAClient(
        "http://o", "s", "k", transport=httpx.MockTransport(lambda r: httpx.Response(404))
    )
    assert await c.download_media("g@g.us", "m", 100) is None


async def test_download_media_transport_error_returns_none():
    def handler(request):
        raise httpx.ConnectError("refused")

    c = OpenWAClient("http://o", "s", "k", transport=httpx.MockTransport(handler))
    assert await c.download_media("g@g.us", "m", 100) is None


async def test_download_aborts_past_cap():
    consumed = []

    async def chunks():
        for i in range(5):
            consumed.append(i)
            yield b"x" * 4

    c = OpenWAClient(
        "http://o",
        "s",
        "k",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=chunks())),
    )
    assert await c.download_media("g@g.us", "m", 10) is None
    assert consumed == [0, 1, 2]
    ok = OpenWAClient(
        "http://o",
        "s",
        "k",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 10)),
    )
    got = await ok.download_media("g@g.us", "m", 10)
    assert got is not None and got.mimetype == ""


async def test_download_media_sends_identity_accept_headers():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=b"x")

    c = OpenWAClient("http://o", "s", "k", transport=httpx.MockTransport(handler))
    assert await c.download_media("g@g.us", "m", 10) is not None
    assert seen[0].headers["Accept"] == "*/*"
    assert seen[0].headers["Accept-Encoding"] == "identity"
    assert await c.send_text("g@g.us", "hi")
    assert seen[1].headers["Accept"] == "application/json"


@pytest.mark.parametrize(
    ("chat_id", "msg_id"),
    [("g@g.us", ""), ("g@g.us", "."), ("g@g.us", ".."), ("..", "m"), (".", "m"), ("", "m")],
)
async def test_download_media_rejects_dot_segment_ids(chat_id, msg_id):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, content=b"secret")

    c = OpenWAClient("http://o", "s", "k", transport=httpx.MockTransport(handler))
    assert await c.download_media(chat_id, msg_id, 100) is None
    assert seen == []


_B64 = base64.b64encode(b"DATA").decode()


@pytest.mark.parametrize(
    ("kind", "suffix", "file", "caption", "expected"),
    [
        (
            "image",
            "send-image",
            MediaFile(b"DATA", "image/png"),
            "cap",
            {"mimetype": "image/png", "caption": "cap"},
        ),
        ("video", "send-video", MediaFile(b"DATA", "video/mp4"), None, {"mimetype": "video/mp4"}),
        (
            "audio",
            "send-audio",
            MediaFile(b"DATA", "audio/mpeg"),
            "ignored",
            {"mimetype": "audio/mpeg", "ptt": False},
        ),
        (
            "voice",
            "send-audio",
            MediaFile(b"DATA", "audio/ogg"),
            "ignored",
            {"mimetype": "audio/ogg; codecs=opus", "ptt": True},
        ),
        (
            "document",
            "send-document",
            MediaFile(b"DATA", "application/pdf", "a.pdf"),
            "cap",
            {"mimetype": "application/pdf", "filename": "a.pdf", "caption": "cap"},
        ),
    ],
)
async def test_send_media_endpoints(kind, suffix, file, caption, expected):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(201, json={})

    c = OpenWAClient("http://o", "sid", "k", transport=httpx.MockTransport(handler))
    assert await c.send_media(kind, "g@g.us", file, caption, "q-1")
    assert calls[0].url.path == f"/api/sessions/sid/messages/{suffix}"
    assert json.loads(calls[0].content) == {
        "chatId": "g@g.us",
        "base64": _B64,
        "quotedMessageId": "q-1",
        **expected,
    }
    assert calls[0].extensions["timeout"]["read"] == 120.0


async def test_send_media_omits_optional_fields():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(201, json={})

    c = OpenWAClient("http://o", "s", "k", transport=httpx.MockTransport(handler))
    assert await c.send_media("image", "g@g.us", MediaFile(b"DATA", "image/png"), "")
    assert json.loads(calls[0].content) == {
        "chatId": "g@g.us",
        "base64": _B64,
        "mimetype": "image/png",
    }


async def test_send_media_unknown_kind_raises():
    c = OpenWAClient(
        "http://o", "s", "k", transport=httpx.MockTransport(lambda r: httpx.Response(201))
    )
    with pytest.raises(ValueError):
        await c.send_media("sticker", "g@g.us", MediaFile(b"x", "image/webp"))


async def test_send_media_failure_returns_false():
    c = OpenWAClient(
        "http://o", "s", "k", transport=httpx.MockTransport(lambda r: httpx.Response(413))
    )
    assert await c.send_media("image", "g@g.us", MediaFile(b"x", "image/png")) is False


async def test_download_media_total_deadline(monkeypatch):
    monkeypatch.setattr("kree.openwa.client.MEDIA_DEADLINE_S", 0.05)
    never = asyncio.Event()

    async def trickle():
        yield b"x"
        await never.wait()
        yield b"x"

    c = OpenWAClient(
        "http://o",
        "s",
        "k",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=trickle())),
    )
    async with asyncio.timeout(5):
        assert await c.download_media("g@g.us", "m", 100) is None


async def test_send_media_total_deadline(monkeypatch):
    monkeypatch.setattr("kree.openwa.client.MEDIA_DEADLINE_S", 0.05)
    never = asyncio.Event()

    async def handler(request):
        await never.wait()
        return httpx.Response(201)

    c = OpenWAClient("http://o", "s", "k", transport=httpx.MockTransport(handler))
    async with asyncio.timeout(5):
        assert await c.send_media("image", "g@g.us", MediaFile(b"x", "image/png")) is False
