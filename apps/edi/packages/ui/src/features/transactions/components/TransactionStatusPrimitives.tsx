import {
  ReplayBadge,
  StatusBadge,
  StatusTone,
  type StatusToneValue,
  useClipboardCopy,
} from '@soopa/ui';
import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import {
  AlertCircle,
  ArrowDownLeft,
  ArrowUpRight,
  Check,
  CheckCircle2,
  Clock,
  Copy,
} from 'lucide-react';
import { OVERALL_STATUS_LABELS } from '../constants';
import type { TransactionOverallStatus, TransactionStageState, TransactionSummary } from '../types';
import {
  formatDurationMs,
  formatRelativeTime,
  formatUtcTimestamp,
  getTransactionDocLabel,
} from '../utils/transactionFormatters';

export const STATUS_BADGE_CLASSES: Readonly<Record<TransactionOverallStatus, string>> = {
  DELIVERED:
    'border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] text-[var(--status-healthy-fg)]',
  COMPLETED:
    'border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] text-[var(--status-healthy-fg)]',
  FAILED:
    'border-[var(--status-critical-border)] bg-[var(--status-critical-bg)] text-[var(--status-critical-fg)]',
  IN_PROGRESS:
    'border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)]',
};

export const STATUS_DOT_CLASSES: Readonly<Record<TransactionOverallStatus, string>> = {
  DELIVERED: 'bg-[var(--status-healthy-fg)]',
  COMPLETED: 'bg-[var(--status-healthy-fg)]',
  FAILED: 'bg-[var(--status-critical-fg)]',
  IN_PROGRESS: 'bg-[var(--status-warning-fg)]',
};

export const STATUS_ICON_CLASSES: Readonly<Record<TransactionOverallStatus, string>> = {
  DELIVERED: 'text-[var(--status-healthy-fg)]',
  COMPLETED: 'text-[var(--status-healthy-fg)]',
  FAILED: 'text-[var(--status-critical-fg)]',
  IN_PROGRESS: 'text-[var(--status-warning-fg)]',
};

export function OverallStatusIcon({
  status,
  className = 'h-4 w-4 shrink-0',
}: {
  readonly status: TransactionOverallStatus;
  readonly className?: string;
}) {
  switch (status) {
    case 'DELIVERED':
    case 'COMPLETED':
      return (
        <CheckCircle2
          aria-hidden="true"
          className={`${className} ${STATUS_ICON_CLASSES[status]}`}
        />
      );
    case 'FAILED':
      return (
        <AlertCircle aria-hidden="true" className={`${className} ${STATUS_ICON_CLASSES.FAILED}`} />
      );
    case 'IN_PROGRESS':
      return (
        <Clock
          aria-hidden="true"
          className={`animate-pulse ${className} ${STATUS_ICON_CLASSES.IN_PROGRESS}`}
        />
      );
  }
}

export const TRANSACTION_STATUS_TONES: Readonly<Record<TransactionOverallStatus, StatusToneValue>> =
  {
    DELIVERED: StatusTone.HEALTHY,
    COMPLETED: StatusTone.HEALTHY,
    FAILED: StatusTone.CRITICAL,
    IN_PROGRESS: StatusTone.WARNING,
  };

export function TransactionStatusBadge({
  status,
  replayCount = 0,
  title,
}: {
  readonly status: TransactionOverallStatus;
  readonly replayCount?: number;
  readonly title?: string;
}) {
  return (
    <div className="inline-flex items-center gap-1.5" title={title}>
      <StatusBadge
        label={OVERALL_STATUS_LABELS[status]}
        tone={TRANSACTION_STATUS_TONES[status]}
        icon={<OverallStatusIcon status={status} className="h-3 w-3 shrink-0" />}
        title={title}
      />
      <ReplayBadge count={replayCount} />
    </div>
  );
}

