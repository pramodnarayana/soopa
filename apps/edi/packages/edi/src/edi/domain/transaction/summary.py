"""Pure domain read models and pipeline state derivation for unified EDI transactions."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.enums import EdiTraceEventType
from edi.domain.exceptions import EdiErrorCode
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.enums import MessageStatus

FAILED_STATUSES: frozenset[str] = frozenset({MessageStatus.FAILED.value, MessageStatus.ERROR.value})
DELIVERED_STATUSES: frozenset[str] = frozenset(
    {MessageStatus.DELIVERED.value, MessageStatus.SUCCESS.value}
)
TRANSFORMED_OR_LATER_STATUSES: frozenset[str] = frozenset(
    {
        MessageStatus.TRANSFORMED.value,
        MessageStatus.PENDING_DELIVERY.value,
        MessageStatus.DELIVERED.value,
        MessageStatus.SUCCESS.value,
    }
)
INGEST_FAILURE_ERROR_CODES: frozenset[str] = frozenset(
    {
        EdiErrorCode.ROUTE_NOT_FOUND.value,
        EdiErrorCode.ROUTE_NOT_ACTIVE.value,
        EdiErrorCode.INVALID_PAYLOAD.value,
        EdiErrorCode.AS2_PARSE_FAILED.value,
        EdiErrorCode.AS2_INVALID_HOST_HEADER.value,
        EdiErrorCode.AS2_DECRYPTION_FAILED.value,
        EdiErrorCode.AS2_AUTHENTICATION_FAILED.value,
        EdiErrorCode.AS2_INTEGRITY_FAILED.value,
        EdiErrorCode.AS2_INSUFFICIENT_SECURITY.value,
        EdiErrorCode.AS2_TENANT_NOT_FOUND.value,
        EdiErrorCode.AS2_AMBIGUOUS_ROUTE.value,
    }
)

_PRIORITY_BUSINESS_REF_KEYS: tuple[str, ...] = (
    "shipment_id",
    "load_number",
    "po_number",
    "order_number",
    "invoice_number",
    "bol_number",
    "pro_number",
    "reference_number",
    "control_number",
)


class TransactionOverallStatus(StrEnum):
    """Coarse-grained operational status of a unified EDI transaction."""

    DELIVERED = "DELIVERED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    IN_PROGRESS = "IN_PROGRESS"


SUCCEEDED_OVERALL_STATUSES: frozenset[TransactionOverallStatus] = frozenset(
    {TransactionOverallStatus.DELIVERED, TransactionOverallStatus.COMPLETED}
)


class TransactionStageState(StrEnum):
    """Execution state of an individual pipeline stage."""

    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    PENDING = "PENDING"
    SKIPPED = "SKIPPED"


class TransactionStageName(StrEnum):
    """Canonical pipeline stages for EDI interchanges."""

    INGEST = "INGEST"
    TRANSFORM = "TRANSFORM"
    DELIVERY = "DELIVERY"


class TransactionSortField(StrEnum):
    """Allowlisted server-side sort columns for unified transactions."""

    CREATED_AT = "created_at"
    STATUS = "status"
    TRANSACTION_TYPE = "transaction_type"
    PARTNER_NAME = "partner_name"
    DIRECTION = "direction"


class SortOrder(StrEnum):
    """Sort direction."""

    ASC = "asc"
    DESC = "desc"


@dataclass(frozen=True, kw_only=True)
class TransactionPipelineState:
    """Derived 3-stage pipeline state and overall operational status for a trace."""

    ingest: TransactionStageState
    transform: TransactionStageState
    delivery: TransactionStageState
    overall_status: TransactionOverallStatus
    failed_stage: TransactionStageName | None = None


class StageDiagnosticRecord(Protocol):
    """Structural contract for stage records providing status and failure diagnostics."""

    @property
    def status(self) -> MessageStatus | str | None: ...

    @property
    def error_code(self) -> str | None: ...

    @property
    def status_message(self) -> str | None: ...


class GatewayDiagnosticRecord(Protocol):
    """Structural contract for gateway delivery receipts providing status and HTTP code."""

    @property
    def status(self) -> MessageStatus | str | None: ...

    @property
    def error_code(self) -> str | None: ...

    @property
    def http_status_code(self) -> int | None: ...


@dataclass(frozen=True, kw_only=True)
class TransactionTraceDiagnostics:
    """Canonical pipeline state plus resolved failure error metadata for a single trace."""

    pipeline: TransactionPipelineState
    error_code: str | None = None
    status_message: str | None = None


def summarize_json_status(jsons: Sequence[StageDiagnosticRecord]) -> str | None:
    """Derive a rolled-up status string across a trace's EdiJson records."""
    if not jsons:
        return None
    statuses = [
        (j.status.value if isinstance(j.status, StrEnum) else str(j.status or "")).upper()
        for j in jsons
    ]
    if any(status in FAILED_STATUSES for status in statuses):
        return MessageStatus.FAILED.value
    if all(status == MessageStatus.SUCCESS.value for status in statuses):
        return MessageStatus.SUCCESS.value
    if all(status in DELIVERED_STATUSES for status in statuses):
        return MessageStatus.DELIVERED.value
    first_status = jsons[0].status
    if first_status is None:
        return None
    return (first_status.value if isinstance(first_status, StrEnum) else str(first_status)).upper()


