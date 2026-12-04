import {
  Button,
  Card,
  DescriptionList,
  MonacoCodeViewer,
  StatusBadge,
  StatusTone,
  type StatusToneValue,
} from '@soopa/ui';
import { AlertTriangle, CheckCircle2, Clock, FileText, Radio, Send } from 'lucide-react';
import React from 'react';
import type { JsonRecord } from '../../domain/enums';
import type { InboundRecord, OutboundRecord, ReplicaRecord } from '../../domain/trace';
import { formatBytesCompact, formatRelativeTimestamp } from '../shared/status-mapping';

function HttpWireHalf({
  title,
  badgeLabel,
  badgeTone,
  subtitle,
  headersTitle,
  headers,
  emptyHeadersLabel,
  bodyPayload,
  headerKeyClassName = 'text-brand-ink',
}: {
  readonly title: string;
  readonly badgeLabel?: string;
  readonly badgeTone?: StatusToneValue;
  readonly subtitle?: string | null;
  readonly headersTitle: string;
  readonly headers: JsonRecord;
  readonly emptyHeadersLabel: string;
  readonly bodyPayload: unknown;
  readonly headerKeyClassName?: string;
}) {
  const headerEntries = Object.entries(headers);
  return (
    <div className="rounded-xl border border-border bg-card p-3.5 space-y-3">
      <div className="flex items-center justify-between pb-2 border-b border-border/60">
        <div className="flex items-center gap-2">
          <span className="font-bold text-foreground text-xs uppercase tracking-wide">{title}</span>
          {badgeLabel ? (
            <StatusBadge label={badgeLabel} tone={badgeTone ?? StatusTone.NEUTRAL} />
          ) : null}
          {subtitle ? (
            <span className="font-mono text-[11px] text-muted-foreground">{subtitle}</span>
          ) : null}
        </div>
      </div>

      <div className="space-y-1">
        <span className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wide">
          {headersTitle}
        </span>
        <div className="p-2.5 rounded-lg bg-muted/30 border border-border/60 font-mono text-[11px] max-h-32 overflow-auto space-y-0.5">
          {headerEntries.length > 0 ? (
            headerEntries.map(([key, val]) => (
              <div key={key} className="flex justify-between gap-2">
                <span className={`${headerKeyClassName} font-semibold truncate`}>{key}:</span>
                <span className="text-muted-foreground truncate">{String(val)}</span>
              </div>
            ))
          ) : (
            <div className="text-muted-foreground italic font-sans text-[11px]">
              {emptyHeadersLabel}
            </div>
          )}
        </div>
      </div>

      <div className="space-y-1">
        <span className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wide">
          Payload Body
        </span>
        <MonacoCodeViewer
          value={JSON.stringify(bodyPayload ?? {}, null, 2)}
          language="json"
          height={220}
        />
      </div>
    </div>
  );
}

export function RecordInboundStageView({
  inboundRecord,
}: {
  readonly inboundRecord: InboundRecord | null;
}): React.JSX.Element {
  const isError =
    Boolean(inboundRecord?.responseStatusCode) && (inboundRecord?.responseStatusCode ?? 0) >= 400;

  return (
    <Card className="rounded-xl border border-border bg-card p-4 space-y-4">
      <div className="flex items-center justify-between pb-2 border-b border-border/50">
        <div className="flex items-center gap-2">
          <Radio className="h-4 w-4 text-brand-ink" />
          <span className="text-xs font-bold text-foreground">Inbound Wire Packet</span>
          <StatusBadge
            label={inboundRecord?.ingestionMode ?? 'WEBHOOK'}
            tone={StatusTone.HEALTHY}
          />
        </div>
        {inboundRecord ? (
          <span className="text-xs text-muted-foreground font-mono">
            Received {formatRelativeTimestamp(inboundRecord.receivedAt)}
          </span>
        ) : null}
      </div>

      {inboundRecord ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
          <HttpWireHalf
            title="Request"
            subtitle={`(${formatBytesCompact(inboundRecord.requestSizeBytes)})`}
            headersTitle="Request Headers"
            headers={inboundRecord.requestHeaders ?? {}}
            emptyHeadersLabel="No HTTP headers recorded"
            bodyPayload={inboundRecord.requestBody ?? {}}
          />
          <HttpWireHalf
            title="Response"
            badgeLabel={
              inboundRecord.responseStatusCode
                ? `HTTP ${inboundRecord.responseStatusCode}`
                : 'HTTP 200 OK'
            }
            badgeTone={isError ? StatusTone.CRITICAL : StatusTone.HEALTHY}
            subtitle={inboundRecord.durationMs != null ? `${inboundRecord.durationMs}ms` : null}
            headersTitle="Response Headers"
            headers={inboundRecord.responseHeaders ?? {}}
            emptyHeadersLabel="Server returned 200/202 standard HTTP response headers"
            headerKeyClassName="text-[var(--status-healthy-fg)]"
            bodyPayload={
              inboundRecord.responseBody ?? {
                statusCode: inboundRecord.responseStatusCode ?? 200,
                status: isError ? 'REJECTED' : 'ACCEPTED',
                traceId: inboundRecord.traceId,
                durationMs: inboundRecord.durationMs,
              }
            }
          />
        </div>
      ) : (
        <div className="py-6 text-center text-xs text-muted-foreground">
          Inbound wire packet payload is archived or unavailable.
        </div>
      )}
    </Card>
  );
}

