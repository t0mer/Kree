"""The relay path must never sleep (CLAUDE.md §10)."""

import ast
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kree.openwa.webhook import create_router
from kree.relay.routing import Router
from kree.telegram.handlers import relay_bot_message
from tests.conftest import GROUP, SECRET, FakeOpenWA, FakeTelegram, make_settings

PKG = Path(__file__).resolve().parent.parent / "kree"


def _forbid_sleep(monkeypatch):
    async def boom(*_a, **_k):
        raise AssertionError("asyncio.sleep awaited in the relay path")

    monkeypatch.setattr(asyncio, "sleep", boom)


def test_no_sleep_calls_in_source():
    offenders = []
    for path in PKG.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Attribute) and node.attr == "sleep":
                offenders.append(f"{path}:{node.lineno}")
            if isinstance(node, ast.Name) and node.id == "sleep":
                offenders.append(f"{path}:{node.lineno}")
    assert offenders == []


async def test_flow_b_does_not_sleep(monkeypatch):
    _forbid_sleep(monkeypatch)
    msg = SimpleNamespace(
        id=1, message="hi", entities=None, reply_markup=None, reply_to_msg_id=None, media=None
    )
    wa = FakeOpenWA()
    s = make_settings()
    await relay_bot_message(msg, settings=s, router=Router(GROUP), openwa=wa)
    assert len(wa.sent) == 1


@pytest.mark.parametrize("fail", [None, ConnectionError("x")])
def test_flow_a_does_not_sleep(monkeypatch, fail):
    _forbid_sleep(monkeypatch)
    s = make_settings()
    app = FastAPI()
    app.include_router(
        create_router(
            s, telegram=FakeTelegram(fail=fail), openwa=FakeOpenWA(), router=Router(GROUP)
        )
    )
    body = {"event": "message.received", "data": {"id": "1", "chatId": GROUP, "body": "!i x"}}
    r = TestClient(app).post("/webhook/openwa", content=json.dumps(body), params={"token": SECRET})
    assert r.status_code == 200
