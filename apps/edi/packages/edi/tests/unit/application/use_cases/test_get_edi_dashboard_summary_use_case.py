"""Unit tests for GetEdiDashboardSummaryUseCase."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from edi.application.use_cases.trace.get_edi_dashboard_summary_use_case import (
    GetEdiDashboardSummaryQuery,
    GetEdiDashboardSummaryUseCase,
)
from edi.domain.transaction.dashboard import DashboardTimeWindow
from edi.domain.transaction.summary import (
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
        _make_summary(
            trace_id="trace_in_progress",
            direction="OUTBOUND",
            overall_status=TransactionOverallStatus.IN_PROGRESS,
            transaction_type="990",
            created_at=datetime(2026, 11, 30, 12, 20, 0, tzinfo=UTC),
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
async def test_dashboard_summary_computes_window_kpis_excluding_out_of_window_items() -> None:
    result = await GetEdiDashboardSummaryUseCase(_seeded_uow()).execute(
        GetEdiDashboardSummaryQuery(
            tenant_id="tnt_1",
            window=DashboardTimeWindow.HOURS_24,
            now=FIXED_NOW,
        )
    )

    assert result.window == "24h"
    assert result.granularity == "hour"
    assert result.kpis.total_transactions == 4
    assert result.kpis.inbound_count == 2
    assert result.kpis.outbound_count == 2
    assert result.kpis.delivered_count == 2
    assert result.kpis.failed_count == 1
    assert result.kpis.in_progress_count == 1
    assert result.kpis.replayed_count == 1
    assert result.kpis.success_rate_pct == 66.7
    assert result.kpis.failed_by_stage.delivery == 1
    assert result.kpis.failed_by_stage.transform == 0


@pytest.mark.asyncio
async def test_dashboard_summary_populates_contiguous_hourly_volume_series() -> None:
    result = await GetEdiDashboardSummaryUseCase(_seeded_uow()).execute(
        GetEdiDashboardSummaryQuery(
            tenant_id="tnt_1",
            window=DashboardTimeWindow.HOURS_24,
            now=FIXED_NOW,
        )
    )

    assert len(result.volume_series) == 24
    hour_11 = next(b for b in result.volume_series if b.bucket_start.hour == 11)
    assert hour_11.total == 2
    assert hour_11.delivered == 2
    assert hour_11.inbound == 1
    assert hour_11.outbound == 1


@pytest.mark.asyncio
async def test_dashboard_summary_breaks_down_document_type_mix() -> None:
    result = await GetEdiDashboardSummaryUseCase(_seeded_uow()).execute(
        GetEdiDashboardSummaryQuery(
            tenant_id="tnt_1",
            window=DashboardTimeWindow.HOURS_24,
            now=FIXED_NOW,
        )
    )

    assert [d.transaction_type for d in result.document_types] == ["204", "214", "990"]
    assert result.document_types[0].failed_count == 1


@pytest.mark.asyncio
async def test_dashboard_summary_prioritizes_failed_attention_before_in_progress() -> None:
    result = await GetEdiDashboardSummaryUseCase(_seeded_uow()).execute(
        GetEdiDashboardSummaryQuery(
            tenant_id="tnt_1",
            window=DashboardTimeWindow.HOURS_24,
            now=FIXED_NOW,
        )
    )

    assert [t.trace_id for t in result.attention_transactions] == [
        "trace_failed_delivery",
        "trace_in_progress",
    ]
    assert result.recent_transactions[0].trace_id == "trace_in_progress"
