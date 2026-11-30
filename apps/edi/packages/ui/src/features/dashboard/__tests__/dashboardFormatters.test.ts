import { describe, expect, it } from 'vitest';
import { parseTransactionsSearchParams } from '../../transactions/types';
import { EdiDashboardSummaryResponseSchema } from '../types';
import {
  computeNiceChartMax,
  computeStagePassRate,
  formatBucketAxisLabel,
  formatBucketTooltipHeading,
  formatFailureStageSummary,
  formatSuccessRate,
  resolveAxisLabelStep,
} from '../utils/dashboardFormatters';

describe('dashboardFormatters', () => {
  it('formats null success rate as em-dash and numeric rates to one decimal place', () => {
    expect(formatSuccessRate(null)).toBe('—');
    expect(formatSuccessRate(100)).toBe('100.0%');
    expect(formatSuccessRate(99.42)).toBe('99.4%');
    expect(formatSuccessRate(0)).toBe('0.0%');
  });

  it('summarizes failure counts across pipeline stages cleanly', () => {
    expect(formatFailureStageSummary({ ingest: 0, transform: 0, delivery: 0 })).toBe(
      'No failures in window',
    );
    expect(formatFailureStageSummary({ ingest: 0, transform: 2, delivery: 4 })).toBe(
      '4 Delivery · 2 Transform',
    );
    expect(formatFailureStageSummary({ ingest: 1, transform: 0, delivery: 0 })).toBe('1 Ingest');
  });

  it('computes clean human-readable Y-axis chart ceilings', () => {
    expect(computeNiceChartMax(0)).toBe(4);
    expect(computeNiceChartMax(3)).toBe(4);
    expect(computeNiceChartMax(7)).toBe(8);
    expect(computeNiceChartMax(9)).toBe(10);
    expect(computeNiceChartMax(14)).toBe(20);
    expect(computeNiceChartMax(42)).toBe(50);
    expect(computeNiceChartMax(73)).toBe(100);
  });

  it('computes stage pass rate over resolved executions only', () => {
    expect(computeStagePassRate(0, 0)).toBeNull();
    expect(computeStagePassRate(10, 0)).toBe(100);
    expect(computeStagePassRate(2, 1)).toBe(66.7);
  });

  it('formats hourly and daily UTC bucket labels deterministically', () => {
    expect(formatBucketAxisLabel('2026-11-30T14:00:00Z', 'hour')).toBe('14:00');
    expect(formatBucketAxisLabel('2026-11-30T00:00:00Z', 'day')).toContain('30');
    expect(formatBucketTooltipHeading('2026-11-30T14:00:00Z', 'hour')).toContain('14:00–15:00 UTC');
    expect(formatBucketTooltipHeading('2026-11-30T00:00:00Z', 'day')).toContain('(UTC)');
  });

  it('selects non-overlapping axis label steps for 24h, 7d, and 30d series', () => {
    expect(resolveAxisLabelStep(24, 'hour')).toBe(4);
    expect(resolveAxisLabelStep(7, 'day')).toBe(1);
    expect(resolveAxisLabelStep(30, 'day')).toBe(5);
  });
});

describe('EdiDashboardSummaryResponseSchema', () => {
  it('parses a complete typed dashboard summary payload', () => {
    const parsed = EdiDashboardSummaryResponseSchema.parse({
      window: '24h',
      granularity: 'hour',
      window_start: '2026-11-29T15:00:00Z',
      window_end: '2026-11-30T14:30:00Z',
      kpis: {
        total_transactions: 10,
        inbound_count: 6,
        outbound_count: 4,
        delivered_count: 8,
        failed_count: 1,
        in_progress_count: 1,
        replayed_count: 2,
        success_rate_pct: 88.9,
        failed_by_stage: { ingest: 0, transform: 0, delivery: 1 },
      },
      volume_series: [
        {
          bucket_start: '2026-11-30T14:00:00Z',
          total: 3,
          inbound: 2,
          outbound: 1,
          delivered: 2,
          failed: 1,
          in_progress: 0,
        },
      ],
      document_types: [
        {
          transaction_type: '204',
          total_count: 5,
          inbound_count: 5,
          outbound_count: 0,
          delivered_count: 4,
          failed_count: 1,
          in_progress_count: 0,
        },
      ],
      stage_health: [
        {
          stage: 'INGEST',
          completed_count: 10,
          failed_count: 0,
          pending_count: 0,
          skipped_count: 0,
        },
        {
          stage: 'TRANSFORM',
          completed_count: 10,
          failed_count: 0,
          pending_count: 0,
          skipped_count: 0,
        },
        {
          stage: 'DELIVERY',
          completed_count: 8,
          failed_count: 1,
          pending_count: 1,
          skipped_count: 0,
        },
      ],
      attention_transactions: [],
      recent_transactions: [],
    });

    expect(parsed.kpis.success_rate_pct).toBe(88.9);
    expect(parsed.document_types[0]?.transaction_type).toBe('204');
  });
});

describe('parseTransactionsSearchParams', () => {
  it('retains valid enum values and trims transactionType', () => {
    expect(
      parseTransactionsSearchParams({
        status: 'FAILED',
        direction: 'OUTBOUND',
        transactionType: ' 204 ',
        timeRange: '7d',
      }),
    ).toEqual({
      status: 'FAILED',
      direction: 'OUTBOUND',
      transactionType: '204',
      timeRange: '7d',
    });
  });

  it('drops invalid or empty search parameters cleanly', () => {
    expect(
      parseTransactionsSearchParams({
        status: 'BOGUS',
        direction: 123,
        transactionType: '   ',
        timeRange: '999d',
      }),
    ).toEqual({});
  });
});
