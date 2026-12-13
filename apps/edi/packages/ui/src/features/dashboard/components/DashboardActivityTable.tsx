import { Button } from '@soopa/ui/components/ui/button';
import { DataTable } from '@soopa/ui/components/ui/data-table';
import {
  SegmentedControl,
  type SegmentedControlOption,
} from '@soopa/ui/components/ui/segmented-control';
import type { ColumnDef } from '@tanstack/react-table';
import { ArrowRight, CheckCircle2, ChevronRight } from 'lucide-react';
import { useId, useMemo, useState } from 'react';
import {
  CopyTraceIdButton,
  DirectionFlowCell,
  MiniPipelineProgress,
  TransactionDocumentCell,
  TransactionPartnerCell,
  TransactionStatusCell,
  TransactionTimeCell,
} from '../../transactions/components/TransactionStatusPrimitives';
import type { TransactionSummary } from '../../transactions/types';
import { formatInteger } from '../utils/dashboardFormatters';

type ActivityFeedTab = 'attention' | 'recent';
type AttentionStatusFilter = 'FAILED' | 'IN_PROGRESS';

export interface DashboardActivityTableProps {
  readonly attentionTransactions: readonly TransactionSummary[];
  readonly recentTransactions: readonly TransactionSummary[];
  readonly failedCount: number;
  readonly stalledCount: number;
  readonly onTraceClick?: (traceId: string) => void;
  readonly getTraceHref?: (traceId: string) => string;
  readonly onViewAllTransactions?: () => void;
  readonly onViewAttentionTransactions?: (status: AttentionStatusFilter) => void;
}

export function DashboardActivityTable({
  attentionTransactions,
  recentTransactions,
  failedCount,
  stalledCount,
  onTraceClick,
  getTraceHref,
  onViewAllTransactions,
  onViewAttentionTransactions,
}: DashboardActivityTableProps) {
  const feedHeadingId = useId();
  const [activeTab, setActiveTab] = useState<ActivityFeedTab>('recent');

  const hasStalled = stalledCount > 0;
  const totalAttentionCount = failedCount + stalledCount;
  const attentionTargetStatus: AttentionStatusFilter = failedCount > 0 ? 'FAILED' : 'IN_PROGRESS';

  const tabOptions = useMemo<readonly SegmentedControlOption<ActivityFeedTab>[]>(
    () => [
      { value: 'recent', label: 'Recent Activity' },
      {
        value: 'attention',
        label: hasStalled ? 'Needs Attention' : 'Failed',
        badge:
          totalAttentionCount > 0 ? (
            <span
              className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums ${
                failedCount > 0
                  ? 'bg-[var(--status-critical-bg)] text-[var(--status-critical-fg)]'
                  : 'bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)]'
              }`}
            >
              {formatInteger(totalAttentionCount)}
            </span>
          ) : undefined,
      },
    ],
    [failedCount, hasStalled, totalAttentionCount],
  );

  const rows = useMemo(
    () => (activeTab === 'attention' ? [...attentionTransactions] : [...recentTransactions]),
    [activeTab, attentionTransactions, recentTransactions],
  );

  const columns = useMemo<ColumnDef<TransactionSummary, unknown>[]>(
    () => [
      {
        id: 'document',
        header: 'Document',
        size: 220,
        cell: ({ row }) => {
          const tx = row.original;
          const href = getTraceHref?.(tx.trace_id);
          const content = <TransactionDocumentCell tx={tx} />;
          if (!href) return content;

          return (
            <a
              href={href}
              onClick={(e) => {
                if (onTraceClick && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
                  e.preventDefault();
                  onTraceClick(tx.trace_id);
                }
              }}
              className="block rounded-xs focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
            >
              {content}
            </a>
          );
        },
      },
      {
        id: 'partner',
        header: 'Partner & Account',
        size: 200,
        cell: ({ row }) => <TransactionPartnerCell tx={row.original} />,
      },
      {
        id: 'direction',
        header: 'Flow',
        size: 135,
        cell: ({ row }) => (
          <DirectionFlowCell
            direction={row.original.direction}
            connectionType={row.original.connection_type}
          />
        ),
      },
      {
        id: 'pipeline',
        header: 'Pipeline',
        size: 110,
        cell: ({ row }) => (
          <MiniPipelineProgress
            ingest={row.original.ingest_status}
            transform={row.original.transform_status}
            delivery={row.original.delivery_status}
          />
        ),
      },
      {
        id: 'status',
        header: 'Status',
        size: 170,
        cell: ({ row }) => <TransactionStatusCell tx={row.original} />,
      },
      {
        id: 'created_at',
        header: 'Time',
        size: 100,
        cell: ({ row }) => <TransactionTimeCell iso={row.original.created_at} />,
        meta: {
          headerClassName: 'text-right',
          cellClassName: 'text-right',
        },
      },
      {
        id: 'inspect',
        header: '',
        size: 64,
        cell: ({ row }) => (
          <div className="flex items-center justify-end gap-1">
            <CopyTraceIdButton traceId={row.original.trace_id} />
            <ChevronRight aria-hidden="true" className="h-4 w-4 text-muted-foreground/60" />
          </div>
        ),
      },
    ],
    [getTraceHref, onTraceClick],
  );

  return (
    <section aria-labelledby={feedHeadingId} className="space-y-3">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <h2 id={feedHeadingId} className="text-base font-semibold tracking-tight text-foreground">
          Live Transaction Feed
        </h2>

        <div className="flex flex-wrap items-center gap-2">
          <SegmentedControl
            value={activeTab}
            onChange={setActiveTab}
            options={tabOptions}
            ariaLabel="Transaction feed filter"
            role="tablist"
          />

          {activeTab === 'attention' && totalAttentionCount > 0 && onViewAttentionTransactions ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={() => onViewAttentionTransactions(attentionTargetStatus)}
            >
              {failedCount > 0 ? 'View All Failures' : 'Inspect Stalled'}
              <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
            </Button>
          ) : onViewAllTransactions ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={onViewAllTransactions}
            >
              All Transactions
              <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
            </Button>
          ) : null}
        </div>
      </div>

      <DataTable
        columns={columns}
        data={rows}
        variant="grid"
        maxHeight="none"
        ariaLabel={
          activeTab === 'attention'
            ? 'Failed or stalled EDI transactions'
            : 'Recent EDI transactions'
        }
        getRowId={(row) => row.trace_id}
        getRowHref={getTraceHref ? (row) => getTraceHref(row.trace_id) : undefined}
        onRowClick={onTraceClick ? (row) => onTraceClick(row.trace_id) : undefined}
        emptyIcon={
          activeTab === 'attention' ? (
            <CheckCircle2 aria-hidden="true" className="h-5 w-5 text-[var(--status-healthy-fg)]" />
          ) : undefined
        }
        emptyTitle={
          activeTab === 'attention' ? 'All clear in this window' : 'No recent transactions'
        }
        emptyDescription={
          activeTab === 'attention'
            ? 'No failed or stalled EDI transactions require triage right now.'
            : 'Transactions will appear here as soon as interchanges flow through EDI.'
        }
      />
    </section>
  );
}
