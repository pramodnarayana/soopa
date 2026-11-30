import {
  computeNiceChartMax,
  formatBucketAxisLabel,
  formatBucketRangeHeading,
  formatChartInteger,
  formatGranularityDescriptor,
  getLocalTimeZoneLabel,
  getTimeWindowDisplayLabel,
  ROLLING_TIME_WINDOW_OPTIONS,
  resolveAxisLabelStep,
} from '@soopa/ui/lib/time-series';
import type { StageFailureBreakdown } from '../types';

export {
  computeNiceChartMax,
  formatBucketAxisLabel,
  formatBucketRangeHeading,
  formatGranularityDescriptor,
  getLocalTimeZoneLabel,
  resolveAxisLabelStep,
};

export const DASHBOARD_WINDOW_OPTIONS = ROLLING_TIME_WINDOW_OPTIONS;

export const getWindowDisplayLabel = getTimeWindowDisplayLabel;

export const formatInteger = formatChartInteger;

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
