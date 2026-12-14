from types import SimpleNamespace

from kree.models import MediaFile
from kree.relay.routing import Router
from kree.telegram.handlers import relay_bot_message
from tests.conftest import GROUP, FakeOpenWA, make_settings

OTHER = "120363111111111111@g.us"


def bot_msg(
    text="hi",
    msg_id=1,
    reply_to=None,
    media=None,
    entities=None,
    markup=None,
    kind_attrs=None,
    size=1,
    mime=None,
    name=None,
    data=b"x",
):
    msg = SimpleNamespace(
        id=msg_id,
        message=text,
        entities=entities,
        reply_markup=markup,
        reply_to_msg_id=reply_to,
        media=media,
        downloads=0,
        **(kind_attrs or {}),
    )
    if kind_attrs:
        msg.media = media or object()
        msg.file = SimpleNamespace(size=size, mime_type=mime, name=name)

        async def download_media(file=None):
            assert file is bytes
            msg.downloads += 1
            if isinstance(data, Exception):
                raise data
            return data

        msg.download_media = download_media
    return msg


def media_msg(attr, text="cap", **kw):
    return bot_msg(text, kind_attrs={attr: object()}, **kw)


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


async def test_photo_with_caption():
    wa = await run(media_msg("photo"))
    assert wa.media == [("image", GROUP, MediaFile(b"x", "image/jpeg", None), "🤖 cap", None)]
    assert wa.sent == []


async def test_photo_without_caption():
    wa = await run(media_msg("photo", text=""))
    assert wa.media == [("image", GROUP, MediaFile(b"x", "image/jpeg", None), None, None)]
    assert wa.sent == []


async def test_voice_caption_sent_as_text():
    wa = await run(media_msg("voice", mime="audio/ogg"))
    assert [(k, c) for k, _, _, c, _ in wa.media] == [("voice", None)]
    assert wa.sent == [(GROUP, "🤖 cap", None)]


async def test_audio_caption_sent_as_text():
    wa = await run(media_msg("audio", mime="audio/mpeg", name="song.mp3"))
    assert wa.media == [("audio", GROUP, MediaFile(b"x", "audio/mpeg", "song.mp3"), None, None)]
    assert wa.sent == [(GROUP, "🤖 cap", None)]


async def test_video_default_mime():
    wa = await run(media_msg("video", text=""))
    assert wa.media[0][0] == "video"
    assert wa.media[0][2].mimetype == "video/mp4"


async def test_document_filename_and_mime():
    wa = await run(
        media_msg("document", text="", mime="application/pdf", name="r.pdf", data=b"%PDF")
    )
    assert wa.media == [
        ("document", GROUP, MediaFile(b"%PDF", "application/pdf", "r.pdf"), None, None)
    ]


async def test_long_caption_split():
    s = make_settings(wa_group_ids=f"{GROUP},{OTHER}")
    wa = await run(media_msg("photo", text="y" * 1100), settings=s)
    assert wa.media[0][3] is None
    assert wa.sent == [(GROUP, "🤖 " + "y" * 1100, None)]


async def test_caption_then_remaining_parts():
    s = make_settings(wa_max_chars=100)
    text = "\n\n".join(["x" * 80] * 3)
    wa = await run(media_msg("photo", text=text), settings=s)
    assert wa.media[0][3] == "🤖 " + "x" * 80
    assert [t for _, t, _ in wa.sent] == ["🤖 " + "x" * 80] * 2


async def test_quote_on_media_only():
    router = Router(GROUP)
    router.record(55, OTHER, "wa-1")
    s = make_settings(wa_max_chars=100)
    text = "\n\n".join(["x" * 80] * 2)
    wa = await run(media_msg("photo", text=text, reply_to=55), settings=s, router=router)
    assert [(c, q) for _, c, _, _, q in wa.media] == [(OTHER, "wa-1")]
    assert wa.sent == [(OTHER, "🤖 " + "x" * 80, None)]


