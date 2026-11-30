import { Alert, AlertDescription, AlertTitle } from '@soopa/ui/components/ui/alert';
import { Button } from '@soopa/ui/components/ui/button';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import {
  SegmentedControl,
  type SegmentedControlOption,
} from '@soopa/ui/components/ui/segmented-control';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { StatCard } from '@soopa/ui/components/ui/stat-card';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  RefreshCw,
} from 'lucide-react';
import { useId, useState } from 'react';
import { useEdiDashboardQuery } from '../api/dashboardApi';
import type { DashboardTimeWindow, DashboardTransactionsFilter } from '../types';
import {
  DASHBOARD_WINDOW_OPTIONS,
  formatFailureStageSummary,
  formatInteger,
  formatSuccessRate,
  getWindowDisplayLabel,
} from '../utils/dashboardFormatters';
import { DashboardActivityTable } from './DashboardActivityTable';
import { TransactionVolumeChart } from './TransactionVolumeChart';

export interface EdiDashboardPageProps {
  readonly onViewTransactions?: (filter?: DashboardTransactionsFilter) => void;
  readonly onTraceClick?: (traceId: string) => void;
  readonly getTraceHref?: (traceId: string) => string;
}

const WINDOW_CONTROL_OPTIONS: readonly SegmentedControlOption<DashboardTimeWindow>[] =
  DASHBOARD_WINDOW_OPTIONS.map((opt) => ({
    value: opt.value,
    label: opt.shortLabel,
  }));

function DashboardLoadingSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading EDI dashboard">
      <div className="space-y-3">
        <Skeleton className="h-5 w-24" />
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          {Array.from({ length: 3 }, (_, idx) => (
            <div key={idx} className="rounded-lg border border-border bg-card p-4">
              <div className="flex items-center gap-3">
                <Skeleton className="h-9 w-9 rounded-lg" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-3 w-24" />
                  <Skeleton className="h-7 w-16" />
                  <Skeleton className="h-3 w-32" />
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="space-y-3">
        <Skeleton className="h-5 w-40" />
        <div className="rounded-lg border border-border bg-card p-5">
          <Skeleton className="h-56 w-full" />
        </div>
      </div>

      <div className="space-y-3">
        <Skeleton className="h-5 w-44" />
        <div className="rounded-lg border border-border bg-card p-5">
          <Skeleton className="h-48 w-full" />
        </div>
      </div>
    </div>
  );
}

export function EdiDashboardPage({
  onViewTransactions,
  onTraceClick,
  getTraceHref,
}: EdiDashboardPageProps = {}) {
  const summaryHeadingId = useId();
  const [timeWindow, setTimeWindow] = useState<DashboardTimeWindow>('24h');
  const [autoRefresh, setAutoRefresh] = useState(true);

  const { data, isLoading, isFetching, error, refetch } = useEdiDashboardQuery(timeWindow, {
    autoRefresh,
  });

  const windowLabel = getWindowDisplayLabel(timeWindow);
  const kpis = data?.kpis;
  const hasFailures = (kpis?.failed_count ?? 0) > 0;
  const hasStalled = (kpis?.stalled_count ?? 0) > 0;

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="EDI Overview"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <SegmentedControl
              value={timeWindow}
              onChange={setTimeWindow}
              options={WINDOW_CONTROL_OPTIONS}
              ariaLabel="Dashboard time window"
            />

            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={() => setAutoRefresh((prev) => !prev)}
              aria-pressed={autoRefresh}
              title={autoRefresh ? 'Auto-refreshing every 30s' : 'Auto-refresh paused'}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  autoRefresh ? 'bg-emerald-500' : 'bg-muted-foreground/40'
                }`}
              />
              {autoRefresh ? 'Live' : 'Paused'}
            </Button>

            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={() => void refetch()}
              disabled={isFetching}
              aria-label="Refresh dashboard"
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`}
              />
              Refresh
            </Button>

            {onViewTransactions ? (
              <Button
                type="button"
                size="sm"
                className="h-8 gap-1.5 text-xs"
                onClick={() => onViewTransactions({ timeRange: timeWindow })}
              >
                Transactions
                <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
              </Button>
            ) : null}
          </div>
        }
      />

      {error ? (
        <Alert variant="destructive">
          <AlertCircle aria-hidden="true" className="h-4 w-4" />
          <AlertTitle>Unable to load EDI overview</AlertTitle>
          <AlertDescription className="mt-1 flex flex-wrap items-center justify-between gap-3">
            <span>
              {error instanceof Error
                ? error.message
                : 'An unexpected error occurred while fetching transaction metrics.'}
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 text-xs"
              onClick={() => void refetch()}
            >
              Try Again
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}

      {isLoading && !data ? (
        <DashboardLoadingSkeleton />
      ) : data && kpis ? (
        <>
          {hasFailures ? (
            <Alert variant="destructive" className="border-destructive/30 bg-destructive/5">
              <AlertCircle aria-hidden="true" className="h-4 w-4" />
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <AlertTitle className="text-sm font-semibold">
                    {formatInteger(kpis.failed_count)} failed transaction
                    {kpis.failed_count === 1 ? '' : 's'} in the {windowLabel.toLowerCase()}
                  </AlertTitle>
                  <AlertDescription className="mt-0.5 text-xs">
                    Failure breakdown: {formatFailureStageSummary(kpis.failed_by_stage)}.
                  </AlertDescription>
                </div>
                {onViewTransactions ? (
                  <Button
                    type="button"
                    variant="destructive"
                    size="sm"
                    className="h-8 shrink-0 gap-1.5 text-xs"
                    onClick={() =>
                      onViewTransactions({ statuses: ['FAILED'], timeRange: timeWindow })
                    }
                  >
                    Inspect Failures
                    <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                  </Button>
                ) : null}
              </div>
            </Alert>
          ) : null}

          {hasStalled ? (
            <Alert className="border-amber-500/35 bg-amber-500/5 text-amber-900 dark:text-amber-200 [&>svg]:text-amber-600 dark:[&>svg]:text-amber-400">
              <AlertTriangle aria-hidden="true" className="h-4 w-4" />
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <AlertTitle className="text-sm font-semibold">
                    {formatInteger(kpis.stalled_count)} stalled transaction
                    {kpis.stalled_count === 1 ? '' : 's'} in progress for over{' '}
                    {data.stalled_threshold_minutes} minutes
                  </AlertTitle>
                  <AlertDescription className="mt-0.5 text-xs text-amber-800/90 dark:text-amber-200/85">
                    A pipeline worker or partner delivery retry may be stuck. Inspect affected
                    interchanges to verify health.
                  </AlertDescription>
                </div>
                {onViewTransactions ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-8 shrink-0 gap-1.5 border-amber-500/40 text-xs hover:bg-amber-500/10"
                    onClick={() =>
                      onViewTransactions({ statuses: ['IN_PROGRESS'], timeRange: timeWindow })
                    }
                  >
                    Inspect Stalled
                    <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                  </Button>
                ) : null}
              </div>
            </Alert>
          ) : null}

          <section aria-labelledby={summaryHeadingId} className="space-y-3">
            <h2
              id={summaryHeadingId}
              className="text-base font-semibold tracking-tight text-foreground"
            >
              Summary
            </h2>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <StatCard
                title={`Transactions (${timeWindow})`}
                value={formatInteger(kpis.total_transactions)}
                subtitle={`↓ ${formatInteger(kpis.inbound_count)} In · ↑ ${formatInteger(kpis.outbound_count)} Out`}
                icon={<Activity aria-hidden="true" />}
                onClick={
                  onViewTransactions
                    ? () => onViewTransactions({ timeRange: timeWindow })
                    : undefined
                }
              />

              <StatCard
                title="Delivered"
                value={formatSuccessRate(kpis.success_rate_pct)}
                subtitle={
                  kpis.replayed_count > 0
                    ? `${formatInteger(kpis.delivered_count)} delivered · ${formatInteger(kpis.replayed_count)} replayed`
                    : `${formatInteger(kpis.delivered_count)} delivered`
                }
                icon={
                  <CheckCircle2
                    aria-hidden="true"
                    className={
                      kpis.success_rate_pct !== null && kpis.success_rate_pct >= 99
                        ? 'text-emerald-600 dark:text-emerald-400'
                        : undefined
                    }
                  />
                }
                onClick={
                  onViewTransactions
                    ? () => onViewTransactions({ statuses: ['DELIVERED'], timeRange: timeWindow })
                    : undefined
                }
              />

              <StatCard
                title="Failed"
                value={
                  <span className={hasFailures ? 'text-destructive' : undefined}>
                    {formatInteger(kpis.failed_count)}
                  </span>
                }
                subtitle={formatFailureStageSummary(kpis.failed_by_stage)}
                icon={
                  <AlertCircle
                    aria-hidden="true"
                    className={hasFailures ? 'text-destructive' : undefined}
                  />
                }
                className={hasFailures ? 'border-destructive/30' : undefined}
                onClick={
                  onViewTransactions
                    ? () => onViewTransactions({ statuses: ['FAILED'], timeRange: timeWindow })
                    : undefined
                }
              />
            </div>
          </section>

          <TransactionVolumeChart
            buckets={data.volume_series}
            documentTypes={data.document_types}
            totalTransactions={kpis.total_transactions}
            granularity={data.granularity}
            onSelectBucket={
              onViewTransactions
                ? (bucket) =>
                    onViewTransactions({
                      createdAfter: bucket.bucket_start,
                      createdBefore: bucket.bucket_end,
                    })
                : undefined
            }
            onSelectDocumentType={
              onViewTransactions
                ? (transactionType) =>
                    onViewTransactions({
                      transactionTypes: [transactionType],
                      timeRange: timeWindow,
                    })
                : undefined
            }
          />

          <DashboardActivityTable
            attentionTransactions={data.attention_transactions}
            recentTransactions={data.recent_transactions}
            failedCount={kpis.failed_count}
            stalledCount={kpis.stalled_count}
            onTraceClick={onTraceClick}
            getTraceHref={getTraceHref}
            onViewAllTransactions={
              onViewTransactions ? () => onViewTransactions({ timeRange: timeWindow }) : undefined
            }
            onViewAttentionTransactions={
              onViewTransactions
                ? (status) => onViewTransactions({ statuses: [status], timeRange: timeWindow })
                : undefined
            }
          />
        </>
      ) : null}
    </div>
  );
}
