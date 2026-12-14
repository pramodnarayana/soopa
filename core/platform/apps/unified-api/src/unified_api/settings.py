from __future__ import annotations

from functools import lru_cache
from typing import Literal, cast

from identity import PlatformIdentitySettings
from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import SettingsConfigDict
from secret_store import PlatformSecretStoreSettings
from seedwork.infra.config import CleanBaseSettings, load_settings_safely, normalize_env_alias
from seedwork.infra.config_models import (
    PlatformDatabaseSettings,
    PlatformOtelSettings,
)
from storage import PlatformStorageSettings


class ApiSettings(CleanBaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    env: Literal["development", "staging", "production"] = Field(
        validation_alias=AliasChoices("ENV", "ENVIRONMENT"), default="development"
    )

    @field_validator("env", mode="before")
    @classmethod
    def _normalize_env_alias(cls, value: object) -> object:
        return normalize_env_alias(value)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        validation_alias="LOG_LEVEL", default="INFO"
    )
    database: PlatformDatabaseSettings = Field(default_factory=PlatformDatabaseSettings)
    otel: PlatformOtelSettings = Field(default_factory=lambda: cast(PlatformOtelSettings, {}))
    identity: PlatformIdentitySettings = Field(
        default_factory=lambda: cast(PlatformIdentitySettings, {})
    )
    secrets: PlatformSecretStoreSettings = Field(default_factory=PlatformSecretStoreSettings)
    storage: PlatformStorageSettings = Field(default_factory=PlatformStorageSettings)
    cors_allowed_origins: list[str] = Field(validation_alias="CORS_ALLOWED_ORIGINS")
    enabled_apps: str = Field(
        default="*",
        validation_alias="ENABLED_APPS",
        description="Comma-separated enabled bounded-context API modules, or '*'/'all' for all installed plugins",
    )
    config_sync_internal_token: str = Field(
        default="",
        validation_alias="CONFIG_SYNC_INTERNAL_TOKEN",
        description="Shared Bearer token authenticating Data Plane Dynamic Watch connections",
    )


@lru_cache
def get_settings() -> ApiSettings:
    return load_settings_safely(ApiSettings)