def _normalized_status(status: MessageStatus | str | None) -> str:
    if status is None:
        return ""
    return (status.value if isinstance(status, StrEnum) else str(status)).upper()


def extract_trace_failure_details(
    *,
    msg: StageDiagnosticRecord | None,
    jsons: Sequence[StageDiagnosticRecord],
    gateways: Sequence[GatewayDiagnosticRecord],
) -> tuple[str | None, str | None]:
    """Extract the highest-signal error_code and human message from failed stage records."""
    failed_gw = next(
        (g for g in reversed(gateways) if _normalized_status(g.status) in FAILED_STATUSES),
        None,
    )
    failed_json = next(
        (j for j in jsons if _normalized_status(j.status) in FAILED_STATUSES),
        None,
    )
    failed_msg = (
        msg if msg is not None and _normalized_status(msg.status) in FAILED_STATUSES else None
    )

    error_code = (
        (failed_gw.error_code if failed_gw else None)
        or (failed_json.error_code if failed_json else None)
        or (failed_msg.error_code if failed_msg else None)
    )
    status_message = (
        (failed_json.status_message if failed_json else None)
        or (failed_msg.status_message if failed_msg else None)
        or (
            f"Webhook delivery failed with HTTP {failed_gw.http_status_code}."
            if failed_gw and failed_gw.http_status_code is not None
            else None
        )
    )
    return error_code, status_message


def derive_trace_diagnostics(
    *,
    direction: str,
    msg: StageDiagnosticRecord | None,
    jsons: Sequence[StageDiagnosticRecord],
    gateways: Sequence[GatewayDiagnosticRecord],
    fallback_msg: StageDiagnosticRecord | None = None,
    fallback_jsons: Sequence[StageDiagnosticRecord] = (),
    business_jsons: Sequence[StageDiagnosticRecord] = (),
    fallback_business_jsons: Sequence[StageDiagnosticRecord] = (),
) -> TransactionTraceDiagnostics:
    """Single source of truth for trace 3-stage state and surfaceable failure diagnostics."""
    effective_msg = msg if msg is not None else fallback_msg
    is_outbound = direction.upper() == EdiDirection.OUTBOUND.value
    own_or_fallback_jsons = jsons if jsons else fallback_jsons
    own_or_fallback_business = business_jsons if business_jsons else fallback_business_jsons
    # Inbound canonical mapping failures live on business_json without failing EDI_JSON routes;
    # Outbound API submissions start in business_json before edi_json exists.
    effective_jsons = (
        own_or_fallback_jsons
        if own_or_fallback_jsons
        else (own_or_fallback_business if is_outbound else ())
    )
    latest_gw = gateways[-1] if gateways else None

    msg_status = _normalized_status(effective_msg.status) or None if effective_msg else None
    json_status = summarize_json_status(effective_jsons)
    gw_status = _normalized_status(latest_gw.status) or None if latest_gw else None

    pipeline = derive_transaction_pipeline_state(
        direction=direction,
        msg_status=msg_status,
        json_status=json_status,
        gw_status=gw_status,
        msg_error_code=effective_msg.error_code if effective_msg else None,
    )
    if pipeline.overall_status != TransactionOverallStatus.FAILED:
        return TransactionTraceDiagnostics(pipeline=pipeline)

    error_code, status_message = extract_trace_failure_details(
        msg=msg,
        jsons=jsons or (business_jsons if is_outbound else ()),
        gateways=gateways,
    )
    if error_code is None and status_message is None:
        error_code, status_message = extract_trace_failure_details(
            msg=effective_msg,
            jsons=effective_jsons or own_or_fallback_business,
            gateways=gateways,
        )
    return TransactionTraceDiagnostics(
        pipeline=pipeline,
        error_code=error_code,
        status_message=status_message,
    )


