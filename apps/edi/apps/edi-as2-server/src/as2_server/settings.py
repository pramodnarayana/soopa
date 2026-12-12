from __future__ import annotations

import typing
from functools import lru_cache

from edi.config.models import (
    CommonSettings,
    EdiAwsSettings,
    EdiDataPlaneSqsSettings,
)
from identity import PlatformIdentitySettings
from pydantic import Field, model_validator
from secret_store import PlatformSecretStoreSettings
from seedwork.infra.config import load_settings_safely
from storage import PlatformStorageSettings


class As2ServerSettings(CommonSettings):
    identity: PlatformIdentitySettings = Field(
        default_factory=lambda: typing.cast(PlatformIdentitySettings, {})
    )
    secrets: PlatformSecretStoreSettings = Field(
        default_factory=lambda: typing.cast(PlatformSecretStoreSettings, {})
    )
    storage: PlatformStorageSettings = Field(
        default_factory=lambda: typing.cast(PlatformStorageSettings, {})
    )
    aws: EdiAwsSettings = Field(default_factory=lambda: typing.cast(EdiAwsSettings, {}))
    sqs: EdiDataPlaneSqsSettings = Field(
        default_factory=lambda: typing.cast(EdiDataPlaneSqsSettings, {})
    )
    as2_base_domain: str = Field(
        default="as2.localhost",
        validation_alias="AS2_BASE_DOMAIN",
        description="Wildcard base domain for Host-routed tenant AS2 ingress (e.g., as2.soopa.io)",
    )

    @model_validator(mode="after")
    def _enforce_non_dev_as2_base_domain(self) -> As2ServerSettings:
        if self.env != "development":
            normalized = self.as2_base_domain.strip().lower()
            if "://" in normalized:
                normalized = normalized.split("://", 1)[1]
            normalized = normalized.split("/", 1)[0].split(":", 1)[0].rstrip(".")
            if normalized == "localhost" or normalized.endswith(".localhost"):
                raise ValueError(
                    "AS2_BASE_DOMAIN cannot be a localhost domain outside development."
                )
        return self


@lru_cache
def get_settings() -> As2ServerSettings:
    return load_settings_safely(As2ServerSettings)
