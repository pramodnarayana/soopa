"""SQLAlchemy ORM models for the Integration Platform Data Plane (tenant shards, public schema)."""

from __future__ import annotations

from datetime import datetime

from ip.engine.adapters.outbound.database.models.base import IpTenantBase
from seedwork.domain.types import JsonDict, JsonPrimitive
from seedwork.utils import generate_id
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from strace.orm import TenantTraceableOrmModel, TraceEventMixin

from database.models.common import OutboxMixin, ProcessedEventMixin


class InboundRecordModel(IpTenantBase, TenantTraceableOrmModel):
    """Database record representation of the inbound_records audit table in tenant shards."""

    __tablename__ = "inbound_records"
    __table_args__ = (
        PrimaryKeyConstraint("id", "received_at"),
        Index("idx_inbound_batch_range", "tenant_id", "batch_id", "batch_seq", "id"),
        Index("idx_inbound_trace", "tenant_id", "trace_id"),
        Index(
            "idx_inbound_orig_trace",
            "tenant_id",
            "original_trace_id",
            postgresql_where=text("original_trace_id IS NOT NULL"),
        ),
        Index("idx_inbound_corr", "tenant_id", "correlation_id"),
        Index("idx_inbound_conn", "tenant_id", "connection_id"),
        Index("idx_inbound_app", "tenant_id", "app_id"),
        Index("idx_inbound_tenant_received_at", "tenant_id", text("received_at DESC")),
        Index(
            "uq_inbound_external_event",
            "tenant_id",
            "connection_id",
            "external_event_id",
            unique=True,
            postgresql_where=text("external_event_id IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    app_id: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    batch_seq: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    causation_depth: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    ingestion_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="PUSH_FULL"
    )
    sync_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    generation_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    external_event_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    request_headers: Mapped[JsonDict] = mapped_column(JSONB, nullable=False, default=dict)
    request_body: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    request_s3_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    request_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_headers: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    response_body: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    response_s3_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ReplicaRecordModel(IpTenantBase, TenantTraceableOrmModel):
    """Database record representation of the replica_records table in tenant shards."""

    __tablename__ = "replica_records"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "stream",
            "record_key",
            name="uq_ip_replica_record_identity",
        ),
        Index("idx_replica_tenant_stream", "tenant_id", "stream"),
        Index("idx_replica_data_hash", "tenant_id", "data_hash"),
        Index("idx_replica_trace", "tenant_id", "trace_id"),
        Index(
            "idx_replica_orig_trace",
            "tenant_id",
            "original_trace_id",
            postgresql_where=text("original_trace_id IS NOT NULL"),
        ),
        Index("idx_replica_corr", "tenant_id", "correlation_id"),
        Index("idx_replica_gen", "tenant_id", "connection_id", "stream", "last_seen_generation"),
        Index(
            "idx_replica_tenant_conn_stream_updated",
            "tenant_id",
            "connection_id",
            "stream",
            text("updated_at DESC"),
        ),
        Index("idx_replica_tenant_updated_at", "tenant_id", text("updated_at DESC")),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream: Mapped[str] = mapped_column(String(128), nullable=False)
    record_key: Mapped[str] = mapped_column(String(64), nullable=False)
    primary_key_values: Mapped[list[JsonPrimitive]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    cursor_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cursor_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    data: Mapped[JsonDict] = mapped_column(JSONB, nullable=False, default=dict)
    data_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    generation_id: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    last_seen_generation: Mapped[int] = mapped_column(BigInteger, nullable=False, default=1)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_inbound_record_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class ReplicaRejectionModel(IpTenantBase, TenantTraceableOrmModel):
    """Database record representation of rejected records at Layer 2."""

    __tablename__ = "replica_rejections"
    __table_args__ = (
        Index("idx_rejection_tenant_conn", "tenant_id", "connection_id", "stream"),
        Index("idx_rejection_trace", "tenant_id", "trace_id"),
        Index("idx_rejection_corr", "tenant_id", "correlation_id"),
        Index("idx_rejection_tenant_created_at", "tenant_id", text("created_at DESC")),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream: Mapped[str] = mapped_column(String(128), nullable=False)
    inbound_record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    record_index: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GlobalEntityMapModel(IpTenantBase, TenantTraceableOrmModel):
    """Database record representation of the global_entity_map table (Cross-System ID Crosswalk)."""

    __tablename__ = "global_entity_map"
    __table_args__ = (
        Index(
            "uq_ip_entity_map_source_dest",
            "tenant_id",
            "entity_domain",
            "source_connection_id",
            "source_entity_id",
            text("COALESCE(dest_connection_id, '')"),
            unique=True,
        ),
        Index(
            "idx_entity_map_dest_lookup",
            "tenant_id",
            "entity_domain",
            "source_entity_id",
            "dest_connection_id",
        ),
        Index("idx_entity_map_canonical", "tenant_id", "canonical_id"),
        Index("idx_entity_map_natural_key", "tenant_id", "entity_domain", "natural_key"),
        Index("idx_entity_map_trace", "tenant_id", "trace_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_domain: Mapped[str] = mapped_column(String(128), nullable=False)
    canonical_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_entity_id: Mapped[str] = mapped_column(String(255), nullable=False)
    dest_connection_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dest_entity_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    natural_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    match_status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="AUTO_MATCHED", server_default="AUTO_MATCHED"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OutboundRecordModel(IpTenantBase, TenantTraceableOrmModel):
    """Database record representation of the outbound_records audit table in tenant shards."""

    __tablename__ = "outbound_records"
    __table_args__ = (
        PrimaryKeyConstraint("id", "sent_at"),
        Index("idx_outbound_trace", "tenant_id", "trace_id"),
        Index(
            "idx_outbound_orig_trace",
            "tenant_id",
            "original_trace_id",
            postgresql_where=text("original_trace_id IS NOT NULL"),
        ),
        Index("idx_outbound_corr", "tenant_id", "correlation_id"),
        Index("idx_outbound_conn", "tenant_id", "connection_id"),
        Index("idx_outbound_app", "tenant_id", "app_id"),
        Index("idx_outbound_status", "tenant_id", "status"),
        Index("idx_outbound_idempotency", "tenant_id", "connection_id", "idempotency_key"),
        Index("idx_outbound_tenant_sent_at", "tenant_id", text("sent_at DESC")),
    )

    id: Mapped[str] = mapped_column(String(64), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    app_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    operation: Mapped[str] = mapped_column(String(32), nullable=False, default="CREATE")
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_record_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    target_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    http_method: Mapped[str] = mapped_column(String(16), nullable=False)
    request_headers: Mapped[JsonDict] = mapped_column(JSONB, nullable=False, default=dict)
    request_body: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    request_s3_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    request_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_headers: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    response_body: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    response_s3_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    conflict_strategy: Mapped[str] = mapped_column(String(32), nullable=False, default="FAIL")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    failure_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    retry_after_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    causation_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    in_flight_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class IpTraceEventModel(IpTenantBase, TraceEventMixin):
    """Database record representation of the ip_trace_events ledger (trace.domain.TraceEvent)."""

    __tablename__ = "ip_trace_events"
    __table_args__ = (
        PrimaryKeyConstraint("id", "created_at"),
        Index("idx_ip_trace_events_trace", "tenant_id", "trace_id", "created_at"),
        Index("idx_ip_trace_events_corr", "tenant_id", "correlation_id"),
        Index("idx_ip_trace_events_type", "tenant_id", "event_type", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)


class NormalizationLedgerModel(IpTenantBase):
    """Database record representation of the append-only normalization_ledger table on tenant shards."""

    __tablename__ = "normalization_ledger"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "replica_record_id",
            "replica_version",
            "normalizer_id",
            "trace_id",
            name="uq_ip_norm_ledger_execution",
        ),
        Index("idx_norm_ledger_replica", "tenant_id", "replica_record_id"),
        Index("idx_norm_ledger_trace", "tenant_id", "trace_id"),
        Index("idx_norm_ledger_tenant_created_at", "tenant_id", text("created_at DESC")),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    replica_record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    replica_version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    normalizer_id: Mapped[str] = mapped_column(String(128), nullable=False)
    produced_canonical_refs: Mapped[list[dict[str, str]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NormalizationRejectionModel(IpTenantBase):
    """Database record representation of the normalization_rejections table on tenant shards."""

    __tablename__ = "normalization_rejections"
    __table_args__ = (
        Index("idx_norm_rej_tenant_replica", "tenant_id", "replica_record_id"),
        Index("idx_norm_rej_trace", "tenant_id", "trace_id"),
        Index("idx_norm_rej_tenant_created_at", "tenant_id", text("created_at DESC")),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    replica_record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream: Mapped[str] = mapped_column(String(128), nullable=False)
    normalizer_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    field_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PendingReferenceModel(IpTenantBase):
    """Database record representation of unresolved late-arriving references."""

    __tablename__ = "pending_references"
    __table_args__ = (
        Index(
            "idx_pending_ref_target",
            "tenant_id",
            "source_connection_id",
            "target_canonical_type",
            "target_source_id",
        ),
        Index("idx_pending_ref_status", "tenant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source_connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_canonical_type: Mapped[str] = mapped_column(String(128), nullable=False)
    target_source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    referencing_canonical_type: Mapped[str] = mapped_column(String(128), nullable=False)
    referencing_source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    referencing_field: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="PENDING")
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IpDataPlaneOutboxRecord(IpTenantBase, OutboxMixin):
    """Data Plane transactional Outbox table in tenant shards (public.ip_outbox)."""

    __tablename__ = "ip_outbox"
    ID_PREFIX = "ip_dp_obx"

    id: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
        default=lambda: generate_id(IpDataPlaneOutboxRecord.ID_PREFIX),
    )
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)

    __table_args__ = (
        Index(
            "ix_ip_dp_outbox_pending",
            "status",
            "lane",
            "created_at",
            postgresql_where=text("status = 'PENDING'"),
        ),
    )


class QuarantineRecordModel(IpTenantBase):
    """Database record representation of the quarantine_records DLQ table in tenant shards."""

    __tablename__ = "quarantine_records"
    __table_args__ = (
        Index("idx_quarantine_tenant_time", "tenant_id", "quarantined_at"),
        Index("idx_quarantine_outbound", "tenant_id", "outbound_record_id"),
        Index("idx_quarantine_trace", "tenant_id", "trace_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    outbound_record_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    failure_category: Mapped[str] = mapped_column(String(64), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    response_status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    request_body: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    request_s3_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    response_body: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    response_s3_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    quarantined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class IpProcessedEventModel(IpTenantBase, ProcessedEventMixin):
    """Consumer idempotency ledger in tenant shards (public.ip_processed_events)."""

    __tablename__ = "ip_processed_events"
    __table_args__ = (Index("idx_ip_processed_events_tenant", "tenant_id", "processed_at"),)


class BatchManifestModel(IpTenantBase, TenantTraceableOrmModel):
    """OLTP Macro-Batch Reconciliation Ledger for High-Frequency Interval Streams (`public.ip_batch_manifests`)."""

    __tablename__ = "ip_batch_manifests"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "payload_sha256",
            name="uq_ip_batch_manifests_sha256",
        ),
        CheckConstraint(
            "status <> 'COMPLETED' OR raw_ingested_count = (duplicates_dropped_count + valid_canonical_count + quarantined_held_count)",
            name="chk_ip_batch_zero_loss_reconciliation",
        ),
        Index("idx_ip_batch_manifests_tenant_conn", "tenant_id", "connection_id", "created_at"),
        Index("idx_ip_batch_manifests_tenant_created_at", "tenant_id", text("created_at DESC")),
        Index("idx_ip_batch_manifests_trace", "tenant_id", "trace_id"),
        Index(
            "idx_ip_batch_manifests_orig_trace",
            "tenant_id",
            "original_trace_id",
            postgresql_where=text("original_trace_id IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    app_id: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    priority_lane: Mapped[str] = mapped_column(String(32), nullable=False, server_default="P1_LIVE")
    payload_format: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="JSON_ARRAY"
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="INGESTED")
    l1_raw_uri: Mapped[str] = mapped_column(Text, nullable=False)
    l2_replica_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    l3_canonical_uri: Mapped[str | None] = mapped_column(Text, nullable=True)
    inline_payload: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    window_start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    raw_ingested_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    duplicates_dropped_count: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    valid_canonical_count: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    quarantined_held_count: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    promoted_outage_clusters_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    delivery_receipt_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IpReplayLedgerModel(IpTenantBase):
    """PostgreSQL Table for app-owned IP Replay Audit Ledger (`public.ip_replay_ledger`)."""

    __tablename__ = "ip_replay_ledger"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_ip_replay_idempotency"),
        Index("idx_ip_replay_target", "tenant_id", "target_type", "target_id"),
        Index("idx_ip_replay_actor", "tenant_id", "actor", "created_at"),
        Index("idx_ip_replay_trace", "tenant_id", "trace_id"),
        Index("idx_ip_replay_status", "tenant_id", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_stage: Mapped[str] = mapped_column(String(32), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    original_trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actor: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    payload_override: Mapped[JsonDict | None] = mapped_column(JSONB, nullable=True)
    affected_records: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="IN_FLIGHT")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StitchRoutingDecisionModel(IpTenantBase):
    """Range-partition-ready Support-First Stitch routing audit log (`ip_stitch_routing_decisions`)."""

    __tablename__ = "ip_stitch_routing_decisions"
    __table_args__ = (
        PrimaryKeyConstraint("id", "created_at"),
        Index("idx_ip_srd_tenant_trace", "tenant_id", "trace_id", "created_at"),
        Index("idx_ip_srd_tenant_corr", "tenant_id", "correlation_id", "created_at"),
        Index("idx_ip_srd_tenant_created", "tenant_id", text("created_at DESC")),
    )

    id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    stitch_id: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    workflow_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class SyncRunModel(IpTenantBase):
    """Database representation of the Data Plane public.sync_runs table for pull sync tracking."""

    __tablename__ = "sync_runs"
    __table_args__ = (
        Index(
            "uq_ip_sync_runs_active_stream",
            "tenant_id",
            "connection_id",
            "stream",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'RUNNING')"),
        ),
        Index(
            "idx_ip_sync_runs_tenant_conn_created",
            "tenant_id",
            "connection_id",
            text("created_at DESC"),
        ),
        Index("idx_ip_sync_runs_trace", "tenant_id", "trace_id"),
        Index("idx_ip_sync_runs_status_updated", "tenant_id", "status", "updated_at"),
        Index(
            "idx_ip_sync_runs_stream_generation",
            "tenant_id",
            "connection_id",
            "stream",
            text("generation_id DESC"),
        ),
        Index(
            "idx_ip_sync_runs_active_watchdog",
            "tenant_id",
            "status",
            "updated_at",
            "created_at",
            postgresql_where=text("status IN ('PENDING', 'RUNNING')"),
        ),
        Index("idx_ip_sync_runs_tenant_created_at", "tenant_id", text("created_at DESC")),
        Index("idx_ip_sync_runs_corr", "tenant_id", "correlation_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream: Mapped[str] = mapped_column(String(128), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    generation_id: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default=text("1")
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING", server_default="PENDING"
    )
    start_checkpoint: Mapped[str | None] = mapped_column(Text, nullable=True)
    end_checkpoint: Mapped[str | None] = mapped_column(Text, nullable=True)
    pages_count: Mapped[int] = mapped_column(
        "pages_synced", Integer, nullable=False, default=0, server_default=text("0")
    )
    records_count: Mapped[int] = mapped_column(
        "records_synced", BigInteger, nullable=False, default=0, server_default=text("0")
    )
    bytes_count: Mapped[int] = mapped_column(
        "bytes_synced", BigInteger, nullable=False, default=0, server_default=text("0")
    )
    retry_count: Mapped[int] = mapped_column(
        "retries_count", Integer, nullable=False, default=0, server_default=text("0")
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    trace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class StreamSyncStateModel(IpTenantBase):
    """Database representation of the Data Plane public.stream_sync_state watermark table."""

    __tablename__ = "stream_sync_state"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "connection_id",
            "stream_name",
            name="uq_ip_stream_sync_state_stream",
        ),
        Index("idx_ip_stream_sync_state_tenant_conn", "tenant_id", "connection_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    connection_id: Mapped[str] = mapped_column(String(64), nullable=False)
    stream_name: Mapped[str] = mapped_column(String(128), nullable=False)
    cursor_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    records_synced_count: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0")
    )
    latest_generation_id: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


__all__ = [
    "BatchManifestModel",
    "GlobalEntityMapModel",
    "InboundRecordModel",
    "IpDataPlaneOutboxRecord",
    "IpProcessedEventModel",
    "IpReplayLedgerModel",
    "IpTraceEventModel",
    "NormalizationLedgerModel",
    "NormalizationRejectionModel",
    "OutboundRecordModel",
    "PendingReferenceModel",
    "QuarantineRecordModel",
    "ReplicaRecordModel",
    "ReplicaRejectionModel",
    "StitchRoutingDecisionModel",
    "StreamSyncStateModel",
    "SyncRunModel",
]