def _coerce_ref_scalar(value: JsonValue) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, list):
        for item in value:
            scalar = _coerce_ref_scalar(item)
            if scalar is not None:
                return scalar
    return None


def extract_business_reference(business_metadata: JsonDict | None) -> str | None:
    """Extract the highest-signal business document reference from extracted EDI metadata."""
    if not business_metadata:
        return None

    for key in _PRIORITY_BUSINESS_REF_KEYS:
        if key in business_metadata:
            scalar = _coerce_ref_scalar(business_metadata[key])
            if scalar is not None:
                return scalar

    for key, val in business_metadata.items():
        if key.startswith("_"):
            continue
        scalar = _coerce_ref_scalar(val)
        if scalar is not None:
            return scalar

    return None


def _derive_outbound_stages(
    msg_norm: str | None, json_norm: str | None
) -> tuple[TransactionStageState, TransactionStageState, TransactionStageState]:
    ingest = (
        TransactionStageState.COMPLETED
        if (json_norm is not None or msg_norm is not None)
        else TransactionStageState.PENDING
    )
    if msg_norm is not None or json_norm in TRANSFORMED_OR_LATER_STATUSES:
        transform = TransactionStageState.COMPLETED
    elif json_norm in FAILED_STATUSES:
        transform = TransactionStageState.FAILED
    else:
        transform = TransactionStageState.PENDING

    if transform == TransactionStageState.FAILED:
        delivery = TransactionStageState.SKIPPED
    elif msg_norm in FAILED_STATUSES:
        delivery = TransactionStageState.FAILED
    elif msg_norm in DELIVERED_STATUSES:
        delivery = TransactionStageState.COMPLETED
    else:
        delivery = TransactionStageState.PENDING

    return ingest, transform, delivery


def _derive_inbound_stages(
    msg_norm: str | None,
    json_norm: str | None,
    gw_norm: str | None,
    msg_error_code_norm: str | None = None,
) -> tuple[TransactionStageState, TransactionStageState, TransactionStageState]:
    is_ingest_failed = (
        msg_norm in FAILED_STATUSES
        and json_norm is None
        and msg_error_code_norm in INGEST_FAILURE_ERROR_CODES
    )
    if is_ingest_failed:
        return (
            TransactionStageState.FAILED,
            TransactionStageState.SKIPPED,
            TransactionStageState.SKIPPED,
        )

    ingest = (
        TransactionStageState.COMPLETED
        if (msg_norm is not None or json_norm is not None)
        else TransactionStageState.PENDING
    )
    if json_norm is not None:
        transform = TransactionStageState.COMPLETED
    elif msg_norm in FAILED_STATUSES:
        transform = TransactionStageState.FAILED
    else:
        transform = TransactionStageState.PENDING

    if transform == TransactionStageState.FAILED:
        delivery = TransactionStageState.SKIPPED
    elif gw_norm in FAILED_STATUSES or json_norm in FAILED_STATUSES:
        delivery = TransactionStageState.FAILED
    elif gw_norm in DELIVERED_STATUSES or json_norm in DELIVERED_STATUSES:
        delivery = TransactionStageState.COMPLETED
    else:
        delivery = TransactionStageState.PENDING

    return ingest, transform, delivery


