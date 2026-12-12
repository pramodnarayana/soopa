import {
  CopyableIdPill,
  DataTable,
  FormSection,
  formatRelativeTime,
  formatUtcTimestamp,
  StatusBadge,
} from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import { ChevronRight } from 'lucide-react';
import React, { useEffect, useMemo, useState } from 'react';
import { ReplayStage, type ReplayStageValue, StitchRoutingOutcome } from '../../domain/enums';
import type { IpEntityRecordPipelineStage } from '../../domain/search-params';
import type {
  InboundRecord,
  IpTrace,
  IpTraceLineageItem,
  NormalizedRecord,
} from '../../domain/trace';
import { isOutboundDelivered, isOutboundFailed } from '../../domain/trace-helpers';
import { mapTraceStatusTone } from '../shared/status-mapping';
import { buildValidationIssueRows } from '../shared/ValidationIssuesSection';
import { InboundStageView } from './pipeline/InboundStageView';
import { OutboundStageView } from './pipeline/OutboundStageView';
import { type PipelineStepState, StepStateIcon } from './pipeline/PipelineSharedBlocks';
import { StitchStageView } from './pipeline/StitchStageView';
import { resolveDefaultPipelineStage, scopeTraceToRecord } from './record-detail-model';

export interface RecordPipelinePanelProps {
  readonly record?: NormalizedRecord | null;
  readonly connectionDisplayName: string;
  readonly entityDisplayName: string;
  readonly trace: IpTrace | undefined;
  readonly lineage: readonly IpTraceLineageItem[];
  readonly canReadRaw: boolean;
  readonly canReplay: boolean;
  readonly isReplayPending: boolean;
  readonly hasUnhydratedS3?: boolean;
  readonly onHydrateS3?: () => void;
  readonly onOpenStitchRun?: (runId: string) => void;
  readonly onSelectLineageTrace?: (traceId: string) => void;
  readonly getLineageTraceHref?: (traceId: string) => string | undefined;
  readonly initialStage?: IpEntityRecordPipelineStage;
  readonly onStageChange?: (stage: IpEntityRecordPipelineStage) => void;
  readonly onReplayStage: (stage: ReplayStageValue) => void;
}

interface PipelineStepDescriptor {
  readonly id: IpEntityRecordPipelineStage;
  readonly stepNumber: number;
  readonly label: string;
  readonly state: PipelineStepState;
  readonly summary: string;
}

const LINEAGE_COLUMNS: readonly ColumnDef<IpTraceLineageItem, unknown>[] = [
  {
    id: 'traceId',
    header: 'Trace ID',
    cell: ({ row }) => <CopyableIdPill value={row.original.traceId} truncateLength={18} />,
  },
  {
    id: 'status',
    header: 'Status',
    cell: ({ row }) => (
      <StatusBadge label={row.original.status} tone={mapTraceStatusTone(row.original.status)} />
    ),
  },
  {
    id: 'replayCount',
    header: 'Replay',
    cell: ({ row }) => (
      <span className="font-mono text-xs tabular-nums text-foreground">
        {row.original.replayCount > 0 ? `#${row.original.replayCount}` : 'Original'}
      </span>
    ),
  },
  {
    id: 'createdAt',
    header: 'Created At',
    cell: ({ row }) => (
      <span className="font-mono text-xs tabular-nums text-muted-foreground">
        {row.original.createdAt ? formatUtcTimestamp(row.original.createdAt) : '—'}
      </span>
    ),
  },
];

