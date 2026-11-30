"""Pure unit tests for shared seedwork rolling time-window and bucket primitives."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from seedwork.domain.time_series import (
    OTHER_CATEGORY,
    CategoryBucketCount,
    RollingTimeWindow,
    TimeBucketGranularity,
    compute_rate_pct,
    fold_top_category_counts,
    get_bucket_step,
    resolve_time_window_bounds,
    truncate_to_utc_bucket,
)


def test_resolve_6h_window_bounds_produces_24_contiguous_15m_utc_buckets() -> None:
    now = datetime(2026, 11, 30, 14, 37, 22, tzinfo=UTC)
    bounds = resolve_time_window_bounds(RollingTimeWindow.HOURS_6, now=now)

    assert bounds.granularity == TimeBucketGranularity.FIFTEEN_MINUTES
    assert get_bucket_step(bounds.granularity) == timedelta(minutes=15)
    assert len(bounds.bucket_starts) == 24
    assert bounds.bucket_starts[0] == datetime(2026, 11, 30, 8, 45, 0, tzinfo=UTC)
    assert bounds.bucket_starts[-1] == datetime(2026, 11, 30, 14, 30, 0, tzinfo=UTC)


def test_resolve_7d_window_converts_non_utc_timestamps_to_utc_days() -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    now = datetime(2026, 11, 30, 15, 0, 0, tzinfo=ist)
    bounds = resolve_time_window_bounds(RollingTimeWindow.DAYS_7, now=now)

    assert bounds.granularity == TimeBucketGranularity.DAY
    assert len(bounds.bucket_starts) == 7
    assert bounds.bucket_starts[0] == datetime(2026, 11, 24, 0, 0, 0, tzinfo=UTC)
    assert bounds.bucket_starts[-1] == datetime(2026, 11, 30, 0, 0, 0, tzinfo=UTC)


def test_truncate_to_utc_bucket_floors_15m_boundary() -> None:
    sample = datetime(2026, 11, 30, 14, 59, 59, tzinfo=UTC)
    assert truncate_to_utc_bucket(sample, TimeBucketGranularity.FIFTEEN_MINUTES) == datetime(
        2026, 11, 30, 14, 45, 0, tzinfo=UTC
    )


def test_truncate_to_utc_bucket_floors_hour_boundary() -> None:
    sample = datetime(2026, 11, 30, 14, 59, 59, tzinfo=UTC)
    assert truncate_to_utc_bucket(sample, TimeBucketGranularity.HOUR) == datetime(
        2026, 11, 30, 14, 0, 0, tzinfo=UTC
    )


def test_truncate_to_utc_bucket_floors_day_boundary() -> None:
    sample = datetime(2026, 11, 30, 14, 59, 59, tzinfo=UTC)
    assert truncate_to_utc_bucket(sample, TimeBucketGranularity.DAY) == datetime(
        2026, 11, 30, 0, 0, 0, tzinfo=UTC
    )


def test_compute_rate_pct_returns_none_for_zero_denominator() -> None:
    assert compute_rate_pct(0, 0) is None


def test_compute_rate_pct_rounds_to_one_decimal_place() -> None:
    assert compute_rate_pct(2, 3) == 66.7
    assert compute_rate_pct(99, 100) == 99.0


def test_fold_top_category_counts_orders_by_top_categories() -> None:
    folded = fold_top_category_counts(
        {"B": 2, "A": 5, "ZERO": 0},
        top_categories=("A", "B"),
    )

    assert folded == (
        CategoryBucketCount(category="A", count=5),
        CategoryBucketCount(category="B", count=2),
    )


def test_fold_top_category_counts_rolls_non_top_categories_into_other() -> None:
    folded = fold_top_category_counts(
        {"B": 2, "A": 5, "C": 1, "D": 3},
        top_categories=("A", "B"),
    )

    assert folded == (
        CategoryBucketCount(category="A", count=5),
        CategoryBucketCount(category="B", count=2),
        CategoryBucketCount(category=OTHER_CATEGORY, count=4),
    )
