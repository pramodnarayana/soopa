import type {
  DashboardBucketGranularity,
  DashboardTimeWindow,
  StageFailureBreakdown,
} from '../types';

export const DASHBOARD_WINDOW_OPTIONS: readonly {
  readonly value: DashboardTimeWindow;
  readonly label: string;
  readonly shortLabel: string;
}[] = [
  { value: '24h', label: 'Last 24 hours', shortLabel: '24h' },
  { value: '7d', label: 'Last 7 days', shortLabel: '7d' },
  { value: '30d', label: 'Last 30 days', shortLabel: '30d' },
];

export function getWindowDisplayLabel(window: DashboardTimeWindow): string {
  return DASHBOARD_WINDOW_OPTIONS.find((opt) => opt.value === window)?.label ?? window;
}

export function formatInteger(value: number): string {
  return new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 }).format(value);
}

export function formatSuccessRate(pct: number | null): string {
  if (pct === null || Number.isNaN(pct)) {
    return '—';
  }
  return `${pct.toFixed(1)}%`;
}

export function formatFailureStageSummary(stages: StageFailureBreakdown): string {
  const parts: string[] = [];
  if (stages.delivery > 0) parts.push(`${formatInteger(stages.delivery)} Delivery`);
  if (stages.transform > 0) parts.push(`${formatInteger(stages.transform)} Transform`);
  if (stages.ingest > 0) parts.push(`${formatInteger(stages.ingest)} Ingest`);
  return parts.length > 0 ? parts.join(' · ') : 'No failures in window';
}

export function computeNiceChartMax(maxValue: number): number {
  if (maxValue <= 0) return 4;
  if (maxValue <= 4) return 4;
  if (maxValue <= 8) return 8;
  const magnitude = 10 ** Math.floor(Math.log10(maxValue));
  const normalized = maxValue / magnitude;
  if (normalized <= 1) return magnitude;
  if (normalized <= 2) return 2 * magnitude;
  if (normalized <= 5) return 5 * magnitude;
  return 10 * magnitude;
}

export function computeStagePassRate(completed: number, failed: number): number | null {
  const resolved = completed + failed;
  if (resolved <= 0) return null;
  return Math.round((completed / resolved) * 1000) / 10;
}

export function formatBucketAxisLabel(
  iso: string,
  granularity: DashboardBucketGranularity,
): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';

  if (granularity === 'hour') {
    return new Intl.DateTimeFormat(undefined, {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: 'UTC',
    }).format(date);
  }

  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  }).format(date);
}

export function formatBucketTooltipHeading(
  iso: string,
  granularity: DashboardBucketGranularity,
): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;

  if (granularity === 'hour') {
    const endDate = new Date(date.getTime() + 60 * 60 * 1000);
    const dayLabel = new Intl.DateTimeFormat(undefined, {
      month: 'short',
      day: 'numeric',
      timeZone: 'UTC',
    }).format(date);
    const startHour = new Intl.DateTimeFormat(undefined, {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: 'UTC',
    }).format(date);
    const endHour = new Intl.DateTimeFormat(undefined, {
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
      timeZone: 'UTC',
    }).format(endDate);
    return `${dayLabel}, ${startHour}–${endHour} UTC`;
  }

  return `${new Intl.DateTimeFormat(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC',
  }).format(date)} (UTC)`;
}

export function resolveAxisLabelStep(
  bucketCount: number,
  granularity: DashboardBucketGranularity,
): number {
  if (granularity === 'hour') {
    return 4;
  }
  if (bucketCount <= 7) {
    return 1;
  }
  return 5;
}