async def test_too_large_notice():
    s = make_settings(media_max_bytes=1000)
    msg = media_msg("document", size=3 * 1048576, name="big.zip")
    wa = await run(msg, settings=s)
    assert msg.downloads == 0
    assert wa.media == []
    assert wa.sent == [
        (GROUP, "🤖 ⚠️ bot sent a file too large to relay (big.zip, 3.0 MB)", None),
        (GROUP, "🤖 cap", None),
    ]


async def test_too_large_notice_uses_kind_without_name():
    s = make_settings(media_max_bytes=1000)
    wa = await run(media_msg("photo", text="", size=2000), settings=s)
    assert wa.sent == [(GROUP, "🤖 ⚠️ bot sent a file too large to relay (image, 0.0 MB)", None)]


async def test_download_failure_notice_and_caption():
    for data in (RuntimeError("boom"), None):
        wa = await run(media_msg("photo", data=data))
        assert wa.media == []
        assert wa.sent == [
            (GROUP, "🤖 ⚠️ could not relay media from Instinct", None),
            (GROUP, "🤖 cap", None),
        ]


async def test_send_media_failure_notice():
    settings = make_settings()
    wa = FakeOpenWA(ok=False)
    await relay_bot_message(media_msg("photo"), settings=settings, router=Router(GROUP), openwa=wa)
    assert len(wa.media) == 1
    assert wa.sent == [
        (GROUP, "🤖 ⚠️ could not relay media from Instinct", None),
        (GROUP, "🤖 cap", None),
    ]


def _quoting_router():
    router = Router(GROUP)
    router.record(55, OTHER, "wa-1")
    return router


async def test_failure_notices_keep_quote():
    too_large = make_settings(media_max_bytes=1000)
    cases = [
        (media_msg("photo", reply_to=55, size=2000), too_large, True),
        (media_msg("photo", reply_to=55, data=None), make_settings(), True),
        (media_msg("photo", reply_to=55), make_settings(), False),
    ]
    for msg, settings, ok in cases:
        wa = FakeOpenWA(ok=ok)
        await relay_bot_message(msg, settings=settings, router=_quoting_router(), openwa=wa)
        assert [(c, q) for c, _, q in wa.sent] == [(OTHER, "wa-1"), (OTHER, None)]
        assert wa.sent[0][1].startswith("🤖 ⚠️")


async def test_unknown_size_over_cap_after_download():
    s = make_settings(media_max_bytes=1000)
    msg = media_msg("document", size=None, name="big.zip", data=b"x" * 1001)
    wa = await run(msg, settings=s)
    assert msg.downloads == 1
    assert wa.media == []
    assert wa.sent == [
        (GROUP, "🤖 ⚠️ bot sent a file too large to relay (big.zip, 0.0 MB)", None),
        (GROUP, "🤖 cap", None),
    ]


async def test_sticker_dropped_caption_kept():
    msg = media_msg("sticker")
    wa = await run(msg)
    assert msg.downloads == 0
    assert wa.media == []
    assert wa.sent == [(GROUP, "🤖 cap", None)]
    assert (await run(media_msg("sticker", text=""))).sent == []


async def test_edited_media_sends_caption_only():
    msg = media_msg("photo")
    wa = await run(msg, edited=True)
    assert msg.downloads == 0
    assert wa.media == []
    assert wa.sent == [(GROUP, "🤖 cap", None)]


async def test_ignore_patterns_apply_to_caption():
    s = make_settings(tg_ignore_patterns="^⏳")
    msg = media_msg("photo", text="⏳ wait")
    wa = await run(msg, settings=s)
    assert (wa.media, wa.sent, msg.downloads) == ([], [], 0)


async def test_link_preview_is_text():
    wa = await run(bot_msg("see https://x", media=object()))
    assert wa.media == []
    assert wa.sent == [(GROUP, "🤖 see https://x", None)]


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
