"""HTTP Request and Response DTOs for the Integration Platform Trace and Lineage API."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlsplit, urlunsplit

from ip.engine.application.responses import (
    CanonicalRecordRefDTO,
    IpTraceDTO,
    IpTraceLineageItemDTO,
)
from ip.engine.application.use_cases.gem.gem_crosswalk_use_cases import GemEntryDTO
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.normalization.dtos import CanonicalDataDict
from ip.engine.domain.normalization.ledger import NormalizationRejectionEntry
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap, NormalizedRecord
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.replica_record import ReplicaRecord, ReplicaRejection
from ip.engine.domain.stitch.routing_decision import (
    StitchRoutingDecision,
    StitchRoutingOutcome,
)
from pydantic import BaseModel, Field
from seedwork.domain.types import JsonDict, JsonPrimitive, JsonValue
from strace.domain import TraceEvent


def _format_dt(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _normalize_canonical_value(value: JsonValue | Decimal) -> JsonValue:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _normalize_canonical_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_canonical_value(item) for item in value]
    return value


def _normalize_canonical_data(canonical_data: CanonicalDataDict) -> JsonDict:
    return {str(k): _normalize_canonical_value(v) for k, v in canonical_data.items()}


class InboundRecordHttpResponse(BaseModel):
    """HTTP representation of an InboundRecord stage snapshot."""

    id: str
    tenant_id: str
    trace_id: str
    correlation_id: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    connection_id: str
    app_id: str
    stream_name: str
    ingestion_mode: str
    sync_run_id: str | None = None
    generation_id: int | None = None
    external_event_id: str | None = None
    request_headers: JsonDict = Field(default_factory=dict)
    request_body: JsonDict | None = None
    request_s3_key: str | None = None
    request_size_bytes: int
    request_sha256: str
    response_status_code: int | None = None
    response_headers: JsonDict | None = None
    response_body: JsonDict | None = None
    response_s3_key: str | None = None
    duration_ms: int | None = None
    received_at: str


class ReplicaRecordHttpResponse(BaseModel):
    """HTTP representation of a ReplicaRecord stage snapshot."""

    id: str
    tenant_id: str
    trace_id: str
    correlation_id: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    connection_id: str
    stream: str
    record_key: str
    primary_key_values: list[JsonPrimitive] = Field(default_factory=list)
    cursor_value: str | None = None
    cursor_kind: str | None = None
    data: JsonDict
    data_hash: str
    version: int
    generation_id: int
    last_seen_generation: int
    first_seen_at: str
    extracted_at: str
    updated_at: str
    deleted_at: str | None = None
    source_inbound_record_id: str


class ReplicaRejectionHttpResponse(BaseModel):
    """HTTP representation of a ReplicaRejection entry."""

    id: str
    tenant_id: str
    connection_id: str
    stream: str
    inbound_record_id: str
    record_index: int
    reason: str
    detail: str
    trace_id: str
    created_at: str


class NormalizedRecordHttpResponse(BaseModel):
    """HTTP representation of a NormalizedRecord stage snapshot."""

    id: str
    tenant_id: str
    trace_id: str
    correlation_id: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    connection_id: str
    canonical_type: str
    source_id: str
    canonical_data: JsonDict
    normalized_at: str


class NormalizationRejectionHttpResponse(BaseModel):
    """HTTP representation of a NormalizationRejectionEntry."""

    id: str
    tenant_id: str
    replica_record_id: str
    stream: str
    normalizer_id: str
    reason_code: str
    field_path: str | None = None
    detail: str
    trace_id: str
    correlation_id: str | None = None
    created_at: str


class GlobalEntityMapHttpResponse(BaseModel):
    """HTTP representation of a GlobalEntityMap cross-reference entry."""

    id: str
    tenant_id: str
    trace_id: str
    correlation_id: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    entity_domain: str
    canonical_id: str
    source_connection_id: str
    source_entity_id: str
    dest_connection_id: str | None = None
    dest_entity_id: str | None = None
    natural_key: str | None = None
    match_status: str = "AUTO_MATCHED"
    created_at: str
    updated_at: str | None = None


class OutboundRecordHttpResponse(BaseModel):
    """HTTP representation of an OutboundRecord wire audit entry."""

    id: str
    tenant_id: str
    trace_id: str
    correlation_id: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    connection_id: str
    app_id: str
    stream_name: str
    operation: str
    idempotency_key: str | None = None
    external_record_id: str | None = None
    target_url: str
    http_method: str
    request_headers: JsonDict = Field(default_factory=dict)
    request_body: JsonDict | None = None
    request_s3_key: str | None = None
    request_size_bytes: int
    request_sha256: str
    status: str
    response_status_code: int | None = None
    response_headers: JsonDict | None = None
    response_body: JsonDict | None = None
    response_s3_key: str | None = None
    duration_ms: int | None = None
    attempt_number: int
    failure_category: str | None = None
    retry_after_seconds: int | None = None
    error_message: str | None = None
    sent_at: str


class StitchRoutingDecisionHttpResponse(BaseModel):
    """HTTP representation of a Support-First StitchRoutingDecision audit entry."""

    id: str
    tenant_id: str
    trace_id: str
    correlation_id: str | None = None
    stitch_id: str
    canonical_event_type: str
    outcome: StitchRoutingOutcome
    reason: str | None = None
    workflow_run_id: str | None = None
    created_at: str


class TraceEventHttpResponse(BaseModel):
    """HTTP representation of an immutable TraceEvent audit entry."""

    id: str
    tenant_id: str
    trace_id: str
    event_type: str
    actor: str
    correlation_id: str | None = None
    created_at: str
    metadata: JsonDict | None = None


class CanonicalRecordRefHttpResponse(BaseModel):
    """Engine-owned lightweight pointer from a trace to a produced L3 canonical record."""

    canonical_type: str
    record_id: str
    replica_record_id: str
    normalizer_id: str
    outcome: str
    trace_id: str
    correlation_id: str | None = None
    created_at: str | None = None


class IpTraceHttpResponse(BaseModel):
    """Engine-owned 5-layer waterfall snapshot of an Integration Platform trace."""

    trace_id: str
    tenant_id: str
    correlation_id: str | None = None
    original_trace_id: str
    parent_trace_id: str | None = None
    replay_count: int
    status: str
    inbound_record: InboundRecordHttpResponse | None = None
    replica_records: list[ReplicaRecordHttpResponse] = Field(default_factory=list)
    replica_rejections: list[ReplicaRejectionHttpResponse] = Field(default_factory=list)
    canonical_refs: list[CanonicalRecordRefHttpResponse] = Field(default_factory=list)
    normalization_rejections: list[NormalizationRejectionHttpResponse] = Field(default_factory=list)
    entity_mappings: list[GlobalEntityMapHttpResponse] = Field(default_factory=list)
    outbound_records: list[OutboundRecordHttpResponse] = Field(default_factory=list)
    stitch_routing_decisions: list[StitchRoutingDecisionHttpResponse] = Field(default_factory=list)
    trace_events: list[TraceEventHttpResponse] = Field(default_factory=list)


class IpTraceLineageItemHttpResponse(BaseModel):
    """Lightweight summary of a single attempt in a trace's replay lineage tree."""

    trace_id: str
    correlation_id: str | None = None
    status: str
    primary_layer: str
    created_at: str | None = None
    replay_count: int = 0
    parent_trace_id: str | None = None
    original_trace_id: str | None = None


