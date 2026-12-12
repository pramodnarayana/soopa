import {
  Button,
  formatRelativeTime,
  PageHeader,
  Skeleton,
  StatusBadge,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@soopa/ui';
import { AlertCircle, RefreshCw, RotateCw } from 'lucide-react';
import React, { useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { useConnectionEntitiesQuery } from '../../application/use-connection-entity-queries';
import { useConnectionDetailQuery } from '../../application/use-connection-queries';
import {
  useNormalizedRecordDetailQuery,
  useReplicaRecordDetailQuery,
} from '../../application/use-record-queries';
import {
  useIpTraceLineageQuery,
  useIpTraceQuery,
  useReplayTransactionMutation,
} from '../../application/use-trace-queries';
import { IpCapability } from '../../domain/capabilities';
import type { ReplayStageValue } from '../../domain/enums';
import { isReplayStageAuthorized } from '../../domain/replay/derive-replay-eligibility';
import type {
  IpEntityRecordPipelineStage,
  IpEntityRecordSourceView,
  IpEntityRecordTab,
} from '../../domain/search-params';
import type { NormalizedRecord } from '../../domain/trace';
import { hasUnhydratedS3Payloads } from '../../domain/trace-helpers';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { mapTraceStatusTone } from '../shared/status-mapping';
import { UNDERLINE_TAB_TRIGGER_CLASS } from '../shared/tab-styles';
import { RecordDetailsPanel } from './RecordDetailsPanel';
import { RecordPipelinePanel } from './RecordPipelinePanel';
import {
  convertReplicaToNormalizedRecord,
  formatRecordFieldLabel,
  getRecordFailureInfo,
  REPLICA_CANONICAL_TYPE_PREFIX,
  resolveOverallRecordStatus,
  resolveRecordDisplayTitle,
  scopeTraceToRecord,
  stripReplicaTypePrefix,
} from './record-detail-model';

export interface EntityRecordDetailPageProps {
  readonly recordId: string;
  readonly connectionId?: string;
  readonly streamName?: string;
  readonly canonicalType?: string;
  readonly traceId?: string;
  readonly from?: IpEntityRecordSourceView;
  readonly entity?: string;
  readonly stitchId?: string;
  readonly initialTab?: IpEntityRecordTab;
  readonly initialStage?: IpEntityRecordPipelineStage;
  readonly onTabChange?: (tab: IpEntityRecordTab) => void;
  readonly onStageChange?: (stage: IpEntityRecordPipelineStage) => void;
}

export function EntityRecordDetailPage({
  recordId,
  connectionId: initialConnectionId,
  streamName: initialStreamName,
  canonicalType: explicitCanonicalType,
  traceId: initialTraceId,
  from,
  entity: explorerEntityKey,
  stitchId,
  initialTab = 'data',
  initialStage,
  onTabChange,
  onStageChange,
}: EntityRecordDetailPageProps): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canReadCanonical = hasCapability(IpCapability.RECORDS_CANONICAL_READ);
  const canReadRaw = hasCapability(IpCapability.RECORDS_RAW_READ);
  const canReadTraces = hasCapability(IpCapability.TRACES_READ);
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canReplay = hasCapability(IpCapability.FLOWS_WRITE);

  const [activeTab, setActiveTab] = useState<IpEntityRecordTab>(initialTab);
  const [hydratePayloads, setHydratePayloads] = useState(false);

  useEffect(() => {
    setActiveTab(initialTab);
  }, [initialTab]);

  const effectiveHydrate = hydratePayloads && canReadRaw;

  const initialTraceQuery = useIpTraceQuery(
    initialTraceId ?? '',
    effectiveHydrate,
    canReadTraces && Boolean(initialTraceId),
  );

  const canonicalTypeHint =
    explicitCanonicalType && !explicitCanonicalType.startsWith(REPLICA_CANONICAL_TYPE_PREFIX)
      ? explicitCanonicalType
      : undefined;

  const normalizedDetailQuery = useNormalizedRecordDetailQuery(
    recordId,
    canonicalTypeHint,
    canReadCanonical,
  );

  const canFallbackToTraceReplica =
    canReadRaw &&
    (!canReadCanonical || (!normalizedDetailQuery.isLoading && !normalizedDetailQuery.data));

  const resolvedFromTraceOrNormalized = useMemo<NormalizedRecord | null>(() => {
    if (normalizedDetailQuery.data) {
      return normalizedDetailQuery.data;
    }

    if (canFallbackToTraceReplica) {
      const fromInitialTraceReplica = (initialTraceQuery.data?.replicaRecords ?? []).find(
        (r) => r.id === recordId || r.recordKey === recordId,
      );
      if (fromInitialTraceReplica) {
        return convertReplicaToNormalizedRecord(fromInitialTraceReplica);
      }
    }

    return null;
  }, [canFallbackToTraceReplica, initialTraceQuery.data, normalizedDetailQuery.data, recordId]);

  const shouldFetchReplicaDetail =
    canReadRaw &&
    !resolvedFromTraceOrNormalized &&
    (!canReadCanonical ||
      (!normalizedDetailQuery.isLoading && normalizedDetailQuery.problem?.status === 404));

  const replicaDetailQuery = useReplicaRecordDetailQuery(recordId, shouldFetchReplicaDetail);

  const resolvedRecord = useMemo<NormalizedRecord | null>(() => {
    if (resolvedFromTraceOrNormalized) {
      return resolvedFromTraceOrNormalized;
    }
    if (canReadRaw && replicaDetailQuery.data) {
      return convertReplicaToNormalizedRecord(replicaDetailQuery.data);
    }
    return null;
  }, [canReadRaw, replicaDetailQuery.data, resolvedFromTraceOrNormalized]);

  const effectiveConnectionId = resolvedRecord?.connectionId || initialConnectionId || '';
  const resolvedStreamName =
    initialStreamName ||
    (resolvedRecord ? stripReplicaTypePrefix(resolvedRecord.canonicalType) : null) ||
    explorerEntityKey ||
    null;

  const connectionQuery = useConnectionDetailQuery(canReadFlows ? effectiveConnectionId : '');
  const entitiesQuery = useConnectionEntitiesQuery(
    effectiveConnectionId,
    canReadFlows && Boolean(effectiveConnectionId),
  );

  const entity = useMemo(() => {
    const list = entitiesQuery.data ?? [];
    return (
      (resolvedStreamName ? list.find((e) => e.streamName === resolvedStreamName) : undefined) ??
      list.find(
        (e) =>
          e.canonicalEntityType &&
          resolvedRecord?.canonicalType &&
          e.canonicalEntityType.toLowerCase() === resolvedRecord.canonicalType.toLowerCase(),
      ) ??
      null
    );
  }, [entitiesQuery.data, resolvedStreamName, resolvedRecord?.canonicalType]);

  const effectiveStreamName = entity?.streamName ?? resolvedStreamName;
  const effectiveTraceId = initialTraceId || resolvedRecord?.traceId || '';

  useEffect(() => {
    setHydratePayloads(false);
  }, [effectiveTraceId]);

  const secondaryTraceQuery = useIpTraceQuery(
    effectiveTraceId,
    effectiveHydrate,
    canReadTraces && Boolean(effectiveTraceId) && effectiveTraceId !== (initialTraceId ?? ''),
  );
  const trace =
    effectiveTraceId === (initialTraceId ?? '') ? initialTraceQuery.data : secondaryTraceQuery.data;
  const traceProblem =
    effectiveTraceId === (initialTraceId ?? '')
      ? initialTraceQuery.problem
      : secondaryTraceQuery.problem;
  const lineageQuery = useIpTraceLineageQuery(effectiveTraceId, canReadTraces);
  const lineage = lineageQuery.data ?? [];

  const replayMutation = useReplayTransactionMutation();

  const scopedTrace = useMemo(
    () => scopeTraceToRecord(trace, resolvedRecord),
    [trace, resolvedRecord],
  );
  const failureInfo = useMemo(() => getRecordFailureInfo(trace, scopedTrace), [trace, scopedTrace]);
  const overallStatus = useMemo(
    () => resolveOverallRecordStatus(trace, resolvedRecord, scopedTrace),
    [trace, resolvedRecord, scopedTrace],
  );

  const hasUnhydratedS3 = canReadRaw && !hydratePayloads && hasUnhydratedS3Payloads(trace);
  const normalizationRejections = scopedTrace.normalizationRejections;
  const entityDisplayName = formatRecordFieldLabel(effectiveStreamName ?? 'Record');
  const backLabel =
    from === 'trace'
      ? 'Sync Run'
      : from === 'explorer'
        ? 'Data Explorer'
        : from === 'stitch'
          ? 'Stitch'
          : entityDisplayName;

  const handleBack = () => {
    if (from === 'trace' && effectiveTraceId) {
      navigation.toTraceDetail(effectiveTraceId, {
        connectionId: effectiveConnectionId || undefined,
        stream: effectiveStreamName ?? undefined,
      });
      return;
    }
    if (from === 'explorer' && navigation.toDataExplorer) {
      navigation.toDataExplorer({
        connectionId: initialConnectionId || undefined,
        entity: explorerEntityKey || initialStreamName,
      });
      return;
    }
    if (from === 'stitch' && stitchId) {
      navigation.toStitchDetail(stitchId, { tab: 'data' });
      return;
    }
    if (effectiveConnectionId && effectiveStreamName && navigation.toConnectionEntityDetail) {
      navigation.toConnectionEntityDetail(effectiveConnectionId, effectiveStreamName, 'data');
      return;
    }
    if (navigation.toDataExplorer) {
      navigation.toDataExplorer();
      return;
    }
    navigation.toConnections();
  };

  const handleTabChange = (nextValue: string) => {
    if (nextValue === 'data' || nextValue === 'pipeline') {
      setActiveTab(nextValue);
      onTabChange?.(nextValue);
    }
  };

  const handleRefresh = () => {
    if (canReadCanonical) void normalizedDetailQuery.refetch();
    if (shouldFetchReplicaDetail) void replicaDetailQuery.refetch();
    if (effectiveTraceId === (initialTraceId ?? '')) {
      if (canReadTraces && initialTraceId) void initialTraceQuery.refetch();
    } else if (canReadTraces && effectiveTraceId) {
      void secondaryTraceQuery.refetch();
    }
    if (canReadTraces && effectiveTraceId) {
      void lineageQuery.refetch();
    }
  };

  const handleReplayStage = async (stage: ReplayStageValue) => {
    if (!effectiveTraceId) return;
    const res = await replayMutation.mutateAsync({ traceId: effectiveTraceId, stage });
    if (res.ok) {
      toast.success(`Replay queued (${stage}) — trace ${res.value.newTraceId}`);
      if (navigation.toRecordDetail) {
        const nextCanonicalType =
          explicitCanonicalType ??
          (resolvedRecord && !resolvedRecord.canonicalType.startsWith(REPLICA_CANONICAL_TYPE_PREFIX)
            ? resolvedRecord.canonicalType
            : undefined);
        navigation.toRecordDetail(recordId, {
          tab: 'pipeline',
          connectionId: effectiveConnectionId || undefined,
          stream: effectiveStreamName ?? undefined,
          canonicalType: nextCanonicalType,
          traceId: res.value.newTraceId,
          from,
          entity: explorerEntityKey,
          stitchId,
        });
      } else {
        navigation.toTraceDetail(res.value.newTraceId);
      }
    } else {
      toast.error(res.error.message || 'Replay request failed.');
    }
  };

  if (!canReadCanonical && !canReadRaw) {
    return (
      <div className="space-y-6">
        <PageHeader
          title={entityDisplayName}
          backButton={{ label: backLabel, onClick: handleBack }}
        />
        <IpAccessRestrictedCard
          title="Record inspection restricted"
          description="You do not have permission to view entity records in this workspace."
          requiredCapability={IpCapability.RECORDS_CANONICAL_READ}
        />
      </div>
    );
  }

  const isLoading =
    !resolvedRecord &&
    ((canReadCanonical && normalizedDetailQuery.isLoading) ||
      (shouldFetchReplicaDetail && replicaDetailQuery.isLoading) ||
      (canReadTraces && Boolean(initialTraceId) && initialTraceQuery.isLoading));

  const nonNotFoundNormalizedProblem =
    normalizedDetailQuery.problem && normalizedDetailQuery.problem.status !== 404
      ? normalizedDetailQuery.problem
      : null;
  const nonNotFoundReplicaProblem =
    replicaDetailQuery.problem && replicaDetailQuery.problem.status !== 404
      ? replicaDetailQuery.problem
      : null;
  const primaryProblem =
    nonNotFoundNormalizedProblem ??
    nonNotFoundReplicaProblem ??
    (traceProblem && traceProblem.status !== 404 ? traceProblem : null);

  if (isLoading) {
    return (
      <div className="space-y-6">
        <PageHeader
          title={entityDisplayName}
          backButton={{ label: backLabel, onClick: handleBack }}
        />
        <div className="flex items-center gap-6 border-b border-border pb-3">
          <Skeleton className="h-5 w-16 rounded-sm" />
          <Skeleton className="h-5 w-20 rounded-sm" />
        </div>
        <Skeleton className="h-64 w-full rounded-lg" />
      </div>
    );
  }

  if (!resolvedRecord) {
    return (
      <div className="space-y-6">
        <PageHeader
          title={entityDisplayName}
          backButton={{ label: backLabel, onClick: handleBack }}
        />
        {primaryProblem ? (
          <ApiProblemBanner problem={primaryProblem} onRetry={handleRefresh} />
        ) : (
          <div className="space-y-3 rounded-lg border border-border bg-card p-6">
            <div className="text-sm font-medium text-foreground">Record not found</div>
            <p className="text-xs text-muted-foreground">
              This record could not be loaded or may have been pruned from recent sync history.
            </p>
            <Button type="button" variant="outline" size="sm" onClick={handleBack}>
              Back to {backLabel}
            </Button>
          </div>
        )}
      </div>
    );
  }

  const connectionDisplayName =
    connectionQuery.data?.name ??
    (effectiveConnectionId ? effectiveConnectionId : 'Source Connection');
  const recordDisplayTitle = resolveRecordDisplayTitle(
    resolvedRecord,
    entity?.primaryKey ?? [],
    entityDisplayName,
  );
  const isRefreshing =
    normalizedDetailQuery.isFetching ||
    replicaDetailQuery.isFetching ||
    initialTraceQuery.isFetching ||
    secondaryTraceQuery.isFetching;

  return (
    <div className="flex w-full flex-col gap-6 pb-12">
      <PageHeader
        title={recordDisplayTitle}
        description={`${connectionDisplayName} · Synced ${formatRelativeTime(resolvedRecord.normalizedAt)}`}
        backButton={{ label: backLabel, onClick: handleBack }}
        actions={
          <div className="flex items-center gap-2">
            <StatusBadge label={overallStatus} tone={mapTraceStatusTone(overallStatus)} />
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={handleRefresh}
              disabled={isRefreshing}
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${isRefreshing ? 'animate-spin' : ''}`}
              />
              <span>Refresh</span>
            </Button>
          </div>
        }
      />

      {primaryProblem ? (
        <ApiProblemBanner problem={primaryProblem} onRetry={handleRefresh} />
      ) : null}

      {failureInfo ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm"
        >
          <div className="flex min-w-0 items-start gap-2.5">
            <AlertCircle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
            <div className="min-w-0">
              <span className="font-semibold text-destructive">
                {failureInfo.stageLabel} failed
              </span>
              {failureInfo.errorCode ? (
                <span className="ml-2 font-mono text-xs text-destructive/80">
                  [{failureInfo.errorCode}]
                </span>
              ) : null}
              <span className="ml-2 text-xs text-foreground">{failureInfo.message}</span>
            </div>
          </div>
          {canReplay &&
          effectiveTraceId &&
          isReplayStageAuthorized(failureInfo.recommendedReplayStage, {
            canReadRaw,
            canReadCanonical,
          }) ? (
            <Button
              type="button"
              size="sm"
              variant="destructive"
              className="h-7 gap-1.5 text-xs"
              disabled={replayMutation.isPending}
              onClick={() => void handleReplayStage(failureInfo.recommendedReplayStage)}
            >
              <RotateCw aria-hidden="true" className="h-3 w-3" />
              <span>Retry Now</span>
            </Button>
          ) : null}
        </div>
      ) : null}

      <Tabs value={activeTab} onValueChange={handleTabChange} className="w-full space-y-6">
        <TabsList className="h-auto w-full justify-start gap-7 rounded-none border-b border-border bg-transparent p-0">
          <TabsTrigger value="data" className={UNDERLINE_TAB_TRIGGER_CLASS}>
            <span>Data</span>
          </TabsTrigger>
          <TabsTrigger value="pipeline" className={UNDERLINE_TAB_TRIGGER_CLASS}>
            <span>Pipeline</span>
          </TabsTrigger>
        </TabsList>

        <TabsContent value="data" className="m-0 outline-none">
          <RecordDetailsPanel
            record={resolvedRecord}
            entityDisplayName={entityDisplayName}
            fields={entity?.fields}
            primaryKey={entity?.primaryKey}
            normalizationRejections={normalizationRejections}
          />
        </TabsContent>

        <TabsContent value="pipeline" className="m-0 outline-none">
          {!canReadTraces ? (
            <IpAccessRestrictedCard
              title="Pipeline trace restricted"
              description="Inspecting inbound/outbound pipeline stages and replay history requires trace read permissions."
              requiredCapability={IpCapability.TRACES_READ}
            />
          ) : (
            <RecordPipelinePanel
              record={resolvedRecord}
              connectionDisplayName={connectionDisplayName}
              entityDisplayName={entityDisplayName}
              trace={trace}
              lineage={lineage}
              canReadRaw={canReadRaw}
              canReplay={canReplay && canReadRaw}
              isReplayPending={replayMutation.isPending}
              hasUnhydratedS3={hasUnhydratedS3}
              onHydrateS3={() => setHydratePayloads(true)}
              onOpenStitchRun={canReadFlows ? (runId) => navigation.toStitchRun(runId) : undefined}
              onSelectLineageTrace={(nextTraceId) =>
                navigation.toTraceDetail(nextTraceId, {
                  from: 'entity',
                  connectionId: effectiveConnectionId || undefined,
                  stream: effectiveStreamName ?? undefined,
                })
              }
              getLineageTraceHref={(nextTraceId) =>
                navigation.getTraceHref?.(nextTraceId, {
                  from: 'entity',
                  connectionId: effectiveConnectionId || undefined,
                  stream: effectiveStreamName ?? undefined,
                })
              }
              initialStage={initialStage}
              onStageChange={onStageChange}
              onReplayStage={(stage) => void handleReplayStage(stage)}
            />
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
