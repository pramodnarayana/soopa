import {
  type ApiProblem,
  Badge,
  Button,
  ConfirmActionDialog,
  CopyableIdPill,
  DataTable,
  FormSection,
  formatRelativeTime,
  formatUtcTimestamp,
  PageHeader,
  ReplayBadge,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  StatusBadge,
  StatusTone,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@soopa/ui';
import { useQueryClient } from '@tanstack/react-query';
import type { ColumnDef } from '@tanstack/react-table';
import { Edit3, RefreshCw, RotateCcw } from 'lucide-react';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { ipQueryKeys } from '../../application/query-keys';
import { useConnectionDetailQuery } from '../../application/use-connection-queries';
import { useNormalizedRecordsQuery } from '../../application/use-record-queries';
import {
  useIpTraceLineageQuery,
  useIpTraceQuery,
  useReplayTransactionMutation,
} from '../../application/use-trace-queries';
import { IpCapability } from '../../domain/capabilities';
import { ReplayStage, type ReplayStageValue } from '../../domain/enums';
import {
  deriveEligibleReplayStages,
  filterAuthorizedReplayStages,
} from '../../domain/replay/derive-replay-eligibility';
import type {
  IpEntityRecordPipelineStage,
  IpTraceDetailSourceView,
  IpTraceDetailTab,
} from '../../domain/search-params';
import type { IpTrace, IpTraceLineageItem, NormalizedRecord } from '../../domain/trace';
import {
  hasUnhydratedS3Payloads,
  isOutboundDelivered,
  isOutboundFailed,
} from '../../domain/trace-helpers';
import { isReplayStageValue } from '../../domain/type-guards';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { RecordPipelinePanel } from '../records/RecordPipelinePanel';
import {
  convertReplicaToNormalizedRecord,
  formatRecordFieldLabel,
  INTERNAL_METADATA_KEYS,
  REPLICA_CANONICAL_TYPE_PREFIX,
  type ScopedRecordTrace,
  scopeTraceToRecord,
  stripReplicaTypePrefix,
} from '../records/record-detail-model';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import {
  formatRecordValueNode,
  ReadOnlyFieldGrid,
  type ReadOnlyFieldItem,
} from '../shared/ReadOnlyFieldGrid';
import { formatReplayStageLabel, mapTraceStatusTone } from '../shared/status-mapping';
import { UNDERLINE_TAB_TRIGGER_CLASS } from '../shared/tab-styles';
import {
  buildValidationIssueRows,
  ValidationIssuesSection,
} from '../shared/ValidationIssuesSection';
import { ModifyAndReplaySheet } from './ModifyAndReplaySheet';

export interface IpTraceWaterfallPageProps {
  readonly traceId: string;
  readonly initialTab?: IpTraceDetailTab;
  readonly initialStage?: IpEntityRecordPipelineStage;
  readonly from?: IpTraceDetailSourceView;
  readonly connectionId?: string;
  readonly streamName?: string;
  readonly onTabChange?: (tab: IpTraceDetailTab) => void;
  readonly onStageChange?: (stage: IpEntityRecordPipelineStage) => void;
}

function resolveBatchRecords(
  trace: IpTrace,
  canonicalRecords: readonly NormalizedRecord[],
  canReadCanonical: boolean,
  canReadRaw: boolean,
  isCanonicalLoading: boolean,
): readonly NormalizedRecord[] {
  if (isCanonicalLoading) {
    return [];
  }
  if (canReadCanonical && canonicalRecords.length > 0) {
    return canonicalRecords;
  }
  if (!canReadRaw) {
    return [];
  }
  return trace.replicaRecords.map(convertReplicaToNormalizedRecord);
}

function derivePreviewAttributeKeys(records: readonly NormalizedRecord[]): readonly string[] {
  const keys: string[] = [];
  const seen = new Set<string>();
  const sourceIdValues = new Set(records.slice(0, 10).map((r) => r.sourceId));
  for (const rec of records.slice(0, 10)) {
    const data = rec.canonicalData;
    if (!data || typeof data !== 'object' || Array.isArray(data)) continue;
    for (const [k, v] of Object.entries(data)) {
      if (INTERNAL_METADATA_KEYS.has(k) || seen.has(k)) continue;
      if (v !== null && typeof v === 'object') continue;
      if (
        typeof v === 'string' &&
        sourceIdValues.has(v) &&
        formatRecordFieldLabel(k) === 'Record ID'
      ) {
        continue;
      }
      seen.add(k);
      keys.push(k);
      if (keys.length >= 4) return keys;
    }
  }
  return keys;
}

function buildRecordDeliveryBadge(scoped: ScopedRecordTrace | undefined): React.JSX.Element {
  const outbounds = scoped?.outboundRecords ?? [];
  if (outbounds.length === 0) {
    return (
      <StatusBadge
        label={scoped?.isBatchSharedOutbound ? 'BATCH SCOPED' : 'NOT ROUTED'}
        tone={StatusTone.NEUTRAL}
      />
    );
  }
  const failed = outbounds.find(isOutboundFailed);
  if (failed) {
    return (
      <StatusBadge
        label={failed.responseStatusCode ? `${failed.responseStatusCode} FAILED` : 'FAILED'}
        tone={StatusTone.CRITICAL}
      />
    );
  }
  if (outbounds.some(isOutboundDelivered)) {
    return <StatusBadge label="DELIVERED" tone={StatusTone.HEALTHY} />;
  }
  return <StatusBadge label="IN FLIGHT" tone={StatusTone.WARNING} />;
}

function resolveExecutionKindLabel(ingestionMode: string | null | undefined): string {
  const upper = (ingestionMode ?? '').toUpperCase();
  if (upper.includes('WEBHOOK') || upper.includes('PUSH')) {
    return 'Webhook Event';
  }
  if (upper.includes('PULL') || upper.includes('SYNC')) {
    return 'Sync Run';
  }
  return 'Execution';
}

function ReplayActionControls({
  trace,
  canReadRaw,
  canReadCanonical,
  authorizedModifiableStages,
  isModifyDisabled = false,
  onNavigateTrace,
  onOpenModifyStudio,
  onProblem,
}: {
  readonly trace: IpTrace;
  readonly canReadRaw: boolean;
  readonly canReadCanonical: boolean;
  readonly authorizedModifiableStages: readonly ReplayStageValue[];
  readonly isModifyDisabled?: boolean;
  readonly onNavigateTrace: (traceId: string) => void;
  readonly onOpenModifyStudio: () => void;
  readonly onProblem: (problem: ApiProblem | null) => void;
}) {
  const eligibility = useMemo(() => deriveEligibleReplayStages(trace), [trace]);
  const authorizedStages = useMemo(
    () =>
      filterAuthorizedReplayStages(eligibility.stages, {
        canReadRaw,
        canReadCanonical,
      }),
    [canReadCanonical, canReadRaw, eligibility.stages],
  );
  const [stageOverride, setStageOverride] = useState<ReplayStageValue | null>(null);
  const [confirmReplayOpen, setConfirmReplayOpen] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const recommendedAuthorized =
    eligibility.recommendedStage && authorizedStages.includes(eligibility.recommendedStage)
      ? eligibility.recommendedStage
      : null;
  const effectiveOverride =
    stageOverride && authorizedStages.includes(stageOverride) ? stageOverride : null;
  const selectedStage = effectiveOverride ?? recommendedAuthorized ?? authorizedStages[0];
  const replayMutation = useReplayTransactionMutation();

  if (!selectedStage && authorizedModifiableStages.length === 0) {
    return null;
  }

  const handleReplay = async (): Promise<void> => {
    if (!selectedStage) {
      return;
    }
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
    toast.success(`Spawned replay run ${res.value.newTraceId}`);
    onNavigateTrace(res.value.newTraceId);
  };

  return (
    <div className="flex flex-wrap items-center gap-2">
      {selectedStage ? (
        <>
          <div className="w-52">
            <Select
              value={selectedStage}
              onValueChange={(val) => {
                if (isReplayStageValue(val)) {
                  setStageOverride(val);
                }
              }}
            >
              <SelectTrigger aria-label="Select deterministic replay stage" className="h-8 text-xs">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {authorizedStages.map((st) => (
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
            className="h-8 gap-1.5 text-xs"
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
                Spawn a replay execution from stage{' '}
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
        </>
      ) : null}

      {authorizedModifiableStages.length > 0 ? (
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={isModifyDisabled}
          onClick={onOpenModifyStudio}
          className="h-8 gap-1.5 text-xs"
        >
          <Edit3 className="h-3.5 w-3.5" />
          <span>Modify &amp; Replay</span>
        </Button>
      ) : null}
    </div>
  );
}

function BatchExecutionBody({
  trace,
  lineageItems,
  connectionDisplayName,
  entityDisplayName,
  rawStreamName,
  hydratePayloads,
  isHydratingS3,
  hydrationProblem,
  initialTab = 'records',
  initialStage,
  navContext,
  onTabChange,
  onStageChange,
  onHydrateS3,
  onProblem,
}: {
  readonly trace: IpTrace;
  readonly lineageItems: readonly IpTraceLineageItem[];
  readonly connectionDisplayName: string;
  readonly entityDisplayName: string;
  readonly rawStreamName: string;
  readonly hydratePayloads: boolean;
  readonly isHydratingS3: boolean;
  readonly hydrationProblem: ApiProblem | null;
  readonly initialTab?: IpTraceDetailTab;
  readonly initialStage?: IpEntityRecordPipelineStage;
  readonly navContext: {
    readonly from?: IpTraceDetailSourceView;
    readonly connectionId?: string;
    readonly stream?: string;
  };
  readonly onTabChange?: (tab: IpTraceDetailTab) => void;
  readonly onStageChange?: (stage: IpEntityRecordPipelineStage) => void;
  readonly onHydrateS3: () => void;
  readonly onProblem: (problem: ApiProblem | null) => void;
}) {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReplayTraces = hasCapability(IpCapability.FLOWS_WRITE);
  const canReadCanonical = hasCapability(IpCapability.RECORDS_CANONICAL_READ);
  const canReadRaw = hasCapability(IpCapability.RECORDS_RAW_READ);
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canInspectRecords = canReadCanonical || canReadRaw;

  const [activeTab, setActiveTab] = useState<IpTraceDetailTab>(initialTab);
  const [modifyOpen, setModifyOpen] = useState(false);

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab]);

  const replayMutation = useReplayTransactionMutation();
  const eligibility = useMemo(() => deriveEligibleReplayStages(trace), [trace]);

  const effectiveRecordsTraceId = trace.canonicalRefs[0]?.traceId ?? trace.traceId;
  const uniqueCanonicalTypes = useMemo(
    () => Array.from(new Set(trace.canonicalRefs.map((ref) => ref.canonicalType))),
    [trace.canonicalRefs],
  );
  const isCanonicalRefStageTruncated = trace.canonicalRefs.length >= 200;
  const singleCanonicalTypeHint =
    !isCanonicalRefStageTruncated && uniqueCanonicalTypes.length === 1
      ? uniqueCanonicalTypes[0]
      : undefined;
  const shouldLoadCanonicalRecords = canReadCanonical && trace.canonicalRefs.length > 0;
  const batchCanonicalQuery = useNormalizedRecordsQuery(
    {
      traceId: effectiveRecordsTraceId,
      canonicalType: singleCanonicalTypeHint,
      limit: 200,
    },
    shouldLoadCanonicalRecords,
  );
  const isBatchLoading = shouldLoadCanonicalRecords && batchCanonicalQuery.isLoading;
  const canonicalRecords = batchCanonicalQuery.data ?? [];
  const seedCanonicalRecord =
    canReadCanonical && !batchCanonicalQuery.problem ? canonicalRecords.at(-1) : undefined;

  const authorizedModifiableStages = useMemo(
    () =>
      eligibility.modifiableStages.filter((stage) => {
        if (stage === ReplayStage.RETRY_INGEST) return canReadRaw;
        if (stage === ReplayStage.RETRY_STITCH) {
          return canReadCanonical && Boolean(seedCanonicalRecord);
        }
        return false;
      }),
    [canReadCanonical, canReadRaw, eligibility.modifiableStages, seedCanonicalRecord],
  );

  const batchRecords = useMemo(
    () =>
      resolveBatchRecords(trace, canonicalRecords, canReadCanonical, canReadRaw, isBatchLoading),
    [trace, canonicalRecords, canReadCanonical, canReadRaw, isBatchLoading],
  );
  const displayedRecordCount =
    batchRecords.length > 0 ? batchRecords.length : trace.canonicalRefs.length;
  const scopedByRecordId = useMemo(
    () => new Map(batchRecords.map((rec) => [rec.id, scopeTraceToRecord(trace, rec)])),
    [batchRecords, trace],
  );
  const previewKeys = useMemo(() => derivePreviewAttributeKeys(batchRecords), [batchRecords]);

  const validationIssues = useMemo(
    () => buildValidationIssueRows(trace.replicaRejections, trace.normalizationRejections),
    [trace.replicaRejections, trace.normalizationRejections],
  );

  const summaryItems = useMemo<readonly ReadOnlyFieldItem[]>(() => {
    const inbound = trace.inboundRecord;
    const items: ReadOnlyFieldItem[] = [
      {
        key: 'entity',
        label: 'Entity',
        value: <span className="font-medium text-foreground">{entityDisplayName}</span>,
      },
      {
        key: 'connection',
        label: 'Connection',
        value: <span className="font-medium text-foreground">{connectionDisplayName}</span>,
      },
      {
        key: 'status',
        label: 'Status',
        value: <StatusBadge label={trace.status} tone={mapTraceStatusTone(trace.status)} />,
      },
      {
        key: 'records_count',
        label: 'Records Synced',
        value: (
          <span className="font-mono text-sm font-medium tabular-nums text-foreground">
            {displayedRecordCount.toLocaleString()}
          </span>
        ),
      },
      {
        key: 'outbound_count',
        label: 'Outbound Deliveries',
        value: (
          <span className="font-mono text-sm font-medium tabular-nums text-foreground">
            {trace.outboundRecords.length.toLocaleString()}
          </span>
        ),
      },
      {
        key: 'issues_count',
        label: 'Validation Issues',
        value: (
          <span
            className={`font-mono text-sm font-medium tabular-nums ${
              validationIssues.length > 0 ? 'text-destructive' : 'text-foreground'
            }`}
          >
            {validationIssues.length.toLocaleString()}
          </span>
        ),
      },
    ];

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
          label: 'Started At',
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
    }

    items.push({
      key: 'trace_id',
      label: 'Trace ID',
      value: <CopyableIdPill value={trace.traceId} truncateLength={18} />,
    });

    if (trace.correlationId) {
      items.push({
        key: 'correlation_id',
        label: 'Correlation ID',
        value: <CopyableIdPill value={trace.correlationId} truncateLength={18} />,
      });
    }

    return items;
  }, [
    displayedRecordCount,
    connectionDisplayName,
    entityDisplayName,
    trace,
    validationIssues.length,
  ]);

  const recordColumns = useMemo<readonly ColumnDef<NormalizedRecord, unknown>[]>(() => {
    const cols: ColumnDef<NormalizedRecord, unknown>[] = [
      {
        id: 'sourceId',
        header: 'Record ID',
        cell: ({ row }) => <CopyableIdPill value={row.original.sourceId} truncateLength={18} />,
      },
      ...previewKeys.map<ColumnDef<NormalizedRecord, unknown>>((key) => ({
        id: `attr_${key}`,
        header: formatRecordFieldLabel(key),
        cell: ({ row }) => formatRecordValueNode(row.original.canonicalData?.[key]),
      })),
      {
        id: 'delivery',
        header: 'Delivery',
        cell: ({ row }) => buildRecordDeliveryBadge(scopedByRecordId.get(row.original.id)),
      },
      {
        id: 'normalizedAt',
        header: 'Synced At',
        cell: ({ row }) => (
          <span
            className="font-mono text-xs tabular-nums text-muted-foreground"
            title={formatUtcTimestamp(row.original.normalizedAt)}
          >
            {formatRelativeTime(row.original.normalizedAt)}
          </span>
        ),
      },
    ];
    return cols;
  }, [previewKeys, scopedByRecordId]);

  const buildRecordNavParams = useCallback(
    (rec: NormalizedRecord) => ({
      connectionId: rec.connectionId || trace.inboundRecord?.connectionId || undefined,
      stream: rawStreamName || stripReplicaTypePrefix(rec.canonicalType),
      canonicalType: rec.canonicalType.startsWith(REPLICA_CANONICAL_TYPE_PREFIX)
        ? undefined
        : rec.canonicalType,
      traceId: trace.traceId,
      from: 'trace' as const,
    }),
    [rawStreamName, trace.inboundRecord?.connectionId, trace.traceId],
  );

  const handleOpenRecord = useCallback(
    (rec: NormalizedRecord) => {
      if (canInspectRecords && navigation.toRecordDetail) {
        navigation.toRecordDetail(rec.id, buildRecordNavParams(rec));
      }
    },
    [buildRecordNavParams, canInspectRecords, navigation],
  );

  const resolveRecordRowHref = useCallback(
    (rec: NormalizedRecord): string | undefined =>
      canInspectRecords
        ? navigation.getRecordDetailHref?.(rec.id, buildRecordNavParams(rec))
        : undefined,
    [buildRecordNavParams, canInspectRecords, navigation],
  );

  const handleReplayStage = async (stage: ReplayStageValue) => {
    onProblem(null);
    const res = await replayMutation.mutateAsync({ traceId: trace.traceId, stage });
    if (res.ok) {
      toast.success(`Spawned replay run ${res.value.newTraceId}`);
      navigation.toTraceDetail(res.value.newTraceId, navContext);
    } else {
      onProblem(res.error);
      toast.error(res.error.message || 'Replay request failed.');
    }
  };

  const hasUnhydratedS3 = canReadRaw && !hydratePayloads && hasUnhydratedS3Payloads(trace);

  return (
    <>
      {canReplayTraces ? (
        <div className="flex flex-wrap items-center justify-end gap-2">
          <ReplayActionControls
            trace={trace}
            canReadRaw={canReadRaw}
            canReadCanonical={canReadCanonical}
            authorizedModifiableStages={authorizedModifiableStages}
            isModifyDisabled={isBatchLoading}
            onNavigateTrace={(nextId) => navigation.toTraceDetail(nextId, navContext)}
            onOpenModifyStudio={() => setModifyOpen(true)}
            onProblem={onProblem}
          />
        </div>
      ) : null}

      <Tabs
        value={activeTab}
        onValueChange={(next) => {
          if (next === 'records' || next === 'pipeline') {
            setActiveTab(next);
            onTabChange?.(next);
          }
        }}
        className="w-full space-y-6"
      >
        <TabsList className="h-auto w-full justify-start gap-7 rounded-none border-b border-border bg-transparent p-0">
          <TabsTrigger value="records" className={UNDERLINE_TAB_TRIGGER_CLASS}>
            <span>Records ({displayedRecordCount})</span>
          </TabsTrigger>
          <TabsTrigger value="pipeline" className={UNDERLINE_TAB_TRIGGER_CLASS}>
            <span>Pipeline</span>
          </TabsTrigger>
        </TabsList>

        <TabsContent value="records" className="m-0 space-y-6 outline-none">
          <FormSection
            title="Run Summary"
            description="Batch execution metrics and timing for this execution."
          >
            <ReadOnlyFieldGrid items={summaryItems} />
          </FormSection>

          <ValidationIssuesSection issues={validationIssues} />

          <FormSection
            title="Synced Records"
            description="Click any record to inspect its fields and delivery pipeline."
            actions={
              canInspectRecords ? (
                <Badge variant="secondary" className="font-mono text-[11px]">
                  {displayedRecordCount} {displayedRecordCount === 1 ? 'record' : 'records'}
                </Badge>
              ) : undefined
            }
          >
            {!canInspectRecords ? (
              <IpAccessRestrictedCard
                title="Record data restricted"
                description="Inspecting synced records requires canonical or raw record read permissions in this tenant."
                requiredCapability={IpCapability.RECORDS_CANONICAL_READ}
              />
            ) : (
              <div className="space-y-3">
                <ApiProblemBanner
                  problem={batchCanonicalQuery.problem}
                  onRetry={() => void batchCanonicalQuery.refetch()}
                />
                <DataTable
                  variant="grid"
                  maxHeight="480px"
                  data={batchRecords}
                  columns={recordColumns}
                  getRowId={(rec) => rec.id}
                  isLoading={isBatchLoading}
                  ariaLabel="Synced records in this run"
                  emptyTitle="No records synced in this execution."
                  pageSize={25}
                  onRowClick={navigation.toRecordDetail ? handleOpenRecord : undefined}
                  getRowHref={navigation.getRecordDetailHref ? resolveRecordRowHref : undefined}
                />
              </div>
            )}
          </FormSection>
        </TabsContent>

        <TabsContent value="pipeline" className="m-0 outline-none">
          <RecordPipelinePanel
            record={null}
            connectionDisplayName={connectionDisplayName}
            entityDisplayName={entityDisplayName}
            trace={trace}
            lineage={lineageItems}
            canReadRaw={canReadRaw}
            canReplay={canReplayTraces && canReadRaw}
            isReplayPending={replayMutation.isPending}
            hasUnhydratedS3={hasUnhydratedS3}
            onHydrateS3={onHydrateS3}
            onOpenStitchRun={canReadFlows ? (runId) => navigation.toStitchRun(runId) : undefined}
            onSelectLineageTrace={(nextTraceId) =>
              navigation.toTraceDetail(nextTraceId, navContext)
            }
            getLineageTraceHref={(nextTraceId) =>
              navigation.getTraceHref?.(nextTraceId, navContext)
            }
            initialStage={initialStage}
            onStageChange={onStageChange}
            onReplayStage={(stage) => void handleReplayStage(stage)}
          />
        </TabsContent>
      </Tabs>

      {canReplayTraces && authorizedModifiableStages.length > 0 ? (
        <ModifyAndReplaySheet
          open={modifyOpen}
          onOpenChange={setModifyOpen}
          trace={trace}
          modifiableStages={authorizedModifiableStages}
          seedCanonicalData={seedCanonicalRecord?.canonicalData}
          targetRecordId={seedCanonicalRecord?.id}
          onHydrateS3={canReadRaw ? onHydrateS3 : undefined}
          isHydratingS3={isHydratingS3}
          hydrationProblem={hydrationProblem}
          onReplayCreated={(newTraceId) => navigation.toTraceDetail(newTraceId, navContext)}
        />
      ) : null}
    </>
  );
}

export function IpTraceWaterfallPage({
  traceId,
  initialTab = 'records',
  initialStage,
  from,
  connectionId: initialConnectionId,
  streamName: initialStreamName,
  onTabChange,
  onStageChange,
}: IpTraceWaterfallPageProps) {
  const { tenantId, navigation, hasCapability } = useIpWorkspace();
  const queryClient = useQueryClient();
  const canReadTraces = hasCapability(IpCapability.TRACES_READ);
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canReadRaw = hasCapability(IpCapability.RECORDS_RAW_READ);
  const [hydratePayloads, setHydratePayloads] = useState(false);
  const [actionProblem, setActionProblem] = useState<ApiProblem | null>(null);
  const [prevTraceId, setPrevTraceId] = useState(traceId);

  if (traceId !== prevTraceId) {
    setPrevTraceId(traceId);
    setHydratePayloads(false);
    setActionProblem(null);
  }

  const traceView = useIpTraceQuery(traceId, hydratePayloads && canReadRaw, canReadTraces);
  const lineageView = useIpTraceLineageQuery(traceId, canReadTraces);
  const trace = traceView.data;
  const combinedProblem = actionProblem ?? traceView.problem ?? lineageView.problem;

  const rawConnectionId =
    initialConnectionId ??
    trace?.inboundRecord?.connectionId ??
    (canReadRaw ? trace?.replicaRecords[0]?.connectionId : undefined) ??
    '';
  const rawStreamName =
    initialStreamName ??
    trace?.inboundRecord?.streamName ??
    (canReadRaw ? trace?.replicaRecords[0]?.stream : undefined) ??
    (trace?.canonicalRefs[0]
      ? stripReplicaTypePrefix(trace.canonicalRefs[0].canonicalType)
      : undefined) ??
    '';
  const connectionQuery = useConnectionDetailQuery(
    canReadTraces && canReadFlows ? rawConnectionId : '',
  );

  const executionKind = resolveExecutionKindLabel(trace?.inboundRecord?.ingestionMode);
  const entityDisplayName = rawStreamName ? formatRecordFieldLabel(rawStreamName) : '—';
  const connectionDisplayName =
    connectionQuery.data?.name ??
    trace?.inboundRecord?.appId ??
    (rawConnectionId || 'Source Connection');
  const pageTitle = rawStreamName
    ? `${formatRecordFieldLabel(rawStreamName)} ${executionKind}`
    : `${executionKind} Detail`;

  const navContext = useMemo(
    () => ({
      from,
      connectionId: initialConnectionId,
      stream: initialStreamName,
    }),
    [from, initialConnectionId, initialStreamName],
  );

  const handleBack = () => {
    if (from === 'overview') {
      navigation.toOverview();
      return;
    }
    if (from === 'explorer' && navigation.toDataExplorer) {
      navigation.toDataExplorer();
      return;
    }
    if (from === 'stitch') {
      navigation.toStitches();
      return;
    }
    if (from === 'traces') {
      navigation.toTraces();
      return;
    }
    if (
      (from === 'entity' || (initialConnectionId && initialStreamName)) &&
      rawConnectionId &&
      rawStreamName &&
      navigation.toConnectionEntityDetail
    ) {
      navigation.toConnectionEntityDetail(rawConnectionId, rawStreamName, 'runs');
      return;
    }
    navigation.toTraces();
  };

  const backLabel =
    from === 'overview'
      ? 'Overview'
      : from === 'explorer'
        ? 'Data Explorer'
        : from === 'stitch'
          ? 'Stitches'
          : from === 'traces'
            ? 'Traces'
            : (from === 'entity' || (initialConnectionId && initialStreamName)) &&
                rawConnectionId &&
                rawStreamName
              ? entityDisplayName
              : 'Traces';

  if (!canReadTraces) {
    return (
      <div className="space-y-6">
        <PageHeader
          title="Execution Detail"
          backButton={{ label: backLabel, onClick: handleBack }}
        />
        <IpAccessRestrictedCard
          title="Trace inspection restricted"
          description="Inspecting sync run traces and execution pipelines requires trace read permissions in this tenant."
          requiredCapability={IpCapability.TRACES_READ}
        />
      </div>
    );
  }

  const timestamp =
    trace?.inboundRecord?.receivedAt ??
    trace?.canonicalRefs[0]?.createdAt ??
    (canReadRaw ? trace?.replicaRecords[0]?.extractedAt : undefined) ??
    null;

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title={pageTitle}
        description={
          trace
            ? `${connectionDisplayName}${trace.inboundRecord ? ` · ${trace.inboundRecord.ingestionMode}` : ''}${timestamp ? ` · ${formatRelativeTime(timestamp)}` : ''}`
            : undefined
        }
        backButton={{
          label: backLabel,
          onClick: handleBack,
        }}
        actions={
          <div className="flex items-center gap-2">
            {trace ? (
              <>
                <StatusBadge label={trace.status} tone={mapTraceStatusTone(trace.status)} />
                <ReplayBadge count={trace.replayCount} />
              </>
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              disabled={traceView.isFetching}
              onClick={() => {
                setActionProblem(null);
                void traceView.refetch();
                void lineageView.refetch();
                void queryClient.invalidateQueries({ queryKey: ipQueryKeys.records.all(tenantId) });
              }}
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${traceView.isFetching ? 'animate-spin' : ''}`}
              />
              <span>Refresh</span>
            </Button>
          </div>
        }
      />

      <ApiProblemBanner
        problem={combinedProblem}
        onRetry={() => {
          setActionProblem(null);
          void traceView.refetch();
          void lineageView.refetch();
          void queryClient.invalidateQueries({ queryKey: ipQueryKeys.records.all(tenantId) });
        }}
      />

      {traceView.isLoading ? (
        <div className="space-y-4">
          <Skeleton className="h-24 w-full rounded-lg" />
          <Skeleton className="h-80 w-full rounded-lg" />
        </div>
      ) : traceView.problem && !trace ? null : !trace ? (
        <div className="space-y-3 rounded-lg border border-border bg-card p-6">
          <div className="text-sm font-medium text-foreground">Execution not found</div>
          <p className="text-xs text-muted-foreground">
            Trace <span className="font-mono text-foreground">{traceId}</span> could not be loaded.
          </p>
        </div>
      ) : (
        <BatchExecutionBody
          key={trace.traceId}
          trace={trace}
          lineageItems={lineageView.data ?? []}
          connectionDisplayName={connectionDisplayName}
          entityDisplayName={entityDisplayName}
          rawStreamName={rawStreamName}
          hydratePayloads={hydratePayloads}
          isHydratingS3={hydratePayloads && traceView.isFetching}
          hydrationProblem={hydratePayloads ? traceView.problem : null}
          initialTab={initialTab}
          initialStage={initialStage}
          navContext={navContext}
          onTabChange={onTabChange}
          onStageChange={onStageChange}
          onHydrateS3={() => setHydratePayloads(true)}
          onProblem={setActionProblem}
        />
      )}
    </div>
  );
}
