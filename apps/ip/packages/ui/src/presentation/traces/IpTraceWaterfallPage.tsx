import {
  type ApiProblem,
  Button,
  ConfirmActionDialog,
  CopyableIdPill,
  LineageTree,
  type LineageTreeNode,
  PageHeader,
  ReplayBadge,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  StatusBadge,
} from '@soopa/ui';
import { Edit3, Network, RotateCcw } from 'lucide-react';
import React, { useMemo, useState } from 'react';
import { toast } from 'sonner';
import {
  useIpTraceLineageQuery,
  useIpTraceQuery,
  useReplayTransactionMutation,
} from '../../application/use-trace-queries';
import { IpCapability } from '../../domain/capabilities';
import {
  PipelineLayer,
  type PipelineLayerValue,
  ReplayStage,
  type ReplayStageValue,
} from '../../domain/enums';
import {
  computePipelineWaterfallSummary,
  deriveEligibleReplayStages,
} from '../../domain/replay/derive-replay-eligibility';
import type { IpTrace, IpTraceLineageItem } from '../../domain/trace';
import { isReplayStageValue } from '../../domain/type-guards';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { FiveLayerStageStrip } from '../shared/FiveLayerStagePill';
import {
  formatLayerLabel,
  formatRelativeTimestamp,
  formatReplayStageLabel,
  mapTraceStatusTone,
} from '../shared/status-mapping';
import { ModifyAndReplaySheet } from './ModifyAndReplaySheet';
import { TraceWaterfallStageContent } from './TraceWaterfallStages';

export interface IpTraceWaterfallPageProps {
  readonly traceId: string;
}

function toLineageNodes(items: readonly IpTraceLineageItem[]): LineageTreeNode[] {
  return items.map((item) => ({
    id: item.traceId,
    parentId: item.parentTraceId,
    title: item.traceId,
    subtitle: `${formatLayerLabel(item.primaryLayer)} · ${formatRelativeTimestamp(item.createdAt)}`,
    statusLabel: item.status,
    statusTone: mapTraceStatusTone(item.status),
    replayCount: item.replayCount,
    timestamp: item.createdAt ?? undefined,
  }));
}

function ReplayActionControls({
  trace,
  authorizedModifiableStages,
  onNavigateTrace,
  onOpenModifyStudio,
  onProblem,
}: {
  readonly trace: IpTrace;
  readonly authorizedModifiableStages: readonly ReplayStageValue[];
  readonly onNavigateTrace: (traceId: string) => void;
  readonly onOpenModifyStudio: () => void;
  readonly onProblem: (problem: ApiProblem | null) => void;
}) {
  const eligibility = useMemo(() => deriveEligibleReplayStages(trace), [trace]);
  const [stageOverride, setStageOverride] = useState<ReplayStageValue | null>(null);
  const [confirmReplayOpen, setConfirmReplayOpen] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const selectedStage = stageOverride ?? eligibility.recommendedStage ?? eligibility.stages[0];
  const replayMutation = useReplayTransactionMutation();

  if (!selectedStage) {
    return null;
  }

  const handleReplay = async (): Promise<void> => {
    onProblem(null);
    setConfirmError(null);
    const res = await replayMutation.mutateAsync({
      traceId: trace.traceId,
      stage: selectedStage,
    });
    if (!res.ok) {
      setConfirmError(res.error.message);
      onProblem(res.error);
      return;
    }
    setConfirmReplayOpen(false);
    toast.success(`Spawned child trace ${res.value.newTraceId}`);
    onNavigateTrace(res.value.newTraceId);
  };

  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="w-60">
        <Select
          value={selectedStage}
          onValueChange={(val) => {
            if (isReplayStageValue(val)) {
              setStageOverride(val);
            }
          }}
        >
          <SelectTrigger aria-label="Select deterministic replay stage" className="h-9 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {eligibility.stages.map((st) => (
              <SelectItem key={st} value={st}>
                {formatReplayStageLabel(st)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <Button
        type="button"
        size="sm"
        disabled={replayMutation.isPending}
        onClick={() => {
          setConfirmError(null);
          setConfirmReplayOpen(true);
        }}
        className="gap-1.5"
      >
        <RotateCcw className="h-3.5 w-3.5" />
        <span>{replayMutation.isPending ? 'Replaying...' : 'Deterministic Replay'}</span>
      </Button>

      <ConfirmActionDialog
        open={confirmReplayOpen}
        onOpenChange={(next) => {
          if (!next) setConfirmError(null);
          setConfirmReplayOpen(next);
        }}
        title="Trigger Deterministic Replay"
        description={
          <>
            Spawn a replay trace from stage{' '}
            <span className="font-semibold text-foreground">
              {formatReplayStageLabel(selectedStage)}
            </span>{' '}
            for <span className="font-mono text-foreground">{trace.traceId}</span>? Downstream
            execution will run against live tenant configuration.
          </>
        }
        confirmLabel="Confirm Replay"
        pendingLabel="Replaying..."
        isPending={replayMutation.isPending}
        errorMessage={confirmError}
        onConfirm={() => void handleReplay()}
      />

      {authorizedModifiableStages.length > 0 ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onOpenModifyStudio}
          className="gap-1.5"
        >
          <Edit3 className="h-3.5 w-3.5" />
          <span>Modify & Replay</span>
        </Button>
      ) : null}
    </div>
  );
}

