import { Button, CopyableIdPill, Skeleton } from '@soopa/ui';
import { Activity, AlertTriangle, CheckCircle2, ExternalLink, Network } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { useStitchesQuery, useStitchRunsQuery } from '../../application/use-stitch-queries';
import { useIpTraceQuery } from '../../application/use-trace-queries';
import { IpCapability } from '../../domain/capabilities';
import { StitchRoutingOutcome, TraceStatus } from '../../domain/enums';
import type { NormalizedRecord, OutboundRecord } from '../../domain/trace';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { RecordEntityStageView } from './RecordEntityStageView';
import { RecordRoutingStageView } from './RecordRoutingStageView';
import {
  RecordInboundStageView,
  RecordOutboundStageView,
  RecordReplicaStageView,
} from './RecordWireStageView';
import { type PipelineStage, parseEntityRecordSummary } from './record-detail-utils';

export type { PipelineStage } from './record-detail-utils';

export interface RecordDetailProps {
  readonly record: NormalizedRecord;
  readonly entityName: string;
  readonly fallbackOutbound?: OutboundRecord;
  readonly fallbackOutbounds?: readonly OutboundRecord[];
  readonly onOpenTraceStitches?: (traceId: string) => void;
  readonly initialStage?: PipelineStage;
}

export function RecordDetail({
  record,
  entityName,
  fallbackOutbound,
  fallbackOutbounds,
  onOpenTraceStitches,
  initialStage,
}: RecordDetailProps): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReadRaw = hasCapability(IpCapability.RECORDS_RAW_READ);
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canReadTraces = hasCapability(IpCapability.TRACES_READ);

  const safeInitialStage: PipelineStage =
    (!canReadRaw && (initialStage === 'inbound' || initialStage === 'replica')) ||
    (!canReadTraces && initialStage === 'routing')
      ? 'entity'
      : (initialStage ?? 'entity');

  const [activeStage, setActiveStage] = useState<PipelineStage>(safeInitialStage);
  const [viewMode, setViewMode] = useState<'saas' | 'json'>('saas');
  const [selectedOutboundIndex, setSelectedOutboundIndex] = useState<number>(0);

  const effectiveStage: PipelineStage =
    (!canReadRaw && (activeStage === 'inbound' || activeStage === 'replica')) ||
    (!canReadTraces && activeStage === 'routing')
      ? 'entity'
      : activeStage;

  const traceQuery = useIpTraceQuery(record.traceId, canReadRaw, canReadTraces);
  const trace = traceQuery.data;

  const stitchesQuery = useStitchesQuery(canReadFlows);
  const runsQuery = useStitchRunsQuery(
    record.traceId ? { traceId: record.traceId } : undefined,
    canReadFlows && Boolean(record.traceId),
  );
  const allStitches = stitchesQuery.data ?? [];
  const runsForTrace = runsQuery.data ?? [];

  const resolvedWorkflowId = useMemo(() => {
    if (runsForTrace.length > 0 && runsForTrace[0]?.workflowId) {
      return runsForTrace[0].workflowId;
    }
    if (fallbackOutbounds && fallbackOutbounds.length > 0) {
      for (const out of fallbackOutbounds) {
        const match = allStitches.find(
          (s) =>
            s.workflowId.toLowerCase() === out.appId.toLowerCase() ||
            s.workflowId.toLowerCase().includes(out.appId.toLowerCase()) ||
            out.appId.toLowerCase().includes(s.workflowId.toLowerCase()),
        );
        if (match) return match.workflowId;
      }
    }
    if (record.canonicalType) {
      const match = allStitches.find((s) => s.canonicalEventType === record.canonicalType);
      if (match) return match.workflowId;
    }
    return allStitches[0]?.workflowId ?? null;
  }, [runsForTrace, fallbackOutbounds, allStitches, record.canonicalType]);

  const inboundRecord = trace?.inboundRecord ?? null;
  const replicaRecord = trace?.replicaRecords?.[0] ?? null;
  const entityMappings = trace?.entityMappings ?? [];
  const routingDecisions = trace?.stitchRoutingDecisions ?? [];
  const traceEvents = trace?.traceEvents ?? [];

  const traceOutbounds = trace?.outboundRecords ?? [];
  const outboundRecords: readonly OutboundRecord[] =
    traceOutbounds.length > 0
      ? traceOutbounds
      : fallbackOutbounds && fallbackOutbounds.length > 0
        ? fallbackOutbounds
        : fallbackOutbound
          ? [fallbackOutbound]
          : [];

  const hasFailedRouting = routingDecisions.some((d) => d.outcome === StitchRoutingOutcome.FAILED);
  const hasFailedOutbound = outboundRecords.some(
    (o) =>
      o.status === TraceStatus.FAILED ||
      (o.responseStatusCode != null && o.responseStatusCode >= 400),
  );

  const entitySummary = useMemo(() => parseEntityRecordSummary(record), [record]);

  const stages: readonly {
    readonly key: PipelineStage;
    readonly label: string;
    readonly visible: boolean;
    readonly failed?: boolean;
  }[] = [
    { key: 'inbound', label: 'Inbound', visible: canReadRaw },
    { key: 'replica', label: 'Replica', visible: canReadRaw },
    { key: 'entity', label: entityName, visible: true },
    {
      key: 'routing',
      label: routingDecisions.length > 0 ? `Routing (${routingDecisions.length})` : 'Routing',
      visible: canReadTraces,
      failed: hasFailedRouting,
    },
    {
      key: 'outbound',
      label: outboundRecords.length > 1 ? `Outbound (${outboundRecords.length})` : 'Outbound',
      visible: true,
      failed: hasFailedOutbound,
    },
  ];

  const visibleStages = stages.filter((s) => s.visible);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-1 border-b border-border/40">
        <div className="flex items-center gap-2 text-xs">
          <span className="font-semibold text-foreground">
            {entityName} #{entitySummary.docIdentifier}
          </span>
          <span className="text-muted-foreground font-mono">Trace ID:</span>
          <CopyableIdPill value={record.traceId} truncateLength={16} />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {record.traceId && canReadTraces ? (
            <Button
              type="button"
              variant="outline"
              size="xs"
              onClick={() => navigation.toTraceDetail(record.traceId)}
              className="gap-1.5 text-xs h-7 px-2.5 hover:bg-muted/60"
            >
              <Activity aria-hidden="true" className="h-3.5 w-3.5 text-brand-ink" />
              <span>Pipeline & Replay</span>
            </Button>
          ) : null}
          {canReadFlows && record.traceId && (resolvedWorkflowId || onOpenTraceStitches) ? (
            <Button
              type="button"
              variant="outline"
              size="xs"
              onClick={() => {
                if (resolvedWorkflowId && navigation.toStitchDefinition) {
                  navigation.toStitchDefinition(resolvedWorkflowId, {
                    traceId: record.traceId,
                    tab: 'canvas',
                  });
                } else if (onOpenTraceStitches) {
                  onOpenTraceStitches(record.traceId);
                }
              }}
              className="gap-1.5 text-xs h-7 px-2.5 hover:bg-muted/60"
            >
              <Network aria-hidden="true" className="h-3.5 w-3.5 text-brand-ink" />
              <span>Workflow (Stitches)</span>
              <ExternalLink aria-hidden="true" className="h-3 w-3 text-muted-foreground" />
            </Button>
          ) : null}
        </div>
      </div>

      <div
        className={`grid gap-2 ${
          visibleStages.length >= 5
            ? 'grid-cols-2 sm:grid-cols-5'
            : visibleStages.length >= 3
              ? 'grid-cols-1 sm:grid-cols-3'
              : 'grid-cols-2'
        }`}
      >
        {visibleStages.map((stage) => {
          const isActive = effectiveStage === stage.key;
          return (
            <Button
              key={stage.key}
              type="button"
              variant="outline"
              aria-pressed={isActive}
              onClick={() => setActiveStage(stage.key)}
              className={`h-auto justify-start gap-2 p-2.5 text-left ${
                isActive
                  ? stage.failed
                    ? 'bg-destructive/10 border-destructive text-destructive font-bold shadow-xs hover:bg-destructive/15'
                    : 'bg-primary/10 border-primary font-bold shadow-xs hover:bg-primary/15'
                  : stage.failed
                    ? 'bg-destructive/10 border-destructive/30 text-destructive hover:bg-destructive/15'
                    : 'bg-muted/40 border-border/50 hover:bg-muted/70 text-foreground'
              }`}
            >
              {stage.failed ? (
                <AlertTriangle aria-hidden="true" className="h-4 w-4 text-destructive shrink-0" />
              ) : (
                <CheckCircle2
                  aria-hidden="true"
                  className="h-4 w-4 text-[var(--status-healthy-fg)] shrink-0"
                />
              )}
              <span className="text-xs font-semibold truncate">{stage.label}</span>
            </Button>
          );
        })}
      </div>

      {effectiveStage !== 'entity' ? (
        <ApiProblemBanner problem={traceQuery.problem} onRetry={() => void traceQuery.refetch()} />
      ) : null}

      {effectiveStage === 'entity' ? (
        <RecordEntityStageView
          record={record}
          entityName={entityName}
          summary={entitySummary}
          entityMappings={entityMappings}
          viewMode={viewMode}
          onChangeViewMode={setViewMode}
        />
      ) : traceQuery.isLoading ? (
        <Skeleton className="h-44 w-full rounded-xl" />
      ) : null}

      {!traceQuery.isLoading && effectiveStage === 'inbound' && canReadRaw ? (
        <RecordInboundStageView inboundRecord={inboundRecord} />
      ) : null}

      {!traceQuery.isLoading && effectiveStage === 'replica' && canReadRaw ? (
        <RecordReplicaStageView replicaRecord={replicaRecord} />
      ) : null}

      {!traceQuery.isLoading && effectiveStage === 'routing' ? (
        <RecordRoutingStageView
          routingDecisions={routingDecisions}
          traceEvents={traceEvents}
          canReadFlows={canReadFlows}
          onOpenRun={(runId) => navigation.toStitchRun(runId)}
        />
      ) : null}

      {!traceQuery.isLoading && effectiveStage === 'outbound' ? (
        <RecordOutboundStageView
          outboundRecords={outboundRecords}
          selectedIndex={selectedOutboundIndex}
          onSelectIndex={setSelectedOutboundIndex}
        />
      ) : null}
    </div>
  );
}
