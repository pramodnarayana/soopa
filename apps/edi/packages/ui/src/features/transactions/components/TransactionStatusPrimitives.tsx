import { Badge } from '@soopa/ui/components/ui/badge';
import {
  AlertCircle,
  ArrowDownLeft,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  RotateCw,
} from 'lucide-react';
import { OVERALL_STATUS_LABELS } from '../constants';
import type { TransactionOverallStatus, TransactionStageState, TransactionSummary } from '../types';
import {
  formatRelativeTime,
  formatUtcTimestamp,
  getTransactionDocLabel,
} from '../utils/transactionFormatters';

const STATUS_BADGE_CLASSES: Readonly<Record<TransactionOverallStatus, string>> = {
  DELIVERED:
    'border-[var(--status-success-border)] bg-[var(--status-success-bg)] text-[var(--status-success-fg)]',
  FAILED: 'border-destructive/30 bg-destructive/10 text-destructive',
  IN_PROGRESS:
    'border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)]',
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
  const Icon = status === 'DELIVERED' ? CheckCircle2 : status === 'FAILED' ? AlertCircle : Clock;

  return (
    <div className="inline-flex items-center gap-1.5" title={title}>
      <Badge
        variant="outline"
        className={`inline-flex items-center gap-1 font-medium ${STATUS_BADGE_CLASSES[status]}`}
      >
        <Icon aria-hidden="true" className="h-3 w-3 shrink-0" />
        <span>{OVERALL_STATUS_LABELS[status]}</span>
      </Badge>
      {replayCount > 0 ? (
        <span
          className="inline-flex items-center gap-0.5 rounded border border-border bg-muted/60 px-1.5 py-0.5 font-mono text-[10px] font-medium text-muted-foreground tabular-nums"
          title={`Replayed ${replayCount} time${replayCount === 1 ? '' : 's'}`}
        >
          <RotateCw aria-hidden="true" className="h-2.5 w-2.5" />
          <span>×{replayCount}</span>
        </span>
      ) : null}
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

export function TransactionDocumentCell({ tx }: { readonly tx: TransactionSummary }) {
  const docLabel = getTransactionDocLabel(tx.transaction_type);
  const primaryRef =
    tx.business_reference ??
    (tx.interchange_control_no ? `#${tx.interchange_control_no}` : null) ??
    tx.trace_id.slice(0, 14);

  return (
    <div className="flex min-w-0 items-center gap-2.5">
      <span
        className="inline-flex h-6 min-w-[2.5rem] shrink-0 items-center justify-center rounded-md border border-border bg-muted/60 px-1.5 font-mono text-xs font-semibold text-foreground"
        title={docLabel ?? undefined}
      >
        {tx.transaction_type ?? 'EDI'}
      </span>
      <div className="min-w-0">
        <div className="flex items-center gap-1.5">
          <p className="truncate font-medium text-foreground" title={primaryRef}>
            {primaryRef}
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
        <p className="truncate font-mono text-[11px] text-muted-foreground" title={tx.trace_id}>
          {tx.trace_id}
        </p>
      </div>
    </div>
  );
}

export function TransactionPartnerCell({ tx }: { readonly tx: TransactionSummary }) {
  const partnerDisplay =
    tx.trading_partner_name ??
    (tx.sender_id && tx.receiver_id ? `${tx.sender_id} → ${tx.receiver_id}` : null) ??
    tx.sender_id ??
    'Unassigned Partner';
  const accountSub = tx.account_name
    ? tx.account_id
      ? `${tx.account_name} · ${tx.account_id}`
      : tx.account_name
    : (tx.account_id ??
      (tx.trading_partner_name && tx.sender_id && tx.receiver_id
        ? `${tx.sender_id} → ${tx.receiver_id}`
        : null));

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

export function TransactionTimeCell({ iso }: { readonly iso: string }) {
  return (
    <span
      className="whitespace-nowrap font-mono text-xs text-muted-foreground tabular-nums"
      title={formatUtcTimestamp(iso)}
    >
      {formatRelativeTime(iso)}
    </span>
  );
}
