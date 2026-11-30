"""Pure domain read models and pipeline state derivation for unified EDI transactions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from seedwork.domain.types import JsonDict, JsonValue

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
    FAILED = "FAILED"
    IN_PROGRESS = "IN_PROGRESS"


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
    msg_norm: str | None, json_norm: str | None, gw_norm: str | None
) -> tuple[TransactionStageState, TransactionStageState, TransactionStageState]:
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
) -> TransactionPipelineState:
    """Derive 3-stage pipeline progress and overall status from stage ledger records."""
    msg_norm = msg_status.upper() if msg_status else None
    json_norm = json_status.upper() if json_status else None
    gw_norm = gw_status.upper() if gw_status else None

    if direction.upper() == EdiDirection.OUTBOUND.value:
        ingest, transform, delivery = _derive_outbound_stages(msg_norm, json_norm)
    else:
        ingest, transform, delivery = _derive_inbound_stages(msg_norm, json_norm, gw_norm)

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

    overall = (
        TransactionOverallStatus.DELIVERED
        if delivery == TransactionStageState.COMPLETED
        else TransactionOverallStatus.IN_PROGRESS
    )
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
    http_status_code: int | None = None
    error_code: str | None = None
    status_message: str | None = None
    replay_count: int = 0
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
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
    "SortOrder",
    "TransactionListCriteria",
    "TransactionOverallStatus",
    "TransactionPage",
    "TransactionPipelineState",
    "TransactionSortField",
    "TransactionStageName",
    "TransactionStageState",
    "TransactionSummary",
    "derive_transaction_pipeline_state",
    "extract_business_reference",
]
