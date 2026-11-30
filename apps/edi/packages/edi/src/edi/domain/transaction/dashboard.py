"""Pure domain read models for the Tenant EDI Operations Dashboard."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from seedwork.domain.time_series import (
    OTHER_CATEGORY,
    UNKNOWN_CATEGORY,
    RollingTimeWindow,
    TimeBucketGranularity,
    TimeWindowBounds,
    compute_rate_pct,
    fold_top_category_counts,
    get_bucket_step,
    resolve_time_window_bounds,
    truncate_to_utc_bucket,
)

from edi.domain.transaction.summary import TransactionSummary

UNKNOWN_TRANSACTION_TYPE = UNKNOWN_CATEGORY
OTHER_TRANSACTION_TYPE = OTHER_CATEGORY
DEFAULT_STALLED_THRESHOLD_MINUTES = 5
DEFAULT_STALLED_THRESHOLD = timedelta(minutes=DEFAULT_STALLED_THRESHOLD_MINUTES)
DEFAULT_CHART_DOC_TYPE_LIMIT = 5

DashboardTimeWindow = RollingTimeWindow
DashboardBucketGranularity = TimeBucketGranularity
DashboardWindowBounds = TimeWindowBounds
resolve_dashboard_window_bounds = resolve_time_window_bounds


def compute_success_rate_pct(delivered: int, failed: int) -> float | None:
    """Compute delivery success rate over resolved transactions (delivered + failed)."""
    return compute_rate_pct(delivered, delivered + failed)


@dataclass(frozen=True, kw_only=True)
class BucketDocumentTypeCount:
    """Transaction count for a single EDI document type within one time bucket."""

    transaction_type: str
    count: int


def fold_bucket_document_types(
    counts: Mapping[str, int],
    *,
    top_doc_types: tuple[str, ...],
) -> tuple[BucketDocumentTypeCount, ...]:
    """Order per-bucket counts by window top document types and fold the rest into OTHER."""
    return tuple(
        BucketDocumentTypeCount(transaction_type=item.category, count=item.count)
        for item in fold_top_category_counts(
            counts,
            top_categories=top_doc_types,
            other_label=OTHER_TRANSACTION_TYPE,
        )
    )


@dataclass(frozen=True, kw_only=True)
class TransactionDashboardCriteria:
    """Repository query criteria for Tenant EDI Dashboard transaction aggregations."""

    tenant_id: str
    window: DashboardTimeWindow
    granularity: DashboardBucketGranularity
    created_after: datetime
    created_before: datetime
    stalled_cutoff: datetime
    bucket_starts: tuple[datetime, ...]
    stalled_threshold_minutes: int = DEFAULT_STALLED_THRESHOLD_MINUTES
    recent_limit: int = 8
    doc_type_limit: int = 8
    chart_doc_type_limit: int = DEFAULT_CHART_DOC_TYPE_LIMIT


@dataclass(frozen=True, kw_only=True)
class StageFailureBreakdown:
    """Failed transaction counts grouped by the failing pipeline stage."""

    ingest: int = 0
    transform: int = 0
    delivery: int = 0


@dataclass(frozen=True, kw_only=True)
class DashboardKpis:
    """Headline operational KPIs for the selected time window."""

    total_transactions: int
    inbound_count: int
    outbound_count: int
    delivered_count: int
    failed_count: int
    in_progress_count: int
    stalled_count: int
    replayed_count: int
    success_rate_pct: float | None
    failed_by_stage: StageFailureBreakdown


@dataclass(frozen=True, kw_only=True)
class VolumeSeriesBucket:
    """Single UTC time-bucketed transaction volume snapshot."""

    bucket_start: datetime
    bucket_end: datetime
    total: int
    inbound: int
    outbound: int
    delivered: int
    failed: int
    in_progress: int
    by_document_type: tuple[BucketDocumentTypeCount, ...] = ()


@dataclass(frozen=True, kw_only=True)
class DocumentTypeBreakdownItem:
    """Aggregated volume and outcome breakdown for an EDI transaction set / document type."""

    transaction_type: str
    total_count: int
    inbound_count: int
    outbound_count: int
    delivered_count: int
    failed_count: int
    in_progress_count: int


@dataclass(frozen=True, kw_only=True)
class TransactionDashboardSummary:
    """Complete pure-transaction operational snapshot for the Tenant EDI Dashboard."""

    window: DashboardTimeWindow
    granularity: DashboardBucketGranularity
    window_start: datetime
    window_end: datetime
    stalled_threshold_minutes: int
    kpis: DashboardKpis
    volume_series: tuple[VolumeSeriesBucket, ...]
    document_types: tuple[DocumentTypeBreakdownItem, ...]
    attention_transactions: tuple[TransactionSummary, ...]
    recent_transactions: tuple[TransactionSummary, ...]


__all__ = [
    "DEFAULT_CHART_DOC_TYPE_LIMIT",
    "DEFAULT_STALLED_THRESHOLD",
    "DEFAULT_STALLED_THRESHOLD_MINUTES",
    "OTHER_TRANSACTION_TYPE",
    "UNKNOWN_TRANSACTION_TYPE",
    "BucketDocumentTypeCount",
    "DashboardBucketGranularity",
    "DashboardKpis",
    "DashboardTimeWindow",
    "DashboardWindowBounds",
    "DocumentTypeBreakdownItem",
    "StageFailureBreakdown",
    "TransactionDashboardCriteria",
    "TransactionDashboardSummary",
    "VolumeSeriesBucket",
    "compute_success_rate_pct",
    "fold_bucket_document_types",
    "get_bucket_step",
    "resolve_dashboard_window_bounds",
    "truncate_to_utc_bucket",
]
