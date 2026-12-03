"""Application configuration read from environment variables and secret files."""

import os
from pathlib import Path
from typing import Any

from pydantic import SecretStr, field_validator
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from app.core.crypto import KEYGEN_CMD, MIN_SECRET_KEY_LENGTH

# Secret fields that also accept `<ENV_NAME>_FILE` (e.g. Docker secrets).
SECRET_FIELDS: tuple[str, ...] = ("bg_secret_key",)


class _SecretFiles(PydanticBaseSettingsSource):
    """Read each configured secret from `<NAME>_FILE` when set."""

    def get_field_value(
        self, field: FieldInfo, field_name: str
    ) -> tuple[Any, str, bool]:
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for field in SECRET_FIELDS:
            name = field.upper()
            path = os.environ.get(f"{name}_FILE")
            if not path:
                continue
            if os.environ.get(name):
                raise ValueError(f"Set {name} or {name}_FILE, not both")
            try:
                secret = Path(path).read_text().strip()
            except OSError as error:
                raise ValueError(f"Cannot read {name}_FILE: {error.strerror}") from None
            if not secret:
                raise ValueError(f"{name}_FILE is empty: {path}")
            values[field] = secret
        return values


class Settings(BaseSettings):
    # `model_config`, not a nested `class Config`: the class-based form is
    # deprecated in pydantic v2 and removed in v3, so it would turn the next
    # pydantic bump into a hard failure at import time — which is app startup,
    # before any handler runs. Behaviour is unchanged (tests/test_config.py
    # pins the env_file, the case-insensitive `TZ` match and `extra=ignore`).
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    tz: str = "UTC"
    bg_secret_key: SecretStr | None = None
    bg_push_test_url: str | None = None

    @field_validator(*SECRET_FIELDS, mode="before")
    @classmethod
    def _strip_secret(cls, value: object) -> object:
        if isinstance(value, SecretStr):
            stripped = value.get_secret_value().strip()
            return SecretStr(stripped) if stripped else None
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("bg_secret_key")
    @classmethod
    def _check_secret_key_length(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                f"BG_SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters. "
                f"Generate a key with: {KEYGEN_CMD}"
            )
        return value

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (
            init_settings,
            env_settings,
            _SecretFiles(settings_cls),
            dotenv_settings,
        )


settings = Settings()
