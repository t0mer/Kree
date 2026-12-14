import asyncio
import base64
import hashlib
import hmac
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from kree.models import MediaFile
from kree.openwa.webhook import (
    ERROR_NOTICE,
    FETCH_NOTICE,
    MAX_BODY_BYTES,
    TOO_LARGE_NOTICE,
    create_router,
    parse,
)
from kree.relay.routing import Router
from tests.conftest import GROUP, OTHER_GROUP, SECRET, FakeOpenWA, FakeTelegram, make_settings

PATH = "/webhook/openwa"


def payload(**data):
    d = {
        "id": "false_120363000000000000@g.us_3A3C_111@lid",
        "from": GROUP,
        "to": "972500000001@c.us",
        "chatId": GROUP,
        "body": "!i hello",
        "type": "text",
        "fromMe": False,
        "isGroup": True,
        "author": "111@lid",
    }
    d.update(data)
    return {
        "event": "message.received",
        "timestamp": "2026-10-06T16:37:35.142Z",
        "sessionId": "00000000-0000-4000-8000-000000000001",
        "idempotencyKey": "k",
        "deliveryId": "d",
        "data": d,
    }


def build(settings=None, telegram=None, openwa=None):
    settings = settings or make_settings()
    telegram = telegram or FakeTelegram()
    openwa = openwa or FakeOpenWA()
    router = Router(settings.default_group_id)
    app = FastAPI()
    app.include_router(create_router(settings, telegram=telegram, openwa=openwa, router=router))
    return app, telegram, openwa, router


def make(settings=None, telegram=None, openwa=None):
    app, telegram, openwa, router = build(settings, telegram, openwa)
    return TestClient(app), telegram, openwa, router


def post(client, body, token=SECRET, **kw):
    params = {"token": token} if token is not None else None
    return client.post(PATH, content=json.dumps(body), params=params, **kw)


def test_parse_group_message():
    m = parse(payload())
    assert m.is_message_event and m.chat_id == GROUP and m.sender_id == "111@lid"
    assert m.text == "!i hello" and not m.from_me


def test_parse_garbage():
    assert not parse([1, 2]).is_message_event
    assert not parse({"event": "message.received"}).is_message_event


def test_wrong_secret_401():
    client, tg, _, _ = make()
    assert post(client, payload(), token="nope").status_code == 401
    assert post(client, payload(), token=None).status_code == 401
    assert tg.sent == []


def test_hmac_signature_accepted():
    client, tg, _, _ = make()
    raw = json.dumps(payload()).encode()
    sig = "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
    r = client.post(PATH, content=raw, headers={"X-OpenWA-Signature": sig})
    assert r.status_code == 200 and tg.sent == ["hello"]
    bad = client.post(PATH, content=raw, headers={"X-OpenWA-Signature": "sha256=00"})
    assert bad.status_code == 401


def test_header_token_accepted():
    client, tg, _, _ = make()
    r = post(client, payload(), token=None, headers={"X-Kree-Token": SECRET})
    assert r.status_code == 200 and tg.sent == ["hello"]


def test_no_secret_configured_is_open():
    client, tg, _, _ = make(make_settings(webhook_secret=None))
    assert post(client, payload(), token=None).status_code == 200
    assert tg.sent == ["hello"]


def test_relays_once_with_prefix_stripped_and_records_route():
    client, tg, _, router = make()
    assert post(client, payload()).status_code == 200
    assert tg.sent == ["hello"]
    assert router.quote_for(101) == (GROUP, payload()["data"]["id"])


def test_dropped_events_still_200():
    client, tg, _, _ = make()
    cases = [
        payload(body="no prefix"),
        payload(fromMe=True),
        payload(chatId=OTHER_GROUP, **{"from": OTHER_GROUP}),
        payload(body="🤖 !i loop"),
        {"event": "session.status", "data": {}},
    ]
    for body in cases:
        assert post(client, body).status_code == 200
    assert client.post(PATH, content=b"not json", params={"token": SECRET}).status_code == 200
    assert tg.sent == []


def test_duplicate_delivery_ignored():
    client, tg, _, _ = make()
    post(client, payload())
    post(client, payload())
    assert tg.sent == ["hello"]


