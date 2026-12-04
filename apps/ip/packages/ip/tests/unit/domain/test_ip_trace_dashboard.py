"""Zero-mock pure unit tests for IP trace dashboard domain rules and deduplication."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ip.engine.domain.connection.enums import ConnectionStatus
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.trace.dashboard import (
    IpDashboardCriteria,
    IpFailureStage,
    IpTraceStageCandidate,
    aggregate_ip_trace_stage_candidates,
    deduplicate_trace_candidates,
    summarize_connection_health,
)
from ip.engine.domain.trace.enums import IpTraceStatus
from seedwork.domain.time_series import RollingTimeWindow, TimeBucketGranularity


def _fixed_now() -> datetime:
    return datetime(2026, 12, 1, 14, 30, tzinfo=UTC)


def test_dashboard_criteria_resolves_6h_15m_granularity() -> None:
    criteria = IpDashboardCriteria.for_window(
        "ten_01",
        RollingTimeWindow.HOURS_6,
        now=_fixed_now(),
    )
    assert criteria.granularity is TimeBucketGranularity.FIFTEEN_MINUTES
    assert len(criteria.bucket_starts) == 24


def test_dashboard_criteria_resolves_7d_daily_granularity() -> None:
    criteria = IpDashboardCriteria.for_window(
        "ten_01",
        RollingTimeWindow.DAYS_7,
        now=_fixed_now(),
    )
    assert criteria.granularity is TimeBucketGranularity.DAY
    assert len(criteria.bucket_starts) == 7


def test_deduplicate_trace_candidates_selects_highest_stage_rank_per_trace() -> None:
    now = _fixed_now()
    criteria = IpDashboardCriteria.for_window("ten_01", RollingTimeWindow.HOURS_24, now=now)
    candidates = [
        IpTraceStageCandidate(
            trace_id="trc_01",
            stage_rank=1,
            primary_layer=PipelineStage.INGEST,
            status=IpTraceStatus.INGESTED,
            timestamp=now - timedelta(minutes=20),
            entity_type="orders",
        ),
        IpTraceStageCandidate(
            trace_id="trc_01",
            stage_rank=3,
            primary_layer=PipelineStage.NORMALIZE,
            status=IpTraceStatus.NORMALIZED,
            timestamp=now - timedelta(minutes=19),
            entity_type="Order",
        ),
        IpTraceStageCandidate(
            trace_id="trc_01",
            stage_rank=5,
            primary_layer=PipelineStage.DELIVER,
            status=IpTraceStatus.DELIVERED,
            timestamp=now - timedelta(minutes=18),
            entity_type="orders",
        ),
    ]

    deduped = deduplicate_trace_candidates(candidates, criteria)
    assert len(deduped) == 1
    assert deduped[0].primary_layer is PipelineStage.DELIVER
    assert deduped[0].status is IpTraceStatus.DELIVERED


def test_deduplicate_trace_candidates_prefers_failure_when_stage_rank_ties() -> None:
    now = _fixed_now()
    criteria = IpDashboardCriteria.for_window("ten_01", RollingTimeWindow.HOURS_24, now=now)
    candidates = [
        IpTraceStageCandidate(
            trace_id="trc_tie",
            stage_rank=3,
            primary_layer=PipelineStage.NORMALIZE,
            status=IpTraceStatus.NORMALIZED,
            timestamp=now - timedelta(minutes=10),
            entity_type="Order",
        ),
        IpTraceStageCandidate(
            trace_id="trc_tie",
            stage_rank=3,
            primary_layer=PipelineStage.NORMALIZE,
            status=IpTraceStatus.REJECTED,
            timestamp=now - timedelta(minutes=10),
            entity_type="orders",
            failing_stage=IpFailureStage.NORMALIZE,
        ),
    ]

    deduped = deduplicate_trace_candidates(candidates, criteria)
    assert len(deduped) == 1
    assert deduped[0].status is IpTraceStatus.REJECTED
    assert deduped[0].failing_stage is IpFailureStage.NORMALIZE


def test_aggregate_candidates_tracks_stalled_replayed_failure_metrics() -> None:
    now = _fixed_now()
    criteria = IpDashboardCriteria.for_window(
        "ten_01",
        RollingTimeWindow.HOURS_24,
        now=now,
        stalled_threshold_minutes=5,
    )
    candidates = [
        IpTraceStageCandidate(
            trace_id="trc_ok",
            stage_rank=5,
            primary_layer=PipelineStage.DELIVER,
            status=IpTraceStatus.DELIVERED,
            timestamp=now - timedelta(minutes=30),
            entity_type="Order",
        ),
        IpTraceStageCandidate(
            trace_id="trc_replayed_fail",
            stage_rank=5,
            primary_layer=PipelineStage.DELIVER,
            status=IpTraceStatus.FAILED,
            timestamp=now - timedelta(minutes=2),
            entity_type="Invoice",
            replay_count=2,
            failing_stage=IpFailureStage.DISPATCH,
        ),
        IpTraceStageCandidate(
            trace_id="trc_stalled",
            stage_rank=1,
            primary_layer=PipelineStage.INGEST,
            status=IpTraceStatus.INGESTED,
            timestamp=now - timedelta(minutes=12),
            entity_type="Order",
        ),
        IpTraceStageCandidate(
            trace_id="trc_outside_window",
            stage_rank=5,
            primary_layer=PipelineStage.DELIVER,
            status=IpTraceStatus.DELIVERED,
            timestamp=now - timedelta(hours=30),
            entity_type="Order",
        ),
    ]

    agg = aggregate_ip_trace_stage_candidates(candidates, criteria)
    assert agg.metrics.total_traces == 3
    assert agg.metrics.succeeded_traces == 1
    assert agg.metrics.failed_traces == 1
    assert agg.metrics.in_progress_traces == 1
    assert agg.metrics.stalled_traces == 1
    assert agg.metrics.replayed_traces == 1
    assert agg.metrics.success_rate_pct == 50.0
    assert agg.metrics.failed_by_stage.dispatch == 1
    assert len(agg.attention_traces) == 2
    assert agg.attention_traces[0].trace_id == "trc_replayed_fail"
    assert agg.recent_traces[0].trace_id == "trc_replayed_fail"


def test_summarize_connection_health_flags_attention_statuses() -> None:
    summary = summarize_connection_health(
        statuses=[
            ConnectionStatus.ACTIVE,
            ConnectionStatus.ACTIVE,
            ConnectionStatus.PENDING_AUTH,
            ConnectionStatus.ERROR,
            ConnectionStatus.DEACTIVATED,
        ],
        active_stitches_count=4,
    )
    assert summary.total_connections == 5
    assert summary.active_connections == 2
    assert summary.attention_connections == 2
    assert summary.active_stitches == 4


def test_dashboard_criteria_clamps_chart_entity_type_limit() -> None:
    criteria = IpDashboardCriteria.for_window(
        "ten_01",
        RollingTimeWindow.HOURS_24,
        now=_fixed_now(),
        chart_entity_type_limit=99,
    )
    assert criteria.chart_entity_type_limit == 10


def test_deduplicate_prefers_newer_success_over_earlier_failure_at_same_stage() -> None:
    now = _fixed_now()
    criteria = IpDashboardCriteria.for_window("ten_01", RollingTimeWindow.HOURS_24, now=now)
    candidates = [
        IpTraceStageCandidate(
            trace_id="trc_retry_ok",
            stage_rank=5,
            primary_layer=PipelineStage.DELIVER,
            status=IpTraceStatus.FAILED,
            timestamp=now - timedelta(minutes=10),
            entity_type="Order",
            failing_stage=IpFailureStage.DISPATCH,
        ),
        IpTraceStageCandidate(
            trace_id="trc_retry_ok",
            stage_rank=5,
            primary_layer=PipelineStage.DELIVER,
            status=IpTraceStatus.DELIVERED,
            timestamp=now - timedelta(minutes=8),
            entity_type="Order",
        ),
    ]
    deduped = deduplicate_trace_candidates(candidates, criteria)
    assert len(deduped) == 1
    assert deduped[0].status is IpTraceStatus.DELIVERED


def test_deduplicate_preserves_replay_lineage_across_stages() -> None:
    now = _fixed_now()
    criteria = IpDashboardCriteria.for_window("ten_01", RollingTimeWindow.HOURS_24, now=now)
    candidates = [
        IpTraceStageCandidate(
            trace_id="trc_replayed_q",
            stage_rank=1,
            primary_layer=PipelineStage.INGEST,
            status=IpTraceStatus.INGESTED,
            timestamp=now - timedelta(minutes=5),
            entity_type="Order",
            replay_count=3,
            parent_trace_id="trc_parent",
            original_trace_id="trc_origin",
        ),
        IpTraceStageCandidate(
            trace_id="trc_replayed_q",
            stage_rank=5,
            primary_layer=PipelineStage.DELIVER,
            status=IpTraceStatus.DEAD_LETTERED,
            timestamp=now - timedelta(minutes=4),
            entity_type="Order",
            replay_count=0,
            failing_stage=IpFailureStage.DISPATCH,
        ),
    ]
    deduped = deduplicate_trace_candidates(candidates, criteria)
    assert len(deduped) == 1
    assert deduped[0].status is IpTraceStatus.DEAD_LETTERED
    assert deduped[0].replay_count == 3
    assert deduped[0].parent_trace_id == "trc_parent"
    assert deduped[0].original_trace_id == "trc_origin"


def test_aggregate_classifies_normalized_trace_as_stalled_in_progress() -> None:
    now = _fixed_now()
    criteria = IpDashboardCriteria.for_window(
        "ten_01",
        RollingTimeWindow.HOURS_24,
        now=now,
        stalled_threshold_minutes=5,
    )
    candidates = [
        IpTraceStageCandidate(
            trace_id="trc_norm_stalled",
            stage_rank=3,
            primary_layer=PipelineStage.NORMALIZE,
            status=IpTraceStatus.NORMALIZED,
            timestamp=now - timedelta(minutes=5),
            entity_type="Order",
        ),
    ]
    agg = aggregate_ip_trace_stage_candidates(candidates, criteria)
    assert agg.metrics.succeeded_traces == 0
    assert agg.metrics.in_progress_traces == 1
    assert agg.metrics.stalled_traces == 1


def test_aggregate_ranks_active_failures_before_newer_stalled_traces() -> None:
    now = _fixed_now()
    criteria = IpDashboardCriteria.for_window(
        "ten_01",
        RollingTimeWindow.HOURS_24,
        now=now,
        stalled_threshold_minutes=5,
    )
    candidates = [
        IpTraceStageCandidate(
            trace_id="trc_norm_stalled",
            stage_rank=3,
            primary_layer=PipelineStage.NORMALIZE,
            status=IpTraceStatus.NORMALIZED,
            timestamp=now - timedelta(minutes=5),
            entity_type="Order",
        ),
        IpTraceStageCandidate(
            trace_id="trc_older_fail",
            stage_rank=1,
            primary_layer=PipelineStage.INGEST,
            status=IpTraceStatus.FAILED,
            timestamp=now - timedelta(minutes=20),
            entity_type="Invoice",
            failing_stage=IpFailureStage.INGEST,
        ),
    ]
    agg = aggregate_ip_trace_stage_candidates(candidates, criteria)
    assert agg.metrics.failed_by_stage.ingest == 1
    assert [item.trace_id for item in agg.attention_traces] == [
        "trc_older_fail",
        "trc_norm_stalled",
    ]


def test_naive_datetime_preserved_as_utc_without_host_timezone_shift() -> None:
    naive_now = datetime(2026, 12, 1, 14, 30)
    criteria = IpDashboardCriteria.for_window("ten_01", RollingTimeWindow.HOURS_6, now=naive_now)
    assert criteria.created_before == datetime(2026, 12, 1, 14, 30, tzinfo=UTC)
