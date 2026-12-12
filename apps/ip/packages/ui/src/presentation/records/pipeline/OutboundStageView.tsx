import {
  Badge,
  Button,
  CopyableIdPill,
  FormSection,
  formatRelativeTime,
  formatUtcTimestamp,
  StatusBadge,
  StatusTone,
} from '@soopa/ui';
import { AlertCircle, RotateCw } from 'lucide-react';
import React, { useEffect, useMemo, useState } from 'react';
import type { GlobalEntityMapEntry, OutboundRecord } from '../../../domain/trace';
import { isOutboundDelivered, isOutboundFailed } from '../../../domain/trace-helpers';
import { ReadOnlyFieldGrid, type ReadOnlyFieldItem } from '../../shared/ReadOnlyFieldGrid';
import { formatByteSize } from '../record-detail-model';
import { HeadersSubsection, PayloadBodyBlock, StepStateIcon } from './PipelineSharedBlocks';

function resolveLinkedDestRecordId(
  outbound: OutboundRecord,
  mappings: readonly GlobalEntityMapEntry[],
): string | null {
  if (outbound.externalRecordId) {
    return outbound.externalRecordId;
  }
  const matched = mappings.find(
    (m) => m.destConnectionId === outbound.connectionId && Boolean(m.destEntityId),
  );
  return matched?.destEntityId ?? null;
}

export interface OutboundStageViewProps {
  readonly outboundRecords: readonly OutboundRecord[];
  readonly entityMappings: readonly GlobalEntityMapEntry[];
  readonly isBatchSharedOutbound?: boolean;
  readonly canReadRaw: boolean;
  readonly canReplay: boolean;
  readonly isReplayPending: boolean;
  readonly hasUnhydratedS3?: boolean;
  readonly onHydrateS3?: () => void;
  readonly onReplayDelivery: () => void;
}

