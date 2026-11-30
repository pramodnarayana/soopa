import { describe, expect, it } from 'vitest';
import { parseTransactionsSearchParams } from '../../transactions/types';
import {
  computeTimeRangeAfter,
  formatTimeWindowChip,
} from '../../transactions/utils/transactionFormatters';
import { EdiDashboardSummaryResponseSchema } from '../types';
import {
  computeNiceChartMax,
  formatBucketAxisLabel,
  formatBucketRangeHeading,
  formatFailureStageSummary,
  formatGranularityDescriptor,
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

  it('describes 15m, hourly, and daily bucket granularities', () => {
    expect(formatGranularityDescriptor('15m')).toEqual({ cadence: '15-minute', unit: '15m' });
    expect(formatGranularityDescriptor('hour')).toEqual({ cadence: 'Hourly', unit: 'hr' });
    expect(formatGranularityDescriptor('day')).toEqual({ cadence: 'Daily', unit: 'day' });
  });

  it('formats 15m, hourly, and daily bucket labels in the target timezone', () => {
    expect(formatBucketAxisLabel('2026-11-30T14:15:00Z', '15m', 'UTC')).toBe('14:15');
    expect(formatBucketAxisLabel('2026-11-30T14:00:00Z', 'hour', 'Asia/Kolkata')).toBe('19:30');
    expect(formatBucketAxisLabel('2026-11-30T00:00:00Z', 'day', 'UTC')).toContain('30');

    expect(
      formatBucketRangeHeading('2026-11-30T14:15:00Z', '2026-11-30T14:30:00Z', '15m', 'UTC'),
    ).toContain('14:15–14:30');
    expect(
      formatBucketRangeHeading(
        '2026-11-30T14:00:00Z',
        '2026-11-30T15:00:00Z',
        'hour',
        'Asia/Kolkata',
      ),
    ).toContain('19:30–20:30');
    expect(
      formatBucketRangeHeading('2026-11-30T00:00:00Z', '2026-12-01T00:00:00Z', 'day', 'UTC'),
    ).toContain('2026');
  });

  it('selects non-overlapping axis label steps for 6h, 24h, 7d, and 30d series', () => {
    expect(resolveAxisLabelStep(24, '15m')).toBe(4);
    expect(resolveAxisLabelStep(24, 'hour')).toBe(4);
    expect(resolveAxisLabelStep(7, 'day')).toBe(1);
    expect(resolveAxisLabelStep(30, 'day')).toBe(5);
  });
});

describe('EdiDashboardSummaryResponseSchema', () => {
  it('parses a complete typed dashboard summary payload with 15m buckets and doc breakdown', () => {
    const parsed = EdiDashboardSummaryResponseSchema.parse({
      window: '6h',
      granularity: '15m',
      window_start: '2026-11-30T08:45:00Z',
      window_end: '2026-11-30T14:30:00Z',
      stalled_threshold_minutes: 5,
      kpis: {
        total_transactions: 10,
        inbound_count: 6,
        outbound_count: 4,
        delivered_count: 8,
        failed_count: 1,
        in_progress_count: 1,
        stalled_count: 1,
        replayed_count: 2,
        success_rate_pct: 88.9,
        failed_by_stage: { ingest: 0, transform: 0, delivery: 1 },
      },
      volume_series: [
        {
          bucket_start: '2026-11-30T14:15:00Z',
          bucket_end: '2026-11-30T14:30:00Z',
          total: 3,
          inbound: 2,
          outbound: 1,
          delivered: 2,
          failed: 1,
          in_progress: 0,
          by_document_type: [
            { transaction_type: '204', count: 2 },
            { transaction_type: '850', count: 1 },
          ],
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
      attention_transactions: [],
      recent_transactions: [],
    });

    expect(parsed.window).toBe('6h');
    expect(parsed.granularity).toBe('15m');
    expect(parsed.kpis.stalled_count).toBe(1);
    expect(parsed.volume_series[0]?.by_document_type).toEqual([
      { transaction_type: '204', count: 2 },
      { transaction_type: '850', count: 1 },
    ]);
  });
});

describe('transactions drill-down search params and window chip', () => {
  it('retains valid enum values, 6h preset, and ISO time bucket bounds', () => {
    expect(
      parseTransactionsSearchParams({
        status: 'FAILED',
        direction: 'OUTBOUND',
        transactionType: ' 204 ',
        timeRange: '6h',
        createdAfter: '2026-11-30T14:15:00Z',
        createdBefore: '2026-11-30T14:30:00Z',
      }),
    ).toEqual({
      status: 'FAILED',
      direction: 'OUTBOUND',
      transactionType: '204',
      timeRange: '6h',
      createdAfter: '2026-11-30T14:15:00Z',
      createdBefore: '2026-11-30T14:30:00Z',
    });
  });

  it('drops invalid or malformed search parameters cleanly', () => {
    expect(
      parseTransactionsSearchParams({
        status: 'BOGUS',
        direction: 123,
        transactionType: '   ',
        timeRange: '999d',
        createdAfter: 'not-a-date',
        createdBefore: '',
      }),
    ).toEqual({});
  });

  it('computes 6h lookback window and formats local time bucket chip', () => {
    const now = new Date('2026-11-30T14:30:00.000Z');
    expect(computeTimeRangeAfter('6h', now)).toBe('2026-11-30T08:30:00.000Z');
    expect(formatTimeWindowChip('2026-11-30T14:15:00Z', '2026-11-30T14:30:00Z', 'UTC')).toContain(
      '14:15–14:30',
    );
  });
});
