import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  Card,
  CardContent,
  Input,
  Label,
  PageHeader,
  SegmentedControl,
  type SegmentedControlOption,
  StatCard,
} from '@soopa/ui';
import { formatChartInteger, ROLLING_TIME_WINDOW_OPTIONS } from '@soopa/ui/lib/time-series';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  Cable,
  CheckCircle2,
  RefreshCw,
  Search,
} from 'lucide-react';
import React, { useId, useState } from 'react';
import { useIpDashboardQuery } from '../../application/use-dashboard-queries';
import { IpCapability } from '../../domain/capabilities';
import type { IpDashboardWindow, IpStageFailureBreakdown } from '../../domain/dashboard';
import { TraceStatus } from '../../domain/enums';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { IpOverviewActivityTable } from './IpOverviewActivityTable';
import { IpOverviewLoadingSkeleton } from './IpOverviewLoadingSkeleton';
import { IpVolumeChart } from './IpVolumeChart';

const WINDOW_CONTROL_OPTIONS: readonly SegmentedControlOption<IpDashboardWindow>[] =
  ROLLING_TIME_WINDOW_OPTIONS.map((opt) => ({
    value: opt.value,
    label: opt.shortLabel,
  }));

function formatSuccessRate(rate: number | null): string {
  if (rate === null) return '—';
  return `${rate.toFixed(1)}%`;
}

function formatStageFailureSummary(breakdown: IpStageFailureBreakdown): string {
  const parts: string[] = [];
  if (breakdown.ingest > 0) parts.push(`L1 ${breakdown.ingest}`);
  if (breakdown.replica > 0) parts.push(`L2 ${breakdown.replica}`);
  if (breakdown.normalize > 0) parts.push(`L3 ${breakdown.normalize}`);
  if (breakdown.hydrate > 0) parts.push(`L4 ${breakdown.hydrate}`);
  if (breakdown.dispatch > 0) parts.push(`L5 ${breakdown.dispatch}`);
  return parts.length > 0 ? parts.join(' · ') : '0 stage failures';
}

