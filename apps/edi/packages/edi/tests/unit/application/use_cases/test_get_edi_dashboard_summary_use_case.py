"""Unit tests for GetEdiDashboardSummaryUseCase."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from edi.application.use_cases.trace.get_edi_dashboard_summary_use_case import (
    GetEdiDashboardSummaryQuery,
    GetEdiDashboardSummaryUseCase,
)
from edi.domain.transaction.dashboard import (
    OTHER_TRANSACTION_TYPE,
    DashboardTimeWindow,
)
from edi.domain.transaction.summary import (
    TransactionListCriteria,
    TransactionOverallStatus,
    TransactionStageName,
    TransactionStageState,
    TransactionSummary,
)
from edi.testing.fakes.pipeline_fakes import FakeDataPlaneUnitOfWork

FIXED_NOW = datetime(2026, 11, 30, 12, 30, 0, tzinfo=UTC)


def _make_summary(
    *,
    trace_id: str,
    direction: str,
    overall_status: TransactionOverallStatus,
    created_at: datetime,
    transaction_type: str | None = "204",
    failed_stage: TransactionStageName | None = None,
    replay_count: int = 0,
) -> TransactionSummary:
    transform = (
        TransactionStageState.FAILED
        if failed_stage == TransactionStageName.TRANSFORM
        else TransactionStageState.COMPLETED
    )
    delivery = (
        TransactionStageState.SKIPPED
        if failed_stage == TransactionStageName.TRANSFORM
        else TransactionStageState.FAILED
        if failed_stage == TransactionStageName.DELIVERY
        else TransactionStageState.COMPLETED
        if overall_status == TransactionOverallStatus.DELIVERED
        else TransactionStageState.PENDING
    )
    return TransactionSummary(
        trace_id=trace_id,
        direction=direction,
        overall_status=overall_status,
        ingest_status=TransactionStageState.COMPLETED,
        transform_status=transform,
        delivery_status=delivery,
        failed_stage=failed_stage,
        transaction_type=transaction_type,
        replay_count=replay_count,
        created_at=created_at,
        updated_at=created_at,
    )


def _seeded_uow() -> FakeDataPlaneUnitOfWork:
    uow = FakeDataPlaneUnitOfWork()
    uow.transactions.items = [
        _make_summary(
            trace_id="trace_delivered_1",
            direction="INBOUND",
            overall_status=TransactionOverallStatus.DELIVERED,
            transaction_type="204",
            created_at=datetime(2026, 11, 30, 11, 15, 0, tzinfo=UTC),
        ),
        _make_summary(
            trace_id="trace_delivered_2",
            direction="OUTBOUND",
            overall_status=TransactionOverallStatus.DELIVERED,
            transaction_type="214",
            replay_count=1,
            created_at=datetime(2026, 11, 30, 11, 45, 0, tzinfo=UTC),
        ),
        _make_summary(
            trace_id="trace_failed_delivery",
            direction="INBOUND",
            overall_status=TransactionOverallStatus.FAILED,
            failed_stage=TransactionStageName.DELIVERY,
            transaction_type="204",
            created_at=datetime(2026, 11, 30, 12, 5, 0, tzinfo=UTC),
        ),
        # Stalled (> 5 minutes old, still IN_PROGRESS)
        _make_summary(
            trace_id="trace_stalled",
            direction="OUTBOUND",
            overall_status=TransactionOverallStatus.IN_PROGRESS,
            transaction_type="990",
            created_at=datetime(2026, 11, 30, 12, 20, 0, tzinfo=UTC),
        ),
        # Fresh in-flight (1 minute old) — must NOT count as stalled or alarm attention feed
        _make_summary(
            trace_id="trace_fresh_inflight",
            direction="INBOUND",
            overall_status=TransactionOverallStatus.IN_PROGRESS,
            transaction_type="850",
            created_at=datetime(2026, 11, 30, 12, 29, 0, tzinfo=UTC),
        ),
        # Outside 24h window — must be excluded
        _make_summary(
            trace_id="trace_old",
            direction="INBOUND",
            overall_status=TransactionOverallStatus.FAILED,
            failed_stage=TransactionStageName.TRANSFORM,
            transaction_type="850",
            created_at=datetime(2026, 11, 28, 10, 0, 0, tzinfo=UTC),
        ),
    ]
    return uow


@pytest.mark.asyncio
async def test_dashboard_summary_computes_window_kpis() -> None:
    result = await GetEdiDashboardSummaryUseCase(_seeded_uow()).execute(
        GetEdiDashboardSummaryQuery(
            tenant_id="tnt_1",
            window=DashboardTimeWindow.HOURS_24,
            now=FIXED_NOW,
        )
    )

    assert result.window == "24h"
    assert result.granularity == "hour"
    assert result.kpis.total_transactions == 5
    assert result.kpis.inbound_count == 3
    assert result.kpis.outbound_count == 2
    assert result.kpis.delivered_count == 2
    assert result.kpis.failed_count == 1
    assert result.kpis.in_progress_count == 2
    assert result.kpis.replayed_count == 1
    assert result.kpis.success_rate_pct == 66.7
    assert result.kpis.failed_by_stage.delivery == 1
    assert result.kpis.failed_by_stage.transform == 0


@pytest.mark.asyncio
async def test_dashboard_summary_counts_only_stalled_in_progress_transactions() -> None:
    result = await GetEdiDashboardSummaryUseCase(_seeded_uow()).execute(
        GetEdiDashboardSummaryQuery(
            tenant_id="tnt_1",
            window=DashboardTimeWindow.HOURS_24,
            now=FIXED_NOW,
        )
    )

    assert result.stalled_threshold_minutes == 5
    assert result.kpis.stalled_count == 1


@pytest.mark.asyncio
async def test_dashboard_summary_populates_contiguous_hourly_buckets_with_doc_types() -> None:
    result = await GetEdiDashboardSummaryUseCase(_seeded_uow()).execute(
        GetEdiDashboardSummaryQuery(
            tenant_id="tnt_1",
            window=DashboardTimeWindow.HOURS_24,
            now=FIXED_NOW,
        )
    )

    assert len(result.volume_series) == 24
    hour_11 = next(b for b in result.volume_series if b.bucket_start.hour == 11)
    assert hour_11.bucket_end == hour_11.bucket_start + timedelta(hours=1)
    assert hour_11.total == 2
    assert hour_11.delivered == 2
    assert hour_11.inbound == 1
    assert hour_11.outbound == 1
    assert [(d.transaction_type, d.count) for d in hour_11.by_document_type] == [
        ("204", 1),
        ("214", 1),
    ]


@pytest.mark.asyncio
async def test_dashboard_summary_uses_15m_granularity_for_6h_window() -> None:
    result = await GetEdiDashboardSummaryUseCase(_seeded_uow()).execute(
        GetEdiDashboardSummaryQuery(
            tenant_id="tnt_1",
            window=DashboardTimeWindow.HOURS_6,
            now=FIXED_NOW,
        )
    )

    assert result.window == "6h"
    assert result.granularity == "15m"
    assert len(result.volume_series) == 24
    bucket_1215 = next(
        b
        for b in result.volume_series
        if b.bucket_start == datetime(2026, 11, 30, 12, 15, tzinfo=UTC)
    )
    assert bucket_1215.bucket_end == datetime(2026, 11, 30, 12, 30, tzinfo=UTC)
    assert bucket_1215.total == 2


@pytest.mark.asyncio
async def test_dashboard_summary_folds_excess_bucket_doc_types_into_other() -> None:
    result = await GetEdiDashboardSummaryUseCase(_seeded_uow()).execute(
        GetEdiDashboardSummaryQuery(
            tenant_id="tnt_1",
            window=DashboardTimeWindow.HOURS_6,
            chart_doc_type_limit=2,
            now=FIXED_NOW,
        )
    )

    bucket_1215 = next(
        b
        for b in result.volume_series
        if b.bucket_start == datetime(2026, 11, 30, 12, 15, tzinfo=UTC)
    )
    # Top 2 doc types across window are 204 (2), 214 (1) -> 850 & 990 in 12:15 bucket fold into OTHER
    assert [(d.transaction_type, d.count) for d in bucket_1215.by_document_type] == [
        (OTHER_TRANSACTION_TYPE, 2),
    ]


@pytest.mark.asyncio
async def test_dashboard_summary_attention_excludes_fresh_inflight_transactions() -> None:
    result = await GetEdiDashboardSummaryUseCase(_seeded_uow()).execute(
        GetEdiDashboardSummaryQuery(
            tenant_id="tnt_1",
            window=DashboardTimeWindow.HOURS_24,
            now=FIXED_NOW,
        )
    )

    assert [t.trace_id for t in result.attention_transactions] == [
        "trace_failed_delivery",
        "trace_stalled",
    ]
    assert result.recent_transactions[0].trace_id == "trace_fresh_inflight"


@pytest.mark.asyncio
async def test_list_transactions_treats_created_before_as_exclusive_bucket_boundary() -> None:
    uow = _seeded_uow()
    page = await uow.transactions.list_transactions(
        TransactionListCriteria(
            tenant_id="tnt_1",
            created_after=datetime(2026, 11, 30, 11, 0, 0, tzinfo=UTC),
            created_before=datetime(2026, 11, 30, 11, 45, 0, tzinfo=UTC),
        )
    )

    assert [item.trace_id for item in page.items] == ["trace_delivered_1"]
