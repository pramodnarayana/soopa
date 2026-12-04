"""Pure, domain-agnostic rolling time-window and time-series bucket primitives."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

UNKNOWN_CATEGORY = "UNKNOWN"
OTHER_CATEGORY = "OTHER"


class RollingTimeWindow(StrEnum):
    """Standard rolling operational time windows for time-series dashboards."""

    HOURS_6 = "6h"
    HOURS_24 = "24h"
    DAYS_7 = "7d"
    DAYS_30 = "30d"


class TimeBucketGranularity(StrEnum):
    """Standard UTC time-series aggregation bucket widths."""

    FIFTEEN_MINUTES = "15m"
    HOUR = "hour"
    DAY = "day"


@dataclass(frozen=True, kw_only=True)
class _RollingWindowSpec:
    granularity: TimeBucketGranularity
    bucket_count: int
    step: timedelta


_GRANULARITY_STEPS: Mapping[TimeBucketGranularity, timedelta] = {
    TimeBucketGranularity.FIFTEEN_MINUTES: timedelta(minutes=15),
    TimeBucketGranularity.HOUR: timedelta(hours=1),
    TimeBucketGranularity.DAY: timedelta(days=1),
}

_WINDOW_SPECS: Mapping[RollingTimeWindow, _RollingWindowSpec] = {
    RollingTimeWindow.HOURS_6: _RollingWindowSpec(
        granularity=TimeBucketGranularity.FIFTEEN_MINUTES,
        bucket_count=24,
        step=_GRANULARITY_STEPS[TimeBucketGranularity.FIFTEEN_MINUTES],
    ),
    RollingTimeWindow.HOURS_24: _RollingWindowSpec(
        granularity=TimeBucketGranularity.HOUR,
        bucket_count=24,
        step=_GRANULARITY_STEPS[TimeBucketGranularity.HOUR],
    ),
    RollingTimeWindow.DAYS_7: _RollingWindowSpec(
        granularity=TimeBucketGranularity.DAY,
        bucket_count=7,
        step=_GRANULARITY_STEPS[TimeBucketGranularity.DAY],
    ),
    RollingTimeWindow.DAYS_30: _RollingWindowSpec(
        granularity=TimeBucketGranularity.DAY,
        bucket_count=30,
        step=_GRANULARITY_STEPS[TimeBucketGranularity.DAY],
    ),
}


@dataclass(frozen=True, kw_only=True)
class TimeWindowBounds:
    """Resolved UTC boundaries and contiguous bucket start sequence for a rolling window."""

    window: RollingTimeWindow
    granularity: TimeBucketGranularity
    start_at: datetime
    end_at: datetime
    bucket_starts: tuple[datetime, ...]


@dataclass(frozen=True, kw_only=True)
class CategoryBucketCount:
    """Single category count within one time-series bucket."""

    category: str
    count: int


def ensure_utc(timestamp: datetime) -> datetime:
    """Normalize a datetime to UTC without shifting naive values by host timezone."""
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=UTC)
    return timestamp.astimezone(UTC)


def get_bucket_step(granularity: TimeBucketGranularity) -> timedelta:
    """Return the fixed UTC duration of a single time-series bucket."""
    return _GRANULARITY_STEPS[granularity]


def truncate_to_utc_bucket(
    timestamp: datetime,
    granularity: TimeBucketGranularity,
) -> datetime:
    """Floor a timestamp to the start of its UTC aggregation bucket."""
    utc_dt = ensure_utc(timestamp)
    if granularity == TimeBucketGranularity.FIFTEEN_MINUTES:
        floored_minute = (utc_dt.minute // 15) * 15
        return utc_dt.replace(minute=floored_minute, second=0, microsecond=0)
    if granularity == TimeBucketGranularity.HOUR:
        return utc_dt.replace(minute=0, second=0, microsecond=0)
    return utc_dt.replace(hour=0, minute=0, second=0, microsecond=0)


def resolve_time_window_bounds(
    window: RollingTimeWindow,
    now: datetime | None = None,
) -> TimeWindowBounds:
    """Resolve deterministic UTC window bounds and contiguous bucket start timestamps."""
    resolved_now = ensure_utc(now) if now is not None else datetime.now(UTC)
    spec = _WINDOW_SPECS[window]
    current_bucket = truncate_to_utc_bucket(resolved_now, spec.granularity)

    start_at = current_bucket - spec.step * (spec.bucket_count - 1)
    bucket_starts = tuple(start_at + spec.step * offset for offset in range(spec.bucket_count))

    return TimeWindowBounds(
        window=window,
        granularity=spec.granularity,
        start_at=start_at,
        end_at=resolved_now,
        bucket_starts=bucket_starts,
    )


def compute_rate_pct(
    numerator: int,
    denominator: int,
    *,
    decimals: int = 1,
) -> float | None:
    """Compute a percentage rounded to ``decimals`` places, or None when denominator <= 0."""
    if denominator <= 0:
        return None
    return round((numerator / denominator) * 100.0, decimals)


def fold_top_category_counts(
    counts: Mapping[str, int],
    *,
    top_categories: tuple[str, ...],
    other_label: str = OTHER_CATEGORY,
) -> tuple[CategoryBucketCount, ...]:
    """Order per-bucket counts by top categories and roll remaining positive counts into OTHER."""
    top_set = frozenset(top_categories)
    ordered = [
        CategoryBucketCount(category=category, count=counts[category])
        for category in top_categories
        if counts.get(category, 0) > 0
    ]
    other_count = sum(
        count for category, count in counts.items() if category not in top_set and count > 0
    )
    if other_count > 0:
        ordered.append(CategoryBucketCount(category=other_label, count=other_count))
    return tuple(ordered)


__all__ = [
    "OTHER_CATEGORY",
    "UNKNOWN_CATEGORY",
    "CategoryBucketCount",
    "RollingTimeWindow",
    "TimeBucketGranularity",
    "TimeWindowBounds",
    "compute_rate_pct",
    "ensure_utc",
    "fold_top_category_counts",
    "get_bucket_step",
    "resolve_time_window_bounds",
    "truncate_to_utc_bucket",
]
