from types import SimpleNamespace

from kree.relay.routing import Router
from kree.telegram.handlers import relay_bot_message
from tests.conftest import GROUP, FakeOpenWA, make_settings

OTHER = "120363111111111111@g.us"


def bot_msg(text="hi", msg_id=1, reply_to=None, media=None, entities=None, markup=None):
    return SimpleNamespace(
        id=msg_id,
        message=text,
        entities=entities,
        reply_markup=markup,
        reply_to_msg_id=reply_to,
        media=media,
    )


async def run(msg, settings=None, router=None, **kw):
    settings = settings or make_settings(wa_group_ids=f"{GROUP},{OTHER}")
    router = router or Router(settings.default_group_id)
    wa = FakeOpenWA()
    await relay_bot_message(msg, settings=settings, router=router, openwa=wa, **kw)
    return wa


async def test_one_immediate_send_with_prefix():
    wa = await run(bot_msg("hello"))
    assert wa.sent == [(GROUP, "🤖 hello", None)]


async def test_ignore_patterns():
    s = make_settings(tg_ignore_patterns="^⏳")
    assert (await run(bot_msg("⏳ thinking"), settings=s)).sent == []
    assert len((await run(bot_msg("done"), settings=s)).sent) == 1


async def test_media_only_dropped_caption_forwarded():
    assert (await run(bot_msg("", media=object()))).sent == []
    assert (await run(bot_msg("caption", media=object()))).sent[0][1] == "🤖 caption"


async def test_quote_only_when_reply_matches():
    router = Router(GROUP)
    router.record(55, OTHER, "wa-1")
    wa = await run(bot_msg("re", reply_to=55), router=router)
    assert wa.sent == [(OTHER, "🤖 re", "wa-1")]
    wa = await run(bot_msg("re", reply_to=999), router=router)
    assert wa.sent == [(GROUP, "🤖 re", None)]  # target is set by note_group, not record


async def test_target_follows_most_recent_group():
    router = Router(GROUP)
    assert (await run(bot_msg("a"), router=router)).sent[0][0] == GROUP
    router.note_group(OTHER)
    assert (await run(bot_msg("b"), router=router)).sent[0][0] == OTHER


async def test_chunks_quote_only_first():
    router = Router(GROUP)
    router.record(7, GROUP, "wa-7")
    s = make_settings(wa_max_chars=100)
    text = "\n\n".join(["x" * 80] * 3)
    wa = await run(bot_msg(text, reply_to=7), settings=s, router=router)
    assert [q for _, _, q in wa.sent] == ["wa-7", None, None]


async def test_edit_handler_registered_only_when_enabled():
    from kree.telegram import handlers

    class FakeClient:
        def __init__(self):
            self.events = []

        def add_event_handler(self, cb, ev):
            self.events.append(type(ev).__name__)

    for enabled, expected in ((False, ["NewMessage"]), (True, ["NewMessage", "MessageEdited"])):
        tg = SimpleNamespace(client=FakeClient(), bot=SimpleNamespace(id=1))
        s = make_settings(tg_forward_edits=enabled)
        handlers.register(tg, settings=s, router=Router(GROUP), openwa=FakeOpenWA())
        assert tg.client.events == expected


def test_record_does_not_move_target():
    router = Router(GROUP)
    router.note_group(OTHER)  # newest writer
    router.record(1, GROUP, "wa-old")  # older send finishing late
    assert router.target_group == OTHER