export function DirectionFlowCell({
  direction,
  connectionType,
}: {
  readonly direction: string;
  readonly connectionType: string | null;
}) {
  const isOutbound = direction.toUpperCase() === 'OUTBOUND';
  const normalizedConn =
    connectionType && connectionType.toUpperCase() !== 'UNKNOWN'
      ? connectionType.toUpperCase()
      : null;

  return (
    <div className="flex items-center gap-1.5 text-xs">
      <span
        className={`inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-md border ${
          isOutbound
            ? 'border-indigo-500/25 bg-indigo-500/10 text-indigo-600 dark:text-indigo-400'
            : 'border-sky-500/25 bg-sky-500/10 text-sky-600 dark:text-sky-400'
        }`}
      >
        {isOutbound ? (
          <ArrowUpRight aria-hidden="true" className="h-3.5 w-3.5" />
        ) : (
          <ArrowDownLeft aria-hidden="true" className="h-3.5 w-3.5" />
        )}
      </span>
      <div className="min-w-0 leading-tight">
        <p className="font-medium text-foreground">{isOutbound ? 'Outbound' : 'Inbound'}</p>
        {normalizedConn ? (
          <p className="font-mono text-[11px] text-muted-foreground">
            {isOutbound ? `API → ${normalizedConn}` : normalizedConn}
          </p>
        ) : (
          <p className="font-mono text-[11px] text-muted-foreground">
            {isOutbound ? 'API' : 'EDI'}
          </p>
        )}
      </div>
    </div>
  );
}

const STAGE_DOT_CLASS: Readonly<Record<TransactionStageState, string>> = {
  COMPLETED: 'bg-emerald-500 ring-emerald-500/20',
  FAILED: 'bg-destructive ring-destructive/20',
  PENDING: 'bg-amber-500 ring-amber-500/20',
  SKIPPED: 'bg-muted-foreground/25 ring-transparent',
};

const STAGE_LINE_CLASS: Readonly<Record<TransactionStageState, string>> = {
  COMPLETED: 'bg-emerald-500/50',
  FAILED: 'bg-destructive/40',
  PENDING: 'bg-border',
  SKIPPED: 'bg-border/60',
};

function formatStageTooltipLabel(state: TransactionStageState): string {
  switch (state) {
    case 'COMPLETED':
      return 'Completed';
    case 'FAILED':
      return 'Failed';
    case 'PENDING':
      return 'In Progress';
    case 'SKIPPED':
      return 'Skipped';
  }
}

export function MiniPipelineProgress({
  ingest,
  transform,
  delivery,
}: {
  readonly ingest: TransactionStageState;
  readonly transform: TransactionStageState;
  readonly delivery: TransactionStageState;
}) {
  const tooltip = `Ingest: ${formatStageTooltipLabel(ingest)} · Transform: ${formatStageTooltipLabel(
    transform,
  )} · Delivery: ${formatStageTooltipLabel(delivery)}`;

  return (
    <div className="inline-flex items-center gap-1" title={tooltip} aria-label={tooltip}>
      <span className={`h-2 w-2 rounded-full ring-2 ${STAGE_DOT_CLASS[ingest]}`} />
      <span className={`h-0.5 w-3.5 rounded-full ${STAGE_LINE_CLASS[transform]}`} />
      <span className={`h-2 w-2 rounded-full ring-2 ${STAGE_DOT_CLASS[transform]}`} />
      <span className={`h-0.5 w-3.5 rounded-full ${STAGE_LINE_CLASS[delivery]}`} />
      <span className={`h-2 w-2 rounded-full ring-2 ${STAGE_DOT_CLASS[delivery]}`} />
    </div>
  );
}

export function CopyTraceIdButton({ traceId }: { readonly traceId: string }) {
  const { copied, copyText } = useClipboardCopy(1_500);

  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      title={copied ? `Copied ${traceId}` : `Copy trace ID (${traceId})`}
      aria-label={copied ? `Copied trace ID ${traceId}` : `Copy trace ID ${traceId}`}
      className="h-6 w-6 text-muted-foreground opacity-0 transition-opacity hover:text-foreground focus-visible:opacity-100 group-hover:opacity-100"
      onClick={(e) => {
        e.stopPropagation();
        void copyText(traceId);
      }}
    >
      {copied ? (
        <Check aria-hidden="true" className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]" />
      ) : (
        <Copy aria-hidden="true" className="h-3.5 w-3.5" />
      )}
    </Button>
  );
}

