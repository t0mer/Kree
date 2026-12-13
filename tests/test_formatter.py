from types import SimpleNamespace

from telethon.tl import types as t

from kree.relay.formatter import build_messages, button_labels, chunk, to_whatsapp


def test_plain_text_unchanged():
    assert to_whatsapp("hi *there*", None) == "hi *there*"


def test_basic_entities():
    text = "bold italic strike code"
    ents = [
        t.MessageEntityBold(0, 4),
        t.MessageEntityItalic(5, 6),
        t.MessageEntityStrike(12, 6),
        t.MessageEntityCode(19, 4),
    ]
    assert to_whatsapp(text, ents) == "*bold* _italic_ ~strike~ `code`"


def test_nested_entities():
    text = "abc def"
    ents = [t.MessageEntityBold(0, 7), t.MessageEntityItalic(4, 3)]
    assert to_whatsapp(text, ents) == "*abc _def_*"


def test_whitespace_moved_outside_markers():
    assert to_whatsapp("x bold y", [t.MessageEntityBold(1, 6)]) == "x *bold* y"


def test_pre_block():
    text = "run:\nls -la\npwd"
    ents = [t.MessageEntityPre(5, 10, language="")]
    assert to_whatsapp(text, ents) == "run:\n```\nls -la\npwd\n```"


def test_text_url_becomes_plain_url():
    text = "see docs now"
    ents = [t.MessageEntityTextUrl(4, 4, url="https://example.com")]
    assert to_whatsapp(text, ents) == "see docs (https://example.com) now"


def test_unsupported_entities_dropped():
    ents = [t.MessageEntityUnderline(0, 5), t.MessageEntitySpoiler(0, 5)]
    assert to_whatsapp("hello", ents) == "hello"


def test_utf16_offsets_with_emoji():
    text = "😀 bold"
    # 😀 is two UTF-16 code units, so "bold" starts at offset 3.
    assert to_whatsapp(text, [t.MessageEntityBold(3, 4)]) == "😀 *bold*"


def test_button_labels():
    markup = SimpleNamespace(
        rows=[
            SimpleNamespace(buttons=[SimpleNamespace(text="A"), SimpleNamespace(text="B")]),
            SimpleNamespace(buttons=[SimpleNamespace(text="C")]),
        ]
    )
    assert button_labels(markup) == "Options: [A] [B] [C]"
    assert button_labels(None) is None


def test_chunk_by_paragraph():
    text = "a" * 30 + "\n\n" + "b" * 30 + "\n\n" + "c" * 30
    parts = chunk(text, 65)
    assert parts == ["a" * 30 + "\n\n" + "b" * 30, "c" * 30]


def test_chunk_falls_back_to_lines_and_hard_split():
    text = "x" * 25 + "\n" + "y" * 10
    assert chunk(text, 10) == ["x" * 10, "x" * 10, "x" * 5, "y" * 10]
    assert all(len(p) <= 10 for p in chunk("z" * 95, 10))


def test_build_messages_prefix_and_limit():
    text = "\n\n".join(["p" * 50] * 5)
    parts = build_messages(text, None, None, "🤖 ", 60)
    assert len(parts) == 5
    assert all(p.startswith("🤖 ") and len(p) <= 60 for p in parts)


def test_build_messages_with_buttons_only():
    markup = SimpleNamespace(rows=[SimpleNamespace(buttons=[SimpleNamespace(text="Yes")])])
    assert build_messages("", None, markup, "🤖 ", 4000) == ["🤖 Options: [Yes]"]


def test_build_messages_empty():
    assert build_messages("  ", None, None, "🤖 ", 4000) == []


def test_identical_spans_nest():
    ents = [t.MessageEntityBold(0, 3), t.MessageEntityItalic(0, 3)]
    assert to_whatsapp("foo bar", ents) == "*_foo_* bar"


def test_hard_split_prefers_spaces():
    assert chunk("abc def ghi", 7) == ["abc def", "ghi"]


def test_split_code_block_is_rebalanced():
    lines = "\n".join(f"line {i:02d} " + "x" * 10 for i in range(40))
    text = "intro\n" + lines
    ents = [t.MessageEntityPre(6, len(lines), language="")]
    parts = build_messages(text, ents, None, "🤖 ", 120)
    assert len(parts) > 1
    assert all(p.count("```") % 2 == 0 for p in parts)
    assert all(len(p) <= 120 for p in parts)
