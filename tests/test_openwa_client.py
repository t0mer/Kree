import json

import httpx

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
