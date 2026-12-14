import hashlib
import hmac
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from kree.openwa.webhook import ERROR_NOTICE, create_router, parse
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


def make(settings=None, telegram=None, openwa=None):
    settings = settings or make_settings()
    telegram = telegram or FakeTelegram()
    openwa = openwa or FakeOpenWA()
    router = Router(settings.default_group_id)
    app = FastAPI()
    app.include_router(create_router(settings, telegram=telegram, openwa=openwa, router=router))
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
    big = b'{"x":"' + b"a" * (70 * 1024) + b'"}'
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
