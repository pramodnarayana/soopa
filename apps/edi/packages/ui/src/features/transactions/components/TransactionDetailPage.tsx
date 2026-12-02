import { CopyableIdPill } from '@soopa/ui';
import { Button } from '@soopa/ui/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@soopa/ui/components/ui/dropdown-menu';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  Clock,
  FileCode2,
  FileJson,
  FileText,
  History,
  Minus,
  Pencil,
  RotateCw,
  Send,
} from 'lucide-react';
import type React from 'react';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  useModifyAndReplayMutation,
  useReplayTransactionMutation,
  useTransactionDetailQuery,
  useTransactionLineageQuery,
} from '../api/transactionsApi';
import type { ReplayCheckpoint, TransactionDetailResponse, TransactionStageState } from '../types';
import {
  type DetailPipelineStage,
  deriveDetailPipelineStages,
  filterVisibleTimelineEvents,
  formatDurationMs,
  formatRelativeTime,
  formatUtcTimestamp,
  getDetailDirection,
  getDetailFailureInfo,
  getDetailHeaderTitle,
  getDetailOverallStatus,
  getEditableArtifact,
  type LineageSummary,
  summarizeLineageAttempts,
  type TransactionDetailTab,
} from '../utils/transactionFormatters';
import {
  DeliveryReceiptsArtifactTab,
  JsonArtifactTab,
  RawEdiArtifactTab,
  SummaryArtifactTab,
} from './TransactionDetailArtifacts';
import { TransactionStatusBadge } from './TransactionStatusPrimitives';
import { TransactionTimelinePanel } from './TransactionTimelinePanel';

interface UnderlineIndicator {
  readonly left: number;
  readonly width: number;
  readonly ready: boolean;
}

export interface TransactionDetailPageProps {
  readonly traceId: string;
  readonly onBack?: () => void;
  readonly onTraceClick?: (traceId: string) => void;
  readonly onSelectPartner?: (partnerId: string) => void;
}

function StageStateIcon({ state }: { readonly state: TransactionStageState }) {
  switch (state) {
    case 'COMPLETED':
      return (
        <CheckCircle2 aria-hidden="true" className="h-4 w-4 text-[var(--status-healthy-fg)]" />
      );
    case 'FAILED':
      return <AlertCircle aria-hidden="true" className="h-4 w-4 text-destructive" />;
    case 'PENDING':
      return <Clock aria-hidden="true" className="h-4 w-4 text-[var(--status-warning-fg)]" />;
    case 'SKIPPED':
      return <Minus aria-hidden="true" className="h-4 w-4 text-muted-foreground/40" />;
  }
}

export function TransactionDetailPage({
  traceId,
  onBack,
  onTraceClick,
  onSelectPartner,
}: TransactionDetailPageProps) {
  const { data, isLoading, isError, error, refetch } = useTransactionDetailQuery(traceId);
  const { data: lineage = [] } = useTransactionLineageQuery(traceId);
  const lineageSummary = useMemo(() => summarizeLineageAttempts(lineage), [lineage]);

  if (isLoading && !data) {
    return (
      <div className="flex flex-col gap-6 pb-12">
        <PageHeader
          title="Transaction"
          backButton={onBack ? { label: 'Transactions', onClick: onBack } : undefined}
        />
        <Skeleton className="h-20 rounded-lg" />
        <Skeleton className="h-20 rounded-lg" />
        <div className="flex items-center gap-7 border-b border-border pb-3">
          <Skeleton className="h-5 w-20 rounded-sm" />
          <Skeleton className="h-5 w-20 rounded-sm" />
          <Skeleton className="h-5 w-16 rounded-sm" />
          <Skeleton className="h-5 w-32 rounded-sm" />
          <Skeleton className="h-5 w-32 rounded-sm" />
        </div>
        <Skeleton className="h-96 rounded-lg" />
      </div>
    );
  }

  if (isError && !data) {
    return (
      <div className="flex flex-col gap-6 pb-12">
        <PageHeader
          title="Transaction"
          backButton={onBack ? { label: 'Transactions', onClick: onBack } : undefined}
        />
        <div
          role="alert"
          className="space-y-3 rounded-lg border border-destructive/30 bg-destructive/5 p-8 text-center"
        >
          <p className="text-sm font-medium text-destructive">Failed to load transaction</p>
          <p className="text-xs text-muted-foreground">
            {error instanceof Error ? error.message : 'Unable to fetch transaction details.'}
          </p>
          <div className="flex items-center justify-center gap-2 pt-1">
            <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
              Retry
            </Button>
            {onBack ? (
              <Button type="button" variant="outline" size="sm" onClick={onBack}>
                Back to Transactions
              </Button>
            ) : null}
          </div>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="flex flex-col gap-6 pb-12">
        <PageHeader
          title="Transaction"
          backButton={onBack ? { label: 'Transactions', onClick: onBack } : undefined}
        />
        <div className="space-y-3 rounded-lg border border-border bg-card p-8 text-center">
          <p className="text-sm font-medium text-foreground">Transaction trace not found</p>
          <p className="text-xs text-muted-foreground">
            Trace <span className="font-mono text-foreground">{traceId}</span> could not be found or
            is not accessible in this workspace.
          </p>
          <div className="flex items-center justify-center gap-2 pt-1">
            <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
              Retry
            </Button>
            {onBack ? (
              <Button type="button" variant="outline" size="sm" onClick={onBack}>
                Back to Transactions
              </Button>
            ) : null}
          </div>
        </div>
      </div>
    );
  }

  return (
    <TransactionDetailContent
      key={traceId}
      traceId={traceId}
      detail={data}
      lineageSummary={lineageSummary}
      onBack={onBack}
      onTraceClick={onTraceClick}
      onSelectPartner={onSelectPartner}
    />
  );
}

