import pytest

from kree.telegram.client import TelegramStartupError, build_client, parse_proxy


@pytest.mark.parametrize("bad", ["garbage", "1AAAA"])
def test_invalid_session_is_friendly(bad):
    with pytest.raises(TelegramStartupError, match="not a valid"):
        build_client(1, "h", bad, None)


def test_client_options():
    c = build_client(1, "h", None, None)
    assert c.flood_sleep_threshold == 0
    assert c._sequential_updates is True


def test_parse_proxy():
    assert parse_proxy("socks5://u:p%40ss@h:1080") == {
        "proxy_type": "socks5",
        "addr": "h",
        "port": 1080,
        "username": "u",
        "password": "p@ss",
        "rdns": True,
    }
    with pytest.raises(ValueError):
        parse_proxy("ftp://h:1")
