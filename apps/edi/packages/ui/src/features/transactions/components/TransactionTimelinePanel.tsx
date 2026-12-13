import {
  type AttemptTabItem,
  AttemptTabStrip,
  StatusTone,
  type StatusToneValue,
  TraceEventTimeline,
  type TraceEventTimelineItem,
} from '@soopa/ui';
import { Card, CardContent, CardHeader, CardTitle } from '@soopa/ui/components/ui/card';
import { History } from 'lucide-react';
import { useState } from 'react';
import type { TraceEventItem, TransactionOverallStatus } from '../types';
import {
  computeAttemptElapsedMs,
  filterVisibleTimelineEvents,
  formatDurationMs,
  formatRelativeTime,
  formatTraceEventLabel,
  formatUtcTimestamp,
  isSucceededOverallStatus,
  type LineageSummary,
  type NormalizedLineageAttempt,
} from '../utils/transactionFormatters';
import { TRANSACTION_STATUS_TONES } from './TransactionStatusPrimitives';

const FAILURE_METADATA_KEYS = new Set([
  'error',
  'error_code',
  'error_details',
  'failure_reason',
  'stack_trace',
  'status_message',
]);

function mapTraceEventTone(eventType: string): StatusToneValue {
  const upperType = eventType.toUpperCase();
  if (upperType.includes('FAILED')) return StatusTone.CRITICAL;
  if (upperType.includes('SUCCESSFUL')) return StatusTone.HEALTHY;
  return StatusTone.NEUTRAL;
}

function formatStageNameLabel(stage: string | null | undefined): string {
  switch (stage?.toUpperCase()) {
    case 'INGEST':
      return 'Ingest';
    case 'TRANSFORM':
      return 'Transform';
    case 'DELIVERY':
      return 'Delivery';
    default:
      return 'Pipeline';
  }
}

function formatDeliveryProof(attempt: NormalizedLineageAttempt): string {
  const { mdn_id: mdnId, mdn_mode: mdnMode, http_status_code: httpCode } = attempt.item;
  if (mdnId) {
    return `AS2 ${mdnMode ?? 'SYNC'} MDN confirmed (${mdnId})`;
  }
  if (httpCode !== null && httpCode !== undefined) {
    return `Webhook delivered · HTTP ${httpCode}`;
  }
  if (attempt.overallStatus === 'COMPLETED') {
    return 'Completed — functional acknowledgment stored cleanly.';
  }
  return 'Completed delivery pipeline without errors.';
}

function formatMetadataEntries(
  metadata: TraceEventItem['metadata'],
  { omitFailureFields }: { readonly omitFailureFields: boolean },
): readonly { readonly key: string; readonly value: string }[] {
  const entries: { key: string; value: string }[] = [];
  for (const [key, raw] of Object.entries(metadata)) {
    if (omitFailureFields && FAILURE_METADATA_KEYS.has(key)) continue;
    if (raw === null || raw === undefined) continue;
    const text =
      typeof raw === 'string'
        ? raw.trim()
        : typeof raw === 'number' || typeof raw === 'boolean'
          ? String(raw)
          : JSON.stringify(raw);
    if (!text) continue;
    entries.push({ key, value: text });
  }
  return entries;
}

function AttemptOutcomeBanner({ attempt }: { readonly attempt: NormalizedLineageAttempt }) {
  const { item } = attempt;

  if (attempt.overallStatus === 'FAILED') {
    return (
      <div className="rounded-md border border-destructive/25 bg-destructive/5 px-4 py-3 text-xs text-destructive">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold">Failed at {formatStageNameLabel(item.failed_stage)}</span>
          {item.error_code ? (
            <span className="rounded border border-destructive/30 bg-background/80 px-1.5 py-0.5 font-mono text-[10px]">
              {item.error_code}
            </span>
          ) : null}
        </div>
        <p className="mt-1 break-words text-destructive/90">
          {item.status_message ?? 'Execution failed without an explicit error message.'}
        </p>
      </div>
    );
  }

  if (isSucceededOverallStatus(attempt.overallStatus)) {
    return (
      <div className="rounded-md border border-[var(--status-healthy-border)] bg-[var(--status-healthy-bg)] px-4 py-3 text-xs font-medium text-[var(--status-healthy-fg)]">
        {formatDeliveryProof(attempt)}
      </div>
    );
  }

  return (
    <div className="rounded-md border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-4 py-3 text-xs text-[var(--status-warning-fg)]">
      Processing in pipeline — updating live until completion.
    </div>
  );
}