function TraceWaterfallBody({
  trace,
  lineageItems,
  hydratePayloads,
  onHydrateS3,
  onProblem,
}: {
  readonly trace: IpTrace;
  readonly lineageItems: readonly IpTraceLineageItem[];
  readonly hydratePayloads: boolean;
  readonly onHydrateS3: () => void;
  readonly onProblem: (problem: ApiProblem | null) => void;
}) {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReplayTraces = hasCapability(IpCapability.FLOWS_WRITE);
  const canReadRaw = hasCapability(IpCapability.RECORDS_RAW_READ);
  const defaultLayer = canReadRaw ? PipelineLayer.L1_INGEST : PipelineLayer.L3_NORMALIZE;
  const [activeLayer, setActiveLayer] = useState<PipelineLayerValue>(defaultLayer);
  const [modifyOpen, setModifyOpen] = useState(false);

  const waterfallSummary = useMemo(() => computePipelineWaterfallSummary(trace), [trace]);
  const eligibility = useMemo(() => deriveEligibleReplayStages(trace), [trace]);
  const authorizedModifiableStages = useMemo(
    () =>
      canReadRaw
        ? eligibility.modifiableStages
        : eligibility.modifiableStages.filter((stage) => stage !== ReplayStage.RETRY_INGEST),
    [canReadRaw, eligibility.modifiableStages],
  );
  const lineageNodes = useMemo(() => toLineageNodes(lineageItems), [lineageItems]);
  const hasLineage = lineageNodes.length > 0;

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge label={trace.status} tone={mapTraceStatusTone(trace.status)} />
          <ReplayBadge count={trace.replayCount} />
          <CopyableIdPill value={trace.traceId} prefixLabel="Trace" />
          {trace.correlationId ? (
            <CopyableIdPill value={trace.correlationId} prefixLabel="Correlation" />
          ) : null}
          <CopyableIdPill value={trace.originalTraceId} prefixLabel="Root" truncateLength={16} />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              if (navigation.toTraceStitches) {
                navigation.toTraceStitches(trace.traceId);
                return;
              }
              const targetWf = trace.outboundRecords?.[0]?.appId;
              if (targetWf) {
                navigation.toStitchDefinition(targetWf, { traceId: trace.traceId });
              } else {
                navigation.toStitches();
              }
            }}
            className="gap-1.5"
          >
            <Network aria-hidden="true" className="h-3.5 w-3.5 text-brand-ink" />
            <span>Workflow (Stitches) Canvas</span>
          </Button>

          {canReplayTraces ? (
            <ReplayActionControls
              trace={trace}
              authorizedModifiableStages={authorizedModifiableStages}
              onNavigateTrace={(nextId) => navigation.toTraceDetail(nextId)}
              onOpenModifyStudio={() => setModifyOpen(true)}
              onProblem={onProblem}
            />
          ) : null}
        </div>
      </div>

      <FiveLayerStageStrip
        layers={waterfallSummary.layers}
        activeLayer={activeLayer}
        onSelectLayer={setActiveLayer}
      />

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {hasLineage ? (
          <div className="xl:col-span-4">
            <LineageTree
              nodes={lineageNodes}
              activeNodeId={trace.traceId}
              onSelectNode={(nextId) => navigation.toTraceDetail(nextId)}
            />
          </div>
        ) : null}

        <div className={hasLineage ? 'xl:col-span-8' : 'xl:col-span-12'}>
          <TraceWaterfallStageContent
            activeLayer={activeLayer}
            trace={trace}
            hasUnhydratedS3={!hydratePayloads && waterfallSummary.hasUnhydratedS3Payloads}
            onHydrateS3={onHydrateS3}
            onOpenStitches={() => navigation.toStitches()}
            onOpenRun={(runId) => navigation.toStitchRun(runId)}
          />
        </div>
      </div>

      {canReplayTraces && authorizedModifiableStages.length > 0 ? (
        <ModifyAndReplaySheet
          open={modifyOpen}
          onOpenChange={setModifyOpen}
          trace={trace}
          modifiableStages={authorizedModifiableStages}
          onReplayCreated={(newTraceId) => navigation.toTraceDetail(newTraceId)}
        />
      ) : null}
    </>
  );
}

export function IpTraceWaterfallPage({ traceId }: IpTraceWaterfallPageProps) {
  const { navigation } = useIpWorkspace();
  const [hydratePayloads, setHydratePayloads] = useState(false);
  const [actionProblem, setActionProblem] = useState<ApiProblem | null>(null);
  const [prevTraceId, setPrevTraceId] = useState(traceId);

  if (traceId !== prevTraceId) {
    setPrevTraceId(traceId);
    setHydratePayloads(false);
    setActionProblem(null);
  }

  const traceView = useIpTraceQuery(traceId, hydratePayloads);
  const lineageView = useIpTraceLineageQuery(traceId);
  const trace = traceView.data;
  const combinedProblem = actionProblem ?? traceView.problem ?? lineageView.problem;

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Trace ${traceId}`}
        backButton={{
          label: 'Back to Traces Timeline',
          onClick: () => navigation.toTraces(),
        }}
      />

      <ApiProblemBanner
        problem={combinedProblem}
        onRetry={() => {
          setActionProblem(null);
          void traceView.refetch();
          void lineageView.refetch();
        }}
      />

      {traceView.isLoading ? (
        <div className="space-y-4">
          <Skeleton className="h-24 w-full rounded-xl" />
          <Skeleton className="h-80 w-full rounded-xl" />
        </div>
      ) : traceView.problem && !trace ? null : !trace ? (
        <div className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
          Trace <span className="font-mono text-foreground">{traceId}</span> was not found.
        </div>
      ) : (
        <TraceWaterfallBody
          key={trace.traceId}
          trace={trace}
          lineageItems={lineageView.data ?? []}
          hydratePayloads={hydratePayloads}
          onHydrateS3={() => setHydratePayloads(true)}
          onProblem={setActionProblem}
        />
      )}
    </div>
  );
}
