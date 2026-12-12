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
import React, { useMemo } from 'react';
import type { InboundRecord, NormalizedRecord, ReplicaRecord } from '../../../domain/trace';
import { ReadOnlyFieldGrid, type ReadOnlyFieldItem } from '../../shared/ReadOnlyFieldGrid';
import {
  type ValidationIssueRow,
  ValidationIssuesSection,
} from '../../shared/ValidationIssuesSection';
import { formatByteSize } from '../record-detail-model';
import { HeadersSubsection, PayloadBodyBlock } from './PipelineSharedBlocks';

export interface InboundStageViewProps {
  readonly record?: NormalizedRecord | null;
  readonly connectionDisplayName: string;
  readonly entityDisplayName: string;
  readonly inbound: InboundRecord | null;
  readonly replica: ReplicaRecord | null;
  readonly traceId: string;
  readonly validationIssues: readonly ValidationIssueRow[];
  readonly canReadRaw: boolean;
  readonly hasUnhydratedS3?: boolean;
  readonly onHydrateS3?: () => void;
}

export function InboundStageView({
  record,
  connectionDisplayName,
  entityDisplayName,
  inbound,
  replica,
  traceId,
  validationIssues,
  canReadRaw,
  hasUnhydratedS3,
  onHydrateS3,
}: InboundStageViewProps): React.JSX.Element {
  const overviewItems = useMemo<readonly ReadOnlyFieldItem[]>(() => {
    const items: ReadOnlyFieldItem[] = [
      {
        key: 'connection',
        label: 'Connection',
        value: <span className="font-medium text-foreground">{connectionDisplayName}</span>,
      },
      {
        key: 'entity',
        label: 'Entity',
        value: <span className="font-medium text-foreground">{entityDisplayName}</span>,
      },
    ];

    if (record?.sourceId) {
      items.push({
        key: 'source_key',
        label: 'Source Key',
        value: <CopyableIdPill value={record.sourceId} truncateLength={18} />,
      });
    }

    if (inbound) {
      items.push(
        {
          key: 'ingestion_mode',
          label: 'Ingestion Mode',
          value: (
            <Badge variant="outline" className="font-mono text-xs">
              {inbound.ingestionMode}
            </Badge>
          ),
        },
        {
          key: 'received_at',
          label: 'Received At',
          value: (
            <span
              className="font-mono text-sm tabular-nums text-foreground"
              title={formatRelativeTime(inbound.receivedAt)}
            >
              {formatUtcTimestamp(inbound.receivedAt)}
            </span>
          ),
        },
        {
          key: 'duration',
          label: 'Duration',
          value: (
            <span className="font-mono text-sm tabular-nums text-foreground">
              {inbound.durationMs !== null ? `${inbound.durationMs} ms` : '—'}
            </span>
          ),
        },
      );
      if (inbound.syncRunId) {
        items.push({
          key: 'sync_run',
          label: 'Sync Run',
          value: <CopyableIdPill value={inbound.syncRunId} truncateLength={18} />,
        });
      }
      if (inbound.externalEventId) {
        items.push({
          key: 'external_event',
          label: 'External Event ID',
          value: <CopyableIdPill value={inbound.externalEventId} truncateLength={18} />,
        });
      }
    } else if (record) {
      items.push({
        key: 'synced_at',
        label: 'Synced At',
        value: (
          <span
            className="font-mono text-sm tabular-nums text-foreground"
            title={formatRelativeTime(record.normalizedAt)}
          >
            {formatUtcTimestamp(record.normalizedAt)}
          </span>
        ),
      });
    }

    const effectiveTraceId = record?.traceId || traceId;
    if (effectiveTraceId) {
      items.push({
        key: 'trace_id',
        label: 'Trace ID',
        value: <CopyableIdPill value={effectiveTraceId} truncateLength={18} />,
      });
    }

    return items;
  }, [connectionDisplayName, entityDisplayName, inbound, record, traceId]);

  const requestMetaItems = useMemo<readonly ReadOnlyFieldItem[]>(() => {
    const items: ReadOnlyFieldItem[] = [];
    const size = formatByteSize(inbound?.requestSizeBytes);
    if (size) {
      items.push({
        key: 'request_size',
        label: 'Payload Size',
        value: <span className="font-mono text-sm tabular-nums text-foreground">{size}</span>,
      });
    }
    if (inbound?.requestSha256) {
      items.push({
        key: 'request_sha256',
        label: 'Content Hash (SHA-256)',
        value: <CopyableIdPill value={inbound.requestSha256} truncateLength={18} />,
      });
    }
    if (canReadRaw && inbound?.requestS3Key) {
      items.push({
        key: 'request_storage',
        label: 'Archive Key',
        value: (
          <span
            className="block truncate font-mono text-xs text-foreground"
            title={inbound.requestS3Key}
          >
            {inbound.requestS3Key}
          </span>
        ),
      });
    }
    return items;
  }, [canReadRaw, inbound]);

  const responseMetaItems = useMemo<readonly ReadOnlyFieldItem[]>(() => {
    const items: ReadOnlyFieldItem[] = [
      {
        key: 'response_status',
        label: 'HTTP Status',
        value:
          inbound?.responseStatusCode !== null && inbound?.responseStatusCode !== undefined ? (
            <StatusBadge
              label={`HTTP ${inbound.responseStatusCode}`}
              tone={
                inbound.responseStatusCode >= 400
                  ? StatusTone.CRITICAL
                  : inbound.responseStatusCode >= 200 && inbound.responseStatusCode < 300
                    ? StatusTone.HEALTHY
                    : StatusTone.WARNING
              }
            />
          ) : (
            <span className="text-sm text-muted-foreground/60">—</span>
          ),
      },
    ];
    if (canReadRaw && inbound?.responseS3Key) {
      items.push({
        key: 'response_storage',
        label: 'Archive Key',
        value: (
          <span
            className="block truncate font-mono text-xs text-foreground"
            title={inbound.responseS3Key}
          >
            {inbound.responseS3Key}
          </span>
        ),
      });
    }
    return items;
  }, [canReadRaw, inbound]);

  const requestBody = canReadRaw ? (inbound?.requestBody ?? replica?.data ?? null) : null;
  const responseBody = canReadRaw ? (inbound?.responseBody ?? null) : null;
  const showInboundRequestHydrate =
    Boolean(hasUnhydratedS3 && onHydrateS3 && canReadRaw) &&
    Boolean(inbound?.requestS3Key && inbound.requestBody === null);
  const showInboundResponseHydrate =
    Boolean(hasUnhydratedS3 && onHydrateS3 && canReadRaw) &&
    Boolean(inbound?.responseS3Key && inbound.responseBody === null);

  const inboundHttpFailed =
    inbound?.responseStatusCode !== null &&
    inbound?.responseStatusCode !== undefined &&
    inbound.responseStatusCode >= 400;
  const overviewBadgeLabel = inboundHttpFailed
    ? 'FAILED'
    : validationIssues.length > 0
      ? 'REJECTED'
      : inbound || record
        ? 'SYNCED'
        : 'PENDING';
  const overviewBadgeTone =
    inboundHttpFailed || validationIssues.length > 0
      ? StatusTone.CRITICAL
      : inbound || record
        ? StatusTone.HEALTHY
        : StatusTone.WARNING;

  return (
    <div className="space-y-6">
      <ValidationIssuesSection issues={validationIssues} />

      <FormSection
        title="Inbound Overview"
        description="Source sync metadata captured from the upstream connection."
        actions={<StatusBadge label={overviewBadgeLabel} tone={overviewBadgeTone} />}
      >
        <ReadOnlyFieldGrid items={overviewItems} />
      </FormSection>

      <FormSection
        title="Request"
        description="Inbound request headers and payload received."
        actions={
          showInboundRequestHydrate && onHydrateS3 ? (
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
        {requestMetaItems.length > 0 ? <ReadOnlyFieldGrid items={requestMetaItems} /> : null}
        <HeadersSubsection
          title="Request Headers"
          headers={inbound?.requestHeaders}
          canReadRaw={canReadRaw}
        />
        <PayloadBodyBlock
          title="Request Body"
          payload={requestBody}
          canReadRaw={canReadRaw}
          emptyMessage={
            showInboundRequestHydrate
              ? 'Full payload is archived in object storage. Click "Load Full Payload" to inspect.'
              : 'No inbound request body captured.'
          }
        />
      </FormSection>

      <FormSection
        title="Response"
        description="Response returned for this inbound sync."
        actions={
          showInboundResponseHydrate && onHydrateS3 ? (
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
          headers={inbound?.responseHeaders}
          canReadRaw={canReadRaw}
        />
        <PayloadBodyBlock
          title="Response Body"
          payload={responseBody}
          canReadRaw={canReadRaw}
          emptyMessage={
            showInboundResponseHydrate
              ? 'Full response body is archived in object storage. Click "Load Full Payload" to inspect.'
              : 'No inbound response body captured.'
          }
        />
      </FormSection>
    </div>
  );
}
