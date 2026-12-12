from __future__ import annotations

from functools import lru_cache
from typing import Literal, cast

from identity import PlatformIdentitySettings
from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import SettingsConfigDict
from secret_store import PlatformSecretStoreSettings
from seedwork.infra.config import CleanBaseSettings, load_settings_safely
from seedwork.infra.config_models import (
    PlatformDatabaseSettings,
    PlatformOtelSettings,
)
from storage import PlatformStorageSettings

_ENV_ALIAS_MAP: dict[str, str] = {
    "dev": "development",
    "local": "development",
    "test": "development",
    "stage": "staging",
    "prod": "production",
}


def normalize_env_alias(value: object) -> object:
    """Normalizes shorthand environment names (`dev`, `stage`, `prod`) into canonical values."""
    if not isinstance(value, str):
        return value
    normalized = value.strip().lower()
    return _ENV_ALIAS_MAP.get(normalized, normalized)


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
    allow_private_ips: bool = Field(
        validation_alias="EDI_ALLOW_PRIVATE_IPS",
        default=False,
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
        default="edi,ip",
        validation_alias="ENABLED_APPS",
        description="Comma-separated list of enabled bounded-context API modules (e.g. 'edi,ip', 'ip', 'edi')",
    )
    as2_base_domain: str = Field(
        default="as2.localhost",
        validation_alias="AS2_BASE_DOMAIN",
        description="Wildcard base domain for Host-routed tenant AS2 ingress (e.g., as2.soopa.io)",
    )
    as2_local_http_port: int = Field(
        default=8001,
        validation_alias="AS2_LOCAL_HTTP_PORT",
        gt=0,
        le=65535,
        description="HTTP port appended to generated AS2 URLs when AS2_BASE_DOMAIN is *.localhost",
    )
    config_sync_internal_token: str = Field(
        default="",
        validation_alias="CONFIG_SYNC_INTERNAL_TOKEN",
        description="Shared Bearer token authenticating Data Plane Dynamic Watch connections",
    )

    @model_validator(mode="after")
    def _enforce_non_dev_as2_guardrails(self) -> ApiSettings:
        if self.env != "development":
            normalized = self.as2_base_domain.strip().lower()
            if "://" in normalized:
                normalized = normalized.split("://", 1)[1]
            normalized = normalized.split("/", 1)[0].split(":", 1)[0].rstrip(".")
            if normalized == "localhost" or normalized.endswith(".localhost"):
                raise ValueError(
                    "AS2_BASE_DOMAIN cannot be a localhost domain outside development."
                )
            if self.allow_private_ips:
                raise ValueError("EDI_ALLOW_PRIVATE_IPS cannot be enabled outside development.")
        return self


@lru_cache
def get_settings() -> ApiSettings:
    return load_settings_safely(ApiSettings)