export function RecordReplicaStageView({
  replicaRecord,
}: {
  readonly replicaRecord: ReplicaRecord | null;
}): React.JSX.Element {
  return (
    <Card className="rounded-xl border border-border bg-card p-4 space-y-3">
      <div className="flex items-center justify-between pb-2 border-b border-border/50">
        <div className="flex items-center gap-2">
          <FileText className="h-4 w-4 text-brand-ink" />
          <span className="text-xs font-bold text-foreground">Replica Document Snapshot</span>
          <StatusBadge label="POSTGRES DATA PLANE" tone={StatusTone.HEALTHY} />
        </div>
        {replicaRecord ? (
          <span className="text-xs text-muted-foreground font-mono">
            Extracted {formatRelativeTimestamp(replicaRecord.extractedAt)}
          </span>
        ) : null}
      </div>

      {replicaRecord ? (
        <div className="space-y-3 text-xs">
          <DescriptionList
            columns={2}
            items={[
              {
                label: 'Stream',
                children: <span className="font-mono">{replicaRecord.stream}</span>,
              },
              {
                label: 'Record ID',
                children: <span className="font-mono">{replicaRecord.recordKey}</span>,
              },
              {
                label: 'Extracted',
                children: (
                  <span className="font-mono text-muted-foreground">
                    {formatRelativeTimestamp(replicaRecord.extractedAt)}
                  </span>
                ),
              },
            ]}
          />
          <div className="space-y-1">
            <span className="text-[11px] font-semibold text-muted-foreground uppercase tracking-wide">
              Raw Stored Payload
            </span>
            <MonacoCodeViewer
              value={JSON.stringify(replicaRecord.data, null, 2)}
              language="json"
              height={240}
            />
          </div>
        </div>
      ) : (
        <div className="py-6 text-center text-xs text-muted-foreground">
          Replica storage record not located.
        </div>
      )}
    </Card>
  );
}

