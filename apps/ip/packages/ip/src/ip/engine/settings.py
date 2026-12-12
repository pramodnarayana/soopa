"""Strongly-typed Pydantic Settings for the Integration Platform (IP) Engine & Workers."""

from __future__ import annotations

from functools import lru_cache

from pubsub.config import PlatformPubSubSettings
from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import SettingsConfigDict
from seedwork.infra.config import CleanBaseSettings, load_settings_safely


class IpEngineSettings(CleanBaseSettings):
    """Unified configuration for IP Engine API, Orchestrator, Delivery, and Jobs workers.

    Reads strictly from environment variables / resolved repo env file in compliance with
    Shopify-style single-image deployment and IaC URL injection standards.
    """

    model_config = SettingsConfigDict(
        extra="ignore",
        populate_by_name=True,
    )

    # Database
    global_database_url: str = Field(
        default="",
        validation_alias="DATABASE_URL",
    )
    db_pool_size: int = Field(default=10, validation_alias="IP_DB_POOL_SIZE")
    db_max_overflow: int = Field(default=20, validation_alias="IP_DB_MAX_OVERFLOW")

    # Pub/Sub Transport Policy
    pubsub: PlatformPubSubSettings = Field(default_factory=PlatformPubSubSettings)

    # AWS & LocalStack transport
    aws_region: str = Field(default="us-east-1", validation_alias="AWS_DEFAULT_REGION")
    aws_endpoint_url: str | None = Field(default=None, validation_alias="AWS_ENDPOINT_URL")
    aws_access_key_id: str | None = Field(default=None, validation_alias="AWS_ACCESS_KEY_ID")
    aws_secret_access_key: SecretStr | None = Field(
        default=None, validation_alias="AWS_SECRET_ACCESS_KEY"
    )

    # Two-Lane Priority SQS Queue URLs & SNS Topic ARNs (IaC Injected)
    ip_orchestrator_realtime_queue_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "SQS_IP_ORCHESTRATOR_REALTIME_QUEUE_URL",
            "IP_ORCHESTRATOR_REALTIME_QUEUE_URL",
        ),
    )
    ip_orchestrator_bulk_queue_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "SQS_IP_ORCHESTRATOR_BULK_QUEUE_URL",
            "IP_ORCHESTRATOR_BULK_QUEUE_URL",
        ),
    )
    ip_delivery_realtime_queue_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "SQS_IP_DELIVERY_REALTIME_QUEUE_URL",
            "IP_DELIVERY_REALTIME_QUEUE_URL",
        ),
    )
    ip_delivery_bulk_queue_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "SQS_IP_DELIVERY_BULK_QUEUE_URL",
            "IP_DELIVERY_BULK_QUEUE_URL",
        ),
    )
    ip_control_plane_jobs_queue_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "SQS_IP_CONTROL_PLANE_JOBS_QUEUE_URL",
            "IP_CONTROL_PLANE_JOBS_QUEUE_URL",
        ),
    )
    ip_data_plane_jobs_queue_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "SQS_IP_DATA_PLANE_JOBS_QUEUE_URL",
            "IP_DATA_PLANE_JOBS_QUEUE_URL",
        ),
    )
    ip_events_topic_arn: str = Field(
        default="",
        validation_alias=AliasChoices(
            "SNS_IP_EVENTS_TOPIC_ARN",
            "IP_EVENTS_TOPIC_ARN",
        ),
    )
    notification_queue_url: str = Field(
        default="",
        validation_alias=AliasChoices(
            "SQS_NOTIFICATION_QUEUE_URL",
            "NOTIFICATION_QUEUE_URL",
        ),
    )

    # Worker Concurrency & SQS Polling
    orchestrator_realtime_max_messages: int = Field(
        default=10,
        validation_alias="IP_ORCHESTRATOR_REALTIME_MAX_MESSAGES",
    )
    orchestrator_bulk_max_messages: int = Field(
        default=5,
        validation_alias="IP_ORCHESTRATOR_BULK_MAX_MESSAGES",
    )
    orchestrator_chunk_concurrency: int = Field(
        default=20,
        validation_alias="IP_ORCHESTRATOR_CHUNK_CONCURRENCY",
    )
    delivery_realtime_max_messages: int = Field(
        default=10,
        validation_alias="IP_DELIVERY_REALTIME_MAX_MESSAGES",
    )
    delivery_bulk_max_messages: int = Field(
        default=5,
        validation_alias="IP_DELIVERY_BULK_MAX_MESSAGES",
    )
    delivery_chunk_concurrency: int = Field(
        default=10,
        validation_alias="IP_DELIVERY_CHUNK_CONCURRENCY",
    )
    sqs_visibility_timeout_sec: int = Field(
        default=60,
        validation_alias="IP_SQS_VISIBILITY_TIMEOUT_SEC",
    )
    sqs_wait_time_seconds: int = Field(
        default=20,
        validation_alias="IP_SQS_WAIT_TIME_SECONDS",
    )

    # Outbox Relay, Sweeper, & Retention
    outbox_batch_size: int = Field(
        default=200,
        validation_alias="IP_OUTBOX_BATCH_SIZE",
    )
    outbox_lock_lease_ms: int = Field(
        default=30000,
        validation_alias="IP_OUTBOX_LOCK_LEASE_MS",
    )
    outbox_poll_interval_sec: float = Field(
        default=0.25,
        gt=0,
        validation_alias="IP_OUTBOX_POLL_INTERVAL_SEC",
    )
    outbox_max_idle_poll_sec: float = Field(
        default=1.0,
        gt=0,
        validation_alias="IP_OUTBOX_MAX_IDLE_POLL_SEC",
    )
    outbox_sweeper_cron: str = Field(
        default="*/1 * * * *",
        validation_alias="IP_OUTBOX_SWEEPER_CRON",
    )
    outbox_retention_cron: str = Field(
        default="0 * * * *",
        validation_alias="IP_OUTBOX_RETENTION_CRON",
    )
    outbox_retention_hours: int = Field(
        default=168,
        validation_alias="IP_OUTBOX_RETENTION_HOURS",
    )
    trace_retention_cron: str = Field(
        default="30 2 * * *",
        validation_alias="IP_TRACE_RETENTION_CRON",
    )
    trace_retention_days: int = Field(
        default=30,
        validation_alias="IP_TRACE_RETENTION_DAYS",
    )
    stitch_tick_interval_sec: float = Field(
        default=2.0,
        validation_alias="IP_STITCH_TICK_INTERVAL_SEC",
    )
    scheduled_sync_poll_interval_sec: float = Field(
        default=10.0,
        gt=0,
        validation_alias="IP_SCHEDULED_SYNC_POLL_INTERVAL_SEC",
    )
    sync_run_pending_timeout_sec: int = Field(
        default=300,
        gt=0,
        validation_alias="IP_SYNC_RUN_PENDING_TIMEOUT_SEC",
    )
    sync_run_stale_timeout_sec: int = Field(
        default=900,
        gt=0,
        validation_alias="IP_SYNC_RUN_STALE_TIMEOUT_SEC",
    )
    max_delivery_attempts: int = Field(
        default=5,
        validation_alias="IP_MAX_DELIVERY_ATTEMPTS",
    )
    max_causation_depth: int = Field(
        default=3,
        validation_alias="IP_MAX_CAUSATION_DEPTH",
    )
    allow_private_ips: bool = Field(
        default=False,
        validation_alias=AliasChoices(
            "ALLOW_PRIVATE_IPS",
            "IP_ALLOW_PRIVATE_IPS",
            "EDI_ALLOW_PRIVATE_IPS",
        ),
    )

    # Queue-Free Control Plane -> Data Plane Dynamic Watch
    config_watch_base_url: str = Field(
        default="",
        validation_alias=AliasChoices("IP_CONFIG_WATCH_BASE_URL", "CONFIG_WATCH_BASE_URL"),
    )
    config_sync_internal_token: str = Field(
        default="",
        validation_alias="CONFIG_SYNC_INTERNAL_TOKEN",
    )
    config_watch_lkg_dir: str = Field(
        default="",
        validation_alias="IP_CONFIG_WATCH_LKG_DIR",
    )
    config_watch_tenant_discovery_sec: float = Field(
        default=30.0,
        validation_alias="IP_CONFIG_WATCH_TENANT_DISCOVERY_SEC",
    )

    @property
    def pubsub_transport(self) -> str | None:
        return self.pubsub.transport

    @model_validator(mode="after")
    def validate_pubsub_transport_uris(self) -> IpEngineSettings:
        self.pubsub.validate_uris(
            {
                "SQS_IP_ORCHESTRATOR_REALTIME_QUEUE_URL": self.ip_orchestrator_realtime_queue_url,
                "SQS_IP_ORCHESTRATOR_BULK_QUEUE_URL": self.ip_orchestrator_bulk_queue_url,
                "SQS_IP_DELIVERY_REALTIME_QUEUE_URL": self.ip_delivery_realtime_queue_url,
                "SQS_IP_DELIVERY_BULK_QUEUE_URL": self.ip_delivery_bulk_queue_url,
                "SQS_IP_CONTROL_PLANE_JOBS_QUEUE_URL": self.ip_control_plane_jobs_queue_url,
                "SQS_IP_DATA_PLANE_JOBS_QUEUE_URL": self.ip_data_plane_jobs_queue_url,
                "SNS_IP_EVENTS_TOPIC_ARN": self.ip_events_topic_arn,
                "SQS_NOTIFICATION_QUEUE_URL": self.notification_queue_url,
            }
        )
        self.aws_endpoint_url = self.pubsub.effective_aws_endpoint_url(self.aws_endpoint_url)
        return self

    @model_validator(mode="after")
    def validate_outbox_polling_bounds(self) -> IpEngineSettings:
        if self.outbox_max_idle_poll_sec < self.outbox_poll_interval_sec:
            raise ValueError(
                "IP_OUTBOX_MAX_IDLE_POLL_SEC must be greater than or equal to "
                "IP_OUTBOX_POLL_INTERVAL_SEC"
            )
        return self


@lru_cache(maxsize=1)
def get_ip_engine_settings() -> IpEngineSettings:
    """Returns a cached singleton of IpEngineSettings."""
    return load_settings_safely(IpEngineSettings)


__all__ = ["IpEngineSettings", "get_ip_engine_settings"]