def test_telegram_failure_returns_200_and_posts_notice():
    client, tg, wa, _ = make(telegram=FakeTelegram(fail=ConnectionError("down")))
    assert post(client, payload()).status_code == 200
    assert wa.sent == [(GROUP, f"🤖 {ERROR_NOTICE}", None)]


def test_oversized_body_rejected_before_auth():
    client, tg, _, _ = make()
    big = b'{"x":"' + b"a" * (MAX_BODY_BYTES + 1) + b'"}'
    assert client.post(PATH, content=big, params={"token": SECRET}).status_code == 413
    assert tg.sent == []


def test_deeply_nested_json_dropped_with_200():
    client, tg, _, _ = make()
    r = client.post(PATH, content=b"[" * 50000, params={"token": SECRET})
    assert r.status_code == 200 and tg.sent == []


def test_parse_media_fields():
    m = parse(
        payload(
            type="image",
            body="",
            media={"mimetype": "image/jpeg", "omitted": True, "sizeBytes": 5000},
        )
    )
    assert m.kind == "image"
    assert m.media.size_bytes == 5000
    assert m.media.inline_b64 is None
    assert m.is_relayable_media


def test_parse_size_string():
    assert parse(payload(type="image", media={"sizeBytes": "77"})).media.size_bytes == 77
    assert parse(payload(type="image", media={"sizeBytes": "abc"})).media.size_bytes is None
    assert parse(payload(type="image", media={"sizeBytes": "9" * 5000})).media.size_bytes is None


def test_parse_inline_document():
    m = parse(
        payload(
            type="document",
            media={"mimetype": "text/plain", "filename": "doc.txt", "data": "aGk="},
        )
    )
    assert m.media.filename == "doc.txt"
    assert m.media.inline_b64 == "aGk="


def test_parse_text_has_no_media():
    m = parse(payload())
    assert m.kind == "text"
    assert m.media is None


IMG_ID = "false_120363000000000000@g.us_3A3C_222@lid"


def image_payload(msg_id=IMG_ID, body="", **media):
    m = {"mimetype": "image/jpeg", "omitted": True, "sizeBytes": 3}
    m.update(media)
    return payload(id=msg_id, type="image", body=body, media=m)


async def asgi_post(app, body, events=None):
    """Drive the ASGI app directly; ``events`` gets "response" when the response starts."""
    events = events if events is not None else []
    raw = json.dumps(body).encode()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": PATH,
        "raw_path": PATH.encode(),
        "root_path": "",
        "query_string": f"token={SECRET}".encode(),
        "headers": [(b"content-type", b"application/json")],
        "client": ("test", 1),
        "server": ("test", 80),
    }
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": raw, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            events.append("response")

    await app(scope, receive, send)
    return events


async def test_ack_before_send():
    events = []

    class Recording(FakeTelegram):
        async def send_to_bot(self, text):
            events.append("tg")
            return await super().send_to_bot(text)

    app, tg, _, _ = build(telegram=Recording())
    await asgi_post(app, payload(), events)
    assert events == ["response", "tg"]
    assert tg.sent == ["hello"]


async def test_in_order_lane():
    release = asyncio.Event()

    class Slow(FakeTelegram):
        async def send_file_to_bot(self, file, kind, caption):
            await release.wait()
            return await super().send_file_to_bot(file, kind, caption)

    app, tg, _, _ = build(make_settings(trigger_prefix=""), telegram=Slow())
    run = asyncio.gather(
        asgi_post(app, image_payload()),
        asgi_post(app, payload(body="after")),
    )
    for _ in range(20):
        await asyncio.sleep(0)
    assert tg.sent == []
    release.set()
    await run
    assert [type(x) for x in tg.sent] == [tuple, str]
    assert tg.sent[0][:2] == ("file", "image") and tg.sent[1] == "after"


async def test_media_downloaded_and_sent():
    app, tg, wa, router = build(make_settings(trigger_prefix=""))
    await asgi_post(app, image_payload())
    assert wa.downloads == [(GROUP, IMG_ID, 16777216)]
    assert tg.sent[0] == ("file", "image", "", MediaFile(b"img", "image/jpeg"))
    assert router.quote_for(101) == (GROUP, IMG_ID)


