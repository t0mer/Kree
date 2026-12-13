from kree.models import IncomingMessage
from kree.relay.filters import evaluate
from tests.conftest import GROUP, OTHER_GROUP, make_settings


def msg(**kw):
    base = dict(
        is_message_event=True,
        msg_id="m1",
        chat_id=GROUP,
        sender_id="111@lid",
        text="!i hello",
        from_me=False,
    )
    base.update(kw)
    return IncomingMessage(**base)


def test_accepts_and_strips_prefix():
    v = evaluate(msg(text="!i  hello there "), make_settings())
    assert v.accepted and v.text == "hello there"


def test_not_message_event():
    assert not evaluate(msg(is_message_event=False), make_settings()).accepted


def test_group_allowlist():
    assert evaluate(msg(chat_id=OTHER_GROUP), make_settings()).reason == "chat not allowed"


def test_from_me_dropped():
    assert evaluate(msg(from_me=True), make_settings()).reason == "fromMe"


def test_reply_prefix_loop_guard():
    v = evaluate(msg(text="🤖 !i echo"), make_settings())
    assert v.reason == "reply prefix (loop guard)"


def test_sender_allowlist():
    s = make_settings(wa_allowed_senders="222@lid")
    assert evaluate(msg(), s).reason == "sender not allowed"
    assert evaluate(msg(sender_id="222@lid"), s).accepted


def test_missing_prefix_dropped():
    assert evaluate(msg(text="hello"), make_settings()).reason == "no trigger prefix"


def test_empty_prefix_forwards_everything():
    v = evaluate(msg(text="hello"), make_settings(trigger_prefix=""))
    assert v.accepted and v.text == "hello"


def test_empty_after_prefix():
    assert evaluate(msg(text="!i    "), make_settings()).reason == "empty text"
