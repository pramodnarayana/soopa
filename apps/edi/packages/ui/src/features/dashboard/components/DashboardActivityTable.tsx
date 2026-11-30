import { Button } from '@soopa/ui/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@soopa/ui/components/ui/card';
import { DataTable } from '@soopa/ui/components/ui/data-table';
import {
  SegmentedControl,
  type SegmentedControlOption,
} from '@soopa/ui/components/ui/segmented-control';
import type { ColumnDef } from '@tanstack/react-table';
import { ArrowRight, CheckCircle2, ChevronRight } from 'lucide-react';
import { useMemo, useState } from 'react';
import {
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
  readonly inProgressCount: number;
  readonly onTraceClick?: (traceId: string) => void;
  readonly getTraceHref?: (traceId: string) => string;
  readonly onViewAllTransactions?: () => void;
  readonly onViewAttentionTransactions?: (status: AttentionStatusFilter) => void;
}

export function DashboardActivityTable({
  attentionTransactions,
  recentTransactions,
  failedCount,
  inProgressCount,
  onTraceClick,
  getTraceHref,
  onViewAllTransactions,
  onViewAttentionTransactions,
}: DashboardActivityTableProps) {
  const [userSelectedTab, setUserSelectedTab] = useState<ActivityFeedTab | null>(null);
  const activeTab: ActivityFeedTab =
    userSelectedTab ?? (attentionTransactions.length > 0 ? 'attention' : 'recent');

  const totalAttentionCount = failedCount + inProgressCount;
  const attentionTargetStatus: AttentionStatusFilter = failedCount > 0 ? 'FAILED' : 'IN_PROGRESS';

  const tabOptions = useMemo<readonly SegmentedControlOption<ActivityFeedTab>[]>(
    () => [
      {
        value: 'attention',
        label: 'Needs Attention',
        badge:
          totalAttentionCount > 0 ? (
            <span
              className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-semibold tabular-nums ${
                failedCount > 0
                  ? 'bg-destructive/15 text-destructive'
                  : 'bg-amber-500/15 text-amber-700 dark:text-amber-400'
              }`}
            >
              {formatInteger(totalAttentionCount)}
            </span>
          ) : undefined,
      },
      { value: 'recent', label: 'Recent Activity' },
    ],
    [failedCount, totalAttentionCount],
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
        size: 36,
        cell: () => (
          <div className="flex justify-end">
            <ChevronRight aria-hidden="true" className="h-4 w-4 text-muted-foreground/60" />
          </div>
        ),
      },
    ],
    [getTraceHref, onTraceClick],
  );

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 pb-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="space-y-1">
          <CardTitle className="text-base font-semibold tracking-tight">
            Live Transaction Feed
          </CardTitle>
          <CardDescription className="text-xs">
            {activeTab === 'attention'
              ? 'Failed and in-progress interchanges prioritized for triage'
              : 'Most recent inbound and outbound interchanges in the selected window'}
          </CardDescription>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <SegmentedControl
            value={activeTab}
            onChange={setUserSelectedTab}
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
              {failedCount > 0 ? 'View All Failures' : 'View In Progress'}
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
      </CardHeader>

      <CardContent className="pt-0">
        <DataTable
          columns={columns}
          data={rows}
          variant="grid"
          maxHeight="none"
          ariaLabel={
            activeTab === 'attention'
              ? 'EDI transactions requiring attention'
              : 'Recent EDI transactions'
          }
          getRowId={(row) => row.trace_id}
          getRowHref={getTraceHref ? (row) => getTraceHref(row.trace_id) : undefined}
          onRowClick={onTraceClick ? (row) => onTraceClick(row.trace_id) : undefined}
          emptyIcon={
            activeTab === 'attention' ? (
              <CheckCircle2
                aria-hidden="true"
                className="h-5 w-5 text-emerald-600 dark:text-emerald-400"
              />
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
      </CardContent>
    </Card>
  );
}
