"""SQLAlchemy ORM models for the Integration Platform Control Plane (global_db, schema 'ip')."""

from __future__ import annotations

from datetime import datetime

from ip.engine.adapters.outbound.database.models.base import IpGlobalBase
from ip.engine.domain.webhook.enums import PayloadSemantic, VerificationStrategy
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.models.common import OutboxMixin


class ConnectionRecord(IpGlobalBase):
    """Database record representation of the ip.connections table."""

    __tablename__ = "connections"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_ip_connections_id_tenant"),
        CheckConstraint(
            "NOT (auth_type = 'NO_AUTH' AND status = 'PENDING_AUTH')",
            name="ck_ip_connections_no_auth_not_pending",
        ),
        Index(
            "uq_tenant_active_fingerprint",
            "tenant_id",
            "connection_fingerprint",
            unique=True,
            postgresql_where=text("status != 'DEACTIVATED'"),
        ),
        Index("ix_ip_connections_tenant_id", "tenant_id"),
        {"schema": "ip"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    app_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    auth_type: Mapped[str] = mapped_column(String(32), nullable=False)
    public_config: Mapped[JsonDict] = mapped_column(JSONB, nullable=False, default=dict)
    encrypted_credentials: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    key_encryption_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    connection_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING_AUTH")
    token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_refreshed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConnectionEntityRecord(IpGlobalBase):
    """Database record representation of the ip.connection_entities table."""

    __tablename__ = "connection_entities"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_ip_connection_entities_id_tenant"),
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "stream_name",
            name="uq_ip_connection_entities_tenant_conn_stream",
        ),
        Index("idx_ip_connection_entities_conn", "tenant_id", "connection_id"),
        Index(
            "idx_ip_connection_entities_due_schedule",
            "schedule",
            postgresql_where=text("is_enabled = true AND schedule != 'manual'"),
        ),
        {"schema": "ip"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey(
            "ip.connections.id",
            name="fk_ip_connection_entities_connection_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    sync_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="INCREMENTAL", server_default="INCREMENTAL"
    )
    schedule: Mapped[str] = mapped_column(
        String(32), nullable=False, default="manual", server_default="manual"
    )
    sync_from: Mapped[str] = mapped_column(
        String(32), nullable=False, default="all", server_default="all"
    )
    sync_from_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    canonical_entity_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    primary_key: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    fields_schema: Mapped[list[JsonDict]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    cursor_field: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class StitchRecord(IpGlobalBase):
    """Database record representation of the ip.stitches table (strictly tenant-owned)."""

    __tablename__ = "stitches"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_ip_stitches_id_tenant"),
        CheckConstraint(
            "status IN ('DRAFT', 'ACTIVE', 'PAUSED')",
            name="ck_ip_stitches_status",
        ),
        CheckConstraint(
            "NOT (source_connection_entity_id IS NOT NULL AND source_canonical_type IS NOT NULL)",
            name="ck_ip_stitches_single_source_mode",
        ),
        ForeignKeyConstraint(
            ["source_connection_entity_id", "tenant_id"],
            ["ip.connection_entities.id", "ip.connection_entities.tenant_id"],
            name="fk_ip_stitches_source_connection_entity",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_ip_stitches_tenant_event",
            "tenant_id",
            "canonical_event_type",
        ),
        Index("ix_ip_stitches_tenant_blueprint", "tenant_id", "blueprint_id"),
        Index("ix_ip_stitches_tenant_status", "tenant_id", "status"),
        {"schema": "ip"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    blueprint_id: Mapped[str] = mapped_column(String(128), nullable=False)
    blueprint_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    canonical_event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="DRAFT", server_default="DRAFT"
    )
    name: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default=text("''")
    )
    description: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    source_connection_entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_canonical_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    mapping_spec_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("ip.mapping_specs.id", ondelete="SET NULL"),
        nullable=True,
    )
    condition: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    config: Mapped[JsonDict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    event_routes: Mapped[list[JsonDict]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    idempotency_key_field: Mapped[str] = mapped_column(
        String(128), nullable=False, default="", server_default=text("''")
    )
    concurrency_key_field: Mapped[str] = mapped_column(
        String(128), nullable=False, default="", server_default=text("''")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    bindings: Mapped[list[StitchConnectionBindingRecord]] = relationship(
        "StitchConnectionBindingRecord",
        back_populates="stitch",
        cascade="all, delete-orphan",
        order_by="(StitchConnectionBindingRecord.slot_key, StitchConnectionBindingRecord.position)",
    )


class StitchConnectionBindingRecord(IpGlobalBase):
    """Normalized child table binding Blueprint slots to tenant Connections with composite FK RESTRICT."""

    __tablename__ = "stitch_connection_bindings"
    __table_args__ = (
        CheckConstraint("position >= 0", name="ck_ip_stitch_bindings_position_non_negative"),
        UniqueConstraint(
            "stitch_id",
            "tenant_id",
            "slot_key",
            "position",
            name="uq_ip_stitch_bindings_slot_position",
        ),
        ForeignKeyConstraint(
            ["stitch_id", "tenant_id"],
            ["ip.stitches.id", "ip.stitches.tenant_id"],
            name="fk_ip_stitch_bindings_stitch",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["connection_id", "tenant_id"],
            ["ip.connections.id", "ip.connections.tenant_id"],
            name="fk_ip_stitch_bindings_connection",
            ondelete="RESTRICT",
        ),
        Index("ix_ip_stitch_bindings_tenant_conn", "tenant_id", "connection_id"),
        {"schema": "ip"},
    )

    stitch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    slot_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    connection_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    stitch: Mapped[StitchRecord] = relationship("StitchRecord", back_populates="bindings")


class MappingSpecRecord(IpGlobalBase):
    """Database record representation of the ip.mapping_specs table."""

    __tablename__ = "mapping_specs"
    __table_args__ = (
        UniqueConstraint("id", "tenant_id", name="uq_ip_mapping_specs_id_tenant"),
        UniqueConstraint(
            "tenant_id",
            "source_type",
            "target_connection_id",
            "target_entity_name",
            name="uq_ip_mapping_specs_tenant_target",
        ),
        Index("idx_ip_mapping_specs_lookup", "tenant_id", "source_type", "target_connection_id"),
        {"schema": "ip"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=text("''")
    )
    source_type: Mapped[str] = mapped_column(String(128), nullable=False)
    target_connection_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("ip.connections.id", ondelete="RESTRICT"),
        nullable=False,
    )
    target_entity_name: Mapped[str] = mapped_column(String(128), nullable=False)
    rules: Mapped[list[JsonDict]] = mapped_column(
        JSONB,
        nullable=False,
        default=list,
        server_default=text("'[]'::jsonb"),
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class IpOutboxRecord(IpGlobalBase, OutboxMixin):
    """Control Plane transactional Outbox table in global_db (ip.outbox)."""

    __tablename__ = "outbox"
    ID_PREFIX = "ip_obx"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: generate_id(IpOutboxRecord.ID_PREFIX),
    )
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)

    __table_args__ = (
        Index("ix_ip_outbox_tenant_id", "tenant_id"),
        Index(
            "ix_ip_outbox_pending",
            "status",
            "lane",
            "created_at",
            postgresql_where=text("status = 'PENDING'"),
        ),
        {"schema": "ip"},
    )


class WebhookEndpointRecord(IpGlobalBase):
    """Database record representation of the ip.webhook_endpoints table."""

    __tablename__ = "webhook_endpoints"
    __table_args__ = (
        UniqueConstraint("tenant_id", "endpoint_slug", name="uq_tenant_endpoint_slug"),
        Index(
            "idx_webhook_slug_lookup",
            "tenant_id",
            "endpoint_slug",
            postgresql_where=text("is_active = TRUE"),
        ),
        Index("ix_ip_webhook_endpoints_tenant_id", "tenant_id"),
        {"schema": "ip"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    endpoint_slug: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    verification_strategy: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=VerificationStrategy.SHARED_HEADER_SECRET.value,
    )
    primary_secret_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    secondary_secret_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    secret_rotated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    bound_connection_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("ip.connections.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    routes: Mapped[list[WebhookEventRouteRecord]] = relationship(
        back_populates="endpoint",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="WebhookEventRouteRecord.priority.asc()",
    )


class WebhookEventRouteRecord(IpGlobalBase):
    """Database record representation of the ip.webhook_event_routes table."""

    __tablename__ = "webhook_event_routes"
    __table_args__ = (
        UniqueConstraint("endpoint_id", "event_pattern", name="uq_endpoint_event_pattern"),
        Index(
            "idx_event_route_lookup",
            "endpoint_id",
            "priority",
            postgresql_where=text("is_active = TRUE"),
        ),
        {"schema": "ip"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    endpoint_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("ip.webhook_endpoints.id", ondelete="CASCADE"),
        nullable=False,
    )
    event_pattern: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_semantic: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=PayloadSemantic.DATA.value,
    )
    target_pipeline_or_workflow_id: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    endpoint: Mapped[WebhookEndpointRecord] = relationship(back_populates="routes")


class ConnectionPolicyRecord(IpGlobalBase):
    """Database record representation of the ip.connection_policies table."""

    __tablename__ = "connection_policies"
    __table_args__ = (
        UniqueConstraint("connection_id", name="uq_ip_conn_policies_conn_id"),
        CheckConstraint("max_query_window_days > 0", name="chk_ip_cpol_window_days"),
        CheckConstraint("min_query_window_minutes > 0", name="chk_ip_cpol_min_window_minutes"),
        CheckConstraint("max_entities_per_call > 0", name="chk_ip_cpol_max_entities"),
        CheckConstraint("max_records_per_batch > 0", name="chk_ip_cpol_max_records"),
        CheckConstraint("max_concurrency > 0", name="chk_ip_cpol_concurrency"),
        CheckConstraint("rate_limit_rpm > 0", name="chk_ip_cpol_rpm"),
        Index("idx_ip_conn_policies_lookup", "tenant_id", "connection_id"),
        {"schema": "ip"},
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("ip.connections.id", ondelete="CASCADE"),
        nullable=False,
    )
    max_query_window_days: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    max_query_window_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_query_window_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    max_entities_per_call: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    max_records_per_batch: Mapped[int] = mapped_column(Integer, nullable=False, default=10000)
    supports_wildcard_queries: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    rate_limit_rpm: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    cooldown_seconds_between_calls: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0
    )
    blackout_cron_schedule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    blackout_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    vendor_quirks: Mapped[JsonDict] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


__all__ = [
    "ConnectionEntityRecord",
    "ConnectionPolicyRecord",
    "ConnectionRecord",
    "IpOutboxRecord",
    "MappingSpecRecord",
    "StitchRecord",
    "WebhookEndpointRecord",
    "WebhookEventRouteRecord",
]
