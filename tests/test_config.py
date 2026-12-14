import pytest

from kree.config import ConfigError, LoginSettings, Settings, load
from tests.conftest import GROUP, make_settings


def test_missing_vars_reported_together(monkeypatch):
    monkeypatch.setenv("KREE_TG_API_ID", "1")
    with pytest.raises(ConfigError) as exc:
        load(Settings)
    msg = str(exc.value)
    for name in (
        "KREE_OPENWA_URL",
        "KREE_OPENWA_INSTANCE_ID",
        "KREE_OPENWA_API_KEY",
        "KREE_WA_GROUP_IDS",
        "KREE_TG_API_HASH",
        "KREE_TG_SESSION",
        "KREE_TG_BOT_USERNAME",
    ):
        assert name in msg
    assert "KREE_TG_API_ID" not in msg


def test_env_parsing(monkeypatch):
    env = {
        "KREE_OPENWA_URL": "http://openwa:2785/",
        "KREE_OPENWA_INSTANCE_ID": "sess",
        "KREE_OPENWA_API_KEY": "key",
        "KREE_WA_GROUP_IDS": f" {GROUP} , other@g.us ",
        "KREE_WA_ALLOWED_SENDERS": "",
        "KREE_TG_API_ID": "42",
        "KREE_TG_API_HASH": "hash",
        "KREE_TG_SESSION": "sess-string",
        "KREE_TG_BOT_USERNAME": "@instinct_telegram_bot",
        "KREE_TG_IGNORE_PATTERNS": '["^⏳", "a{1,3}"]',
        "KREE_TG_FORWARD_EDITS": "true",
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    s = load(Settings)
    assert s.wa_group_ids == [GROUP, "other@g.us"]
    assert s.wa_allowed_senders == []
    assert s.default_group_id == GROUP
    assert s.openwa_url == "http://openwa:2785"
    assert s.tg_bot_username == "instinct_telegram_bot"
    assert s.tg_ignore_patterns == ["^⏳", "a{1,3}"]
    assert s.tg_forward_edits is True
    assert s.trigger_prefix == ""
    assert s.reply_prefix == "🤖 "
    assert s.http_port == 8080


def test_secrets_masked_in_repr():
    s = make_settings(tg_session="SUPER-SECRET-SESSION", tg_api_hash="HASH-VALUE-XYZ")
    text = repr(s) + str(s)
    for secret in ("SUPER-SECRET-SESSION", "s3cret-token-value", "HASH-VALUE-XYZ", "owa_k1_"):
        assert secret not in text


def test_invalid_regex_rejected():
    with pytest.raises(Exception, match="invalid regex"):
        make_settings(tg_ignore_patterns="(")


def test_default_group_override():
    s = make_settings(wa_group_ids=f"{GROUP},x@g.us", wa_default_group_id="x@g.us")
    assert s.default_group_id == "x@g.us"


def test_login_settings_need_only_telegram(monkeypatch):
    monkeypatch.setenv("KREE_TG_API_ID", "1")
    monkeypatch.setenv("KREE_TG_API_HASH", "h")
    s = load(LoginSettings)
    assert s.tg_phone is None


def test_proxy_is_secret():
    s = make_settings(tg_proxy="socks5://u:PROXYPASS@h:1080")
    assert "PROXYPASS" not in repr(s)
    assert s.ignore_regexes is s.ignore_regexes  # compiled once


def test_ignore_pattern_character_class(monkeypatch):
    s = make_settings(tg_ignore_patterns="[⏳⌛]")
    assert s.tg_ignore_patterns == ["[⏳⌛]"]


def test_default_group_must_be_allowed():
    with pytest.raises(Exception, match="KREE_WA_DEFAULT_GROUP_ID"):
        make_settings(wa_default_group_id="stranger@g.us")


_REQUIRED_ENV = {
    "KREE_OPENWA_URL": "http://openwa:2785",
    "KREE_OPENWA_INSTANCE_ID": "sess",
    "KREE_OPENWA_API_KEY": "key",
    "KREE_WA_GROUP_IDS": GROUP,
    "KREE_TG_API_ID": "1",
    "KREE_TG_API_HASH": "hash",
    "KREE_TG_SESSION": "session-string",
    "KREE_TG_BOT_USERNAME": "bot",
}


def _set_required_env(monkeypatch):
    for key, value in _REQUIRED_ENV.items():
        monkeypatch.setenv(key, value)


def test_trigger_prefix_defaults_empty():
    s = Settings(
        openwa_url="http://openwa:2785",
        openwa_instance_id="sess",
        openwa_api_key="key",
        wa_group_ids=GROUP,
        tg_api_id=1,
        tg_api_hash="hash",
        tg_session="session-string",
        tg_bot_username="bot",
    )
    assert s.trigger_prefix == ""


def test_media_max_bytes_default_and_env(monkeypatch):
    _set_required_env(monkeypatch)
    assert load(Settings).media_max_bytes == 16777216
    monkeypatch.setenv("KREE_MEDIA_MAX_BYTES", "1000")
    assert load(Settings).media_max_bytes == 1000
    monkeypatch.setenv("KREE_MEDIA_MAX_BYTES", "0")
    with pytest.raises(ConfigError, match="KREE_MEDIA_MAX_BYTES"):
        load(Settings)