def map_inbound_record_to_http(
    record: InboundRecord,
    *,
    include_raw_wire: bool = False,
) -> InboundRecordHttpResponse:
    return InboundRecordHttpResponse(
        id=record.id,
        tenant_id=record.tenant_id,
        trace_id=record.trace_id,
        correlation_id=record.correlation_id,
        parent_trace_id=record.parent_trace_id,
        original_trace_id=record.original_trace_id,
        replay_count=record.replay_count,
        connection_id=record.connection_id,
        app_id=record.app_id,
        stream_name=record.stream_name,
        ingestion_mode=record.ingestion_mode.value,
        sync_run_id=record.sync_run_id,
        generation_id=record.generation_id,
        external_event_id=record.external_event_id,
        request_headers=dict(record.request_headers) if include_raw_wire else {},
        request_body=(
            dict(record.request_body)
            if include_raw_wire and record.request_body is not None
            else None
        ),
        request_s3_key=record.request_s3_key if include_raw_wire else None,
        request_size_bytes=record.request_size_bytes,
        request_sha256=record.request_sha256,
        response_status_code=record.response_status_code,
        response_headers=(
            dict(record.response_headers)
            if include_raw_wire and record.response_headers is not None
            else None
        ),
        response_body=(
            dict(record.response_body)
            if include_raw_wire and record.response_body is not None
            else None
        ),
        response_s3_key=record.response_s3_key if include_raw_wire else None,
        duration_ms=record.duration_ms,
        received_at=record.received_at.isoformat(),
    )


