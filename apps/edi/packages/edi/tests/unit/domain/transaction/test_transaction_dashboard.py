"""Pure Domain Unit Tests for Tenant EDI Dashboard window bounds and KPI helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from edi.domain.transaction.dashboard import (
    DashboardBucketGranularity,
    DashboardTimeWindow,
    compute_success_rate_pct,
    resolve_dashboard_window_bounds,
)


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
