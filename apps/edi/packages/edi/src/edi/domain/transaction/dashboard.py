"""Pure domain read models and window calculations for the Tenant EDI Operations Dashboard."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from edi.domain.transaction.summary import TransactionStageName, TransactionSummary

UNKNOWN_TRANSACTION_TYPE = "UNKNOWN"


class DashboardTimeWindow(StrEnum):
    """Supported rolling operational windows for the Tenant EDI Dashboard."""

    HOURS_24 = "24h"
    DAYS_7 = "7d"
    DAYS_30 = "30d"


class DashboardBucketGranularity(StrEnum):
    """Time-series aggregation bucket width."""

    HOUR = "hour"
    DAY = "day"


@dataclass(frozen=True, kw_only=True)
class _DashboardWindowSpec:
    granularity: DashboardBucketGranularity
    bucket_count: int
    step: timedelta


_WINDOW_SPECS: Mapping[DashboardTimeWindow, _DashboardWindowSpec] = {
    DashboardTimeWindow.HOURS_24: _DashboardWindowSpec(
        granularity=DashboardBucketGranularity.HOUR,
        bucket_count=24,
        step=timedelta(hours=1),
    ),
    DashboardTimeWindow.DAYS_7: _DashboardWindowSpec(
        granularity=DashboardBucketGranularity.DAY,
        bucket_count=7,
        step=timedelta(days=1),
    ),
    DashboardTimeWindow.DAYS_30: _DashboardWindowSpec(
        granularity=DashboardBucketGranularity.DAY,
        bucket_count=30,
        step=timedelta(days=1),
    ),
}


@dataclass(frozen=True, kw_only=True)
class DashboardWindowBounds:
    """Resolved UTC boundaries and gapless bucket sequence for a dashboard window."""

    window: DashboardTimeWindow
    granularity: DashboardBucketGranularity
    start_at: datetime
    end_at: datetime
    bucket_starts: tuple[datetime, ...]


def resolve_dashboard_window_bounds(
    window: DashboardTimeWindow,
    now: datetime | None = None,
) -> DashboardWindowBounds:
    """Resolve deterministic UTC window bounds and contiguous bucket start timestamps."""
    resolved_now = (now or datetime.now(UTC)).astimezone(UTC)
    spec = _WINDOW_SPECS[window]

    if spec.granularity == DashboardBucketGranularity.HOUR:
        current_bucket = resolved_now.replace(minute=0, second=0, microsecond=0)
    else:
        current_bucket = resolved_now.replace(hour=0, minute=0, second=0, microsecond=0)

    start_at = current_bucket - spec.step * (spec.bucket_count - 1)
    bucket_starts = tuple(start_at + spec.step * offset for offset in range(spec.bucket_count))

    return DashboardWindowBounds(
        window=window,
        granularity=spec.granularity,
        start_at=start_at,
        end_at=resolved_now,
        bucket_starts=bucket_starts,
    )


def compute_success_rate_pct(delivered: int, failed: int) -> float | None:
    """Compute delivery success rate over resolved transactions (delivered + failed)."""
    resolved_total = delivered + failed
    if resolved_total <= 0:
        return None
    return round((delivered / resolved_total) * 100.0, 1)


@dataclass(frozen=True, kw_only=True)
class TransactionDashboardCriteria:
    """Repository query criteria for Tenant EDI Dashboard transaction aggregations."""

    tenant_id: str
    window: DashboardTimeWindow
    granularity: DashboardBucketGranularity
    created_after: datetime
    created_before: datetime
    bucket_starts: tuple[datetime, ...]
    recent_limit: int = 8
    doc_type_limit: int = 8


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
    replayed_count: int
    success_rate_pct: float | None
    failed_by_stage: StageFailureBreakdown


@dataclass(frozen=True, kw_only=True)
class VolumeSeriesBucket:
    """Single time-bucketed transaction volume snapshot."""

    bucket_start: datetime
    total: int
    inbound: int
    outbound: int
    delivered: int
    failed: int
    in_progress: int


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
class PipelineStageHealthItem:
    """Execution state distribution for one canonical EDI pipeline stage."""

    stage: TransactionStageName
    completed_count: int
    failed_count: int
    pending_count: int
    skipped_count: int


@dataclass(frozen=True, kw_only=True)
class TransactionDashboardSummary:
    """Complete pure-transaction operational snapshot for the Tenant EDI Dashboard."""

    window: DashboardTimeWindow
    granularity: DashboardBucketGranularity
    window_start: datetime
    window_end: datetime
    kpis: DashboardKpis
    volume_series: tuple[VolumeSeriesBucket, ...]
    document_types: tuple[DocumentTypeBreakdownItem, ...]
    stage_health: tuple[PipelineStageHealthItem, ...]
    attention_transactions: tuple[TransactionSummary, ...]
    recent_transactions: tuple[TransactionSummary, ...]


__all__ = [
    "UNKNOWN_TRANSACTION_TYPE",
    "DashboardBucketGranularity",
    "DashboardKpis",
    "DashboardTimeWindow",
    "DashboardWindowBounds",
    "DocumentTypeBreakdownItem",
    "PipelineStageHealthItem",
    "StageFailureBreakdown",
    "TransactionDashboardCriteria",
    "TransactionDashboardSummary",
    "VolumeSeriesBucket",
    "compute_success_rate_pct",
    "resolve_dashboard_window_bounds",
]
