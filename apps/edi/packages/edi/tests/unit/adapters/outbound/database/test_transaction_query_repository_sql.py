"""SQL contract unit tests for SqlAlchemyTransactionQueryRepository."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from database.types import TenantSession
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Dialect
from sqlalchemy.sql import ClauseElement

from edi.adapters.outbound.database.data_plane.transaction_query_repository import (
    SqlAlchemyTransactionQueryRepository,
)
from edi.domain.transaction.dashboard import (
    DEFAULT_STALLED_THRESHOLD,
    DashboardTimeWindow,
    TransactionDashboardCriteria,
    resolve_dashboard_window_bounds,
)
from edi.domain.transaction.summary import (
    SortOrder,
    TransactionListCriteria,
    TransactionOverallStatus,
    TransactionSortField,
)


class _RecordingResult:
    def __init__(
        self,
        scalar_val: int = 0,
        one_mapping: dict[str, object] | None = None,
    ) -> None:
        self._scalar_val = scalar_val
        self._one_mapping = one_mapping or {}

    def scalar_one(self) -> int:
        return self._scalar_val

    def mappings(self) -> _RecordingResult:
        return self

    def one(self) -> dict[str, object]:
        return self._one_mapping

    def all(self) -> list[dict[str, object]]:
        return []


class _RecordingAsyncSession:
    def __init__(
        self,
        *,
        count_val: int = 1,
        one_mapping: dict[str, object] | None = None,
    ) -> None:
        self.info: dict[str, object] = {"session_type": "tenant"}
        self.compiled_sql: list[str] = []
        self._count_val = count_val
        self._one_mapping = one_mapping
        self._call_index = 0

    async def execute(self, stmt: ClauseElement) -> _RecordingResult:
        dialect_factory = cast(Callable[[], Dialect], postgresql.dialect)
        sql = str(
            stmt.compile(
                dialect=dialect_factory(),
                compile_kwargs={"literal_binds": False},
            )
        )
        self.compiled_sql.append(sql)
        idx = self._call_index
        self._call_index += 1
        return _RecordingResult(
            scalar_val=self._count_val if idx == 0 else 0,
            one_mapping=self._one_mapping if idx == 0 else None,
        )


@pytest.mark.asyncio
async def test_list_transactions_compiles_postgresql_cte_query() -> None:
    session = _RecordingAsyncSession(count_val=5)
    repo = SqlAlchemyTransactionQueryRepository(cast(TenantSession, session))

    page = await repo.list_transactions(
        TransactionListCriteria(
            tenant_id="tnt_123",
            directions=("INBOUND", "OUTBOUND"),
            statuses=(TransactionOverallStatus.FAILED, TransactionOverallStatus.DELIVERED),
            trading_partner_ids=("tp_1",),
            partner_account_ids=("edi_acct_1",),
            transaction_types=("204", "850"),
            connection_types=("AS2",),
            search="LOAD-88412",
            created_after=datetime(2026, 1, 1, tzinfo=UTC),
            created_before=datetime(2026, 12, 31, tzinfo=UTC),
            sort_by=TransactionSortField.PARTNER_NAME,
            sort_order=SortOrder.ASC,
            limit=20,
            offset=40,
        )
    )

    assert page.total_count == 5
    assert page.limit == 20
    assert page.offset == 40
    assert len(session.compiled_sql) == 2

    count_sql, page_sql = session.compiled_sql
    assert "edi_msg_latest" in count_sql
    assert "edi_json_agg" in count_sql
    assert "api_gw_agg" in count_sql
    assert "unified_transactions" in count_sql
    assert "filtered_transactions" in count_sql
    assert "EXISTS" in count_sql
    assert "ILIKE" in count_sql
    assert "file_name" in page_sql
    assert "LIMIT" in page_sql
    assert "OFFSET" in page_sql
    assert "NULLS LAST" in page_sql


def _kpi_row(total: int) -> dict[str, object]:
    return {
        "total_transactions": total,
        "inbound_count": total,
        "outbound_count": 0,
        "delivered_count": total,
        "failed_count": 0,
        "in_progress_count": 0,
        "stalled_count": 0,
        "replayed_count": 0,
        "failed_ingest_count": 0,
        "failed_transform_count": 0,
        "failed_delivery_count": 0,
    }


@pytest.mark.asyncio
async def test_get_dashboard_summary_short_circuits_when_window_is_empty() -> None:
    now = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)
    bounds = resolve_dashboard_window_bounds(DashboardTimeWindow.HOURS_24, now=now)
    session = _RecordingAsyncSession(one_mapping=_kpi_row(0))
    repo = SqlAlchemyTransactionQueryRepository(cast(TenantSession, session))

    summary = await repo.get_dashboard_summary(
        TransactionDashboardCriteria(
            tenant_id="tnt_123",
            window=bounds.window,
            granularity=bounds.granularity,
            created_after=bounds.start_at,
            created_before=bounds.end_at,
            stalled_cutoff=bounds.end_at - DEFAULT_STALLED_THRESHOLD,
            bucket_starts=bounds.bucket_starts,
        )
    )

    assert len(session.compiled_sql) == 1
    assert summary.kpis.total_transactions == 0
    assert summary.kpis.success_rate_pct is None
    assert len(summary.volume_series) == 24
    assert all(bucket.total == 0 for bucket in summary.volume_series)
    assert summary.volume_series[0].bucket_end == summary.volume_series[0].bucket_start + timedelta(
        hours=1
    )


@pytest.mark.asyncio
async def test_get_dashboard_summary_compiles_postgresql_daily_aggregations() -> None:
    now = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)
    bounds = resolve_dashboard_window_bounds(DashboardTimeWindow.DAYS_7, now=now)
    session = _RecordingAsyncSession(one_mapping=_kpi_row(12))
    repo = SqlAlchemyTransactionQueryRepository(cast(TenantSession, session))

    summary = await repo.get_dashboard_summary(
        TransactionDashboardCriteria(
            tenant_id="tnt_123",
            window=bounds.window,
            granularity=bounds.granularity,
            created_after=bounds.start_at,
            created_before=bounds.end_at,
            stalled_cutoff=bounds.end_at - DEFAULT_STALLED_THRESHOLD,
            bucket_starts=bounds.bucket_starts,
        )
    )

    assert summary.kpis.total_transactions == 12
    assert summary.kpis.success_rate_pct == 100.0
    assert len(session.compiled_sql) == 3

    kpi_sql, series_sql, feed_sql = session.compiled_sql
    assert "FILTER (WHERE" in kpi_sql
    assert "stalled_count" in kpi_sql
    assert "windowed_metrics" in kpi_sql
    assert "trading_partners" not in kpi_sql
    assert "partner_accounts" not in kpi_sql
    assert "date_trunc(" in series_sql
    assert "GROUP BY" in series_sql
    assert "doc_type" in series_sql
    assert "trading_partners" not in series_sql
    assert "UNION ALL" in feed_sql
    assert "attention_feed" in feed_sql
    assert "recent_feed" in feed_sql


@pytest.mark.asyncio
async def test_get_dashboard_summary_compiles_date_bin_for_15m_granularity() -> None:
    now = datetime(2026, 11, 30, 12, 22, 0, tzinfo=UTC)
    bounds = resolve_dashboard_window_bounds(DashboardTimeWindow.HOURS_6, now=now)
    session = _RecordingAsyncSession(one_mapping=_kpi_row(4))
    repo = SqlAlchemyTransactionQueryRepository(cast(TenantSession, session))

    summary = await repo.get_dashboard_summary(
        TransactionDashboardCriteria(
            tenant_id="tnt_123",
            window=bounds.window,
            granularity=bounds.granularity,
            created_after=bounds.start_at,
            created_before=bounds.end_at,
            stalled_cutoff=bounds.end_at - DEFAULT_STALLED_THRESHOLD,
            bucket_starts=bounds.bucket_starts,
        )
    )

    assert len(summary.volume_series) == 24
    assert summary.volume_series[0].bucket_end == summary.volume_series[0].bucket_start + timedelta(
        minutes=15
    )
    _, series_sql, _ = session.compiled_sql
    assert "date_bin(" in series_sql


@pytest.mark.asyncio
async def test_list_transactions_sql_unions_business_json_cte() -> None:
    session = _RecordingAsyncSession(count_val=2)
    repo = SqlAlchemyTransactionQueryRepository(cast(TenantSession, session))

    await repo.list_transactions(
        TransactionListCriteria(
            tenant_id="tnt_123",
            partner_account_ids=("edi_acct_1",),
            transaction_types=("204",),
            search="20415391",
        )
    )

    count_sql, page_sql = session.compiled_sql
    assert "business_json_agg" in count_sql
    assert "business_json_first" in count_sql
    assert "business_json_err" in count_sql
    assert "FROM business_json" in count_sql
    assert "edi_json_agg.trace_id IS NULL" in page_sql
    assert "WHEN (overall_status = " in page_sql or "CASE WHEN (" in page_sql
