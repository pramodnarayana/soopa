import { useClipboardCopy } from '@soopa/ui';
import { Button } from '@soopa/ui/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@soopa/ui/components/ui/dropdown-menu';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@soopa/ui/components/ui/tabs';
import {
  AlertCircle,
  Check,
  ChevronDown,
  Clock,
  Copy,
  FileCode2,
  FileJson,
  FileText,
  History,
  Pencil,
  RotateCw,
  Send,
  X,
} from 'lucide-react';
import type React from 'react';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  useModifyAndReplayMutation,
  useReplayTransactionMutation,
  useTransactionDetailQuery,
  useTransactionLineageQuery,
} from '../api/transactionsApi';
import type {
  ModifyPayloadFormat,
  ReplayCheckpoint,
  TransactionDetailResponse,
  TransactionStageState,
} from '../types';
import {
  type DetailPipelineStage,
  deriveDetailPipelineStages,
  filterVisibleTimelineEvents,
  formatDurationMs,
  formatUtcTimestamp,
  getDetailDirection,
  getDetailFailureInfo,
  getDetailHeaderTitle,
  getDetailOverallStatus,
  getEditableArtifact,
  type LineageSummary,
  resolveSlotEditTargetTab,
  summarizeLineageAttempts,
  type TransactionDetailTab,
} from '../utils/transactionFormatters';
import {
  DeliveryReceiptsArtifactTab,
  DocumentArtifactTab,
  JsonArtifactTab,
  RawEdiArtifactTab,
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

function resolveStepConnectorClass(
  fromState: TransactionStageState,
  toState: TransactionStageState,
): string {
  if (fromState === 'COMPLETED' && toState === 'COMPLETED') {
    return 'bg-emerald-600 dark:bg-emerald-500';
  }
  if (fromState === 'COMPLETED' && toState === 'FAILED') {
    return 'bg-destructive';
  }
  if (fromState === 'COMPLETED' && toState === 'PENDING') {
    return 'bg-emerald-600/50';
  }
  return 'bg-border';
}

function StepNodeCircle({
  state,
  stepNumber,
  isActiveTarget,
}: {
  readonly state: TransactionStageState;
  readonly stepNumber: number;
  readonly isActiveTarget: boolean;
}) {
  const activeRingClass = isActiveTarget
    ? 'ring-2 ring-foreground/25 ring-offset-2 ring-offset-background'
    : '';
  switch (state) {
    case 'COMPLETED':
      return (
        <span
          className={`flex h-7 w-7 items-center justify-center rounded-full bg-emerald-700 text-white shadow-xs transition-transform group-hover:scale-105 ${activeRingClass}`}
        >
          <Check aria-hidden="true" className="h-3.5 w-3.5 stroke-[2.5]" />
        </span>
      );
    case 'FAILED':
      return (
        <span
          className={`flex h-7 w-7 items-center justify-center rounded-full bg-destructive text-destructive-foreground shadow-xs transition-transform group-hover:scale-105 ${activeRingClass}`}
        >
          <X aria-hidden="true" className="h-3.5 w-3.5 stroke-[2.5]" />
        </span>
      );
    case 'PENDING':
      return (
        <span
          className={`flex h-7 w-7 items-center justify-center rounded-full border-2 border-[var(--status-warning-fg)] bg-background text-[var(--status-warning-fg)] transition-transform group-hover:scale-105 ${activeRingClass}`}
        >
          <Clock aria-hidden="true" className="h-3.5 w-3.5" />
        </span>
      );
    case 'SKIPPED':
      return (
        <span
          className={`flex h-7 w-7 items-center justify-center rounded-full border border-border bg-background text-[11px] font-medium text-muted-foreground transition-transform group-hover:scale-105 ${activeRingClass}`}
        >
          {stepNumber}
        </span>
      );
  }
}

function PipelineProgressStepper({
  stages,
  activeTab,
  onSelectStage,
}: {
  readonly stages: readonly DetailPipelineStage[];
  readonly activeTab: TransactionDetailTab;
  readonly onSelectStage: (targetTab: TransactionDetailTab) => void;
}) {
  return (
    <ol
      aria-label="Processing pipeline"
      className="grid grid-cols-2 gap-y-4 pt-1 sm:grid-cols-4 sm:gap-y-0"
    >
      {stages.map((stage, index) => {
        const prevStage = index > 0 ? stages[index - 1] : undefined;
        const nextStage = index < stages.length - 1 ? stages[index + 1] : undefined;
        const isActiveTarget = activeTab === stage.targetTab;
        const accessibleLabel = `Step ${index + 1}: ${stage.label} (${stage.state.toLowerCase()}) — ${stage.subtitle}`;
        const tooltip = [
          stage.label,
          stage.subtitle,
          stage.durationMs !== null && stage.durationMs !== undefined
            ? formatDurationMs(stage.durationMs)
            : null,
          stage.timestamp ? formatUtcTimestamp(stage.timestamp) : null,
        ]
          .filter(Boolean)
          .join(' · ');

        const labelClass =
          stage.state === 'FAILED'
            ? 'font-semibold text-destructive'
            : stage.state === 'COMPLETED'
              ? 'font-medium text-foreground'
              : stage.state === 'PENDING'
                ? 'font-medium text-[var(--status-warning-fg)]'
                : 'text-muted-foreground';

        return (
          <li key={stage.id} className="relative flex min-w-0 flex-col items-center">
            {prevStage ? (
              <div
                aria-hidden="true"
                className={`absolute top-3.5 right-1/2 left-0 hidden h-0.5 sm:block ${resolveStepConnectorClass(prevStage.state, stage.state)}`}
              />
            ) : null}
            {nextStage ? (
              <div
                aria-hidden="true"
                className={`absolute top-3.5 right-0 left-1/2 hidden h-0.5 sm:block ${resolveStepConnectorClass(stage.state, nextStage.state)}`}
              />
            ) : null}

            <button
              type="button"
              title={tooltip}
              aria-label={accessibleLabel}
              aria-pressed={isActiveTarget}
              aria-current={
                stage.state === 'PENDING' || stage.state === 'FAILED' ? 'step' : undefined
              }
              onClick={() => onSelectStage(stage.targetTab)}
              className="group relative z-10 flex max-w-full flex-col items-center gap-1.5 rounded-md px-1.5 pt-0 pb-0.5 text-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:px-2"
            >
              <StepNodeCircle
                state={stage.state}
                stepNumber={index + 1}
                isActiveTarget={isActiveTarget}
              />
              <span
                className={`max-w-full truncate text-[11px] transition-colors group-hover:text-foreground sm:text-xs ${labelClass}`}
              >
                {stage.label}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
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
          <Skeleton className="h-5 w-24 rounded-sm" />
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
  const { copied: traceCopied, copyText: copyTraceId } = useClipboardCopy(1_600);

  const [activeTab, setActiveTab] = useState<TransactionDetailTab>(() =>
    detail.edi_json.length > 0 || detail.business_json.length > 0 ? 'document' : 'raw_edi',
  );
  const docIndices = useMemo(() => {
    const indexSet = new Set<number>();
    detail.edi_json.forEach((doc, idx) => indexSet.add(doc.doc_index ?? idx));
    detail.business_json.forEach((doc, idx) => indexSet.add(doc.doc_index ?? idx));
    return Array.from(indexSet).sort((a, b) => a - b);
  }, [detail.edi_json, detail.business_json]);

  const [selectedDocIndex, setSelectedDocIndex] = useState(() => docIndices[0] ?? 0);
  const [isEditingArtifact, setIsEditingArtifact] = useState(false);
  const [editSession, setEditSession] = useState(0);

  const direction = useMemo(() => getDetailDirection(detail), [detail]);
  const overallStatus = useMemo(() => getDetailOverallStatus(detail), [detail]);
  const stages = useMemo(() => deriveDetailPipelineStages(detail), [detail]);
  const failureInfo = useMemo(() => getDetailFailureInfo(detail), [detail]);
  const headerTitle = useMemo(() => getDetailHeaderTitle(detail, traceId), [detail, traceId]);
  const editableArtifact = useMemo(() => getEditableArtifact(detail), [detail]);

  const msg = detail.edi_message;
  const primaryJson = detail.edi_json[0] ?? detail.business_json[0] ?? null;
  const businessDocCount = detail.business_json.length;
  const ediJsonDocCount = detail.edi_json.length;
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

  const timestampRaw = msg?.created_at ?? primaryJson?.created_at ?? null;
  const timestampLabel = timestampRaw ? formatUtcTimestamp(timestampRaw) : '—';
  const timestampTooltip = [
    timestampLabel !== '—' ? timestampLabel : null,
    detail.processing_time_ms !== null && detail.processing_time_ms !== undefined
      ? `Duration: ${formatDurationMs(detail.processing_time_ms)}`
      : null,
  ]
    .filter(Boolean)
    .join(' · ');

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
    const targetTab = resolveSlotEditTargetTab(detail, selectedDocIndex, activeTab);
    if (!editableArtifact || !targetTab) return;
    if (activeTab !== targetTab) {
      setActiveTab(targetTab);
    }
    startEditingArtifact();
  };

  const handleSubmitModified = (
    modifiedPayload: string,
    payloadFormat: ModifyPayloadFormat = 'RAW_EDI',
    docIndex = 0,
  ) => {
    modifyAndReplay.mutate(
      { traceId, modifiedPayload, payloadFormat, docIndex },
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
      { id: 'document', label: 'Document', icon: FileText },
      {
        id: 'business_json',
        label: 'Business JSON',
        count: businessDocCount > 0 ? businessDocCount : undefined,
        icon: FileJson,
      },
      {
        id: 'edi_json',
        label: 'EDI JSON',
        count: ediJsonDocCount > 0 ? ediJsonDocCount : undefined,
        icon: FileJson,
      },
      { id: 'raw_edi', label: 'Raw EDI', icon: FileCode2 },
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
        label: 'Audit Log',
        count: visibleTimelineCount > 0 ? visibleTimelineCount : undefined,
        icon: History,
      },
    ],
    [
      businessDocCount,
      ediJsonDocCount,
      detail.api_gateway.length,
      detail.ack_receipts?.length,
      visibleTimelineCount,
    ],
  );

  const tabListRef = useRef<HTMLDivElement | null>(null);
  const tabTriggerRefs = useRef<Record<TransactionDetailTab, HTMLButtonElement | null>>({
    document: null,
    business_json: null,
    edi_json: null,
    raw_edi: null,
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
  }, [
    measureIndicator,
    businessDocCount,
    ediJsonDocCount,
    detail.api_gateway.length,
    detail.ack_receipts?.length,
    visibleTimelineCount,
  ]);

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
            <Button
              type="button"
              variant="ghost"
              size="sm"
              title={traceId}
              onClick={() => void copyTraceId(traceId)}
              aria-label={traceCopied ? `Copied ${traceId}` : `Copy trace ID ${traceId}`}
              className="h-8 gap-1.5 px-2.5 text-xs text-muted-foreground hover:text-foreground"
            >
              {traceCopied ? (
                <Check aria-hidden="true" className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]" />
              ) : (
                <Copy aria-hidden="true" className="h-3.5 w-3.5" />
              )}
              <span>{traceCopied ? 'Copied' : 'Copy Trace ID'}</span>
            </Button>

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

      {/* Horizontal Pipeline Stepper */}
      <PipelineProgressStepper
        stages={stages}
        activeTab={activeTab}
        onSelectStage={(targetTab) => {
          setIsEditingArtifact(false);
          setActiveTab(targetTab);
        }}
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

      {/* Operational Identity Strip */}
      <div className="grid grid-cols-2 gap-x-6 gap-y-3 rounded-lg border border-border bg-card px-4 py-3 text-xs lg:grid-cols-4">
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
            title={
              primaryJson?.account_name && primaryJson?.account_id
                ? `${primaryJson.account_name} (${primaryJson.account_id})`
                : (accountLabel ?? undefined)
            }
          >
            {accountLabel ?? '—'}
          </p>
        </div>

        <div className="min-w-0">
          <p className="text-[11px] font-medium text-muted-foreground">
            {direction === 'OUTBOUND' ? 'Sent' : 'Received'}
          </p>
          <p
            className="mt-0.5 truncate font-mono font-medium text-foreground tabular-nums"
            title={timestampTooltip || undefined}
          >
            {timestampLabel}
          </p>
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
      </div>

      {/* Radix Artifact Tabs with Animated Underline */}
      <Tabs
        value={activeTab}
        onValueChange={(nextTab) => {
          setIsEditingArtifact(false);
          setActiveTab(nextTab as TransactionDetailTab);
        }}
      >
        <TabsList
          ref={tabListRef}
          aria-label="Transaction artifacts"
          className="relative flex h-auto w-full items-center justify-start gap-7 overflow-x-auto rounded-none border-b border-border bg-transparent p-0"
        >
          {tabs.map((tab) => {
            const Icon = tab.icon;
            return (
              <TabsTrigger
                key={tab.id}
                ref={(el) => {
                  tabTriggerRefs.current[tab.id] = el;
                }}
                value={tab.id}
                className="relative flex shrink-0 items-center gap-2 rounded-none bg-transparent px-0.5 pt-1 pb-3 text-sm font-medium text-muted-foreground shadow-none transition-colors duration-150 hover:text-foreground data-[state=active]:bg-transparent data-[state=active]:text-foreground data-[state=active]:shadow-none"
              >
                <Icon aria-hidden={true} className="h-4 w-4" />
                <span>{tab.label}</span>
                {tab.count !== undefined ? (
                  <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                    {tab.count}
                  </span>
                ) : null}
              </TabsTrigger>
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
        </TabsList>

        <TabsContent value="document" className="mt-4">
          <DocumentArtifactTab detail={detail} onSwitchTab={setActiveTab} />
        </TabsContent>

        <TabsContent value="business_json" className="mt-4">
          <JsonArtifactTab
            key={`business-json-${traceId}`}
            detail={detail}
            traceId={traceId}
            format="BUSINESS_JSON"
            selectedDocIndex={selectedDocIndex}
            onSelectDocIndex={setSelectedDocIndex}
            editSession={editSession}
            isEditing={isEditingArtifact}
            onStartEdit={startEditingArtifact}
            onCancelEdit={() => setIsEditingArtifact(false)}
            onSubmitModified={handleSubmitModified}
            isSubmitting={modifyAndReplay.isPending}
          />
        </TabsContent>

        <TabsContent value="edi_json" className="mt-4">
          <JsonArtifactTab
            key={`edi-json-${traceId}`}
            detail={detail}
            traceId={traceId}
            format="EDI_JSON"
            selectedDocIndex={selectedDocIndex}
            onSelectDocIndex={setSelectedDocIndex}
            editSession={editSession}
            isEditing={isEditingArtifact}
            onStartEdit={startEditingArtifact}
            onCancelEdit={() => setIsEditingArtifact(false)}
            onSubmitModified={handleSubmitModified}
            isSubmitting={modifyAndReplay.isPending}
          />
        </TabsContent>

        <TabsContent value="raw_edi" className="mt-4">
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
        </TabsContent>

        <TabsContent value="delivery" className="mt-4">
          <DeliveryReceiptsArtifactTab detail={detail} onTraceClick={onTraceClick} />
        </TabsContent>

        <TabsContent value="timeline" className="mt-4">
          <TransactionTimelinePanel
            traceId={traceId}
            overallStatus={overallStatus}
            summary={lineageSummary}
            fallbackEvents={detail.trace_events ?? []}
            processingTimeMs={detail.processing_time_ms ?? null}
          />
        </TabsContent>
      </Tabs>
    </div>
  );
}