def derive_transaction_pipeline_state(
    *,
    direction: str,
    msg_status: str | None,
    json_status: str | None,
    gw_status: str | None,
    msg_error_code: str | None = None,
) -> TransactionPipelineState:
    """Derive 3-stage pipeline progress and overall status from stage ledger records."""
    msg_norm = msg_status.upper() if msg_status else None
    json_norm = json_status.upper() if json_status else None
    gw_norm = gw_status.upper() if gw_status else None
    msg_error_code_norm = msg_error_code.upper() if msg_error_code else None

    if direction.upper() == EdiDirection.OUTBOUND.value:
        ingest, transform, delivery = _derive_outbound_stages(msg_norm, json_norm)
    else:
        ingest, transform, delivery = _derive_inbound_stages(
            msg_norm, json_norm, gw_norm, msg_error_code_norm
        )

    stage_pairs = (
        (TransactionStageName.INGEST, ingest),
        (TransactionStageName.TRANSFORM, transform),
        (TransactionStageName.DELIVERY, delivery),
    )
    for stage_name, stage_state in stage_pairs:
        if stage_state == TransactionStageState.FAILED:
            return TransactionPipelineState(
                ingest=ingest,
                transform=transform,
                delivery=delivery,
                overall_status=TransactionOverallStatus.FAILED,
                failed_stage=stage_name,
            )

    is_inbound = direction.upper() != EdiDirection.OUTBOUND.value
    completed_without_delivery = (
        is_inbound
        and json_norm == MessageStatus.SUCCESS.value
        and (gw_norm is None or gw_norm not in DELIVERED_STATUSES)
    )
    if delivery == TransactionStageState.COMPLETED:
        overall = (
            TransactionOverallStatus.COMPLETED
            if completed_without_delivery
            else TransactionOverallStatus.DELIVERED
        )
    else:
        overall = TransactionOverallStatus.IN_PROGRESS
    return TransactionPipelineState(
        ingest=ingest,
        transform=transform,
        delivery=delivery,
        overall_status=overall,
        failed_stage=None,
    )


@dataclass(frozen=True, kw_only=True)
class TransactionListCriteria:
    """Server-side query criteria for the unified EDI transactions feed."""

    tenant_id: str
    directions: tuple[str, ...] = ()
    statuses: tuple[TransactionOverallStatus, ...] = ()
    trading_partner_ids: tuple[str, ...] = ()
    partner_account_ids: tuple[str, ...] = ()
    transaction_types: tuple[str, ...] = ()
    connection_types: tuple[str, ...] = ()
    search: str | None = None
    created_after: datetime | None = None
    created_before: datetime | None = None
    sort_by: TransactionSortField = TransactionSortField.CREATED_AT
    sort_order: SortOrder = SortOrder.DESC
    limit: int = 20
    offset: int = 0


class StageTimestampRecord(Protocol):
    """Structural contract for pipeline records carrying created/updated timestamps."""

    @property
    def created_at(self) -> datetime: ...

    @property
    def updated_at(self) -> datetime: ...


class EventTimestampRecord(Protocol):
    """Structural contract for immutable trace audit events carrying timestamp & type."""

    @property
    def event_type(self) -> str: ...

    @property
    def created_at(self) -> datetime: ...


@dataclass(frozen=True, kw_only=True)
class TraceProcessingMetrics:
    """End-to-end and stage-level elapsed processing durations in milliseconds."""

    total_duration_ms: int | None = None
    transform_duration_ms: int | None = None
    delivery_duration_ms: int | None = None


_INGEST_EVENT_TYPES: frozenset[str] = frozenset(
    {
        EdiTraceEventType.RECEIVED.value,
        EdiTraceEventType.CREATED_FROM_MODIFICATION.value,
    }
)
_TRANSFORM_DONE_EVENT_TYPES: frozenset[str] = frozenset(
    {
        EdiTraceEventType.TRANSFORMATION_SUCCESSFUL.value,
        EdiTraceEventType.TRANSFORMATION_FAILED.value,
    }
)
_TERMINAL_EVENT_TYPES: frozenset[str] = frozenset(
    {
        EdiTraceEventType.DELIVERY_SUCCESSFUL.value,
        EdiTraceEventType.DELIVERY_FAILED.value,
        EdiTraceEventType.TRANSFORMATION_FAILED.value,
        EdiTraceEventType.ACK_RECONCILED.value,
        EdiTraceEventType.ACK_STORED_UNMATCHED.value,
    }
)


def _diff_ms(start: datetime | None, end: datetime | None) -> int | None:
    if start is None or end is None:
        return None
    return max(0, round((end - start).total_seconds() * 1000))


