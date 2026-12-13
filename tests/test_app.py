from fastapi.testclient import TestClient

from kree.app import create_app
from tests.conftest import FakeOpenWA, FakeTelegram, make_settings


def test_healthz_and_lifecycle():
    tg = FakeTelegram()
    app = create_app(make_settings(), telegram=tg, openwa=FakeOpenWA())
    with TestClient(app) as client:
        assert tg.started
        assert client.get("/healthz").status_code == 200
        tg.healthy = False
        r = client.get("/healthz")
        assert r.status_code == 503 and r.json() == {"status": "telegram disconnected"}
    assert tg.stopped


def test_docs_disabled():
    app = create_app(make_settings(), telegram=FakeTelegram(), openwa=FakeOpenWA())
    with TestClient(app) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert client.get(path).status_code == 404


def test_exits_when_telegram_gives_up(monkeypatch):
    import signal

    killed = []
    monkeypatch.setattr("kree.app.os.kill", lambda pid, sig: killed.append(sig))
    tg = FakeTelegram()
    app = create_app(make_settings(), telegram=tg, openwa=FakeOpenWA())
    with TestClient(app) as client:
        client.portal.call(tg.lost.set)
        client.get("/healthz")  # let the event loop run the watcher
    assert killed == [signal.SIGTERM]
