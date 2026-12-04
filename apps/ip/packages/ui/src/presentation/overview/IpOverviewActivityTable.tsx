import {
  Button,
  CopyableIdPill,
  DataTable,
  ReplayBadge,
  SegmentedControl,
  type SegmentedControlOption,
  StatusBadge,
} from '@soopa/ui';
import { formatChartInteger } from '@soopa/ui/lib/time-series';
import type { ColumnDef } from '@tanstack/react-table';
import { ArrowRight, CheckCircle2, ChevronRight } from 'lucide-react';
import React, { useId, useMemo, useState } from 'react';
import { PipelineLayer } from '../../domain/enums';
import type { IpTraceLineageItem } from '../../domain/trace';
import { LayerTagBadge } from '../shared/FiveLayerStagePill';
import { formatRelativeTimestamp, mapTraceStatusTone } from '../shared/status-mapping';

type ActivityFeedTab = 'attention' | 'recent';

export interface IpOverviewActivityTableProps {
  readonly attentionTraces: readonly IpTraceLineageItem[];
  readonly recentTraces: readonly IpTraceLineageItem[];
  readonly failedCount: number;
  readonly stalledCount: number;
  readonly onTraceClick: (traceId: string) => void;
  readonly getTraceHref?: (traceId: string) => string;
  readonly onViewAllTraces: () => void;
}

export function IpOverviewActivityTable({
  attentionTraces,
  recentTraces,
  failedCount,
  stalledCount,
  onTraceClick,
  getTraceHref,
  onViewAllTraces,
}: IpOverviewActivityTableProps) {
  const feedHeadingId = useId();
  const [activeTab, setActiveTab] = useState<ActivityFeedTab>(
    failedCount + stalledCount > 0 ? 'attention' : 'recent',
  );

  const totalAttentionCount = failedCount + stalledCount;

  const tabOptions = useMemo<readonly SegmentedControlOption<ActivityFeedTab>[]>(
    () => [
      { value: 'recent', label: 'Recent Activity' },
      {
        value: 'attention',
        label: stalledCount > 0 && failedCount === 0 ? 'Stalled' : 'Needs Attention',
        badge:
          totalAttentionCount > 0 ? (
            <span
              className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums ${
                failedCount > 0
                  ? 'bg-[var(--status-critical-bg)] text-[var(--status-critical-fg)]'
                  : 'bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)]'
              }`}
            >
              {formatChartInteger(totalAttentionCount)}
            </span>
          ) : undefined,
      },
    ],
    [failedCount, stalledCount, totalAttentionCount],
  );

  const rows = useMemo(
    () => (activeTab === 'attention' ? [...attentionTraces] : [...recentTraces]),
    [activeTab, attentionTraces, recentTraces],
  );

  const columns = useMemo<ColumnDef<IpTraceLineageItem, unknown>[]>(
    () => [
      {
        id: 'traceId',
        header: 'Trace',
        size: 240,
        cell: ({ row }) => {
          const item = row.original;
          return (
            <div className="flex items-center gap-2">
              <span className="font-mono text-xs font-medium text-brand-ink">
                {item.traceId.slice(0, 18)}
              </span>
              <CopyableIdPill value={item.traceId} />
            </div>
          );
        },
      },
      {
        id: 'correlationId',
        header: 'Correlation ID',
        size: 180,
        cell: ({ row }) => (
          <span className="font-mono text-xs text-foreground">
            {row.original.correlationId ?? '—'}
          </span>
        ),
      },
      {
        id: 'layer',
        header: 'Stage',
        size: 140,
        cell: ({ row }) => (
          <LayerTagBadge layer={row.original.primaryLayer || PipelineLayer.L1_INGEST} />
        ),
      },
      {
        id: 'status',
        header: 'Status',
        size: 160,
        cell: ({ row }) => {
          const item = row.original;
          return (
            <div className="flex items-center gap-1.5">
              <StatusBadge tone={mapTraceStatusTone(item.status)} label={item.status} />
              <ReplayBadge count={item.replayCount} />
            </div>
          );
        },
      },
      {
        id: 'createdAt',
        header: 'Observed',
        size: 140,
        cell: ({ row }) => (
          <span className="text-xs text-muted-foreground tabular-nums">
            {formatRelativeTimestamp(row.original.createdAt)}
          </span>
        ),
      },
      {
        id: 'actions',
        header: () => <span className="sr-only">Open trace</span>,
        size: 48,
        cell: ({ row }) => (
          <div className="flex justify-end">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className="h-7 w-7 text-muted-foreground"
              aria-label={`Inspect trace ${row.original.traceId}`}
              onClick={(event) => {
                event.stopPropagation();
                onTraceClick(row.original.traceId);
              }}
            >
              <ChevronRight aria-hidden="true" className="h-4 w-4" />
            </Button>
          </div>
        ),
      },
    ],
    [onTraceClick],
  );

  return (
    <section aria-labelledby={feedHeadingId} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={feedHeadingId} className="text-base font-semibold tracking-tight text-foreground">
          Pipeline Activity
        </h2>
        <div className="flex items-center gap-2">
          <SegmentedControl
            value={activeTab}
            onChange={setActiveTab}
            options={tabOptions}
            ariaLabel="Activity feed view"
            role="tablist"
          />
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-8 gap-1 text-xs"
            onClick={onViewAllTraces}
          >
            View all
            <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      <DataTable
        columns={columns}
        data={rows}
        variant="grid"
        maxHeight="none"
        ariaLabel={
          activeTab === 'attention' ? 'Failed or stalled IP traces' : 'Recent IP pipeline traces'
        }
        getRowId={(row) => row.traceId}
        getRowHref={getTraceHref ? (row) => getTraceHref(row.traceId) : undefined}
        onRowClick={(row) => onTraceClick(row.traceId)}
        emptyIcon={
          activeTab === 'attention' ? (
            <CheckCircle2 aria-hidden="true" className="h-5 w-5 text-[var(--status-healthy-fg)]" />
          ) : undefined
        }
        emptyTitle={
          activeTab === 'attention'
            ? 'No failed or stalled traces in this window'
            : 'No trace activity recorded in this window'
        }
        emptyDescription={
          activeTab === 'attention'
            ? 'All L1 through L5 executions completed normally.'
            : 'Trigger a sync or webhook payload to observe live trace telemetry.'
        }
      />
    </section>
  );
}
