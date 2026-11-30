"""Pure Domain Unit Tests for Tenant EDI Dashboard window bounds and KPI helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from edi.domain.transaction.dashboard import (
    OTHER_TRANSACTION_TYPE,
    BucketDocumentTypeCount,
    DashboardBucketGranularity,
    DashboardTimeWindow,
    compute_success_rate_pct,
    fold_bucket_document_types,
    get_bucket_step,
    resolve_dashboard_window_bounds,
)


def test_resolve_6h_window_bounds_produces_24_contiguous_utc_15m_buckets() -> None:
    now = datetime(2026, 11, 30, 14, 37, 22, tzinfo=UTC)
    bounds = resolve_dashboard_window_bounds(DashboardTimeWindow.HOURS_6, now=now)

    assert bounds.granularity == DashboardBucketGranularity.FIFTEEN_MINUTES
    assert get_bucket_step(bounds.granularity) == timedelta(minutes=15)
    assert len(bounds.bucket_starts) == 24
    assert bounds.bucket_starts[0] == datetime(2026, 11, 30, 8, 45, 0, tzinfo=UTC)
    assert bounds.bucket_starts[-1] == datetime(2026, 11, 30, 14, 30, 0, tzinfo=UTC)
    assert bounds.start_at == bounds.bucket_starts[0]
    assert bounds.end_at == now


def test_resolve_24h_window_bounds_produces_24_contiguous_utc_hours() -> None:
    now = datetime(2026, 11, 30, 14, 37, 22, tzinfo=UTC)
    bounds = resolve_dashboard_window_bounds(DashboardTimeWindow.HOURS_24, now=now)

    assert bounds.granularity == DashboardBucketGranularity.HOUR
    assert len(bounds.bucket_starts) == 24
    assert bounds.bucket_starts[0] == datetime(2026, 11, 29, 15, 0, 0, tzinfo=UTC)
    assert bounds.bucket_starts[-1] == datetime(2026, 11, 30, 14, 0, 0, tzinfo=UTC)
    assert bounds.start_at == bounds.bucket_starts[0]
    assert bounds.end_at == now


def test_resolve_7d_window_bounds_produces_7_contiguous_utc_days() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime(2026, 11, 30, 15, 0, 0, tzinfo=ist)  # 09:30 UTC on Nov 30
    bounds = resolve_dashboard_window_bounds(DashboardTimeWindow.DAYS_7, now=now)

    assert bounds.granularity == DashboardBucketGranularity.DAY
    assert len(bounds.bucket_starts) == 7
    assert bounds.bucket_starts[0] == datetime(2026, 11, 24, 0, 0, 0, tzinfo=UTC)
    assert bounds.bucket_starts[-1] == datetime(2026, 11, 30, 0, 0, 0, tzinfo=UTC)


def test_resolve_30d_window_bounds_produces_30_contiguous_utc_days() -> None:
    now = datetime(2026, 11, 30, 10, 0, 0, tzinfo=UTC)
    bounds = resolve_dashboard_window_bounds(DashboardTimeWindow.DAYS_30, now=now)

    assert bounds.granularity == DashboardBucketGranularity.DAY
    assert len(bounds.bucket_starts) == 30
    assert bounds.bucket_starts[0] == datetime(2026, 11, 1, 0, 0, 0, tzinfo=UTC)
    assert bounds.bucket_starts[-1] == datetime(2026, 11, 30, 0, 0, 0, tzinfo=UTC)


def test_compute_success_rate_pct_returns_none_when_no_resolved_transactions() -> None:
    assert compute_success_rate_pct(0, 0) is None


def test_compute_success_rate_pct_rounds_to_one_decimal() -> None:
    assert compute_success_rate_pct(99, 1) == 99.0
    assert compute_success_rate_pct(2, 1) == 66.7
    assert compute_success_rate_pct(0, 4) == 0.0


def test_fold_bucket_document_types_rolls_tail_into_other() -> None:
    folded = fold_bucket_document_types(
        {"810": 2, "850": 5, "997": 1, "204": 3},
        top_doc_types=("850", "810"),
    )

    assert folded == (
        BucketDocumentTypeCount(transaction_type="850", count=5),
        BucketDocumentTypeCount(transaction_type="810", count=2),
        BucketDocumentTypeCount(transaction_type=OTHER_TRANSACTION_TYPE, count=4),
    )
