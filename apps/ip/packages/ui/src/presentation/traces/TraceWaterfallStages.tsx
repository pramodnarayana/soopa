import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  CopyableIdPill,
  MonacoCodeViewer,
  StatusBadge,
  StatusTone,
  TraceEventTimeline,
} from '@soopa/ui';
import { CloudDownload, Lock } from 'lucide-react';
import React from 'react';
import { IpCapability } from '../../domain/capabilities';
import { PipelineLayer, type PipelineLayerValue } from '../../domain/enums';
import type {
  InboundRecord,
  IpTrace,
  NormalizationRejection,
  NormalizedRecord,
  OutboundRecord,
  ReplicaRecord,
  ReplicaRejection,
  StitchRoutingDecision,
  TraceEventEntry,
} from '../../domain/trace';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { GemRosettaStrip } from '../shared/GemRosettaStrip';
import {
  formatBytesCompact,
  formatRelativeTimestamp,
  mapStitchRoutingOutcomeTone,
  projectTraceAuditTimelineItems,
  stringifyJsonPretty,
} from '../shared/status-mapping';

function InboundWireStagePanel({
  record,
  hasUnhydratedS3,
  onHydrateS3,
}: {
  readonly record: InboundRecord | null;
  readonly hasUnhydratedS3: boolean;
  readonly onHydrateS3: () => void;
}) {
  if (!record) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-sm text-muted-foreground">
          No direct Inbound record on this child trace (replayed from downstream state).
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <CardTitle className="flex flex-wrap items-center gap-2">
            <span>Inbound · {record.appId}</span>
            <StatusBadge label={record.ingestionMode} tone={StatusTone.NEUTRAL} />
          </CardTitle>
          <CardDescription>
            Stream <span className="font-mono">{record.streamName}</span> ·{' '}
            {formatBytesCompact(record.requestSizeBytes)} ·{' '}
            {record.durationMs !== null ? `${record.durationMs}ms` : 'sync'} ·{' '}
            {formatRelativeTimestamp(record.receivedAt)}
          </CardDescription>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CopyableIdPill value={record.requestSha256} prefixLabel="SHA-256" truncateLength={16} />
          {hasUnhydratedS3 ? (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onHydrateS3}
              className="gap-1.5"
            >
              <CloudDownload className="h-3.5 w-3.5" />
              <span>Hydrate S3 Body</span>
            </Button>
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="space-y-1.5">
          <div className="text-xs font-semibold text-muted-foreground uppercase">Request</div>
          <MonacoCodeViewer
            height={280}
            value={stringifyJsonPretty({
              headers: record.requestHeaders,
              body: record.requestBody,
              s3OffloadKey: record.requestS3Key,
            })}
          />
        </div>
        <div className="space-y-1.5">
          <div className="text-xs font-semibold text-muted-foreground uppercase">
            Response ({record.responseStatusCode ?? 200})
          </div>
          <MonacoCodeViewer
            height={280}
            value={stringifyJsonPretty({
              statusCode: record.responseStatusCode,
              headers: record.responseHeaders,
              body: record.responseBody,
              s3OffloadKey: record.responseS3Key,
            })}
          />
        </div>
      </CardContent>
    </Card>
  );
}

