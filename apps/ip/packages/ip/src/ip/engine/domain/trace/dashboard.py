"""Pure domain value objects and aggregation rules for the Tenant IP Operations Dashboard."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import IntEnum, StrEnum

from seedwork.domain.time_series import (
    UNKNOWN_CATEGORY,
    RollingTimeWindow,
    TimeBucketGranularity,
    compute_rate_pct,
    ensure_utc,
    fold_top_category_counts,
    get_bucket_step,
    resolve_time_window_bounds,
    truncate_to_utc_bucket,
)
from strace.domain.lineage import TraceLineageItemDTO

from ip.engine.domain.connection.enums import ConnectionStatus
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.trace.enums import IpTraceStatus

DEFAULT_IP_STALLED_THRESHOLD_MINUTES = 5
DEFAULT_IP_STALLED_THRESHOLD = timedelta(minutes=DEFAULT_IP_STALLED_THRESHOLD_MINUTES)
DEFAULT_IP_DASHBOARD_RECENT_LIMIT = 10
MAX_IP_DASHBOARD_RECENT_LIMIT = 50
DEFAULT_IP_DASHBOARD_ENTITY_TYPE_LIMIT = 8
MAX_IP_DASHBOARD_ENTITY_TYPE_LIMIT = 25
DEFAULT_IP_DASHBOARD_CHART_ENTITY_TYPE_LIMIT = 5
MAX_IP_DASHBOARD_CHART_ENTITY_TYPE_LIMIT = 10

FAILED_TRACE_STATUSES: frozenset[IpTraceStatus] = frozenset(
    {
        IpTraceStatus.FAILED,
        IpTraceStatus.REJECTED,
        IpTraceStatus.DEAD_LETTERED,
    }
)
SUCCEEDED_TRACE_STATUSES: frozenset[IpTraceStatus] = frozenset(
    {
        IpTraceStatus.DELIVERED,
        IpTraceStatus.PROCESSED,
    }
)
ATTENTION_CONNECTION_STATUSES: frozenset[ConnectionStatus] = frozenset(
    {
        ConnectionStatus.PENDING_AUTH,
        ConnectionStatus.ERROR,
    }
)


class IpFailureStage(StrEnum):
    """Pipeline stage key where a trace failed or was rejected/quarantined."""

    INGEST = "ingest"
    REPLICA = "replica"
    NORMALIZE = "normalize"
    HYDRATE = "hydrate"
    DISPATCH = "dispatch"


class IpStageRank(IntEnum):
    """Deterministic SEDA stage precedence for per-trace terminal status deduplication."""

    INGEST = 1
    REPLICA = 2
    NORMALIZE = 3
    HYDRATE = 4
    DELIVER = 5


_LAYER_TO_FAILURE_STAGE: Mapping[str, IpFailureStage] = {
    PipelineStage.INGEST.value: IpFailureStage.INGEST,
    PipelineStage.REPLICA.value: IpFailureStage.REPLICA,
    PipelineStage.NORMALIZE.value: IpFailureStage.NORMALIZE,
    PipelineStage.HYDRATE.value: IpFailureStage.HYDRATE,
    PipelineStage.DELIVER.value: IpFailureStage.DISPATCH,
}


@dataclass(frozen=True, kw_only=True)
class IpDashboardCriteria:
    """Explicit query criteria bounding Tenant IP Dashboard aggregation queries."""

    tenant_id: str
    window: RollingTimeWindow
    granularity: TimeBucketGranularity
    created_after: datetime
    created_before: datetime
    stalled_cutoff: datetime
    bucket_starts: tuple[datetime, ...]
    stalled_threshold_minutes: int = DEFAULT_IP_STALLED_THRESHOLD_MINUTES
    recent_limit: int = DEFAULT_IP_DASHBOARD_RECENT_LIMIT
    entity_type_limit: int = DEFAULT_IP_DASHBOARD_ENTITY_TYPE_LIMIT
    chart_entity_type_limit: int = DEFAULT_IP_DASHBOARD_CHART_ENTITY_TYPE_LIMIT

    @classmethod
    def for_window(
        cls,
        tenant_id: str,
        window: RollingTimeWindow = RollingTimeWindow.HOURS_24,
        *,
        now: datetime | None = None,
        stalled_threshold_minutes: int = DEFAULT_IP_STALLED_THRESHOLD_MINUTES,
        recent_limit: int = DEFAULT_IP_DASHBOARD_RECENT_LIMIT,
        entity_type_limit: int = DEFAULT_IP_DASHBOARD_ENTITY_TYPE_LIMIT,
        chart_entity_type_limit: int = DEFAULT_IP_DASHBOARD_CHART_ENTITY_TYPE_LIMIT,
    ) -> IpDashboardCriteria:
        bounds = resolve_time_window_bounds(window, now=now)
        threshold_mins = max(1, stalled_threshold_minutes)
        return cls(
            tenant_id=tenant_id,
            window=bounds.window,
            granularity=bounds.granularity,
            created_after=bounds.start_at,
            created_before=bounds.end_at,
            stalled_cutoff=bounds.end_at - timedelta(minutes=threshold_mins),
            bucket_starts=bounds.bucket_starts,
            stalled_threshold_minutes=threshold_mins,
            recent_limit=min(max(1, recent_limit), MAX_IP_DASHBOARD_RECENT_LIMIT),
            entity_type_limit=min(max(1, entity_type_limit), MAX_IP_DASHBOARD_ENTITY_TYPE_LIMIT),
            chart_entity_type_limit=min(
                max(1, chart_entity_type_limit), MAX_IP_DASHBOARD_CHART_ENTITY_TYPE_LIMIT
            ),
        )


@dataclass(frozen=True, kw_only=True)
class IpStageFailureBreakdown:
    """Failed trace counts grouped by the failing IP SEDA pipeline stage."""

    ingest: int = 0
    replica: int = 0
    normalize: int = 0
    hydrate: int = 0
    dispatch: int = 0


@dataclass(frozen=True, kw_only=True)
class IpConnectionHealthSummary:
    """Control Plane summary of connection health and active stitches for a tenant."""

    total_connections: int = 0
    active_connections: int = 0
    attention_connections: int = 0
    active_stitches: int = 0


@dataclass(frozen=True, kw_only=True)
class IpTraceWindowMetrics:
    """Pure Data Plane KPI totals computed from deduplicated traces in a window."""

    total_traces: int = 0
    succeeded_traces: int = 0
    failed_traces: int = 0
    in_progress_traces: int = 0
    stalled_traces: int = 0
    replayed_traces: int = 0
    success_rate_pct: float | None = None
    failed_by_stage: IpStageFailureBreakdown = IpStageFailureBreakdown()


@dataclass(frozen=True, kw_only=True)
class IpDashboardKpis:
    """Combined Control Plane + Data Plane KPI snapshot for the IP Operations Overview."""

    total_traces: int
    succeeded_traces: int
    failed_traces: int
    in_progress_traces: int
    stalled_traces: int
    replayed_traces: int
    success_rate_pct: float | None
    active_connections: int
    attention_connections: int
    active_stitches: int
    failed_by_stage: IpStageFailureBreakdown


@dataclass(frozen=True, kw_only=True)
class IpBucketEntityTypeCount:
    """Single entity-type / stream count inside one UTC time bucket."""

    entity_type: str
    count: int


@dataclass(frozen=True, kw_only=True)
class IpVolumeSeriesBucket:
    """Single UTC time-bucketed trace volume snapshot."""

    bucket_start: datetime
    bucket_end: datetime
    total: int
    succeeded: int
    failed: int
    in_progress: int
    by_entity_type: tuple[IpBucketEntityTypeCount, ...] = ()


@dataclass(frozen=True, kw_only=True)
class IpEntityTypeBreakdownItem:
    """Aggregated volume and outcome breakdown for a canonical entity type or stream."""

    entity_type: str
    total_count: int
    succeeded_count: int
    failed_count: int
    in_progress_count: int


@dataclass(frozen=True, kw_only=True)
class IpTraceDashboardAggregation:
    """Data Plane trace aggregation snapshot returned by `TraceDashboardQueryPort`."""

    metrics: IpTraceWindowMetrics
    volume_series: tuple[IpVolumeSeriesBucket, ...]
    entity_types: tuple[IpEntityTypeBreakdownItem, ...]
    attention_traces: tuple[TraceLineageItemDTO, ...]
    recent_traces: tuple[TraceLineageItemDTO, ...]


@dataclass(frozen=True, kw_only=True)
class IpDashboardSummary:
    """Complete operational snapshot for the Tenant IP Overview dashboard."""

    window: RollingTimeWindow
    granularity: TimeBucketGranularity
    window_start: datetime
    window_end: datetime
    stalled_threshold_minutes: int
    kpis: IpDashboardKpis
    volume_series: tuple[IpVolumeSeriesBucket, ...]
    entity_types: tuple[IpEntityTypeBreakdownItem, ...]
    attention_traces: tuple[TraceLineageItemDTO, ...]
    recent_traces: tuple[TraceLineageItemDTO, ...]


@dataclass(frozen=True, kw_only=True)
class IpTraceStageCandidate:
    """Pure candidate row emitted by a single SEDA stage prior to per-trace deduplication."""

    trace_id: str
    stage_rank: int
    primary_layer: PipelineStage
    status: IpTraceStatus
    timestamp: datetime
    entity_type: str = UNKNOWN_CATEGORY
    correlation_id: str | None = None
    replay_count: int = 0
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    failing_stage: IpFailureStage | None = None


def parse_trace_status(raw: IpTraceStatus | str | None) -> IpTraceStatus:
    """Coerces a raw trace status string into `IpTraceStatus`, defaulting to `UNKNOWN`."""
    if isinstance(raw, IpTraceStatus):
        return raw
    if isinstance(raw, str):
        try:
            return IpTraceStatus(raw)
        except ValueError:
            return IpTraceStatus.UNKNOWN
    return IpTraceStatus.UNKNOWN


def is_failed_trace_status(status: IpTraceStatus) -> bool:
    return status in FAILED_TRACE_STATUSES


def is_succeeded_trace_status(status: IpTraceStatus) -> bool:
    return status in SUCCEEDED_TRACE_STATUSES


def derive_failure_stage(status: IpTraceStatus, primary_layer: str) -> IpFailureStage | None:
    """Maps a failed trace status + primary pipeline layer to its failing stage bucket."""
    if not is_failed_trace_status(status):
        return None
    return _LAYER_TO_FAILURE_STAGE.get(primary_layer, IpFailureStage.DISPATCH)


def normalize_entity_type(raw: str | None) -> str:
    """Normalizes blank or missing stream/canonical type names to `UNKNOWN`."""
    if raw is None:
        return UNKNOWN_CATEGORY
    cleaned = raw.strip()
    return cleaned if cleaned else UNKNOWN_CATEGORY


def build_empty_volume_series(
    criteria: IpDashboardCriteria,
) -> tuple[IpVolumeSeriesBucket, ...]:
    """Builds a contiguous zero-filled sequence of UTC buckets for `criteria`."""
    step = get_bucket_step(criteria.granularity)
    return tuple(
        IpVolumeSeriesBucket(
            bucket_start=bucket_start,
            bucket_end=bucket_start + step,
            total=0,
            succeeded=0,
            failed=0,
            in_progress=0,
            by_entity_type=(),
        )
        for bucket_start in criteria.bucket_starts
    )


def summarize_connection_health(
    *,
    statuses: Sequence[ConnectionStatus],
    active_stitches_count: int,
) -> IpConnectionHealthSummary:
    """Aggregates Control Plane connection status counts and active stitch count."""
    active_connections = sum(1 for s in statuses if s == ConnectionStatus.ACTIVE)
    attention_connections = sum(1 for s in statuses if s in ATTENTION_CONNECTION_STATUSES)
    return IpConnectionHealthSummary(
        total_connections=len(statuses),
        active_connections=active_connections,
        attention_connections=attention_connections,
        active_stitches=max(0, active_stitches_count),
    )


def build_ip_dashboard_summary(
    *,
    criteria: IpDashboardCriteria,
    control_plane: IpConnectionHealthSummary,
    data_plane: IpTraceDashboardAggregation,
) -> IpDashboardSummary:
    """Combines independent Control Plane and Data Plane read models into one pure summary."""
    return IpDashboardSummary(
        window=criteria.window,
        granularity=criteria.granularity,
        window_start=criteria.created_after,
        window_end=criteria.created_before,
        stalled_threshold_minutes=criteria.stalled_threshold_minutes,
        kpis=IpDashboardKpis(
            total_traces=data_plane.metrics.total_traces,
            succeeded_traces=data_plane.metrics.succeeded_traces,
            failed_traces=data_plane.metrics.failed_traces,
            in_progress_traces=data_plane.metrics.in_progress_traces,
            stalled_traces=data_plane.metrics.stalled_traces,
            replayed_traces=data_plane.metrics.replayed_traces,
            success_rate_pct=data_plane.metrics.success_rate_pct,
            active_connections=control_plane.active_connections,
            attention_connections=control_plane.attention_connections,
            active_stitches=control_plane.active_stitches,
            failed_by_stage=data_plane.metrics.failed_by_stage,
        ),
        volume_series=data_plane.volume_series,
        entity_types=data_plane.entity_types,
        attention_traces=data_plane.attention_traces,
        recent_traces=data_plane.recent_traces,
    )


@dataclass(frozen=True, kw_only=True)
class IpSeriesBucketRow:
    """Normalized pre-aggregated count row for one (UTC bucket, entity_type) cell."""

    bucket_start: datetime
    entity_type: str
    total: int
    succeeded: int
    failed: int
    in_progress: int


def deduplicate_trace_candidates(
    candidates: Sequence[IpTraceStageCandidate],
    criteria: IpDashboardCriteria,
) -> tuple[IpTraceStageCandidate, ...]:
    """Reduces multi-stage rows to one deterministic terminal candidate per `trace_id` within window.

    Precedence: highest `stage_rank`, then newest UTC timestamp, then failure over non-failure on ties.
    Preserves replay lineage (`replay_count`, `parent_trace_id`, `original_trace_id`) across stages.
    """
    in_window = [
        candidate
        for candidate in candidates
        if criteria.created_after <= ensure_utc(candidate.timestamp) <= criteria.created_before
    ]
    selected: dict[str, IpTraceStageCandidate] = {}
    max_replay_by_trace: dict[str, int] = {}
    parent_by_trace: dict[str, str] = {}
    original_by_trace: dict[str, str] = {}

    for candidate in in_window:
        tid = candidate.trace_id
        if candidate.replay_count > max_replay_by_trace.get(tid, 0):
            max_replay_by_trace[tid] = candidate.replay_count
        if candidate.parent_trace_id and tid not in parent_by_trace:
            parent_by_trace[tid] = candidate.parent_trace_id
        if candidate.original_trace_id and tid not in original_by_trace:
            original_by_trace[tid] = candidate.original_trace_id

        existing = selected.get(tid)
        if existing is None:
            selected[tid] = candidate
            continue
        candidate_key = (
            candidate.stage_rank,
            ensure_utc(candidate.timestamp),
            1 if is_failed_trace_status(candidate.status) else 0,
        )
        existing_key = (
            existing.stage_rank,
            ensure_utc(existing.timestamp),
            1 if is_failed_trace_status(existing.status) else 0,
        )
        if candidate_key > existing_key:
            selected[tid] = candidate

    resolved: list[IpTraceStageCandidate] = []
    for tid, winner in selected.items():
        resolved.append(
            replace(
                winner,
                replay_count=max(winner.replay_count, max_replay_by_trace.get(tid, 0)),
                parent_trace_id=winner.parent_trace_id or parent_by_trace.get(tid),
                original_trace_id=winner.original_trace_id or original_by_trace.get(tid),
            )
        )
    return tuple(resolved)


@dataclass
class _BucketAccumulator:
    total: int = 0
    succeeded: int = 0
    failed: int = 0
    in_progress: int = 0
    entity_counts: dict[str, int] | None = None

    def add(
        self,
        *,
        entity_type: str,
        total: int,
        succeeded: int,
        failed: int,
        in_progress: int,
    ) -> None:
        self.total += total
        self.succeeded += succeeded
        self.failed += failed
        self.in_progress += in_progress
        if self.entity_counts is None:
            self.entity_counts = {}
        self.entity_counts[entity_type] = self.entity_counts.get(entity_type, 0) + total


def build_volume_series_and_entity_types(
    rows: Sequence[IpSeriesBucketRow],
    criteria: IpDashboardCriteria,
) -> tuple[tuple[IpVolumeSeriesBucket, ...], tuple[IpEntityTypeBreakdownItem, ...]]:
    """Folds pre-aggregated (bucket, entity_type) rows into dense UTC series and ranked breakdowns."""
    buckets_acc: dict[datetime, _BucketAccumulator] = {}
    entity_acc: dict[str, _BucketAccumulator] = {}

    for row in rows:
        bucket_dt = ensure_utc(row.bucket_start)
        entity_name = normalize_entity_type(row.entity_type)
        buckets_acc.setdefault(bucket_dt, _BucketAccumulator()).add(
            entity_type=entity_name,
            total=row.total,
            succeeded=row.succeeded,
            failed=row.failed,
            in_progress=row.in_progress,
        )
        entity_acc.setdefault(entity_name, _BucketAccumulator()).add(
            entity_type=entity_name,
            total=row.total,
            succeeded=row.succeeded,
            failed=row.failed,
            in_progress=row.in_progress,
        )

    sorted_entities = sorted(entity_acc.items(), key=lambda kv: (-kv[1].total, kv[0]))
    chart_limit = min(
        max(1, criteria.chart_entity_type_limit), MAX_IP_DASHBOARD_CHART_ENTITY_TYPE_LIMIT
    )
    top_chart_entities = tuple(name for name, _ in sorted_entities[:chart_limit])
    step = get_bucket_step(criteria.granularity)
    volume_series = tuple(
        IpVolumeSeriesBucket(
            bucket_start=bucket_start,
            bucket_end=bucket_start + step,
            total=(acc.total if (acc := buckets_acc.get(bucket_start)) is not None else 0),
            succeeded=acc.succeeded if acc is not None else 0,
            failed=acc.failed if acc is not None else 0,
            in_progress=acc.in_progress if acc is not None else 0,
            by_entity_type=tuple(
                IpBucketEntityTypeCount(entity_type=item.category, count=item.count)
                for item in fold_top_category_counts(
                    acc.entity_counts or {}, top_categories=top_chart_entities
                )
            )
            if acc is not None
            else (),
        )
        for bucket_start in criteria.bucket_starts
    )

    entity_limit = min(max(1, criteria.entity_type_limit), MAX_IP_DASHBOARD_ENTITY_TYPE_LIMIT)
    entity_types = tuple(
        IpEntityTypeBreakdownItem(
            entity_type=name,
            total_count=acc.total,
            succeeded_count=acc.succeeded,
            failed_count=acc.failed,
            in_progress_count=acc.in_progress,
        )
        for name, acc in sorted_entities[:entity_limit]
    )
    return volume_series, entity_types


def aggregate_ip_trace_stage_candidates(
    candidates: Sequence[IpTraceStageCandidate],
    criteria: IpDashboardCriteria,
) -> IpTraceDashboardAggregation:
    """Pure reference aggregation engine over stage candidate records (zero DB/IO dependencies)."""
    deduped = deduplicate_trace_candidates(candidates, criteria)
    if not deduped:
        return IpTraceDashboardAggregation(
            metrics=IpTraceWindowMetrics(),
            volume_series=build_empty_volume_series(criteria),
            entity_types=(),
            attention_traces=(),
            recent_traces=(),
        )

    stage_failures = {stage: 0 for stage in IpFailureStage}
    succeeded_count = 0
    failed_count = 0
    in_progress_count = 0
    stalled_count = 0
    replayed_count = 0
    series_rows: list[IpSeriesBucketRow] = []
    attention_rows: list[IpTraceStageCandidate] = []

    for row in deduped:
        failed = is_failed_trace_status(row.status)
        succeeded = is_succeeded_trace_status(row.status)
        in_progress = not failed and not succeeded
        ts_utc = ensure_utc(row.timestamp)
        stalled = in_progress and ts_utc <= criteria.stalled_cutoff

        if succeeded:
            succeeded_count += 1
        elif failed:
            failed_count += 1
            failure_stage = row.failing_stage or derive_failure_stage(
                row.status, row.primary_layer.value
            )
            if failure_stage is not None:
                stage_failures[failure_stage] += 1
        else:
            in_progress_count += 1
            if stalled:
                stalled_count += 1

        if failed or stalled:
            attention_rows.append(row)

        if row.replay_count > 0:
            replayed_count += 1

        entity_name = normalize_entity_type(row.entity_type)
        bucket_dt = truncate_to_utc_bucket(ts_utc, criteria.granularity)
        series_rows.append(
            IpSeriesBucketRow(
                bucket_start=bucket_dt,
                entity_type=entity_name,
                total=1,
                succeeded=1 if succeeded else 0,
                failed=1 if failed else 0,
                in_progress=1 if in_progress else 0,
            )
        )

    volume_series, entity_types = build_volume_series_and_entity_types(series_rows, criteria)

    recent_limit = min(max(1, criteria.recent_limit), MAX_IP_DASHBOARD_RECENT_LIMIT)
    ordered_recent = sorted(
        deduped,
        key=lambda r: (ensure_utc(r.timestamp), r.trace_id),
        reverse=True,
    )[:recent_limit]
    ordered_attention = sorted(
        attention_rows,
        key=lambda r: (
            1 if is_failed_trace_status(r.status) else 0,
            ensure_utc(r.timestamp),
            r.trace_id,
        ),
        reverse=True,
    )[:recent_limit]

    def _to_lineage_item(item: IpTraceStageCandidate) -> TraceLineageItemDTO:
        return TraceLineageItemDTO(
            trace_id=item.trace_id,
            correlation_id=item.correlation_id,
            status=item.status.value,
            primary_layer=item.primary_layer.value,
            created_at=ensure_utc(item.timestamp),
            replay_count=item.replay_count,
            parent_trace_id=item.parent_trace_id,
            original_trace_id=item.original_trace_id or item.trace_id,
        )

    return IpTraceDashboardAggregation(
        metrics=IpTraceWindowMetrics(
            total_traces=len(deduped),
            succeeded_traces=succeeded_count,
            failed_traces=failed_count,
            in_progress_traces=in_progress_count,
            stalled_traces=stalled_count,
            replayed_traces=replayed_count,
            success_rate_pct=compute_rate_pct(succeeded_count, succeeded_count + failed_count),
            failed_by_stage=IpStageFailureBreakdown(
                ingest=stage_failures[IpFailureStage.INGEST],
                replica=stage_failures[IpFailureStage.REPLICA],
                normalize=stage_failures[IpFailureStage.NORMALIZE],
                hydrate=stage_failures[IpFailureStage.HYDRATE],
                dispatch=stage_failures[IpFailureStage.DISPATCH],
            ),
        ),
        volume_series=volume_series,
        entity_types=entity_types,
        attention_traces=tuple(_to_lineage_item(r) for r in ordered_attention),
        recent_traces=tuple(_to_lineage_item(r) for r in ordered_recent),
    )


__all__ = [
    "ATTENTION_CONNECTION_STATUSES",
    "DEFAULT_IP_DASHBOARD_CHART_ENTITY_TYPE_LIMIT",
    "DEFAULT_IP_DASHBOARD_ENTITY_TYPE_LIMIT",
    "DEFAULT_IP_DASHBOARD_RECENT_LIMIT",
    "DEFAULT_IP_STALLED_THRESHOLD",
    "DEFAULT_IP_STALLED_THRESHOLD_MINUTES",
    "FAILED_TRACE_STATUSES",
    "MAX_IP_DASHBOARD_CHART_ENTITY_TYPE_LIMIT",
    "MAX_IP_DASHBOARD_ENTITY_TYPE_LIMIT",
    "MAX_IP_DASHBOARD_RECENT_LIMIT",
    "SUCCEEDED_TRACE_STATUSES",
    "IpBucketEntityTypeCount",
    "IpConnectionHealthSummary",
    "IpDashboardCriteria",
    "IpDashboardKpis",
    "IpDashboardSummary",
    "IpEntityTypeBreakdownItem",
    "IpFailureStage",
    "IpSeriesBucketRow",
    "IpStageFailureBreakdown",
    "IpStageRank",
    "IpTraceDashboardAggregation",
    "IpTraceStageCandidate",
    "IpTraceWindowMetrics",
    "IpVolumeSeriesBucket",
    "aggregate_ip_trace_stage_candidates",
    "build_empty_volume_series",
    "build_ip_dashboard_summary",
    "build_volume_series_and_entity_types",
    "deduplicate_trace_candidates",
    "derive_failure_stage",
    "is_failed_trace_status",
    "is_succeeded_trace_status",
    "normalize_entity_type",
    "parse_trace_status",
    "summarize_connection_health",
]
