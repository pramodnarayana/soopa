import {
  TimeSeriesBarChart,
  type TimeSeriesChartMode,
  type TimeSeriesLegendItem,
} from '@soopa/ui/components/ui/time-series-bar-chart';
import { CHART_SERIES_PALETTE, formatChartInteger } from '@soopa/ui/lib/time-series';
import React, { useMemo } from 'react';
import {
  IP_OTHER_ENTITY_TYPE,
  IP_UNKNOWN_ENTITY_TYPE,
  type IpBucketGranularity,
  type IpEntityTypeBreakdownItem,
  type IpVolumeSeriesBucket,
} from '../../domain/dashboard';

type IpVolumeChartMode = 'health' | 'entity_type';

const MAX_CHART_ENTITY_TYPES = 5;

function formatEntityLabel(code: string): string {
  if (code === IP_OTHER_ENTITY_TYPE) return 'Other';
  if (code === IP_UNKNOWN_ENTITY_TYPE) return 'Unclassified';
  return code;
}

export interface IpVolumeChartProps {
  readonly buckets: readonly IpVolumeSeriesBucket[];
  readonly entityTypes: readonly IpEntityTypeBreakdownItem[];
  readonly totalTraces: number;
  readonly granularity: IpBucketGranularity;
  readonly onSelectBucket?: (bucket: IpVolumeSeriesBucket) => void;
}

export function IpVolumeChart({
  buckets,
  entityTypes,
  totalTraces,
  granularity,
  onSelectBucket,
}: IpVolumeChartProps) {
  const bucketByStartIso = useMemo(
    () => new Map(buckets.map((bucket) => [bucket.bucketStart, bucket])),
    [buckets],
  );

  const modes = useMemo<readonly TimeSeriesChartMode<IpVolumeChartMode>[]>(() => {
    const colorMap = new Map<string, string>();
    const topItems = entityTypes.slice(0, MAX_CHART_ENTITY_TYPES);
    const entityLegendItems: TimeSeriesLegendItem[] = [];
    let topSum = 0;

    topItems.forEach((item, index) => {
      const colorClass = CHART_SERIES_PALETTE[index] ?? 'bg-muted-foreground/50';
      colorMap.set(item.entityType, colorClass);
      topSum += item.totalCount;
      entityLegendItems.push({
        key: item.entityType,
        label: formatEntityLabel(item.entityType),
        colorClass,
        count: item.totalCount,
        sharePct: totalTraces > 0 ? Math.round((item.totalCount / totalTraces) * 100) : 0,
        alertLabel:
          item.failedCount > 0 ? `${formatChartInteger(item.failedCount)} failed` : undefined,
      });
    });

    colorMap.set(IP_OTHER_ENTITY_TYPE, 'bg-muted-foreground/50');
    const otherCount = Math.max(0, totalTraces - topSum);
    if (otherCount > 0) {
      entityLegendItems.push({
        key: IP_OTHER_ENTITY_TYPE,
        label: 'Other',
        colorClass: 'bg-muted-foreground/50',
        count: otherCount,
        sharePct: totalTraces > 0 ? Math.round((otherCount / totalTraces) * 100) : 0,
      });
    }

    return [
      {
        value: 'health',
        label: 'Health',
        legendPlacement: 'header',
        unplottedRemainderLabel: 'in progress',
        legendItems: [
          { key: 'succeeded', label: 'Succeeded', colorClass: 'bg-[var(--status-healthy-fg)]' },
          { key: 'failed', label: 'Failed', colorClass: 'bg-destructive' },
        ],
        buckets: buckets.map((bucket) => ({
          startIso: bucket.bucketStart,
          endIso: bucket.bucketEnd,
          total: bucket.total,
          ariaSummary: `${bucket.succeeded} succeeded, ${bucket.failed} failed`,
          segments: [
            {
              key: 'succeeded',
              label: 'succeeded',
              count: bucket.succeeded,
              colorClass: 'bg-[var(--status-healthy-fg)]',
              textColorClass: 'text-[var(--status-healthy-fg)]',
            },
            {
              key: 'failed',
              label: 'failed',
              count: bucket.failed,
              colorClass: 'bg-destructive',
              textColorClass: 'font-medium text-destructive',
            },
          ],
        })),
      },
      {
        value: 'entity_type',
        label: 'Streams & Entities',
        legendPlacement: 'footer',
        legendItems: entityLegendItems,
        buckets: buckets.map((bucket) => ({
          startIso: bucket.bucketStart,
          endIso: bucket.bucketEnd,
          total: bucket.total,
          segments: bucket.byEntityType.map((entry) => ({
            key: entry.entityType,
            label: formatEntityLabel(entry.entityType),
            count: entry.count,
            colorClass: colorMap.get(entry.entityType) ?? 'bg-muted-foreground/50',
          })),
        })),
      },
    ];
  }, [buckets, entityTypes, totalTraces]);

  return (
    <TimeSeriesBarChart<IpVolumeChartMode>
      title="Pipeline Throughput"
      granularity={granularity}
      modes={modes}
      defaultMode="health"
      totalUnitLabel="traces"
      emptyTitle="No integration traces in this window"
      onSelectBucket={
        onSelectBucket
          ? (item) => {
              const matched = bucketByStartIso.get(item.startIso);
              if (matched) onSelectBucket(matched);
            }
          : undefined
      }
    />
  );
}