def map_replica_record_to_http(record: ReplicaRecord) -> ReplicaRecordHttpResponse:
    return ReplicaRecordHttpResponse(
        id=record.id,
        tenant_id=record.tenant_id,
        trace_id=record.trace_id,
        correlation_id=record.correlation_id,
        parent_trace_id=record.parent_trace_id,
        original_trace_id=record.original_trace_id,
        replay_count=record.replay_count,
        connection_id=record.connection_id,
        stream=record.stream,
        record_key=record.record_key,
        primary_key_values=list(record.primary_key_values),
        cursor_value=record.cursor_value,
        cursor_kind=record.cursor_kind,
        data=dict(record.data),
        data_hash=record.data_hash,
        version=record.version,
        generation_id=record.generation_id,
        last_seen_generation=record.last_seen_generation,
        first_seen_at=record.first_seen_at.isoformat(),
        extracted_at=record.extracted_at.isoformat(),
        updated_at=record.updated_at.isoformat(),
        deleted_at=_format_dt(record.deleted_at),
        source_inbound_record_id=record.source_inbound_record_id,
    )


_REDACTED_DETAIL_TEXT = "Redacted"
_SENSITIVE_EVENT_METADATA_KEYS: frozenset[str] = frozenset(
    {
        "target_url",
        "error_message",
        "detail",
        "request_headers",
        "response_headers",
        "request_body",
        "response_body",
    }
)


@dataclass(frozen=True)
class TraceProjectionPolicy:
    """Explicit RBAC projection policy governing field visibility on HTTP trace responses."""

    can_read_raw: bool = False
    can_read_canonical: bool = False


_SENSITIVE_METADATA_SUBSTRINGS: frozenset[str] = frozenset(
    {
        "authorization",
        "token",
        "secret",
        "password",
        "api_key",
        "apikey",
        "cookie",
        "credential",
        "modified_payload",
    }
)


def _sanitize_target_url(url: str) -> str:
    """Strips userinfo credentials, query-string parameters, and fragments from target URLs."""
    if not url:
        return url
    parts = urlsplit(url)
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{parts.port}" if parts.port is not None else host
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


def _is_sensitive_metadata_key(key: str) -> bool:
    lowered = key.lower()
    return lowered in _SENSITIVE_EVENT_METADATA_KEYS or any(
        token in lowered for token in _SENSITIVE_METADATA_SUBSTRINGS
    )


def _redact_trace_event_metadata(
    metadata: JsonDict | None,
    *,
    include_raw_wire: bool = False,
) -> JsonDict | None:
    if metadata is None:
        return None
    if include_raw_wire:
        return dict(metadata)
    sanitized: JsonDict = {}
    for key, val in metadata.items():
        if _is_sensitive_metadata_key(key):
            continue
        if isinstance(val, dict):
            nested = _redact_trace_event_metadata(val, include_raw_wire=False)
            if nested is not None:
                sanitized[key] = nested
        else:
            sanitized[key] = val
    return sanitized or None


def map_replica_rejection_to_http(
    rejection: ReplicaRejection,
    *,
    include_raw_wire: bool = False,
) -> ReplicaRejectionHttpResponse:
    return ReplicaRejectionHttpResponse(
        id=rejection.id,
        tenant_id=rejection.tenant_id,
        connection_id=rejection.connection_id,
        stream=rejection.stream,
        inbound_record_id=rejection.inbound_record_id,
        record_index=rejection.record_index,
        reason=rejection.reason,
        detail=rejection.detail if include_raw_wire else _REDACTED_DETAIL_TEXT,
        trace_id=rejection.trace_id,
        created_at=rejection.created_at.isoformat(),
    )


def map_normalized_record_to_http(record: NormalizedRecord) -> NormalizedRecordHttpResponse:
    return NormalizedRecordHttpResponse(
        id=record.id,
        tenant_id=record.tenant_id,
        trace_id=record.trace_id,
        correlation_id=record.correlation_id,
        parent_trace_id=record.parent_trace_id,
        original_trace_id=record.original_trace_id,
        replay_count=record.replay_count,
        connection_id=record.connection_id,
        canonical_type=record.canonical_type,
        source_id=record.source_id,
        canonical_data=_normalize_canonical_data(record.canonical_data),
        normalized_at=record.normalized_at.isoformat(),
    )


def map_normalization_rejection_to_http(
    rejection: NormalizationRejectionEntry,
    *,
    include_canonical_data: bool = False,
) -> NormalizationRejectionHttpResponse:
    return NormalizationRejectionHttpResponse(
        id=rejection.id,
        tenant_id=rejection.tenant_id,
        replica_record_id=rejection.replica_record_id,
        stream=rejection.stream,
        normalizer_id=rejection.normalizer_id,
        reason_code=rejection.reason_code,
        field_path=rejection.field_path if include_canonical_data else None,
        detail=rejection.detail if include_canonical_data else _REDACTED_DETAIL_TEXT,
        trace_id=rejection.trace_id,
        correlation_id=rejection.correlation_id,
        created_at=rejection.created_at.isoformat(),
    )