export function RecordOutboundStageView({
  outboundRecords,
  selectedIndex,
  onSelectIndex,
}: {
  readonly outboundRecords: readonly OutboundRecord[];
  readonly selectedIndex: number;
  readonly onSelectIndex: (idx: number) => void;
}): React.JSX.Element {
  const safeIndex =
    selectedIndex >= 0 && selectedIndex < outboundRecords.length ? selectedIndex : 0;
  const activeOutbound = outboundRecords[safeIndex] ?? null;
  const isActiveFailed =
    Boolean(activeOutbound) &&
    (activeOutbound?.status === 'FAILED' ||
      (activeOutbound?.responseStatusCode !== null &&
        (activeOutbound?.responseStatusCode ?? 0) >= 400));
  const isActiveDelivered =
    Boolean(activeOutbound) &&
    (activeOutbound?.status === 'DELIVERED' || activeOutbound?.responseStatusCode === 200);

  return (
    <Card className="rounded-xl border border-border bg-card p-4 space-y-4">
      <div className="flex items-center justify-between pb-2 border-b border-border/50">
        <div className="flex items-center gap-2">
          <Send className="h-4 w-4 text-brand-ink" />
          <span className="text-xs font-bold text-foreground">Target Endpoint Delivery</span>
          {activeOutbound ? (
            <StatusBadge
              label={
                isActiveFailed
                  ? `FAILED (${activeOutbound.responseStatusCode ?? 503})`
                  : isActiveDelivered
                    ? 'DELIVERED (200 OK)'
                    : activeOutbound.status
              }
              tone={
                isActiveFailed
                  ? StatusTone.CRITICAL
                  : isActiveDelivered
                    ? StatusTone.HEALTHY
                    : StatusTone.NEUTRAL
              }
            />
          ) : (
            <StatusBadge label="PROCESSING" tone={StatusTone.NEUTRAL} />
          )}
        </div>
        {activeOutbound ? (
          <span className="text-xs font-mono text-muted-foreground">
            Dispatched {formatRelativeTimestamp(activeOutbound.sentAt)}
          </span>
        ) : null}
      </div>

      {outboundRecords.length > 1 ? (
        <div className="flex flex-wrap items-center gap-1.5 p-2 rounded-lg bg-muted/30 border border-border/50">
          <span className="text-[10px] font-semibold text-muted-foreground uppercase tracking-wider mr-1">
            Destinations ({outboundRecords.length}):
          </span>
          {outboundRecords.map((out, idx) => {
            const isFailed =
              out.status === 'FAILED' ||
              (out.responseStatusCode != null && out.responseStatusCode >= 400);
            const isDelivered = out.status === 'DELIVERED' || out.responseStatusCode === 200;
            const targetName = out.appId.replace(/[_-]/g, ' ').toUpperCase();
            return (
              <Button
                key={out.id || idx}
                type="button"
                variant={safeIndex === idx ? 'secondary' : 'outline'}
                size="xs"
                aria-pressed={safeIndex === idx}
                onClick={() => onSelectIndex(idx)}
                className={
                  safeIndex === idx
                    ? 'h-7 gap-1.5 border-primary text-xs font-medium ring-1 ring-primary/20'
                    : 'h-7 gap-1.5 text-xs font-medium'
                }
              >
                {isFailed ? (
                  <AlertTriangle aria-hidden="true" className="h-3 w-3 text-destructive" />
                ) : isDelivered ? (
                  <CheckCircle2
                    aria-hidden="true"
                    className="h-3 w-3 text-[var(--status-healthy-fg)]"
                  />
                ) : (
                  <Clock aria-hidden="true" className="h-3 w-3 text-muted-foreground" />
                )}
                <span>{targetName}</span>
                {out.responseStatusCode ? (
                  <span
                    className={`text-[10px] font-mono ${
                      isFailed ? 'text-destructive font-bold' : 'text-muted-foreground'
                    }`}
                  >
                    {out.responseStatusCode}
                  </span>
                ) : null}
              </Button>
            );
          })}
        </div>
      ) : null}

      {activeOutbound ? (
        <div className="space-y-4 text-xs">
          <DescriptionList
            columns={2}
            items={[
              {
                label: 'Target App',
                children: (
                  <span className="font-semibold">
                    {activeOutbound.appId.replace(/[_-]/g, ' ').toUpperCase()}
                  </span>
                ),
              },
              {
                label: 'Latency',
                children: (
                  <span className="font-mono">
                    {activeOutbound.durationMs != null ? `${activeOutbound.durationMs}ms` : '—'}
                  </span>
                ),
              },
              {
                label: 'Endpoint URL',
                span: 2,
                children: <span className="font-mono text-[11px]">{activeOutbound.targetUrl}</span>,
              },
            ]}
          />

          {isActiveFailed && activeOutbound.errorMessage ? (
            <div className="p-3 rounded-lg bg-destructive/10 border border-destructive/20 text-destructive text-xs space-y-1">
              <div className="font-semibold text-xs flex items-center gap-1.5">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                <span>Target Delivery Error</span>
              </div>
              <div className="font-mono text-[11px] break-words pl-5">
                {activeOutbound.errorMessage}
              </div>
            </div>
          ) : null}

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <HttpWireHalf
              title="Request"
              badgeLabel={activeOutbound.httpMethod || 'POST'}
              badgeTone={StatusTone.NEUTRAL}
              subtitle={`(${formatBytesCompact(activeOutbound.requestSizeBytes)})`}
              headersTitle="Request Headers"
              headers={activeOutbound.requestHeaders ?? {}}
              emptyHeadersLabel="Standard Application/JSON HTTP headers"
              headerKeyClassName="text-[var(--status-replay-fg)]"
              bodyPayload={
                activeOutbound.requestBody ?? {
                  url: activeOutbound.targetUrl,
                  method: activeOutbound.httpMethod,
                  headers: activeOutbound.requestHeaders,
                }
              }
            />
            <HttpWireHalf
              title="Response"
              badgeLabel={
                activeOutbound.responseStatusCode
                  ? `HTTP ${activeOutbound.responseStatusCode}`
                  : activeOutbound.status
              }
              badgeTone={
                isActiveFailed
                  ? StatusTone.CRITICAL
                  : isActiveDelivered
                    ? StatusTone.HEALTHY
                    : StatusTone.NEUTRAL
              }
              subtitle={activeOutbound.durationMs != null ? `${activeOutbound.durationMs}ms` : null}
              headersTitle="Response Headers"
              headers={activeOutbound.responseHeaders ?? {}}
              emptyHeadersLabel="Target server returned standard HTTP response headers"
              headerKeyClassName="text-[var(--status-healthy-fg)]"
              bodyPayload={
                activeOutbound.responseBody ?? {
                  statusCode: activeOutbound.responseStatusCode,
                  status: activeOutbound.status,
                  errorMessage: activeOutbound.errorMessage,
                  headers: activeOutbound.responseHeaders,
                }
              }
            />
          </div>
        </div>
      ) : (
        <div className="py-6 text-center text-xs text-muted-foreground">
          No outbound delivery record dispatched yet.
        </div>
      )}
    </Card>
  );
}