export function RecordPipelinePanel({
  record = null,
  connectionDisplayName,
  entityDisplayName,
  trace,
  lineage,
  canReadRaw,
  canReplay,
  isReplayPending,
  hasUnhydratedS3 = false,
  onHydrateS3,
  onOpenStitchRun,
  onSelectLineageTrace,
  getLineageTraceHref,
  initialStage,
  onStageChange,
  onReplayStage,
}: RecordPipelinePanelProps): React.JSX.Element {
  const scoped = useMemo(() => scopeTraceToRecord(trace, record), [trace, record]);
  const inbound: InboundRecord | null = trace?.inboundRecord ?? null;
  const replica = canReadRaw ? scoped.matchedReplica : null;
  const routingDecisions = scoped.stitchRoutingDecisions;
  const outboundRecords = scoped.outboundRecords;
  const entityMappings = scoped.entityMappings;

  const validationIssues = useMemo(
    () =>
      buildValidationIssueRows(
        scoped.isMultiRecordBatch && record ? [] : (trace?.replicaRejections ?? []),
        scoped.normalizationRejections,
      ),
    [record, scoped.isMultiRecordBatch, scoped.normalizationRejections, trace?.replicaRejections],
  );

  const defaultStage = useMemo(() => resolveDefaultPipelineStage(trace, scoped), [trace, scoped]);
  const [selectedStage, setSelectedStage] = useState<IpEntityRecordPipelineStage | null>(
    initialStage ?? null,
  );

  useEffect(() => {
    setSelectedStage(initialStage ?? null);
  }, [initialStage, trace?.traceId]);

  const activeStage: IpEntityRecordPipelineStage = selectedStage ?? defaultStage;

  const handleSelectStage = (stage: IpEntityRecordPipelineStage) => {
    setSelectedStage(stage);
    onStageChange?.(stage);
  };

  const steps = useMemo<readonly PipelineStepDescriptor[]>(() => {
    const inboundHttpFailed =
      inbound?.responseStatusCode !== null &&
      inbound?.responseStatusCode !== undefined &&
      inbound.responseStatusCode >= 400;
    const inboundState: PipelineStepState =
      validationIssues.length > 0 || inboundHttpFailed
        ? 'failed'
        : inbound || record
          ? 'completed'
          : 'pending';
    const inboundSummary = inboundHttpFailed
      ? `HTTP ${inbound.responseStatusCode} failed`
      : validationIssues.length > 0
        ? `${validationIssues.length} validation ${validationIssues.length === 1 ? 'issue' : 'issues'}`
        : inbound
          ? `${inbound.ingestionMode} · ${formatRelativeTime(inbound.receivedAt)}`
          : record
            ? `Synced ${formatRelativeTime(record.normalizedAt)}`
            : 'Pending';

    const hasFailedStitch = routingDecisions.some((d) => d.outcome === StitchRoutingOutcome.FAILED);
    const matchedStitches = routingDecisions.filter(
      (d) => d.outcome === StitchRoutingOutcome.MATCHED,
    );
    const filteredStitches = routingDecisions.filter(
      (d) => d.outcome === StitchRoutingOutcome.FILTERED,
    );
    const stitchState: PipelineStepState = hasFailedStitch
      ? 'failed'
      : matchedStitches.length > 0
        ? 'completed'
        : 'skipped';
    const stitchSummary = hasFailedStitch
      ? 'Routing failed'
      : matchedStitches.length > 0
        ? `${matchedStitches.length} ${matchedStitches.length === 1 ? 'rule' : 'rules'} matched`
        : filteredStitches.length > 0
          ? `${filteredStitches.length} filtered`
          : scoped.isBatchSharedStitch
            ? 'Batch scoped'
            : 'No active stitch';

    const failedOutbounds = outboundRecords.filter(isOutboundFailed);
    const deliveredOutbounds = outboundRecords.filter(isOutboundDelivered);
    const outboundState: PipelineStepState =
      failedOutbounds.length > 0
        ? 'failed'
        : deliveredOutbounds.length > 0
          ? 'completed'
          : outboundRecords.length > 0
            ? 'pending'
            : 'skipped';
    const outboundSummary =
      failedOutbounds.length > 0
        ? `Failed${failedOutbounds[0]?.responseStatusCode ? ` · HTTP ${failedOutbounds[0].responseStatusCode}` : ''}`
        : deliveredOutbounds.length > 0
          ? `Delivered${deliveredOutbounds[0]?.responseStatusCode ? ` · HTTP ${deliveredOutbounds[0].responseStatusCode}` : ''}`
          : outboundRecords.length > 0
            ? 'In flight'
            : scoped.isBatchSharedOutbound
              ? 'Batch scoped'
              : 'Not routed';

    return [
      {
        id: 'inbound',
        stepNumber: 1,
        label: 'Inbound',
        state: inboundState,
        summary: inboundSummary,
      },
      {
        id: 'stitch',
        stepNumber: 2,
        label: 'Stitch Routing',
        state: stitchState,
        summary: stitchSummary,
      },
      {
        id: 'outbound',
        stepNumber: 3,
        label: 'Outbound',
        state: outboundState,
        summary: outboundSummary,
      },
    ];
  }, [
    inbound,
    outboundRecords,
    record,
    routingDecisions,
    scoped.isBatchSharedOutbound,
    scoped.isBatchSharedStitch,
    validationIssues.length,
  ]);

  return (
    <div className="space-y-6">
      <nav
        aria-label="Pipeline stages"
        className="grid grid-cols-1 gap-2 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)_auto_minmax(0,1fr)] sm:items-center"
      >
        {steps.map((step, index) => {
          const isActive = step.id === activeStage;
          return (
            <React.Fragment key={step.id}>
              <button
                type="button"
                aria-current={isActive ? 'step' : undefined}
                onClick={() => handleSelectStage(step.id)}
                className={`flex min-w-0 items-center justify-between gap-3 rounded-lg border px-4 py-3 text-left transition-colors ${
                  isActive
                    ? 'border-primary bg-primary/[0.04] ring-1 ring-primary/25'
                    : 'border-input bg-card hover:border-foreground/30'
                }`}
              >
                <div className="min-w-0 space-y-0.5">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[11px] font-medium text-muted-foreground">
                      {step.stepNumber}.
                    </span>
                    <span className="truncate text-sm font-medium text-foreground">
                      {step.label}
                    </span>
                  </div>
                  <div className="truncate text-xs text-muted-foreground">{step.summary}</div>
                </div>
                <StepStateIcon state={step.state} />
              </button>

              {index < steps.length - 1 ? (
                <ChevronRight
                  aria-hidden="true"
                  className="hidden h-4 w-4 shrink-0 text-muted-foreground/50 sm:block"
                />
              ) : null}
            </React.Fragment>
          );
        })}
      </nav>

      {activeStage === 'inbound' ? (
        <InboundStageView
          record={record}
          connectionDisplayName={connectionDisplayName}
          entityDisplayName={entityDisplayName}
          inbound={inbound}
          replica={replica}
          traceId={trace?.traceId ?? ''}
          validationIssues={validationIssues}
          canReadRaw={canReadRaw}
          hasUnhydratedS3={hasUnhydratedS3}
          onHydrateS3={onHydrateS3}
        />
      ) : null}

      {activeStage === 'stitch' ? (
        <StitchStageView
          routingDecisions={routingDecisions}
          isBatchSharedStitch={scoped.isBatchSharedStitch}
          onOpenStitchRun={onOpenStitchRun}
        />
      ) : null}

      {activeStage === 'outbound' ? (
        <OutboundStageView
          outboundRecords={outboundRecords}
          entityMappings={entityMappings}
          isBatchSharedOutbound={scoped.isBatchSharedOutbound}
          canReadRaw={canReadRaw}
          canReplay={canReplay}
          isReplayPending={isReplayPending}
          hasUnhydratedS3={hasUnhydratedS3}
          onHydrateS3={onHydrateS3}
          onReplayDelivery={() => onReplayStage(ReplayStage.RETRY_DELIVER)}
        />
      ) : null}

      {lineage.length > 1 ? (
        <FormSection
          title="Replay History"
          description="Previous and replayed execution runs for this record."
        >
          <DataTable
            variant="grid"
            data={lineage}
            columns={LINEAGE_COLUMNS}
            getRowId={(item) => item.traceId}
            ariaLabel="Replay history"
            emptyTitle="No replay history."
            pageSize={10}
            onRowClick={
              onSelectLineageTrace ? (row) => onSelectLineageTrace(row.traceId) : undefined
            }
            getRowHref={getLineageTraceHref ? (row) => getLineageTraceHref(row.traceId) : undefined}
          />
        </FormSection>
      ) : null}
    </div>
  );
}