function ReplicaStagePanel({
  records,
  rejections,
}: {
  readonly records: readonly ReplicaRecord[];
  readonly rejections: readonly ReplicaRejection[];
}) {
  return (
    <div className="space-y-4">
      {rejections.map((rej) => (
        <Card key={rej.id} className="border-status-critical-border bg-status-critical-bg">
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-status-critical-fg">
              <StatusBadge label={rej.reason} tone={StatusTone.CRITICAL} />
              <span className="font-mono text-sm">
                Stream {rej.stream} · Record #{rej.recordIndex}
              </span>
            </CardTitle>
            <CardDescription className="text-status-critical-fg">{rej.detail}</CardDescription>
          </CardHeader>
        </Card>
      ))}

      {records.length === 0 && rejections.length === 0 ? (
        <Card>
          <CardContent className="py-8 text-center text-sm text-muted-foreground">
            No Replica records materialized on this trace.
          </CardContent>
        </Card>
      ) : null}

      {records.map((replica) => (
        <Card key={replica.id}>
          <CardHeader className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="font-mono text-sm">
                {replica.stream} · Key: {replica.recordKey}
              </CardTitle>
              <CardDescription>
                Generation #{replica.generationId} · Version v{replica.version} · Cursor:{' '}
                <span className="font-mono">{replica.cursorValue ?? 'none'}</span>
              </CardDescription>
            </div>
            <CopyableIdPill value={replica.dataHash} prefixLabel="Hash" truncateLength={16} />
          </CardHeader>
          <CardContent>
            <MonacoCodeViewer height={240} value={stringifyJsonPretty(replica.data)} />
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

function BusinessRecordsStagePanel({
  records,
  rejections,
  trace,
}: {
  readonly records: readonly NormalizedRecord[];
  readonly rejections: readonly NormalizationRejection[];
  readonly trace: IpTrace;
}) {
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Cross-System Identity Mappings</CardTitle>
          <CardDescription>
            Bidirectional identity bindings linking source system keys, entity identifiers, and
            destination ERP/CRM IDs.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <GemRosettaStrip mappings={trace.entityMappings} />
        </CardContent>
      </Card>

      {rejections.map((rej) => (
        <Card key={rej.id} className="border-status-critical-border bg-status-critical-bg">
          <CardHeader>
            <CardTitle className="flex flex-wrap items-center gap-2 text-status-critical-fg">
              <StatusBadge label={rej.reasonCode} tone={StatusTone.CRITICAL} />
              <span className="font-mono text-sm">
                {rej.transformationId} (v{rej.transformationVersion})
              </span>
              {rej.fieldPath ? <CopyableIdPill value={rej.fieldPath} prefixLabel="Field" /> : null}
            </CardTitle>
            <CardDescription className="text-status-critical-fg">{rej.detail}</CardDescription>
          </CardHeader>
        </Card>
      ))}

      {records.length === 0 && rejections.length === 0 ? (
        <Card>
          <CardContent className="py-8 text-center text-sm text-muted-foreground">
            No Canonical Business Records materialized on this trace yet.
          </CardContent>
        </Card>
      ) : null}

      {records.map((norm) => (
        <Card key={norm.id}>
          <CardHeader className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="font-mono text-sm">{norm.canonicalType}</CardTitle>
              <CardDescription>
                Source ID <span className="font-mono">{norm.sourceId}</span> · Processed{' '}
                {formatRelativeTimestamp(norm.normalizedAt)}
              </CardDescription>
            </div>
            <CopyableIdPill value={norm.id} prefixLabel="Entity ID" truncateLength={16} />
          </CardHeader>
          <CardContent>
            <MonacoCodeViewer height={260} value={stringifyJsonPretty(norm.canonicalData)} />
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

function StitchEventsStagePanel({
  routingDecisions,
  events,
  canReadFlows,
  onOpenStitches,
  onOpenRun,
}: {
  readonly routingDecisions: readonly StitchRoutingDecision[];
  readonly events: readonly TraceEventEntry[];
  readonly canReadFlows: boolean;
  readonly onOpenStitches: () => void;
  readonly onOpenRun?: (runId: string) => void;
}) {
  const timelineItems = projectTraceAuditTimelineItems(events);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <div>
            <CardTitle>Stitch Routing Decisions ({routingDecisions.length})</CardTitle>
            <CardDescription>
              Audit record of every Stitch evaluated for this canonical event — including exact
              predicate mismatch reasons for filtered routes.
            </CardDescription>
          </div>
          {canReadFlows ? (
            <Button type="button" variant="outline" size="sm" onClick={onOpenStitches}>
              Inspect Durable Stitch Runs
            </Button>
          ) : null}
        </CardHeader>
        <CardContent>
          {routingDecisions.length === 0 ? (
            <div className="rounded-lg border border-dashed border-border py-6 text-center text-sm text-muted-foreground">
              No Stitch routing decisions recorded on this trace yet.
            </div>
          ) : (
            <div className="space-y-2.5">
              {routingDecisions.map((decision) => (
                <div
                  key={decision.id}
                  className="flex flex-col gap-2 rounded-lg border border-border bg-muted/20 p-3 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge
                        label={decision.outcome}
                        tone={mapStitchRoutingOutcomeTone(decision.outcome)}
                      />
                      <CopyableIdPill value={decision.stitchId} prefixLabel="Stitch" />
                      <span className="font-mono text-xs text-muted-foreground">
                        {decision.canonicalEventType}
                      </span>
                    </div>
                    {decision.reason ? (
                      <p className="text-xs text-muted-foreground">{decision.reason}</p>
                    ) : null}
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs text-muted-foreground">
                      {formatRelativeTimestamp(decision.createdAt)}
                    </span>
                    {(() => {
                      const runId = decision.workflowRunId;
                      if (!runId) return null;
                      if (canReadFlows && onOpenRun) {
                        return (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => onOpenRun(runId)}
                            className="h-7 px-2.5 text-xs"
                          >
                            Open Run
                          </Button>
                        );
                      }
                      return <CopyableIdPill value={runId} prefixLabel="Run" truncateLength={16} />;
                    })()}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Stitch / Workflow Timeline Events ({events.length})</CardTitle>
          <CardDescription>
            Immutable trace transition log across ingestion, canonical fan-out, Stitch step
            execution, and replay actors.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <TraceEventTimeline
            events={timelineItems}
            emptyMessage="No orchestration timeline events recorded on this trace yet."
          />
        </CardContent>
      </Card>
    </div>
  );
}

function OutboundDeliveryCard({ record }: { readonly record: OutboundRecord }) {
  const isFailure = record.status === 'FAILED' || record.failureCategory !== null;
  const tone = isFailure ? StatusTone.CRITICAL : StatusTone.HEALTHY;

  return (
    <Card className={isFailure ? 'border-status-critical-border' : undefined}>
      <CardHeader className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <CardTitle className="flex flex-wrap items-center gap-2 font-mono text-sm">
            <StatusBadge
              label={`${record.httpMethod} ${record.responseStatusCode ?? 'ERR'}`}
              tone={tone}
            />
            <span>{record.targetUrl}</span>
          </CardTitle>
          <CardDescription>
            Connector <span className="font-mono">{record.appId}</span> · Operation{' '}
            <span className="font-mono">{record.operation}</span> · Attempt #{record.attemptNumber}{' '}
            · {record.durationMs !== null ? `${record.durationMs}ms` : '—'}
          </CardDescription>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {record.failureCategory ? (
            <StatusBadge label={record.failureCategory} tone={StatusTone.CRITICAL} />
          ) : null}
          {record.retryAfterSeconds !== null ? (
            <StatusBadge
              label={`Retry-After: ${record.retryAfterSeconds}s`}
              tone={StatusTone.WARNING}
            />
          ) : null}
          {record.externalRecordId ? (
            <CopyableIdPill value={record.externalRecordId} prefixLabel="External ID" />
          ) : null}
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {record.errorMessage ? (
          <div className="rounded-lg border border-status-critical-border bg-status-critical-bg px-3 py-2 text-xs text-status-critical-fg">
            {record.errorMessage}
          </div>
        ) : null}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="space-y-1">
            <div className="text-xs font-semibold text-muted-foreground uppercase">
              Outbound Request (Redacted)
            </div>
            <MonacoCodeViewer
              height={240}
              value={stringifyJsonPretty({
                idempotencyKey: record.idempotencyKey,
                headers: record.requestHeaders,
                body: record.requestBody,
              })}
            />
          </div>
          <div className="space-y-1">
            <div className="text-xs font-semibold text-muted-foreground uppercase">
              Destination Wire Response
            </div>
            <MonacoCodeViewer
              height={240}
              value={stringifyJsonPretty({
                statusCode: record.responseStatusCode,
                headers: record.responseHeaders,
                body: record.responseBody,
              })}
            />
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function RestrictedDiagnosticStageCard({ layerLabel }: { readonly layerLabel: string }) {
  return (
    <Card className="border-dashed border-status-warning-border bg-status-warning-bg">
      <CardContent className="flex flex-col items-center justify-center gap-3 py-12 text-center">
        <div className="flex h-12 w-12 items-center justify-center rounded-full bg-status-warning-bg text-status-warning-fg">
          <Lock aria-hidden="true" className="h-6 w-6" />
        </div>
        <div className="space-y-1">
          <h3 className="text-base font-semibold text-foreground">{layerLabel} is Restricted</h3>
          <p className="max-w-md text-sm text-muted-foreground">
            Internal diagnostic payloads (inbound wire captures and replica staging) are restricted
            to roles granted the{' '}
            <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
              {IpCapability.RECORDS_RAW_READ}
            </code>{' '}
            capability by the workspace policy engine.
          </p>
        </div>
        <div className="text-xs text-muted-foreground">
          Request temporary Support Engineer elevation from a Tenant Administrator to inspect raw
          wire payloads.
        </div>
      </CardContent>
    </Card>
  );
}

export interface TraceWaterfallStageContentProps {
  readonly activeLayer: PipelineLayerValue;
  readonly trace: IpTrace;
  readonly hasUnhydratedS3: boolean;
  readonly onHydrateS3: () => void;
  readonly onOpenStitches: () => void;
  readonly onOpenRun?: (runId: string) => void;
}

export function TraceWaterfallStageContent({
  activeLayer,
  trace,
  hasUnhydratedS3,
  onHydrateS3,
  onOpenStitches,
  onOpenRun,
}: TraceWaterfallStageContentProps) {
  const { hasCapability } = useIpWorkspace();
  const canInspectRawDiagnostics = hasCapability(IpCapability.RECORDS_RAW_READ);
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);

  if (activeLayer === PipelineLayer.L1_INGEST) {
    if (!canInspectRawDiagnostics) {
      return <RestrictedDiagnosticStageCard layerLabel="Layer 1: Raw Inbound Wire Capture" />;
    }
    return (
      <InboundWireStagePanel
        record={trace.inboundRecord}
        hasUnhydratedS3={hasUnhydratedS3}
        onHydrateS3={onHydrateS3}
      />
    );
  }
  if (activeLayer === PipelineLayer.L2_REPLICA) {
    if (!canInspectRawDiagnostics) {
      return <RestrictedDiagnosticStageCard layerLabel="Layer 2: Universal Replica Staging" />;
    }
    return (
      <ReplicaStagePanel records={trace.replicaRecords} rejections={trace.replicaRejections} />
    );
  }
  if (activeLayer === PipelineLayer.L3_NORMALIZE) {
    return (
      <BusinessRecordsStagePanel
        records={trace.normalizedRecords}
        rejections={trace.normalizationRejections}
        trace={trace}
      />
    );
  }
  if (activeLayer === PipelineLayer.L4_STITCH) {
    return (
      <StitchEventsStagePanel
        routingDecisions={trace.stitchRoutingDecisions ?? []}
        events={trace.traceEvents}
        canReadFlows={canReadFlows}
        onOpenStitches={onOpenStitches}
        onOpenRun={onOpenRun}
      />
    );
  }
  if (trace.outboundRecords.length === 0) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-sm text-muted-foreground">
          No Outbound deliveries have executed for this trace yet.
        </CardContent>
      </Card>
    );
  }
  return (
    <div className="space-y-4">
      {trace.outboundRecords.map((rec) => (
        <OutboundDeliveryCard key={rec.id} record={rec} />
      ))}
    </div>
  );
}