def map_gem_dto_to_http(dto: GemEntryDTO) -> GlobalEntityMapHttpResponse:
    return GlobalEntityMapHttpResponse(
        id=dto.id,
        tenant_id=dto.tenant_id,
        trace_id=dto.trace_id,
        correlation_id=dto.correlation_id,
        parent_trace_id=dto.parent_trace_id,
        original_trace_id=dto.original_trace_id,
        replay_count=dto.replay_count,
        entity_domain=dto.entity_domain,
        canonical_id=dto.canonical_id,
        source_connection_id=dto.source_connection_id,
        source_entity_id=dto.source_entity_id,
        dest_connection_id=dto.dest_connection_id,
        dest_entity_id=dto.dest_entity_id,
        natural_key=dto.natural_key,
        match_status=dto.match_status,
        created_at=dto.created_at,
        updated_at=dto.updated_at,
    )


def map_entity_mapping_to_http(mapping: GlobalEntityMap) -> GlobalEntityMapHttpResponse:
    return GlobalEntityMapHttpResponse(
        id=mapping.id,
        tenant_id=mapping.tenant_id,
        trace_id=mapping.trace_id,
        correlation_id=mapping.correlation_id,
        parent_trace_id=mapping.parent_trace_id,
        original_trace_id=mapping.original_trace_id,
        replay_count=mapping.replay_count,
        entity_domain=mapping.entity_domain,
        canonical_id=mapping.canonical_id,
        source_connection_id=mapping.source_connection_id,
        source_entity_id=mapping.source_entity_id,
        dest_connection_id=mapping.dest_connection_id,
        dest_entity_id=mapping.dest_entity_id,
        natural_key=mapping.natural_key,
        match_status=mapping.match_status.value,
        created_at=mapping.created_at.isoformat(),
        updated_at=mapping.updated_at.isoformat(),
    )


def map_outbound_record_to_http(
    record: OutboundRecord,
    *,
    include_raw_wire: bool = False,
) -> OutboundRecordHttpResponse:
    return OutboundRecordHttpResponse(
        id=record.id,
        tenant_id=record.tenant_id,
        trace_id=record.trace_id,
        correlation_id=record.correlation_id,
        parent_trace_id=record.parent_trace_id,
        original_trace_id=record.original_trace_id,
        replay_count=record.replay_count,
        connection_id=record.connection_id,
        app_id=record.app_id,
        stream_name=record.stream_name,
        operation=record.operation,
        idempotency_key=record.idempotency_key,
        external_record_id=record.external_record_id,
        target_url=record.target_url
        if include_raw_wire
        else _sanitize_target_url(record.target_url),
        http_method=record.http_method,
        request_headers=dict(record.request_headers) if include_raw_wire else {},
        request_body=(
            dict(record.request_body)
            if include_raw_wire and record.request_body is not None
            else None
        ),
        request_s3_key=record.request_s3_key if include_raw_wire else None,
        request_size_bytes=record.request_size_bytes,
        request_sha256=record.request_sha256,
        status=record.status.value,
        response_status_code=record.response_status_code,
        response_headers=(
            dict(record.response_headers)
            if include_raw_wire and record.response_headers is not None
            else None
        ),
        response_body=(
            dict(record.response_body)
            if include_raw_wire and record.response_body is not None
            else None
        ),
        response_s3_key=record.response_s3_key if include_raw_wire else None,
        duration_ms=record.duration_ms,
        attempt_number=record.attempt_number,
        failure_category=record.failure_category,
        retry_after_seconds=record.retry_after_seconds,
        error_message=record.error_message if include_raw_wire else None,
        sent_at=record.sent_at.isoformat(),
    )


def map_stitch_routing_decision_to_http(
    decision: StitchRoutingDecision,
) -> StitchRoutingDecisionHttpResponse:
    return StitchRoutingDecisionHttpResponse(
        id=decision.id,
        tenant_id=decision.tenant_id,
        trace_id=decision.trace_id,
        correlation_id=decision.correlation_id,
        stitch_id=decision.stitch_id,
        canonical_event_type=decision.canonical_event_type,
        outcome=decision.outcome,
        reason=decision.reason,
        workflow_run_id=decision.workflow_run_id,
        created_at=decision.created_at.isoformat(),
    )