export function OutboundStageView({
  outboundRecords,
  entityMappings,
  isBatchSharedOutbound = false,
  canReadRaw,
  canReplay,
  isReplayPending,
  hasUnhydratedS3 = false,
  onHydrateS3,
  onReplayDelivery,
}: OutboundStageViewProps): React.JSX.Element {
  const defaultOutboundId = useMemo(() => {
    const firstFailed = outboundRecords.find(isOutboundFailed);
    return firstFailed?.id ?? outboundRecords[0]?.id ?? null;
  }, [outboundRecords]);

  const [selectedOutboundId, setSelectedOutboundId] = useState<string | null>(defaultOutboundId);

  useEffect(() => {
    setSelectedOutboundId(defaultOutboundId);
  }, [defaultOutboundId]);

  const activeOutbound = useMemo(
    () =>
      outboundRecords.find((o) => o.id === selectedOutboundId) ??
      outboundRecords.find((o) => o.id === defaultOutboundId) ??
      outboundRecords[0] ??
      null,
    [outboundRecords, selectedOutboundId, defaultOutboundId],
  );

  const overviewItems = useMemo<readonly ReadOnlyFieldItem[]>(() => {
    if (!activeOutbound) return [];
    const linkedTargetId = resolveLinkedDestRecordId(activeOutbound, entityMappings);
    const failed = isOutboundFailed(activeOutbound);
    const delivered = isOutboundDelivered(activeOutbound);

    const items: ReadOnlyFieldItem[] = [
      {
        key: 'destination',
        label: 'Destination',
        value: <span className="font-medium text-foreground">{activeOutbound.appId}</span>,
      },
      {
        key: 'status',
        label: 'Status',
        value: (
          <StatusBadge
            label={activeOutbound.status}
            tone={
              failed ? StatusTone.CRITICAL : delivered ? StatusTone.HEALTHY : StatusTone.WARNING
            }
          />
        ),
      },
      {
        key: 'operation',
        label: 'Operation',
        value: (
          <Badge variant="outline" className="font-mono text-xs">
            {activeOutbound.operation}
          </Badge>
        ),
      },
      {
        key: 'target_record_id',
        label: 'Target Record ID',
        value: linkedTargetId ? (
          <CopyableIdPill value={linkedTargetId} truncateLength={18} />
        ) : (
          <span className="text-sm text-muted-foreground/60">—</span>
        ),
      },
      {
        key: 'attempt',
        label: 'Attempt',
        value: (
          <span className="font-mono text-sm tabular-nums text-foreground">
            #{activeOutbound.attemptNumber}
          </span>
        ),
      },
      {
        key: 'sent_at',
        label: 'Sent At',
        value: (
          <span
            className="font-mono text-sm tabular-nums text-foreground"
            title={formatRelativeTime(activeOutbound.sentAt)}
          >
            {formatUtcTimestamp(activeOutbound.sentAt)}
          </span>
        ),
      },
    ];
    if (activeOutbound.idempotencyKey) {
      items.push({
        key: 'idempotency_key',
        label: 'Idempotency Key',
        value: <CopyableIdPill value={activeOutbound.idempotencyKey} truncateLength={18} />,
      });
    }
    return items;
  }, [activeOutbound, entityMappings]);

  const requestMetaItems = useMemo<readonly ReadOnlyFieldItem[]>(() => {
    if (!activeOutbound) return [];
    const items: ReadOnlyFieldItem[] = [
      {
        key: 'http_method',
        label: 'HTTP Method',
        value: (
          <Badge variant="outline" className="font-mono text-xs">
            {activeOutbound.httpMethod}
          </Badge>
        ),
      },
      {
        key: 'target_url',
        label: 'Target URL',
        value: (
          <span
            className="block truncate font-mono text-xs text-foreground"
            title={activeOutbound.targetUrl}
          >
            {activeOutbound.targetUrl}
          </span>
        ),
      },
    ];
    const size = formatByteSize(activeOutbound.requestSizeBytes);
    if (size) {
      items.push({
        key: 'request_size',
        label: 'Payload Size',
        value: <span className="font-mono text-sm tabular-nums text-foreground">{size}</span>,
      });
    }
    if (activeOutbound.requestSha256) {
      items.push({
        key: 'request_sha256',
        label: 'Content Hash (SHA-256)',
        value: <CopyableIdPill value={activeOutbound.requestSha256} truncateLength={18} />,
      });
    }
    if (canReadRaw && activeOutbound.requestS3Key) {
      items.push({
        key: 'request_storage',
        label: 'Archive Key',
        value: (
          <span
            className="block truncate font-mono text-xs text-foreground"
            title={activeOutbound.requestS3Key}
          >
            {activeOutbound.requestS3Key}
          </span>
        ),
      });
    }
    return items;
  }, [activeOutbound, canReadRaw]);

  const responseMetaItems = useMemo<readonly ReadOnlyFieldItem[]>(() => {
    if (!activeOutbound) return [];
    const failed = isOutboundFailed(activeOutbound);
    const delivered = isOutboundDelivered(activeOutbound);
    const items: ReadOnlyFieldItem[] = [
      {
        key: 'response_status',
        label: 'HTTP Status',
        value:
          activeOutbound.responseStatusCode !== null ? (
            <StatusBadge
              label={`HTTP ${activeOutbound.responseStatusCode}`}
              tone={
                failed ? StatusTone.CRITICAL : delivered ? StatusTone.HEALTHY : StatusTone.WARNING
              }
            />
          ) : (
            <span className="text-sm text-muted-foreground/60">—</span>
          ),
      },
      {
        key: 'duration',
        label: 'Duration',
        value: (
          <span className="font-mono text-sm tabular-nums text-foreground">
            {activeOutbound.durationMs !== null ? `${activeOutbound.durationMs} ms` : '—'}
          </span>
        ),
      },
    ];
    if (activeOutbound.failureCategory) {
      items.push({
        key: 'failure_category',
        label: 'Failure Category',
        value: (
          <span className="font-mono text-xs font-medium text-destructive">
            {activeOutbound.failureCategory}
          </span>
        ),
      });
    }
    if (activeOutbound.retryAfterSeconds !== null) {
      items.push({
        key: 'retry_after',
        label: 'Retry After',
        value: (
          <span className="font-mono text-sm tabular-nums text-foreground">
            {activeOutbound.retryAfterSeconds}s
          </span>
        ),
      });
    }
    if (canReadRaw && activeOutbound.responseS3Key) {
      items.push({
        key: 'response_storage',
        label: 'Archive Key',
        value: (
          <span
            className="block truncate font-mono text-xs text-foreground"
            title={activeOutbound.responseS3Key}
          >
            {activeOutbound.responseS3Key}
          </span>
        ),
      });
    }
    return items;
  }, [activeOutbound, canReadRaw]);

  if (!activeOutbound) {
    return (
      <FormSection
        title="Outbound Delivery"
        description="Destination delivery attempts and HTTP responses."
        actions={
          <StatusBadge
            label={isBatchSharedOutbound ? 'BATCH SCOPED' : 'NOT ROUTED'}
            tone={StatusTone.NEUTRAL}
          />
        }
      >
        <p className="text-sm text-muted-foreground">
          {isBatchSharedOutbound
            ? 'No record-specific outbound delivery was correlated to this individual record. Open the parent batch Sync Run to inspect batch-level outbound deliveries.'
            : 'Not routed to any destination yet. Create or activate a Stitch to deliver this entity.'}
        </p>
      </FormSection>
    );
  }

  const activeFailed = isOutboundFailed(activeOutbound);
  const activeDelivered = isOutboundDelivered(activeOutbound);
  const showRequestHydrate =
    Boolean(hasUnhydratedS3 && onHydrateS3 && canReadRaw) &&
    Boolean(activeOutbound.requestS3Key && activeOutbound.requestBody === null);
  const showResponseHydrate =
    Boolean(hasUnhydratedS3 && onHydrateS3 && canReadRaw) &&
    Boolean(activeOutbound.responseS3Key && activeOutbound.responseBody === null);

  return (
    <div className="space-y-6">
      {outboundRecords.length > 1 ? (
        <FormSection
          title="Delivery Attempts"
          description="Select an attempt to inspect its request and response."
          actions={
            <Badge variant="secondary" className="font-mono text-[11px]">
              {outboundRecords.length} attempts
            </Badge>
          }
        >
          <div className="flex flex-wrap gap-2">
            {outboundRecords.map((attempt) => {
              const selected = attempt.id === activeOutbound.id;
              const failed = isOutboundFailed(attempt);
              const delivered = isOutboundDelivered(attempt);
              return (
                <button
                  key={attempt.id}
                  type="button"
                  aria-pressed={selected}
                  onClick={() => setSelectedOutboundId(attempt.id)}
                  className={`inline-flex items-center gap-2 rounded-md border px-3 py-2 text-xs transition-colors ${
                    selected
                      ? 'border-primary bg-primary/[0.05] text-foreground ring-1 ring-primary/25'
                      : 'border-border bg-background text-muted-foreground hover:border-foreground/30 hover:text-foreground'
                  }`}
                >
                  <StepStateIcon state={failed ? 'failed' : delivered ? 'completed' : 'pending'} />
                  <span className="font-mono font-medium">#{attempt.attemptNumber}</span>
                  <span>{attempt.appId}</span>
                  {attempt.responseStatusCode !== null ? (
                    <span className="font-mono text-[11px] text-muted-foreground">
                      HTTP {attempt.responseStatusCode}
                    </span>
                  ) : null}
                </button>
              );
            })}
          </div>
        </FormSection>
      ) : null}

      <FormSection
        title="Outbound Overview"
        description="Destination delivery metadata and outcome."
        actions={
          <div className="flex items-center gap-2">
            <StatusBadge
              label={
                activeOutbound.responseStatusCode !== null
                  ? `HTTP ${activeOutbound.responseStatusCode} · ${activeOutbound.status}`
                  : activeOutbound.status
              }
              tone={
                activeFailed
                  ? StatusTone.CRITICAL
                  : activeDelivered
                    ? StatusTone.HEALTHY
                    : StatusTone.WARNING
              }
            />
            {activeFailed && canReplay ? (
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={isReplayPending}
                onClick={onReplayDelivery}
                className="h-7 gap-1.5 border-destructive/30 text-xs text-destructive hover:bg-destructive/10 hover:text-destructive"
              >
                <RotateCw aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Retry Delivery</span>
              </Button>
            ) : null}
          </div>
        }
      >
        {activeOutbound.errorMessage ? (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3.5 py-2.5 text-xs text-destructive"
          >
            <AlertCircle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <div className="min-w-0 space-y-0.5">
              <div className="font-semibold">
                {activeOutbound.failureCategory ?? 'Delivery Error'}
              </div>
              <div className="break-words">{activeOutbound.errorMessage}</div>
            </div>
          </div>
        ) : null}

        <ReadOnlyFieldGrid items={overviewItems} />
      </FormSection>

      <FormSection
        title="Request"
        description="Outbound HTTP request sent to the destination."
        actions={
          showRequestHydrate && onHydrateS3 ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onHydrateS3}
              className="h-7 text-xs"
            >
              Load Full Payload
            </Button>
          ) : undefined
        }
      >
        <ReadOnlyFieldGrid items={requestMetaItems} />
        <HeadersSubsection
          title="Request Headers"
          headers={activeOutbound.requestHeaders}
          canReadRaw={canReadRaw}
        />
        <PayloadBodyBlock
          title="Request Body"
          payload={canReadRaw ? activeOutbound.requestBody : null}
          canReadRaw={canReadRaw}
          emptyMessage={
            showRequestHydrate
              ? 'Full outbound request body is archived in object storage. Click "Load Full Payload" to inspect.'
              : 'No outbound request body captured.'
          }
        />
      </FormSection>

      <FormSection
        title="Response"
        description="HTTP response returned by the destination."
        actions={
          showResponseHydrate && onHydrateS3 ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onHydrateS3}
              className="h-7 text-xs"
            >
              Load Full Payload
            </Button>
          ) : undefined
        }
      >
        <ReadOnlyFieldGrid items={responseMetaItems} />
        <HeadersSubsection
          title="Response Headers"
          headers={activeOutbound.responseHeaders}
          canReadRaw={canReadRaw}
        />
        <PayloadBodyBlock
          title="Response Body"
          payload={canReadRaw ? activeOutbound.responseBody : null}
          canReadRaw={canReadRaw}
          emptyMessage={
            showResponseHydrate
              ? 'Full outbound response body is archived in object storage. Click "Load Full Payload" to inspect.'
              : 'No outbound response body captured.'
          }
        />
      </FormSection>
    </div>
  );
}
