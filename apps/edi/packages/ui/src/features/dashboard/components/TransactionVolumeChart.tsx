import {
  TimeSeriesBarChart,
  type TimeSeriesChartMode,
  type TimeSeriesLegendItem,
} from '@soopa/ui/components/ui/time-series-bar-chart';
import { CHART_SERIES_PALETTE } from '@soopa/ui/lib/time-series';
import { useMemo } from 'react';
import { getTransactionDocLabel } from '../../transactions/utils/transactionFormatters';
import {
  type DashboardBucketGranularity,
  type DocumentTypeBreakdownItem,
  OTHER_DOCUMENT_TYPE,
  UNKNOWN_DOCUMENT_TYPE,
  type VolumeSeriesBucket,
} from '../types';
import { formatInteger } from '../utils/dashboardFormatters';

type EdiVolumeChartMode = 'health' | 'direction' | 'doc_type';

const MAX_CHART_DOC_TYPES = 5;

function getDocTypeDisplayName(code: string): string | null {
  if (code === OTHER_DOCUMENT_TYPE) return 'Other';
  if (code === UNKNOWN_DOCUMENT_TYPE) return 'Unclassified';
  return getTransactionDocLabel(code);
}

export interface TransactionVolumeChartProps {
  readonly buckets: readonly VolumeSeriesBucket[];
  readonly documentTypes: readonly DocumentTypeBreakdownItem[];
  readonly totalTransactions: number;
  readonly granularity: DashboardBucketGranularity;
  readonly onSelectBucket?: (bucket: VolumeSeriesBucket) => void;
  readonly onSelectDocumentType?: (transactionType: string) => void;
}

export function TransactionVolumeChart({
  buckets,
  documentTypes,
  totalTransactions,
  granularity,
  onSelectBucket,
  onSelectDocumentType,
}: TransactionVolumeChartProps) {
  const bucketByStartIso = useMemo(
    () => new Map(buckets.map((bucket) => [bucket.bucket_start, bucket])),
    [buckets],
  );

  const modes = useMemo<readonly TimeSeriesChartMode<EdiVolumeChartMode>[]>(() => {
    const docTypeColorMap = new Map<string, string>();
    const topItems = documentTypes.slice(0, MAX_CHART_DOC_TYPES);
    const docTypeLegendItems: TimeSeriesLegendItem[] = [];
    let topSum = 0;

    topItems.forEach((item, index) => {
      const colorClass = CHART_SERIES_PALETTE[index] ?? 'bg-muted-foreground/50';
      docTypeColorMap.set(item.transaction_type, colorClass);
      topSum += item.total_count;
      const isClickable =
        Boolean(onSelectDocumentType) && item.transaction_type !== UNKNOWN_DOCUMENT_TYPE;
      docTypeLegendItems.push({
        key: item.transaction_type,
        label: item.transaction_type,
        secondaryLabel: getDocTypeDisplayName(item.transaction_type),
        colorClass,
        count: item.total_count,
        sharePct:
          totalTransactions > 0 ? Math.round((item.total_count / totalTransactions) * 100) : 0,
        alertLabel:
          item.failed_count > 0 ? `${formatInteger(item.failed_count)} failed` : undefined,
        onClick: isClickable ? () => onSelectDocumentType?.(item.transaction_type) : undefined,
      });
    });

    docTypeColorMap.set(OTHER_DOCUMENT_TYPE, 'bg-muted-foreground/50');
    const otherCount = Math.max(0, totalTransactions - topSum);
    if (otherCount > 0) {
      docTypeLegendItems.push({
        key: OTHER_DOCUMENT_TYPE,
        label: 'Other',
        colorClass: 'bg-muted-foreground/50',
        count: otherCount,
        sharePct: totalTransactions > 0 ? Math.round((otherCount / totalTransactions) * 100) : 0,
      });
    }

    return [
      {
        value: 'health',
        label: 'Health',
        legendPlacement: 'header',
        unplottedRemainderLabel: 'in flight',
        legendItems: [
          { key: 'delivered', label: 'Delivered', colorClass: 'bg-emerald-500/85' },
          { key: 'failed', label: 'Failed', colorClass: 'bg-destructive' },
        ],
        buckets: buckets.map((bucket) => ({
          startIso: bucket.bucket_start,
          endIso: bucket.bucket_end,
          total: bucket.total,
          ariaSummary: `${bucket.delivered} delivered, ${bucket.failed} failed`,
          segments: [
            {
              key: 'delivered',
              label: 'delivered',
              count: bucket.delivered,
              colorClass: 'bg-emerald-500/85',
              textColorClass: 'text-emerald-600 dark:text-emerald-400',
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
        value: 'direction',
        label: 'Direction',
        legendPlacement: 'header',
        legendItems: [
          { key: 'inbound', label: 'Inbound', colorClass: 'bg-sky-500/85' },
          { key: 'outbound', label: 'Outbound', colorClass: 'bg-indigo-500/85' },
        ],
        buckets: buckets.map((bucket) => ({
          startIso: bucket.bucket_start,
          endIso: bucket.bucket_end,
          total: bucket.total,
          ariaSummary: `${bucket.inbound} inbound, ${bucket.outbound} outbound`,
          segments: [
            {
              key: 'inbound',
              label: 'inbound',
              count: bucket.inbound,
              colorClass: 'bg-sky-500/85',
              textColorClass: 'text-sky-600 dark:text-sky-400',
            },
            {
              key: 'outbound',
              label: 'outbound',
              count: bucket.outbound,
              colorClass: 'bg-indigo-500/85',
              textColorClass: 'text-indigo-600 dark:text-indigo-400',
            },
          ],
        })),
      },
      {
        value: 'doc_type',
        label: 'Doc Type',
        legendPlacement: 'footer',
        legendItems: docTypeLegendItems,
        buckets: buckets.map((bucket) => ({
          startIso: bucket.bucket_start,
          endIso: bucket.bucket_end,
          total: bucket.total,
          segments: bucket.by_document_type.map((entry) => ({
            key: entry.transaction_type,
            label:
              entry.transaction_type === OTHER_DOCUMENT_TYPE ? 'Other' : entry.transaction_type,
            count: entry.count,
            colorClass: docTypeColorMap.get(entry.transaction_type) ?? 'bg-muted-foreground/50',
          })),
        })),
      },
    ];
  }, [buckets, documentTypes, onSelectDocumentType, totalTransactions]);

  return (
    <TimeSeriesBarChart<EdiVolumeChartMode>
      title="Transaction Volume"
      granularity={granularity}
      modes={modes}
      defaultMode="health"
      totalUnitLabel="transactions"
      emptyTitle="No EDI transactions in this window"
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