async def test_mimetype_from_download_wins():
    wa = FakeOpenWA()
    wa.download_result = MediaFile(b"png", "image/png")
    app, tg, _, _ = build(make_settings(trigger_prefix=""), openwa=wa)
    await asgi_post(app, image_payload())
    assert tg.sent[0][3].mimetype == "image/png"

    wa.download_result = MediaFile(b"raw", "")
    await asgi_post(app, image_payload(msg_id="other"))
    assert tg.sent[1][3] == MediaFile(b"raw", "image/jpeg")


async def test_inline_data_used():
    app, tg, wa, _ = build(make_settings(trigger_prefix=""))
    inline = base64.b64encode(b"inline-bytes").decode()
    body = payload(
        id=IMG_ID,
        type="document",
        body="",
        media={"mimetype": "text/plain", "filename": "doc.txt", "data": inline},
    )
    await asgi_post(app, body)
    assert wa.downloads == []
    sent = MediaFile(b"inline-bytes", "text/plain", "doc.txt")
    assert tg.sent == [("file", "document", "", sent)]


async def test_too_large_notice_and_caption():
    app, tg, wa, _ = build(make_settings(trigger_prefix="", media_max_bytes=100))
    await asgi_post(app, image_payload(body="see", sizeBytes=500))
    assert wa.downloads == []
    expected = "🤖 " + TOO_LARGE_NOTICE.format(mb=f"{500 / 1048576:.1f}")
    assert expected == "🤖 ⚠️ file too large to relay (0.0 MB)"
    assert wa.sent == [(GROUP, expected, None)]
    assert tg.sent == ["see"]


async def test_download_failure_notice():
    wa = FakeOpenWA()
    wa.download_result = None
    app, tg, _, _ = build(make_settings(trigger_prefix=""), openwa=wa)
    await asgi_post(app, image_payload(body="cap"))
    assert wa.sent == [(GROUP, f"🤖 {FETCH_NOTICE}", None)]
    assert tg.sent == ["cap"]


async def test_bad_inline_data_posts_fetch_notice():
    app, tg, wa, _ = build(make_settings(trigger_prefix=""))
    await asgi_post(app, image_payload(data="not base64!"))
    assert wa.downloads == []
    assert wa.sent == [(GROUP, f"🤖 {FETCH_NOTICE}", None)]
    assert tg.sent == []


async def test_media_telegram_failure_posts_error_notice():
    app, tg, wa, _ = build(
        make_settings(trigger_prefix=""), telegram=FakeTelegram(fail=ConnectionError("down"))
    )
    await asgi_post(app, image_payload())
    assert wa.sent == [(GROUP, f"🤖 {ERROR_NOTICE}", None)]


async def test_retry_during_transfer_deduped():
    release = asyncio.Event()

    class Slow(FakeTelegram):
        async def send_file_to_bot(self, file, kind, caption):
            await release.wait()
            return await super().send_file_to_bot(file, kind, caption)

    app, tg, wa, _ = build(make_settings(trigger_prefix=""), telegram=Slow())
    first = asyncio.ensure_future(asgi_post(app, image_payload()))
    for _ in range(20):
        await asyncio.sleep(0)
    await asgi_post(app, image_payload())
    release.set()
    await first
    assert len(tg.sent) == 1 and len(wa.downloads) == 1


async def test_lane_survives_exception():
    class Broken(FakeTelegram):
        async def send_file_to_bot(self, file, kind, caption):
            raise RuntimeError("boom")

    class BrokenWA(FakeOpenWA):
        async def send_text(self, chat_id, text, quoted_msg_id=None):
            raise RuntimeError("wa down")

    app, tg, _, _ = build(make_settings(trigger_prefix=""), telegram=Broken(), openwa=BrokenWA())
    await asgi_post(app, image_payload())
    await asgi_post(app, payload(id="next", body="still here"))
    assert tg.sent == ["still here"]


def test_body_cap_2mib():
    assert MAX_BODY_BYTES == 2 * 1024 * 1024
    client, _, _, _ = make()

    def sized(n):
        return b'{"x":"' + b"a" * (n - 8) + b'"}'

    ok = client.post(PATH, content=sized(int(1.5 * 1024 * 1024)), params={"token": SECRET})
    assert ok.status_code == 200
    big = client.post(PATH, content=sized(MAX_BODY_BYTES + 1), params={"token": SECRET})
    assert big.status_code == 413