function TransactionDetailContent({
  traceId,
  detail,
  lineageSummary,
  onBack,
  onTraceClick,
  onSelectPartner,
}: {
  readonly traceId: string;
  readonly detail: TransactionDetailResponse;
  readonly lineageSummary: LineageSummary;
  readonly onBack?: () => void;
  readonly onTraceClick?: (traceId: string) => void;
  readonly onSelectPartner?: (partnerId: string) => void;
}) {
  const replayMutation = useReplayTransactionMutation();
  const modifyAndReplay = useModifyAndReplayMutation();

  const [activeTab, setActiveTab] = useState<TransactionDetailTab>(() =>
    detail.edi_json.length > 0 ? 'summary' : 'raw_edi',
  );
  const [selectedDocIndex, setSelectedDocIndex] = useState(0);
  const [isEditingArtifact, setIsEditingArtifact] = useState(false);
  const [editSession, setEditSession] = useState(0);

  const direction = useMemo(() => getDetailDirection(detail), [detail]);
  const overallStatus = useMemo(() => getDetailOverallStatus(detail), [detail]);
  const stages = useMemo(() => deriveDetailPipelineStages(detail), [detail]);
  const failureInfo = useMemo(() => getDetailFailureInfo(detail), [detail]);
  const headerTitle = useMemo(() => getDetailHeaderTitle(detail, traceId), [detail, traceId]);
  const editableArtifact = useMemo(() => getEditableArtifact(detail), [detail]);

  const msg = detail.edi_message;
  const primaryJson = detail.edi_json[0] ?? null;
  const latestGw = detail.api_gateway[detail.api_gateway.length - 1] ?? null;

  const replayCount = Math.max(
    msg?.replay_count ?? 0,
    primaryJson?.replay_count ?? 0,
    Math.max(0, lineageSummary.totalCount - 1),
  );
  const partnerId =
    detail.trading_partner_id ?? msg?.trading_partner_id ?? primaryJson?.trading_partner_id ?? null;
  const partnerName = detail.trading_partner_name ?? null;
  const accountLabel = primaryJson?.account_name ?? primaryJson?.account_id ?? null;

  const receiptSummary = useMemo(() => {
    const primaryAck = detail.ack_receipts?.[0] ?? null;
    const ackSuffix = primaryAck ? ` · ${primaryAck.type} ${primaryAck.status}` : '';
    if (direction === 'INBOUND') {
      if (latestGw?.http_status_code) return `HTTP ${latestGw.http_status_code}${ackSuffix}`;
      if (latestGw?.status) return `${latestGw.status}${ackSuffix}`;
      return `Pending${ackSuffix}`;
    }
    if (msg?.mdn_id) return `MDN · ${msg.mdn_mode ?? 'SYNC'}${ackSuffix}`;
    if (msg?.status) return `${msg.status}${ackSuffix}`;
    return `Pending${ackSuffix}`;
  }, [detail.ack_receipts, direction, latestGw, msg]);

  const processingTimeLabel =
    formatDurationMs(detail.processing_time_ms, {
      isInProgress: overallStatus === 'IN_PROGRESS',
    }) ?? '—';

  const triggerReplay = (checkpoint: ReplayCheckpoint) => {
    replayMutation.mutate(
      { traceId, checkpoint },
      {
        onSuccess: (res) => {
          if (res.new_trace_id && onTraceClick) {
            onTraceClick(res.new_trace_id);
          }
        },
      },
    );
  };

  const startEditingArtifact = () => {
    setEditSession((prev) => prev + 1);
    setIsEditingArtifact(true);
  };

  const handleOpenEditAndReplay = () => {
    if (!editableArtifact) return;
    setActiveTab(editableArtifact.language === 'edi' ? 'raw_edi' : 'json');
    startEditingArtifact();
  };

  const handleSubmitModified = (modifiedPayload: string) => {
    modifyAndReplay.mutate(
      { traceId, modifiedPayload },
      {
        onSuccess: (res) => {
          setIsEditingArtifact(false);
          if (res.new_trace_id && onTraceClick) {
            onTraceClick(res.new_trace_id);
          }
        },
      },
    );
  };

  const recommendedCheckpoint: ReplayCheckpoint = failureInfo?.recommendedCheckpoint ?? 'DELIVERY';
  const currentAttempt = lineageSummary.attempts.find((a) => a.item.trace_id === traceId) ?? null;
  const currentEvents =
    currentAttempt && currentAttempt.item.events.length > 0
      ? currentAttempt.item.events
      : (detail.trace_events ?? []);
  const visibleTimelineCount =
    lineageSummary.totalCount > 1
      ? lineageSummary.totalCount
      : filterVisibleTimelineEvents(currentEvents, overallStatus).length;

  const tabs: readonly {
    readonly id: TransactionDetailTab;
    readonly label: string;
    readonly count?: number;
    readonly icon: React.ComponentType<{ className?: string; 'aria-hidden'?: boolean }>;
  }[] = useMemo(
    () => [
      { id: 'summary', label: 'Summary', icon: FileText },
      { id: 'raw_edi', label: 'Raw EDI', icon: FileCode2 },
      {
        id: 'json',
        label: 'JSON',
        count: detail.edi_json.length > 0 ? detail.edi_json.length : undefined,
        icon: FileJson,
      },
      {
        id: 'delivery',
        label: 'Delivery & Receipts',
        count:
          detail.api_gateway.length + (detail.ack_receipts?.length ?? 0) > 0
            ? detail.api_gateway.length + (detail.ack_receipts?.length ?? 0)
            : undefined,
        icon: Send,
      },
      {
        id: 'timeline',
        label: 'Timeline',
        count: visibleTimelineCount > 0 ? visibleTimelineCount : undefined,
        icon: History,
      },
    ],
    [
      detail.edi_json.length,
      detail.api_gateway.length,
      detail.ack_receipts?.length,
      visibleTimelineCount,
    ],
  );

  const tabListRef = useRef<HTMLDivElement | null>(null);
  const tabTriggerRefs = useRef<Record<TransactionDetailTab, HTMLButtonElement | null>>({
    summary: null,
    raw_edi: null,
    json: null,
    delivery: null,
    timeline: null,
  });
  const [indicator, setIndicator] = useState<UnderlineIndicator>({
    left: 0,
    width: 0,
    ready: false,
  });

  const measureIndicator = useCallback(() => {
    const activeEl = tabTriggerRefs.current[activeTab];
    if (!activeEl) return;
    setIndicator({
      left: activeEl.offsetLeft,
      width: activeEl.offsetWidth,
      ready: true,
    });
  }, [activeTab]);

  useLayoutEffect(() => {
    measureIndicator();
  }, [measureIndicator, detail.edi_json.length, detail.api_gateway.length, visibleTimelineCount]);

  useEffect(() => {
    const listEl = tabListRef.current;
    if (!listEl || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => measureIndicator());
    observer.observe(listEl);
    return () => observer.disconnect();
  }, [measureIndicator]);

  const headerSubtitle = [
    direction === 'OUTBOUND' ? 'Outbound' : 'Inbound',
    msg?.connection_type && msg.connection_type !== 'UNKNOWN' ? msg.connection_type : null,
    msg?.format_standard ? msg.format_standard.toUpperCase() : null,
    partnerName,
    msg?.created_at || primaryJson?.created_at
      ? formatUtcTimestamp(msg?.created_at ?? primaryJson?.created_at)
      : null,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <div className="flex flex-col gap-6 pb-12">
      <PageHeader
        title={headerTitle}
        description={headerSubtitle}
        backButton={onBack ? { label: 'Transactions', onClick: onBack } : undefined}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <TransactionStatusBadge status={overallStatus} replayCount={replayCount} />

            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-8 gap-1.5 text-xs"
                  disabled={replayMutation.isPending}
                >
                  <RotateCw aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Replay</span>
                  <ChevronDown aria-hidden="true" className="h-3 w-3 opacity-60" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {recommendedCheckpoint === 'DELIVERY' ? (
                  <>
                    <DropdownMenuItem onSelect={() => triggerReplay('DELIVERY')}>
                      <Send aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                      Replay Delivery Only{failureInfo ? ' (Recommended)' : ''}
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => triggerReplay('TRANSFORM')}>
                      <RotateCw aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                      Replay from Transform
                    </DropdownMenuItem>
                  </>
                ) : (
                  <>
                    <DropdownMenuItem onSelect={() => triggerReplay('TRANSFORM')}>
                      <RotateCw aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                      Replay from Transform (Recommended)
                    </DropdownMenuItem>
                    <DropdownMenuItem onSelect={() => triggerReplay('DELIVERY')}>
                      <Send aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                      Replay Delivery Only
                    </DropdownMenuItem>
                  </>
                )}
              </DropdownMenuContent>
            </DropdownMenu>

            {editableArtifact ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={modifyAndReplay.isPending}
                className="h-8 gap-1.5 text-xs"
                onClick={handleOpenEditAndReplay}
              >
                <Pencil aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Edit & Replay</span>
              </Button>
            ) : null}
          </div>
        }
      />

      {/* Actionable Failure Banner */}
      {failureInfo ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-xs text-destructive"
        >
          <div className="flex min-w-0 items-start gap-2.5">
            <AlertCircle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
            <div className="min-w-0 space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <strong className="font-semibold">Failed at {failureInfo.stageLabel}</strong>
                {failureInfo.errorCode ? (
                  <span className="rounded border border-destructive/30 bg-background/80 px-1.5 py-0.5 font-mono text-[10px] font-medium">
                    {failureInfo.errorCode}
                  </span>
                ) : null}
              </div>
              <p className="break-words text-destructive/90">{failureInfo.message}</p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={replayMutation.isPending}
              className="h-7 border-destructive/30 bg-background px-2.5 text-xs text-foreground hover:bg-muted"
              onClick={() => triggerReplay(failureInfo.recommendedCheckpoint)}
            >
              <RotateCw aria-hidden="true" className="mr-1.5 h-3 w-3" />
              Replay {failureInfo.recommendedCheckpoint === 'DELIVERY' ? 'Delivery' : 'Transform'}
            </Button>
            {editableArtifact ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={modifyAndReplay.isPending}
                className="h-7 border-destructive/30 bg-background px-2.5 text-xs text-foreground hover:bg-muted"
                onClick={handleOpenEditAndReplay}
              >
                <Pencil aria-hidden="true" className="mr-1.5 h-3 w-3" />
                Edit & Replay
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Compact Operational Identity Strip */}
      <div className="grid grid-cols-2 gap-x-6 gap-y-3 rounded-lg border border-border bg-card px-4 py-3.5 text-xs sm:grid-cols-3 lg:grid-cols-7">
        <div className="min-w-0">
          <p className="text-[11px] font-medium text-muted-foreground">Trading Partner</p>
          {partnerName && partnerId && onSelectPartner ? (
            <button
              type="button"
              onClick={() => onSelectPartner(partnerId)}
              className="mt-0.5 block max-w-full truncate text-left font-medium text-foreground underline-offset-2 hover:underline"
              title={partnerName}
            >
              {partnerName}
            </button>
          ) : (
            <p className="mt-0.5 truncate font-medium text-foreground">
              {partnerName ?? 'Unassigned'}
            </p>
          )}
        </div>

        <div className="min-w-0">
          <p className="text-[11px] font-medium text-muted-foreground">Account</p>
          <p
            className="mt-0.5 truncate font-medium text-foreground"
            title={accountLabel ?? undefined}
          >
            {accountLabel ?? '—'}
          </p>
          {primaryJson?.account_name && primaryJson?.account_id ? (
            <p className="truncate font-mono text-[10px] text-muted-foreground">
              {primaryJson.account_id}
            </p>
          ) : null}
        </div>

        <div className="min-w-0">
          <p className="text-[11px] font-medium text-muted-foreground">ISA / GS Pair</p>
          <p
            className="mt-0.5 truncate font-mono text-foreground"
            title={
              msg?.sender_id || msg?.receiver_id
                ? `${msg?.sender_id ?? '—'} → ${msg?.receiver_id ?? '—'}`
                : undefined
            }
          >
            {msg?.sender_id || msg?.receiver_id
              ? `${msg?.sender_id ?? '—'} → ${msg?.receiver_id ?? '—'}`
              : '—'}
          </p>
          {msg?.gs_sender_id || msg?.gs_receiver_id ? (
            <p className="truncate font-mono text-[10px] text-muted-foreground">
              GS: {msg.gs_sender_id ?? '—'} → {msg.gs_receiver_id ?? '—'}
            </p>
          ) : null}
        </div>

        <div className="min-w-0">
          <p className="text-[11px] font-medium text-muted-foreground">Control #</p>
          <p
            className="mt-0.5 truncate font-mono text-foreground"
            title={msg?.interchange_control_no ?? undefined}
          >
            {msg?.interchange_control_no ?? '—'}
          </p>
          {msg?.envelope_version ? (
            <p className="font-mono text-[10px] text-muted-foreground">
              v{msg.envelope_version}
              {msg.usage_indicator ? ` · ${msg.usage_indicator}` : ''}
            </p>
          ) : null}
        </div>

        <div className="min-w-0">
          <p className="text-[11px] font-medium text-muted-foreground">Processing Time</p>
          <p
            className="mt-0.5 truncate font-mono font-medium text-foreground tabular-nums"
            title={
              detail.processing_time_ms !== null && detail.processing_time_ms !== undefined
                ? `End-to-end processing time: ${detail.processing_time_ms} ms`
                : undefined
            }
          >
            {processingTimeLabel}
          </p>
          {detail.stage_timings?.transform_duration_ms != null ||
          detail.stage_timings?.delivery_duration_ms != null ? (
            <p className="truncate font-mono text-[10px] text-muted-foreground tabular-nums">
              {[
                detail.stage_timings.transform_duration_ms != null
                  ? `T ${formatDurationMs(detail.stage_timings.transform_duration_ms)}`
                  : null,
                detail.stage_timings.delivery_duration_ms != null
                  ? `D ${formatDurationMs(detail.stage_timings.delivery_duration_ms)}`
                  : null,
              ]
                .filter(Boolean)
                .join(' · ')}
            </p>
          ) : null}
        </div>

        <div className="min-w-0">
          <p className="text-[11px] font-medium text-muted-foreground">Receipt</p>
          <p
            className="mt-0.5 truncate font-mono font-medium text-foreground"
            title={receiptSummary}
          >
            {receiptSummary}
          </p>
        </div>

        <div className="min-w-0">
          <p className="text-[11px] font-medium text-muted-foreground">Trace ID</p>
          <div className="mt-0.5 max-w-full">
            <CopyableIdPill value={traceId} truncateLength={22} />
          </div>
        </div>
      </div>

      {/* Horizontal 4-Stage Pipeline Stepper */}
      <div className="grid grid-cols-2 gap-2.5 lg:grid-cols-4">
        {stages.map((stage: DetailPipelineStage, index: number) => {
          const isFailed = stage.state === 'FAILED';
          const isActiveTarget = activeTab === stage.targetTab;
          return (
            <button
              key={stage.id}
              type="button"
              onClick={() => {
                setIsEditingArtifact(false);
                setActiveTab(stage.targetTab);
              }}
              className={`group flex flex-col justify-between gap-2 rounded-lg border px-3.5 py-3 text-left transition-colors ${
                isFailed
                  ? 'border-destructive/40 bg-destructive/5 hover:bg-destructive/10'
                  : isActiveTarget
                    ? 'border-foreground/30 bg-muted/40'
                    : 'border-border bg-card hover:bg-muted/30'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <StageStateIcon state={stage.state} />
                  <span className="text-xs font-semibold text-foreground">
                    {index + 1}. {stage.label}
                  </span>
                </div>
                <div className="flex items-center gap-1.5 font-mono text-[10px] text-muted-foreground tabular-nums">
                  {stage.durationMs !== null && stage.durationMs !== undefined ? (
                    <span className="rounded bg-muted px-1.5 py-0.5 text-foreground/80">
                      {formatDurationMs(stage.durationMs)}
                    </span>
                  ) : null}
                  {stage.timestamp ? (
                    <span title={formatUtcTimestamp(stage.timestamp)}>
                      {formatRelativeTime(stage.timestamp)}
                    </span>
                  ) : null}
                </div>
              </div>
              <p className="truncate text-[11px] text-muted-foreground" title={stage.subtitle}>
                {stage.subtitle}
              </p>
            </button>
          );
        })}
      </div>

      {/* Animated Underline Artifact Tabs */}
      <nav
        ref={tabListRef}
        aria-label="Transaction artifacts"
        className="relative flex w-full items-center justify-start gap-7 overflow-x-auto border-b border-border"
      >
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              ref={(el) => {
                tabTriggerRefs.current[tab.id] = el;
              }}
              type="button"
              aria-current={isActive ? 'page' : undefined}
              onClick={() => {
                setIsEditingArtifact(false);
                setActiveTab(tab.id);
              }}
              className={`relative flex shrink-0 items-center gap-2 px-0.5 pt-1 pb-3 text-sm font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                isActive ? 'text-foreground' : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <Icon aria-hidden={true} className="h-4 w-4" />
              <span>{tab.label}</span>
              {tab.count !== undefined ? (
                <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                  {tab.count}
                </span>
              ) : null}
            </button>
          );
        })}

        <span
          aria-hidden="true"
          style={{
            transform: `translateX(${indicator.left}px)`,
            width: `${indicator.width}px`,
          }}
          className={`pointer-events-none absolute -bottom-px left-0 h-0.5 rounded-full bg-foreground transition-[transform,width] duration-200 ease-out motion-reduce:transition-none ${
            indicator.ready ? 'opacity-100' : 'opacity-0'
          }`}
        />
      </nav>

      <div>
        {activeTab === 'summary' ? (
          <SummaryArtifactTab
            detail={detail}
            selectedDocIndex={selectedDocIndex}
            onSelectDocIndex={setSelectedDocIndex}
            onSwitchTab={setActiveTab}
          />
        ) : null}

        {activeTab === 'raw_edi' ? (
          <RawEdiArtifactTab
            key={`raw-edi-${traceId}-${editSession}`}
            detail={detail}
            traceId={traceId}
            isEditing={isEditingArtifact}
            onStartEdit={startEditingArtifact}
            onCancelEdit={() => setIsEditingArtifact(false)}
            onSubmitModified={handleSubmitModified}
            isSubmitting={modifyAndReplay.isPending}
          />
        ) : null}

        {activeTab === 'json' ? (
          <JsonArtifactTab
            key={`json-${traceId}-${selectedDocIndex}-${editSession}`}
            detail={detail}
            traceId={traceId}
            selectedDocIndex={selectedDocIndex}
            onSelectDocIndex={setSelectedDocIndex}
            isEditing={isEditingArtifact}
            onStartEdit={startEditingArtifact}
            onCancelEdit={() => setIsEditingArtifact(false)}
            onSubmitModified={handleSubmitModified}
            isSubmitting={modifyAndReplay.isPending}
          />
        ) : null}

        {activeTab === 'delivery' ? (
          <DeliveryReceiptsArtifactTab detail={detail} onTraceClick={onTraceClick} />
        ) : null}

        {activeTab === 'timeline' ? (
          <TransactionTimelinePanel
            traceId={traceId}
            overallStatus={overallStatus}
            summary={lineageSummary}
            fallbackEvents={detail.trace_events ?? []}
            processingTimeMs={detail.processing_time_ms ?? null}
          />
        ) : null}
      </div>
    </div>
  );
}
