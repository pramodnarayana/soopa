import ipaddress
import typing
from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from pubsub.config import PlatformPubSubSettings
from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import SettingsConfigDict
from seedwork.infra.config import CleanBaseSettings, load_settings_safely, normalize_env_alias
from seedwork.infra.config_models import (
    PlatformAwsSettings,
    PlatformDatabaseSettings,
    PlatformOtelSettings,
)

"""
Shared application settings for all EDI AS2 services.
All settings are loaded from environment variables and validated by Pydantic.
Each service can use the full AppSettings or cherry-pick specific groups.
"""


class EdiAwsSettings(PlatformAwsSettings):
    """
    Extends the base PlatformAwsSettings to include EDI-specific topics.
    """

    sns_topic_arn: str = Field(validation_alias="SNS_PLATFORM_EVENTS_TOPIC_ARN", default="")


class EdiDataPlaneSqsSettings(CleanBaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    orchestrator_queue_url: str = Field(
        validation_alias="SQS_ORCHESTRATOR_QUEUE_URL",
        description="The SQS queue URL for EDI Orchestrator (Transform & Lifecycle)",
    )
    compute_queue_url: str = Field(
        validation_alias="SQS_COMPUTE_QUEUE_URL",
        description="The SQS queue URL for EDI Compute (BOTS)",
    )
    deliver_queue_url: str = Field(
        validation_alias="SQS_DELIVER_QUEUE_URL", description="The SQS queue URL for EDI Deliver"
    )
    deliver_dlq_url: str | None = Field(
        default=None,
        validation_alias="SQS_DELIVER_DLQ_URL",
        description="The SQS queue URL for EDI Deliver DLQ",
    )
    data_plane_jobs_queue_url: str = Field(
        validation_alias="SQS_DATA_PLANE_JOBS_QUEUE_URL",
        description="The SQS queue URL for EDI Data Plane Jobs",
    )

    def pubsub_uris(self) -> dict[str, str | None]:
        return {
            "SQS_ORCHESTRATOR_QUEUE_URL": self.orchestrator_queue_url,
            "SQS_COMPUTE_QUEUE_URL": self.compute_queue_url,
            "SQS_DELIVER_QUEUE_URL": self.deliver_queue_url,
            "SQS_DELIVER_DLQ_URL": self.deliver_dlq_url,
            "SQS_DATA_PLANE_JOBS_QUEUE_URL": self.data_plane_jobs_queue_url,
        }


class EdiControlPlaneSqsSettings(CleanBaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    control_plane_jobs_queue_url: str = Field(
        validation_alias="SQS_CONTROL_PLANE_JOBS_QUEUE_URL",
        description="The SQS queue URL for EDI Control Plane Jobs",
    )
    platform_events_queue_url: str = Field(
        default="db://edi-platform-events.fifo",
        validation_alias="SQS_EDI_PLATFORM_EVENTS_QUEUE_URL",
        description="The Pub/Sub queue URI for EDI consumption of platform lifecycle events",
    )

    def pubsub_uris(self) -> dict[str, str | None]:
        return {
            "SQS_CONTROL_PLANE_JOBS_QUEUE_URL": self.control_plane_jobs_queue_url,
            "SQS_EDI_PLATFORM_EVENTS_QUEUE_URL": self.platform_events_queue_url,
        }


class PublicSettings(CleanBaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    base_url: str = Field(
        validation_alias="PUBLIC_BASE_URL",
        description="The external base URL of the EDI platform",
    )


class CommonSettings(CleanBaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    env: Literal["development", "staging", "production"] = Field(
        validation_alias="ENV", default="development"
    )
    edi_environment: Literal["P", "T", "I"] = Field(
        validation_alias="EDI_ENVIRONMENT",
        description="EDI Environment flag (Production, Test, Information)",
    )
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        validation_alias="LOG_LEVEL", default="INFO"
    )
    allow_private_ips: bool = Field(
        validation_alias="EDI_ALLOW_PRIVATE_IPS",
        default=False,
        description="Allow private IPs in AS2/HTTP delivery (for local docker testing)",
    )
    database: PlatformDatabaseSettings = Field(default_factory=PlatformDatabaseSettings)
    pubsub: PlatformPubSubSettings = Field(default_factory=PlatformPubSubSettings)
    otel: PlatformOtelSettings = Field(
        default_factory=lambda: typing.cast(PlatformOtelSettings, {})
    )
    public: PublicSettings = Field(default_factory=lambda: typing.cast(PublicSettings, {}))

    @property
    def pubsub_transport(self) -> str | None:
        return self.pubsub.transport

    def effective_aws_endpoint_url(self, endpoint_url: str | None) -> str | None:
        return self.pubsub.effective_aws_endpoint_url(endpoint_url)

    @model_validator(mode="after")
    def validate_and_resolve_settings(self) -> "CommonSettings":
        if self.env != "development":
            if self.allow_private_ips:
                raise ValueError("allow_private_ips must be False in non-development environments")

            if "://" not in self.public.base_url:
                raise ValueError("base_url must include a scheme (e.g. https://)")

            parsed = urlparse(self.public.base_url)
            host = parsed.hostname or ""

            if host == "localhost":
                raise ValueError(
                    "base_url must not be a loopback address in non-development environments"
                )

            try:
                ip = ipaddress.ip_address(host)
            except ValueError:
                ip = None

            if ip and (ip.is_loopback or ip.is_unspecified):
                raise ValueError(
                    "base_url must not be a loopback address in non-development environments"
                )

        return self


@lru_cache
def get_worker_settings() -> CommonSettings:
    return load_settings_safely(CommonSettings)


class EdiApiSettings(CleanBaseSettings):
    """HTTP API & self-service AS2 configuration owned by the EDI bounded context."""

    model_config = SettingsConfigDict(extra="ignore")

    env: Literal["development", "staging", "production"] = Field(
        validation_alias=AliasChoices("ENV", "ENVIRONMENT"), default="development"
    )

    @field_validator("env", mode="before")
    @classmethod
    def _normalize_env_alias(cls, value: object) -> object:
        return normalize_env_alias(value)

    allow_private_ips: bool = Field(
        validation_alias="EDI_ALLOW_PRIVATE_IPS",
        default=False,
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

    @model_validator(mode="after")
    def _enforce_non_dev_as2_guardrails(self) -> "EdiApiSettings":
        if self.env != "development":
            candidate = self.as2_base_domain.strip().lower()
            if "://" in candidate or "/" in candidate:
                raise ValueError(
                    "AS2_BASE_DOMAIN must be a bare hostname without scheme or path outside development."
                )
            parsed_url = urlparse(f"http://{candidate}")
            normalized = (parsed_url.hostname or "").rstrip(".")
            if not normalized:
                raise ValueError("AS2_BASE_DOMAIN cannot be empty outside development.")
            if normalized == "localhost" or normalized.endswith(".localhost"):
                raise ValueError(
                    "AS2_BASE_DOMAIN cannot be a localhost domain outside development."
                )
            try:
                parsed_ip = ipaddress.ip_address(normalized)
            except ValueError:
                parsed_ip = None
            if parsed_ip is not None and (
                parsed_ip.is_loopback or parsed_ip.is_unspecified or parsed_ip.is_private
            ):
                raise ValueError(
                    "AS2_BASE_DOMAIN cannot be a loopback, private, or unspecified IP outside development."
                )
            if self.allow_private_ips:
                raise ValueError("EDI_ALLOW_PRIVATE_IPS cannot be enabled outside development.")
        return self


@lru_cache(maxsize=1)
def get_edi_api_settings() -> EdiApiSettings:
    """Returns cached HTTP API settings for the EDI bounded context."""
    return load_settings_safely(EdiApiSettings)