def map_trace_event_to_http(
    event: TraceEvent,
    *,
    include_raw_wire: bool = False,
) -> TraceEventHttpResponse:
    return TraceEventHttpResponse(
        id=event.id,
        tenant_id=event.tenant_id,
        trace_id=event.trace_id,
        event_type=event.event_type,
        actor=event.actor,
        correlation_id=event.correlation_id,
        created_at=event.created_at.isoformat(),
        metadata=_redact_trace_event_metadata(event.metadata, include_raw_wire=include_raw_wire),
    )


def map_canonical_ref_to_http(ref: CanonicalRecordRefDTO) -> CanonicalRecordRefHttpResponse:
    return CanonicalRecordRefHttpResponse(
        canonical_type=ref.canonical_type,
        record_id=ref.record_id,
        replica_record_id=ref.replica_record_id,
        normalizer_id=ref.normalizer_id,
        outcome=ref.outcome,
        trace_id=ref.trace_id,
        correlation_id=ref.correlation_id,
        created_at=_format_dt(ref.created_at),
    )


def map_ip_trace_dto_to_http(
    dto: IpTraceDTO,
    *,
    policy: TraceProjectionPolicy | None = None,
) -> IpTraceHttpResponse:
    effective = policy or TraceProjectionPolicy()
    can_view_pipeline_io = effective.can_read_raw or effective.can_read_canonical
    return IpTraceHttpResponse(
        trace_id=dto.trace_id,
        tenant_id=dto.tenant_id,
        correlation_id=dto.correlation_id,
        original_trace_id=dto.original_trace_id,
        parent_trace_id=dto.parent_trace_id,
        replay_count=dto.replay_count,
        status=dto.status.value,
        inbound_record=(
            map_inbound_record_to_http(dto.inbound_record, include_raw_wire=effective.can_read_raw)
            if can_view_pipeline_io and dto.inbound_record is not None
            else None
        ),
        replica_records=(
            [map_replica_record_to_http(r) for r in dto.replica_records]
            if effective.can_read_raw
            else []
        ),
        replica_rejections=[
            map_replica_rejection_to_http(r, include_raw_wire=effective.can_read_raw)
            for r in dto.replica_rejections
        ],
        canonical_refs=(
            [map_canonical_ref_to_http(r) for r in dto.canonical_refs]
            if effective.can_read_canonical
            else []
        ),
        normalization_rejections=[
            map_normalization_rejection_to_http(
                r, include_canonical_data=effective.can_read_canonical
            )
            for r in dto.normalization_rejections
        ],
        entity_mappings=(
            [map_entity_mapping_to_http(m) for m in dto.entity_mappings]
            if effective.can_read_canonical
            else []
        ),
        outbound_records=(
            [
                map_outbound_record_to_http(r, include_raw_wire=effective.can_read_raw)
                for r in dto.outbound_records
            ]
            if can_view_pipeline_io
            else []
        ),
        stitch_routing_decisions=[
            map_stitch_routing_decision_to_http(d) for d in dto.stitch_routing_decisions
        ],
        trace_events=[
            map_trace_event_to_http(e, include_raw_wire=effective.can_read_raw)
            for e in dto.trace_events
        ],
    )


def map_lineage_item_to_http(item: IpTraceLineageItemDTO) -> IpTraceLineageItemHttpResponse:
    return IpTraceLineageItemHttpResponse(
        trace_id=item.trace_id,
        correlation_id=item.correlation_id,
        status=str(item.status),
        primary_layer=item.primary_layer,
        created_at=_format_dt(item.created_at),
        replay_count=item.replay_count,
        parent_trace_id=item.parent_trace_id,
        original_trace_id=item.original_trace_id,
    )


__all__ = [
    "CanonicalRecordRefHttpResponse",
    "GlobalEntityMapHttpResponse",
    "InboundRecordHttpResponse",
    "IpTraceHttpResponse",
    "IpTraceLineageItemHttpResponse",
    "NormalizationRejectionHttpResponse",
    "NormalizedRecordHttpResponse",
    "OutboundRecordHttpResponse",
    "ReplicaRecordHttpResponse",
    "ReplicaRejectionHttpResponse",
    "StitchRoutingDecisionHttpResponse",
    "TraceEventHttpResponse",
    "TraceProjectionPolicy",
    "map_canonical_ref_to_http",
    "map_entity_mapping_to_http",
    "map_gem_dto_to_http",
    "map_inbound_record_to_http",
    "map_ip_trace_dto_to_http",
    "map_lineage_item_to_http",
    "map_normalization_rejection_to_http",
    "map_normalized_record_to_http",
    "map_outbound_record_to_http",
    "map_replica_record_to_http",
    "map_replica_rejection_to_http",
    "map_stitch_routing_decision_to_http",
    "map_trace_event_to_http",
]