export function TransactionDocumentCell({ tx }: { readonly tx: TransactionSummary }) {
  const docLabel = getTransactionDocLabel(tx.transaction_type);
  const standardLabel = tx.format_standard ? tx.format_standard.toUpperCase() : null;
  const fileLabel = tx.file_name?.trim() || null;
  const primaryTitle = tx.business_reference ?? fileLabel ?? docLabel ?? 'EDI Transmission';
  const subtitleParts = [
    docLabel && primaryTitle !== docLabel ? docLabel : null,
    standardLabel,
  ].filter((part): part is string => Boolean(part));
  const subtitle = subtitleParts.join(' · ');

  return (
    <div className="flex min-w-0 items-center gap-2.5">
      <span
        className="inline-flex h-6 min-w-[2.5rem] shrink-0 items-center justify-center rounded-md border border-indigo-500/25 bg-indigo-500/10 px-1.5 font-mono text-xs font-semibold text-indigo-700 dark:text-indigo-300"
        title={docLabel ?? undefined}
      >
        {tx.transaction_type ?? 'EDI'}
      </span>
      <div className="min-w-0">
        <div className="flex items-center gap-1.5">
          <p className="truncate font-medium text-foreground" title={primaryTitle}>
            {primaryTitle}
          </p>
          {tx.document_count > 1 ? (
            <Badge
              variant="secondary"
              className="h-4 shrink-0 px-1.5 font-mono text-[10px] font-medium"
            >
              {tx.document_count} docs
            </Badge>
          ) : null}
        </div>
        {subtitle ? (
          <p className="truncate text-[11px] text-muted-foreground" title={subtitle}>
            {subtitle}
          </p>
        ) : null}
      </div>
    </div>
  );
}

export function TransactionPartnerCell({ tx }: { readonly tx: TransactionSummary }) {
  const partnerDisplay = tx.trading_partner_name ?? 'Unassigned Partner';
  const accountSub = tx.account_name ?? tx.account_id ?? null;

  return (
    <div className="min-w-0">
      <p className="truncate font-medium text-foreground" title={partnerDisplay}>
        {partnerDisplay}
      </p>
      {accountSub ? (
        <p className="truncate text-xs text-muted-foreground" title={accountSub}>
          {accountSub}
        </p>
      ) : null}
    </div>
  );
}

export function TransactionStatusCell({ tx }: { readonly tx: TransactionSummary }) {
  const errorHint =
    tx.overall_status === 'FAILED' ? (tx.status_message ?? tx.error_code ?? undefined) : undefined;
  const failureDetail =
    tx.overall_status === 'FAILED'
      ? (tx.error_code ??
        tx.status_message ??
        (tx.failed_stage ? `${tx.failed_stage} failed` : null))
      : null;

  return (
    <div className="min-w-0 space-y-0.5">
      <TransactionStatusBadge
        status={tx.overall_status}
        replayCount={tx.replay_count}
        title={errorHint}
      />
      {failureDetail ? (
        <p
          className="max-w-[180px] truncate font-mono text-[10px] text-destructive/80"
          title={tx.status_message ?? failureDetail}
        >
          {failureDetail}
        </p>
      ) : null}
    </div>
  );
}

export function TransactionTimeCell({
  iso,
  processingTimeMs,
  overallStatus,
}: {
  readonly iso: string;
  readonly processingTimeMs?: number | null;
  readonly overallStatus?: TransactionOverallStatus;
}) {
  const durationLabel = formatDurationMs(processingTimeMs, {
    isInProgress: overallStatus === 'IN_PROGRESS',
  });

  return (
    <div className="flex flex-col items-end gap-0.5">
      <span
        className="whitespace-nowrap font-mono text-xs text-muted-foreground tabular-nums"
        title={formatUtcTimestamp(iso)}
      >
        {formatRelativeTime(iso)}
      </span>
      {durationLabel ? (
        <span
          className="whitespace-nowrap font-mono text-[11px] text-muted-foreground/80 tabular-nums"
          title={
            processingTimeMs !== null && processingTimeMs !== undefined
              ? `End-to-end processing time: ${processingTimeMs} ms`
              : 'Processing in progress'
          }
        >
          {durationLabel}
        </span>
      ) : null}
    </div>
  );
}
