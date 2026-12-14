from types import SimpleNamespace

import pytest

from kree.telegram.media import classify, mimetype_for

DOC = object()


@pytest.mark.parametrize(
    ("attrs", "expected"),
    [
        ({"sticker": DOC, "document": DOC}, None),
        ({"voice": DOC, "document": DOC}, "voice"),
        ({"audio": DOC, "document": DOC}, "audio"),
        ({"photo": DOC}, "image"),
        ({"video_note": DOC, "video": DOC, "document": DOC}, "video"),
        ({"gif": DOC, "document": DOC}, "video"),
        ({"video": DOC, "document": DOC}, "video"),
        ({"document": DOC}, "document"),
        ({}, None),
    ],
)
def test_classify(attrs, expected):
    assert classify(SimpleNamespace(**attrs)) == expected


def test_sticker_beats_document():
    assert classify(SimpleNamespace(sticker=DOC, document=DOC)) is None


def test_web_page_only_is_not_media():
    assert classify(SimpleNamespace(media=object())) is None
    # Telethon exposes a link preview's photo via `.photo`; it must stay text.
    preview = SimpleNamespace(photo=DOC)
    assert classify(SimpleNamespace(media=object(), web_preview=preview, photo=DOC)) is None


def test_mimetype_for():
    def msg(mime):
        return SimpleNamespace(file=SimpleNamespace(mime_type=mime))

    assert mimetype_for("image", msg("image/png")) == "image/jpeg"
    assert mimetype_for("video", msg(None)) == "video/mp4"
    assert mimetype_for("video", msg("video/webm")) == "video/webm"
    assert mimetype_for("document", msg("application/pdf")) == "application/pdf"
    assert mimetype_for("audio", msg(None)) == "application/octet-stream"
    assert mimetype_for("document", SimpleNamespace(file=None)) == "application/octet-stream"