function toTimelineItems(
  events: readonly TraceEventItem[],
  overallStatus: TransactionOverallStatus,
): readonly TraceEventTimelineItem[] {
  const isSucceeded = isSucceededOverallStatus(overallStatus);
  return filterVisibleTimelineEvents(events, overallStatus).map((ev) => ({
    id: ev.id,
    label: formatTraceEventLabel(ev.event_type),
    actor: ev.actor,
    timestamp: formatRelativeTime(ev.created_at),
    timestampTitle: formatUtcTimestamp(ev.created_at),
    tone: mapTraceEventTone(ev.event_type),
    metadataChips: formatMetadataEntries(ev.metadata, {
      omitFailureFields: isSucceeded,
    }),
  }));
}

export function TransactionTimelinePanel({
  traceId,
  overallStatus,
  summary,
  fallbackEvents,
  processingTimeMs,
}: {
  readonly traceId: string;
  readonly overallStatus: TransactionOverallStatus;
  readonly summary: LineageSummary;
  readonly fallbackEvents: readonly TraceEventItem[];
  readonly processingTimeMs?: number | null;
}) {
  const [attemptSelection, setAttemptSelection] = useState<{
    readonly traceId: string;
    readonly attemptId: string;
  } | null>(null);
  const effectiveAttemptId =
    attemptSelection && attemptSelection.traceId === traceId ? attemptSelection.attemptId : traceId;

  const selectedAttempt =
    summary.attempts.find((attempt) => attempt.item.trace_id === effectiveAttemptId) ??
    summary.attempts.find((attempt) => attempt.item.trace_id === traceId) ??
    null;

  const activeOverallStatus: TransactionOverallStatus =
    selectedAttempt?.overallStatus ?? overallStatus;

  const activeEvents: readonly TraceEventItem[] =
    selectedAttempt === null
      ? fallbackEvents
      : selectedAttempt.item.events.length > 0
        ? selectedAttempt.item.events
        : selectedAttempt.item.trace_id === traceId
          ? fallbackEvents
          : [];

  const attemptTabs: readonly AttemptTabItem[] = summary.attempts.map((attempt) => ({
    id: attempt.item.trace_id,
    label: `Attempt ${attempt.attemptNumber}`,
    subtitle: attempt.triggerLabel,
    tone: TRANSACTION_STATUS_TONES[attempt.overallStatus],
  }));

  const selectedElapsedLabel = formatDurationMs(
    selectedAttempt?.item.processing_time_ms ??
      ((!selectedAttempt || selectedAttempt.item.trace_id === traceId) &&
      processingTimeMs !== undefined &&
      processingTimeMs !== null
        ? processingTimeMs
        : computeAttemptElapsedMs(
            selectedAttempt?.item.created_at,
            selectedAttempt?.item.updated_at,
            activeOverallStatus,
          )),
    { isInProgress: activeOverallStatus === 'IN_PROGRESS' },
  );

  return (
    <div className="space-y-4">
      <AttemptTabStrip
        attempts={attemptTabs}
        activeAttemptId={selectedAttempt?.item.trace_id ?? ''}
        onSelectAttempt={(attemptId) => setAttemptSelection({ traceId, attemptId })}
      />

      <Card>
        <CardHeader className="border-b border-border py-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle className="flex items-center gap-2 text-sm font-medium">
              <History aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
              <span>
                {selectedAttempt && summary.attempts.length > 1
                  ? `Attempt ${selectedAttempt.attemptNumber} · ${selectedAttempt.triggerLabel}`
                  : 'Audit Log'}
              </span>
            </CardTitle>
            <div className="flex items-center gap-3 text-xs text-muted-foreground">
              {selectedElapsedLabel ? (
                <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px] text-foreground/85 tabular-nums">
                  {selectedElapsedLabel}
                </span>
              ) : null}
              {selectedAttempt?.item.created_at ? (
                <span
                  className="font-mono tabular-nums"
                  title={formatUtcTimestamp(selectedAttempt.item.created_at)}
                >
                  {formatRelativeTime(selectedAttempt.item.created_at)}
                </span>
              ) : null}
              <span className="font-mono text-[11px]">
                {selectedAttempt?.item.trace_id ?? traceId}
              </span>
            </div>
          </div>
        </CardHeader>

        <CardContent className="space-y-5 p-5">
          {selectedAttempt && summary.attempts.length > 1 ? (
            <AttemptOutcomeBanner attempt={selectedAttempt} />
          ) : null}
          <TraceEventTimeline
            events={toTimelineItems(activeEvents, activeOverallStatus)}
            emptyMessage="No audit events recorded yet for this attempt."
          />
        </CardContent>
      </Card>
    </div>
  );
}