export function IpOverviewPage() {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReadTraces = hasCapability(IpCapability.TRACES_READ);
  const [timeWindow, setTimeWindow] = useState<IpDashboardWindow>('24h');
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [correlationInput, setCorrelationInput] = useState('');
  const summaryHeadingId = useId();
  const searchInputId = useId();

  const { data, isLoading, isFetching, isError, problem, refetch } = useIpDashboardQuery(
    timeWindow,
    { autoRefresh, enabled: canReadTraces },
  );

  if (!canReadTraces) {
    return (
      <div className="space-y-6">
        <PageHeader
          title="IP Overview"
          description="Real-time L1–L5 integration pipeline throughput, stage failures, and connector health."
        />
        <IpAccessRestrictedCard
          title="Pipeline Overview Restricted"
          description="Viewing integration pipeline telemetry and trace metrics requires trace read permissions in this tenant."
          requiredCapability={IpCapability.TRACES_READ}
        />
      </div>
    );
  }

  const kpis = data?.kpis;
  const hasFailures = Boolean(kpis && kpis.failedTraces > 0);
  const hasStalled = Boolean(kpis && kpis.stalledTraces > 0);
  const hasAttentionConnections = Boolean(kpis && kpis.attentionConnections > 0);

  const handleCorrelationSearch = (event: React.FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const trimmed = correlationInput.trim();
    if (!trimmed) {
      navigation.toTraces();
      return;
    }
    navigation.toTraces(trimmed);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="IP Overview"
        description="Real-time L1–L5 integration pipeline throughput, stage failures, and connector health."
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
                  autoRefresh ? 'bg-[var(--status-healthy-fg)]' : 'bg-muted-foreground/40'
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

            <Button
              type="button"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={() =>
                navigation.toDataExplorer ? navigation.toDataExplorer() : navigation.toTraces()
              }
            >
              Data Explorer
              <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
            </Button>
          </div>
        }
      />

      <Card>
        <CardContent className="p-3.5">
          <form
            onSubmit={handleCorrelationSearch}
            className="flex flex-col gap-2 sm:flex-row sm:items-center"
          >
            <Label htmlFor={searchInputId} className="sr-only">
              Search by Correlation ID or Trace ID
            </Label>
            <div className="relative flex-1">
              <Search
                aria-hidden="true"
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
              />
              <Input
                id={searchInputId}
                type="search"
                value={correlationInput}
                onChange={(e) => setCorrelationInput(e.target.value)}
                placeholder="Jump to traces by Correlation ID, Invoice #, or Order #..."
                className="pl-9 font-mono text-xs"
              />
            </div>
            <Button type="submit" variant="secondary" size="sm" className="h-9 shrink-0 px-4">
              Lookup Traces
            </Button>
          </form>
        </CardContent>
      </Card>

      <ApiProblemBanner problem={isError ? problem : null} onRetry={() => void refetch()} />

      {isLoading && !data ? (
        <IpOverviewLoadingSkeleton />
      ) : data && kpis ? (
        <>
          {hasStalled ? (
            <Alert className="border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)] [&>svg]:text-[var(--status-warning-fg)]">
              <AlertTriangle aria-hidden="true" className="h-4 w-4" />
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <AlertTitle className="text-sm font-semibold">
                    {formatChartInteger(kpis.stalledTraces)} stalled trace
                    {kpis.stalledTraces === 1 ? '' : 's'} in progress for over{' '}
                    {data.stalledThresholdMinutes} minutes
                  </AlertTitle>
                  <AlertDescription className="mt-0.5 text-xs text-[var(--status-warning-fg)]/90">
                    An ingestion, stitch, or delivery worker retry may be delayed. Inspect affected
                    traces to diagnose pipeline posture.
                  </AlertDescription>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-8 shrink-0 gap-1.5 border-[var(--status-warning-border)] text-xs text-[var(--status-warning-fg)] hover:bg-[var(--status-warning-bg)]"
                  onClick={() => navigation.toTraces({ status: TraceStatus.PENDING })}
                >
                  Inspect Stalled
                  <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                </Button>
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
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <StatCard
                title={`Traces (${timeWindow})`}
                value={formatChartInteger(kpis.totalTraces)}
                subtitle={`${formatChartInteger(kpis.succeededTraces)} succeeded · ${formatChartInteger(kpis.inProgressTraces)} active`}
                icon={<Activity aria-hidden="true" />}
                onClick={() => navigation.toTraces()}
              />

              <StatCard
                title="Success Rate"
                value={formatSuccessRate(kpis.successRatePct)}
                subtitle={
                  kpis.replayedTraces > 0
                    ? `${formatChartInteger(kpis.succeededTraces)} ok · ${formatChartInteger(kpis.replayedTraces)} replayed`
                    : `${formatChartInteger(kpis.succeededTraces)} settled cleanly`
                }
                icon={
                  <CheckCircle2
                    aria-hidden="true"
                    className={
                      kpis.successRatePct !== null && kpis.successRatePct >= 99
                        ? 'text-[var(--status-healthy-fg)]'
                        : undefined
                    }
                  />
                }
                onClick={() => navigation.toTraces()}
              />

              <StatCard
                title="Failed"
                value={
                  <span className={hasFailures ? 'text-[var(--status-critical-fg)]' : undefined}>
                    {formatChartInteger(kpis.failedTraces)}
                  </span>
                }
                subtitle={formatStageFailureSummary(kpis.failedByStage)}
                icon={
                  <AlertCircle
                    aria-hidden="true"
                    className={hasFailures ? 'text-[var(--status-critical-fg)]' : undefined}
                  />
                }
                className={hasFailures ? 'border-[var(--status-critical-border)]' : undefined}
                onClick={() => navigation.toTraces({ status: TraceStatus.FAILED })}
              />

              <StatCard
                title="Connections & Stitches"
                value={`${formatChartInteger(kpis.activeConnections)} active`}
                subtitle={
                  hasAttentionConnections
                    ? `${formatChartInteger(kpis.attentionConnections)} needing auth/repair · ${formatChartInteger(kpis.activeStitches)} stitches`
                    : `${formatChartInteger(kpis.activeStitches)} active stitches`
                }
                icon={
                  <Cable
                    aria-hidden="true"
                    className={
                      hasAttentionConnections
                        ? 'text-[var(--status-warning-fg)]'
                        : 'text-[var(--status-healthy-fg)]'
                    }
                  />
                }
                className={
                  hasAttentionConnections ? 'border-[var(--status-warning-border)]' : undefined
                }
                onClick={() => navigation.toConnections()}
              />
            </div>
          </section>

          <IpVolumeChart
            buckets={data.volumeSeries}
            entityTypes={data.entityTypes}
            totalTraces={kpis.totalTraces}
            granularity={data.granularity}
            onSelectBucket={() => navigation.toTraces()}
          />

          <IpOverviewActivityTable
            attentionTraces={data.attentionTraces}
            recentTraces={data.recentTraces}
            failedCount={kpis.failedTraces}
            stalledCount={kpis.stalledTraces}
            onTraceClick={(traceId) => navigation.toTraceDetail(traceId)}
            getTraceHref={navigation.getTraceHref}
            onViewAllTraces={() => navigation.toTraces()}
          />
        </>
      ) : null}
    </div>
  );
}