def compute_trace_processing_metrics(
    *,
    direction: str,
    pipeline: TransactionPipelineState,
    msg: StageTimestampRecord | None,
    jsons: Sequence[StageTimestampRecord],
    gateways: Sequence[StageTimestampRecord],
    events: Sequence[EventTimestampRecord],
) -> TraceProcessingMetrics:
    """Compute immutable E2E and stage processing latencies from trace events & records."""
    ingest_ev_ts = [ev.created_at for ev in events if ev.event_type.upper() in _INGEST_EVENT_TYPES]
    transform_ev_ts = [
        ev.created_at for ev in events if ev.event_type.upper() in _TRANSFORM_DONE_EVENT_TYPES
    ]
    terminal_ev_ts = [
        ev.created_at for ev in events if ev.event_type.upper() in _TERMINAL_EVENT_TYPES
    ]

    all_starts = [
        ts
        for ts in (
            *ingest_ev_ts,
            msg.created_at if msg else None,
            jsons[0].created_at if jsons else None,
        )
        if ts is not None
    ]
    started_at = min(all_starts) if all_starts else None

    is_outbound = direction.upper() == EdiDirection.OUTBOUND.value
    record_transform_at = (
        (msg.created_at if msg else None)
        if is_outbound
        else (jsons[0].created_at if jsons else None)
    )
    transformed_at = (
        min(transform_ev_ts)
        if transform_ev_ts
        else (
            record_transform_at
            if pipeline.transform == TransactionStageState.COMPLETED
            or pipeline.transform == TransactionStageState.FAILED
            else None
        )
    )

    transform_duration_ms = _diff_ms(started_at, transformed_at)

    if pipeline.overall_status == TransactionOverallStatus.IN_PROGRESS:
        return TraceProcessingMetrics(
            total_duration_ms=None,
            transform_duration_ms=transform_duration_ms,
            delivery_duration_ms=None,
        )

    fallback_terminal: datetime | None
    if is_outbound:
        fallback_terminal = msg.updated_at if msg else (jsons[-1].updated_at if jsons else None)
    elif gateways:
        fallback_terminal = gateways[-1].created_at
    elif jsons:
        fallback_terminal = jsons[-1].updated_at
    else:
        fallback_terminal = msg.updated_at if msg else None

    terminal_at = max(terminal_ev_ts) if terminal_ev_ts else fallback_terminal
    total_duration_ms = _diff_ms(started_at, terminal_at)

    delivery_duration_ms: int | None = None
    if pipeline.failed_stage not in (TransactionStageName.INGEST, TransactionStageName.TRANSFORM):
        delivery_duration_ms = _diff_ms(transformed_at, terminal_at)

    return TraceProcessingMetrics(
        total_duration_ms=total_duration_ms,
        transform_duration_ms=transform_duration_ms,
        delivery_duration_ms=delivery_duration_ms,
    )


@dataclass(frozen=True, kw_only=True)
class TransactionSummary:
    """Unified interchange-level projection (one row per trace_id)."""

    trace_id: str
    direction: str
    overall_status: TransactionOverallStatus
    ingest_status: TransactionStageState
    transform_status: TransactionStageState
    delivery_status: TransactionStageState
    failed_stage: TransactionStageName | None = None
    transaction_type: str | None = None
    format_standard: str | None = None
    document_count: int = 1
    business_reference: str | None = None
    trading_partner_id: str | None = None
    trading_partner_name: str | None = None
    partner_account_id: str | None = None
    account_id: str | None = None
    account_name: str | None = None
    connection_type: str | None = None
    sender_id: str | None = None
    receiver_id: str | None = None
    interchange_control_no: str | None = None
    file_name: str | None = None
    http_status_code: int | None = None
    error_code: str | None = None
    status_message: str | None = None
    replay_count: int = 0
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    processing_time_ms: int | None = None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, kw_only=True)
class TransactionPage:
    """Paginated unified transaction read result."""

    items: tuple[TransactionSummary, ...]
    total_count: int
    limit: int
    offset: int


__all__ = [
    "DELIVERED_STATUSES",
    "FAILED_STATUSES",
    "INGEST_FAILURE_ERROR_CODES",
    "SUCCEEDED_OVERALL_STATUSES",
    "EventTimestampRecord",
    "GatewayDiagnosticRecord",
    "SortOrder",
    "StageDiagnosticRecord",
    "StageTimestampRecord",
    "TraceProcessingMetrics",
    "TransactionListCriteria",
    "TransactionOverallStatus",
    "TransactionPage",
    "TransactionPipelineState",
    "TransactionSortField",
    "TransactionStageName",
    "TransactionStageState",
    "TransactionSummary",
    "TransactionTraceDiagnostics",
    "compute_trace_processing_metrics",
    "derive_trace_diagnostics",
    "derive_transaction_pipeline_state",
    "extract_business_reference",
    "extract_trace_failure_details",
    "summarize_json_status",
]
