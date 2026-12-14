"""Environment-only configuration (prefix ``KREE_``). No config files are read."""

from __future__ import annotations

import json
import re
from functools import cached_property
from typing import Annotated

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_ENV_PREFIX = "KREE_"

CsvList = Annotated[list[str], NoDecode]


def _split_list(value: object) -> list[str]:
    """Accept a JSON array or a comma-separated string; drop empty items."""
    if value is None:
        return []
    if isinstance(value, list):
        items = value
    else:
        raw = str(value).strip()
        if not raw:
            return []
        items = raw.split(",")
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = None  # e.g. a regex character class such as "[⏳⌛]"
            if isinstance(parsed, list):
                items = parsed
    return [str(i).strip() for i in items if str(i).strip()]


class ConfigError(Exception):
    """Raised with one message that lists every missing/invalid env var."""


class _Base(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=_ENV_PREFIX,
        env_file=None,
        case_sensitive=False,
        extra="ignore",
    )

    tg_api_id: int
    tg_api_hash: SecretStr
    tg_proxy: SecretStr | None = None
    log_level: str = "INFO"

    @field_validator("tg_proxy", mode="before")
    @classmethod
    def _empty_to_none(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("log_level")
    @classmethod
    def _upper_level(cls, v: str) -> str:
        level = v.strip().upper()
        if level not in {"TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"unknown log level {v!r}")
        return level


class LoginSettings(_Base):
    """Settings for the one-off ``login`` command."""

    tg_phone: str | None = None
    tg_2fa_password: SecretStr | None = None


class Settings(_Base):
    """Settings for ``run``."""

    # OpenWA
    openwa_url: str
    openwa_instance_id: str
    openwa_api_key: SecretStr
    webhook_secret: SecretStr | None = None
    webhook_path: str = "/webhook/openwa"

    # WhatsApp
    wa_group_ids: CsvList = Field(min_length=1)
    wa_default_group_id: str | None = None
    wa_allowed_senders: CsvList = Field(default_factory=list)
    trigger_prefix: str = ""
    reply_prefix: str = "🤖 "
    wa_max_chars: int = Field(default=4000, ge=100)
    media_max_bytes: int = Field(default=16 * 1024 * 1024, ge=1)

    # Telegram
    tg_session: SecretStr
    tg_bot_username: str
    tg_forward_edits: bool = False
    tg_ignore_patterns: CsvList = Field(default_factory=list)

    # Runtime
    http_port: int = Field(default=8080, ge=1, le=65535)

    @field_validator("wa_group_ids", "wa_allowed_senders", "tg_ignore_patterns", mode="before")
    @classmethod
    def _parse_list(cls, v: object) -> list[str]:
        return _split_list(v)

    @field_validator("tg_ignore_patterns")
    @classmethod
    def _check_regex(cls, v: list[str]) -> list[str]:
        for pattern in v:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"invalid regex {pattern!r}: {exc}") from exc
        return v

    @field_validator("tg_bot_username")
    @classmethod
    def _strip_at(cls, v: str) -> str:
        v = v.strip().lstrip("@")
        if not v:
            raise ValueError("must not be empty")
        return v

    @field_validator("openwa_url")
    @classmethod
    def _check_url(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if not v.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return v

    @field_validator("webhook_path")
    @classmethod
    def _check_path(cls, v: str) -> str:
        v = v.strip()
        if not v.startswith("/"):
            raise ValueError("must start with '/'")
        return v

    @field_validator("webhook_secret", "wa_default_group_id", mode="before")
    @classmethod
    def _blank_to_none(cls, v: object) -> object:
        return None if isinstance(v, str) and not v.strip() else v

    @model_validator(mode="after")
    def _check_session(self) -> Settings:
        if not self.tg_session.get_secret_value().strip():
            raise ValueError("KREE_TG_SESSION must not be empty")
        if self.wa_default_group_id and self.wa_default_group_id not in self.wa_group_ids:
            raise ValueError("KREE_WA_DEFAULT_GROUP_ID must be one of KREE_WA_GROUP_IDS")
        return self

    @property
    def default_group_id(self) -> str:
        return self.wa_default_group_id or self.wa_group_ids[0]

    @cached_property
    def ignore_regexes(self) -> list[re.Pattern[str]]:
        return [re.compile(p) for p in self.tg_ignore_patterns]


def _format_error(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors():
        loc = err.get("loc") or ()
        name = f"{_ENV_PREFIX}{loc[0]}".upper() if loc else "(settings)"
        msg = "is required" if err.get("type") == "missing" else err.get("msg", "invalid")
        lines.append(f"  - {name}: {msg}")
    return "invalid configuration:\n" + "\n".join(lines)


def load[T: BaseSettings](cls: type[T]) -> T:
    """Build settings from the environment or raise one ConfigError listing every problem."""
    try:
        return cls()
    except ValidationError as exc:
        raise ConfigError(_format_error(exc)) from None
