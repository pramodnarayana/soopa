import {
  Badge,
  Button,
  CopyableIdPill,
  PageHeader,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
  StatusBadge,
  StatusTone,
  Tabs,
  TabsList,
  TabsTrigger,
} from '@soopa/ui';
import {
  Database,
  ExternalLink,
  History,
  Network,
  Pause,
  Pencil,
  Play,
  Send,
  Trash2,
} from 'lucide-react';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { useCatalogAppLookup } from '../../application/use-catalog-queries';
import { useConnectionsQuery } from '../../application/use-connection-queries';
import { useMappingSpecsQuery } from '../../application/use-mapping-spec-queries';
import {
  useNormalizedRecordsQuery,
  useOutboundRecordsQuery,
} from '../../application/use-record-queries';
import {
  useBlueprintQuery,
  useStitchQuery,
  useStitchRunsQuery,
  useTenantHubEntitiesQuery,
  useUpdateStitchMutation,
} from '../../application/use-stitch-queries';
import { IpCapability } from '../../domain/capabilities';
import { ProcessingLane, StitchRunStatus, StitchStatus } from '../../domain/enums';
import {
  formatProcessingLaneLabel,
  formatStitchConditionSummary,
  type StitchRun,
} from '../../domain/stitch';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { deriveFriendlyEntityName } from '../records/DataExplorer';
import { NormalizedEntityDataTable } from '../records/NormalizedEntityDataTable';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import {
  formatRelativeTimestamp,
  mapStitchRunStatusTone,
  mapStitchStatusTone,
} from '../shared/status-mapping';
import { UNDERLINE_TAB_TRIGGER_CLASS } from '../shared/tab-styles';
import { DeleteStitchDialog } from './DeleteStitchDialog';
import { DispatchCanonicalEventSheet } from './DispatchCanonicalEventSheet';
import { StitchExecutionsTable } from './StitchExecutionsTable';
import { VisualStitchPipeline } from './VisualStitchPipeline';

export type StitchPageTab = 'canvas' | 'executions' | 'data';

const BLUEPRINT_RUN_VALUE = '__BLUEPRINT__';

export interface IpStitchDetailPageProps {
  readonly stitchId: string;
  readonly initialTraceId?: string;
  readonly initialRunId?: string;
  readonly initialTab?: StitchPageTab;
  readonly onTabChange?: (tab: StitchPageTab) => void;
}

export function IpStitchDetailPage({
  stitchId,
  initialTraceId,
  initialRunId,
  initialTab,
  onTabChange,
}: IpStitchDetailPageProps): React.JSX.Element {
  const { navigation, hasCapability } = useIpWorkspace();
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const canReadCanonical = hasCapability(IpCapability.RECORDS_CANONICAL_READ);
  const canReadTraces = hasCapability(IpCapability.TRACES_READ);

  const [activeMainTab, setActiveMainTab] = useState<StitchPageTab>(initialTab ?? 'canvas');
  const [prevInitialTab, setPrevInitialTab] = useState<StitchPageTab | undefined>(initialTab);
  const [selectedNodeKey, setSelectedNodeKey] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(initialRunId ?? null);
  const [prevInitialRunId, setPrevInitialRunId] = useState<string | undefined>(initialRunId);
  const [dispatchOpen, setDispatchOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);

  if (initialTab !== prevInitialTab) {
    setPrevInitialTab(initialTab);
    setActiveMainTab(initialTab ?? 'canvas');
  }
  if (initialRunId !== prevInitialRunId) {
    setPrevInitialRunId(initialRunId);
    setSelectedRunId(initialRunId ?? null);
  }

  const handleMainTabChange = (nextTab: StitchPageTab): void => {
    setActiveMainTab(nextTab);
    onTabChange?.(nextTab);
  };

  const stitchView = useStitchQuery(stitchId);
  const stitch = stitchView.data;
  const blueprintView = useBlueprintQuery(stitch?.blueprintId ?? '', Boolean(stitch?.blueprintId));
  const blueprint = blueprintView.data;

  const connectionsView = useConnectionsQuery();
  const catalogAppsById = useCatalogAppLookup();
  const hubEntitiesView = useTenantHubEntitiesQuery(
    undefined,
    Boolean(stitch?.sourceConnectionEntityId),
  );
  const mappingSpecsView = useMappingSpecsQuery(undefined, Boolean(stitch?.mappingSpecId));
  const updateMutation = useUpdateStitchMutation();

  const runsQuery = useStitchRunsQuery({ stitchId }, Boolean(stitchId));
  const traceRunsQuery = useStitchRunsQuery(
    initialTraceId ? { traceId: initialTraceId } : undefined,
    Boolean(initialTraceId),
  );
  const normalizedQuery = useNormalizedRecordsQuery(
    { limit: 100 },
    canReadCanonical && activeMainTab === 'data',
  );
  const outboundQuery = useOutboundRecordsQuery(
    { limit: 100 },
    canReadCanonical && activeMainTab === 'data',
  );

  const connectionsById = useMemo(
    () => new Map((connectionsView.data ?? []).map((conn) => [conn.id, conn])),
    [connectionsView.data],
  );

  const sourceHubEntity = useMemo(
    () =>
      stitch?.sourceConnectionEntityId
        ? ((hubEntitiesView.data ?? []).find(
            (e) => e.entityId === stitch.sourceConnectionEntityId,
          ) ?? null)
        : null,
    [hubEntitiesView.data, stitch?.sourceConnectionEntityId],
  );

  const mappingSpec = useMemo(
    () =>
      stitch?.mappingSpecId
        ? ((mappingSpecsView.data ?? []).find((s) => s.id === stitch.mappingSpecId) ?? null)
        : null,
    [mappingSpecsView.data, stitch?.mappingSpecId],
  );

  const allRuns = useMemo<readonly StitchRun[]>(() => {
    const byId = new Map<string, StitchRun>();
    for (const r of runsQuery.data ?? []) {
      byId.set(r.runId, r);
    }
    for (const r of traceRunsQuery.data ?? []) {
      if (r.stitchId === stitchId || (stitch && r.workflowId === stitch.blueprintId)) {
        byId.set(r.runId, r);
      }
    }
    return Array.from(byId.values()).sort(
      (a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime(),
    );
  }, [runsQuery.data, traceRunsQuery.data, stitchId, stitch]);

  const autoSelectedTraceRef = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!initialTraceId) {
      autoSelectedTraceRef.current = undefined;
      return;
    }
    if (autoSelectedTraceRef.current === initialTraceId) {
      return;
    }
    const match = allRuns.find((r) => r.traceId === initialTraceId);
    if (match) {
      autoSelectedTraceRef.current = initialTraceId;
      setSelectedRunId(match.runId);
    }
  }, [initialTraceId, allRuns]);

  const activeRun = useMemo(
    () => allRuns.find((r) => r.runId === selectedRunId) ?? null,
    [allRuns, selectedRunId],
  );

  const stitchRecords = useMemo(() => {
    const allRecs = normalizedQuery.data ?? [];
    if (activeRun?.traceId) {
      return allRecs.filter((r) => r.traceId === activeRun.traceId);
    }
    if (!stitch && allRuns.length === 0) {
      return [];
    }
    const runTraceIds = new Set(allRuns.map((r) => r.traceId));
    return allRecs.filter((r) => {
      if (runTraceIds.has(r.traceId)) return true;
      if (stitch?.canonicalEventType && r.canonicalType === stitch.canonicalEventType) {
        return true;
      }
      return false;
    });
  }, [normalizedQuery.data, stitch, activeRun, allRuns]);

  const entityDisplayName = useMemo(() => {
    if (sourceHubEntity) {
      return sourceHubEntity.streamName;
    }
    if (stitch?.canonicalEventType) {
      return deriveFriendlyEntityName(stitch.canonicalEventType);
    }
    return stitch?.name || blueprint?.name || 'Records';
  }, [sourceHubEntity, stitch, blueprint]);

  const handleToggleStatus = async (): Promise<void> => {
    if (!stitch) return;
    const nextStatus =
      stitch.status === StitchStatus.ACTIVE ? StitchStatus.PAUSED : StitchStatus.ACTIVE;
    const res = await updateMutation.mutateAsync({
      stitchId: stitch.id,
      input: { status: nextStatus },
    });
    if (!res.ok) {
      toast.error(res.error.message || 'Failed to update Stitch status.');
      return;
    }
    toast.success(nextStatus === StitchStatus.ACTIVE ? 'Stitch activated.' : 'Stitch paused.');
  };

  const displayName = stitch?.name?.trim() || blueprint?.name || stitchId;
  const pageProblem =
    stitchView.problem ??
    blueprintView.problem ??
    runsQuery.problem ??
    traceRunsQuery.problem ??
    (activeMainTab === 'data' ? (normalizedQuery.problem ?? outboundQuery.problem) : null);

  const slotEntries = useMemo(() => {
    if (!stitch) return [];
    const slotsByKey = new Map((blueprint?.connectionSlots ?? []).map((s) => [s.key, s]));
    const keys = new Set<string>([
      ...(blueprint?.connectionSlots.map((s) => s.key) ?? []),
      ...Object.keys(stitch.bindings),
    ]);
    return Array.from(keys).map((key) => ({
      key,
      label: slotsByKey.get(key)?.label ?? key,
      connectionIds: stitch.bindings[key] ?? [],
    }));
  }, [stitch, blueprint]);

  return (
    <div className="space-y-6">
      <PageHeader
        title={displayName}
        description={stitch?.description || blueprint?.description}
        backButton={{
          label: 'Back to Stitches',
          onClick: () => navigation.toStitches(),
        }}
        actions={
          canWriteFlows && stitch ? (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => navigation.toEditStitch(stitch.id)}
                className="gap-1.5"
              >
                <Pencil aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Edit</span>
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={updateMutation.isPending}
                onClick={() => void handleToggleStatus()}
                className="gap-1.5"
              >
                {stitch.status === StitchStatus.ACTIVE ? (
                  <>
                    <Pause aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>Pause</span>
                  </>
                ) : (
                  <>
                    <Play aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>Activate</span>
                  </>
                )}
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setDispatchOpen(true)}
                className="gap-1.5"
              >
                <Send aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Test Dispatch</span>
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setDeleteOpen(true)}
                className="gap-1.5 text-destructive hover:text-destructive"
              >
                <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Delete</span>
              </Button>
            </div>
          ) : undefined
        }
      />

      <ApiProblemBanner
        problem={pageProblem}
        onRetry={() => {
          void stitchView.refetch();
          if (stitch?.blueprintId) void blueprintView.refetch();
          void runsQuery.refetch();
          if (initialTraceId) void traceRunsQuery.refetch();
          if (activeMainTab === 'data') {
            void normalizedQuery.refetch();
            void outboundQuery.refetch();
          }
        }}
      />

      {stitchView.isLoading ? (
        <Skeleton className="h-96 w-full rounded-xl" />
      ) : stitchView.problem && !stitch ? null : !stitch ? (
        <div className="rounded-xl border border-dashed border-border p-8 text-center text-sm text-muted-foreground">
          Stitch <span className="font-mono text-foreground">{stitchId}</span> was not found.
        </div>
      ) : (
        <>
          <div className="space-y-3 rounded-xl border border-border bg-card/60 p-4 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge label={stitch.status} tone={mapStitchStatusTone(stitch.status)} />
              {blueprint ? (
                <>
                  <Badge variant="secondary" className="text-[11px] font-medium">
                    {blueprint.name}
                  </Badge>
                  <StatusBadge
                    label={formatProcessingLaneLabel(blueprint.processingLane)}
                    tone={
                      blueprint.processingLane === ProcessingLane.GEAR_2_BATCH_COLUMNAR
                        ? StatusTone.REPLAY
                        : StatusTone.HEALTHY
                    }
                  />
                  <Badge variant="outline" className="text-[10px]">
                    {blueprint.category}
                  </Badge>
                </>
              ) : null}
              <StatusBadge
                label={formatStitchConditionSummary(stitch.condition)}
                tone={stitch.condition ? StatusTone.REPLAY : StatusTone.NEUTRAL}
              />
              <div className="ml-auto">
                <CopyableIdPill value={stitch.id} prefixLabel="Stitch" truncateLength={16} />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 border-t border-border/60 pt-3 sm:grid-cols-2 lg:grid-cols-3">
              {sourceHubEntity ? (
                <div className="space-y-1">
                  <span className="block text-[11px] font-medium text-muted-foreground">
                    Source Hub Entity
                  </span>
                  <div className="flex items-center gap-2">
                    <ConnectorIcon
                      appId={sourceHubEntity.appId}
                      displayName={sourceHubEntity.connectionName}
                      iconUrl={catalogAppsById.get(sourceHubEntity.appId)?.iconUrl}
                      category={catalogAppsById.get(sourceHubEntity.appId)?.category}
                      size="xs"
                    />
                    <span className="font-medium text-foreground">
                      {sourceHubEntity.streamName}
                    </span>
                    <Badge variant="outline" className="text-[10px]">
                      {sourceHubEntity.isCanonical ? 'Canonical' : 'Replica'}
                    </Badge>
                  </div>
                </div>
              ) : null}

              {slotEntries.map((entry) => (
                <div key={entry.key} className="space-y-1">
                  <span className="block text-[11px] font-medium text-muted-foreground">
                    {entry.label}
                  </span>
                  {entry.connectionIds.length === 0 ? (
                    <span className="text-muted-foreground italic">Not bound</span>
                  ) : (
                    <div className="flex flex-wrap gap-1.5">
                      {entry.connectionIds.map((connId) => {
                        const conn = connectionsById.get(connId);
                        const app = conn ? catalogAppsById.get(conn.appId) : undefined;
                        return (
                          <Button
                            key={connId}
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => navigation.toConnectionDetail(connId)}
                            className="h-6 gap-1.5 px-2 text-xs"
                          >
                            {conn ? (
                              <ConnectorIcon
                                appId={conn.appId}
                                displayName={conn.name}
                                iconUrl={app?.iconUrl}
                                category={app?.category}
                                size="xs"
                              />
                            ) : null}
                            <span>{conn?.name ?? connId}</span>
                          </Button>
                        );
                      })}
                    </div>
                  )}
                </div>
              ))}

              {mappingSpec ? (
                <div className="space-y-1">
                  <span className="block text-[11px] font-medium text-muted-foreground">
                    Field Mapping Spec
                  </span>
                  <span className="font-medium text-foreground">
                    {mappingSpec.name} ({mappingSpec.targetEntityName})
                  </span>
                </div>
              ) : null}

              {Object.keys(stitch.config).length > 0 ? (
                <div className="space-y-1 sm:col-span-2 lg:col-span-3">
                  <span className="block text-[11px] font-medium text-muted-foreground">
                    Parameters
                  </span>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(stitch.config).map(([k, v]) => (
                      <Badge key={k} variant="secondary" className="font-mono text-[10px]">
                        {k}: {String(v)}
                      </Badge>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
          </div>

          <Tabs
            value={activeMainTab}
            onValueChange={(next) => {
              if (next === 'canvas' || next === 'executions' || next === 'data') {
                handleMainTabChange(next);
              }
            }}
          >
            <TabsList className="h-auto w-full justify-start gap-6 rounded-none border-b border-border bg-transparent p-0">
              <TabsTrigger
                value="canvas"
                className={`${UNDERLINE_TAB_TRIGGER_CLASS} gap-2 px-1 text-xs`}
              >
                <Network aria-hidden="true" className="h-4 w-4" />
                <span>Pipeline</span>
                {activeRun ? (
                  <span className="ml-1.5 rounded-full bg-[var(--status-healthy-bg)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--status-healthy-fg)]">
                    Active Run
                  </span>
                ) : null}
              </TabsTrigger>
              <TabsTrigger
                value="executions"
                className={`${UNDERLINE_TAB_TRIGGER_CLASS} gap-2 px-1 text-xs`}
              >
                <History aria-hidden="true" className="h-4 w-4" />
                <span>Executions</span>
                <span className="ml-1 rounded-full bg-muted px-1.5 py-0.2 font-mono text-[10px] text-muted-foreground">
                  {allRuns.length}
                </span>
              </TabsTrigger>
              <TabsTrigger
                value="data"
                className={`${UNDERLINE_TAB_TRIGGER_CLASS} gap-2 px-1 text-xs`}
              >
                <Database aria-hidden="true" className="h-4 w-4" />
                <span>Data</span>
                {stitchRecords.length > 0 ? (
                  <span className="ml-1 rounded-full bg-muted px-1.5 py-0.2 font-mono text-[10px] text-muted-foreground">
                    {stitchRecords.length}
                  </span>
                ) : null}
              </TabsTrigger>
            </TabsList>
          </Tabs>

          {activeMainTab === 'canvas' ? (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card p-3 text-xs">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                    Overlay Run:
                  </span>
                  <Select
                    value={selectedRunId ?? BLUEPRINT_RUN_VALUE}
                    onValueChange={(value) =>
                      setSelectedRunId(value === BLUEPRINT_RUN_VALUE ? null : value)
                    }
                  >
                    <SelectTrigger
                      aria-label="Overlay stitch run"
                      className="h-8 w-80 font-mono text-xs"
                    >
                      <SelectValue placeholder="Blueprint (No Run Selected)" />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value={BLUEPRINT_RUN_VALUE}>
                        Blueprint (No Run Selected)
                      </SelectItem>
                      {allRuns.map((r) => (
                        <SelectItem key={r.runId} value={r.runId}>
                          {r.runId} ({r.status}) · {formatRelativeTimestamp(r.createdAt)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>

                  {activeRun ? (
                    <div className="flex items-center gap-2">
                      <StatusBadge
                        label={activeRun.status}
                        tone={mapStitchRunStatusTone(activeRun.status)}
                      />
                      <span className="font-mono text-xs text-muted-foreground">
                        (
                        {
                          activeRun.steps.filter((s) => s.status === StitchRunStatus.SUCCEEDED)
                            .length
                        }
                        /{activeRun.steps.length} steps)
                      </span>
                    </div>
                  ) : null}
                </div>

                <div className="flex items-center gap-2">
                  {activeRun ? (
                    <>
                      <Button
                        type="button"
                        variant="ghost"
                        size="xs"
                        onClick={() => setSelectedRunId(null)}
                        className="h-7 text-xs text-muted-foreground hover:text-foreground"
                      >
                        Reset Overlay
                      </Button>
                      {canReadTraces ? (
                        <Button
                          type="button"
                          variant="outline"
                          size="xs"
                          onClick={() => navigation.toTraceDetail(activeRun.traceId)}
                          className="h-7 gap-1 text-xs"
                        >
                          <span>Trace Waterfall</span>
                          <ExternalLink className="h-3 w-3" />
                        </Button>
                      ) : null}
                      <Button
                        type="button"
                        variant="secondary"
                        size="xs"
                        onClick={() => handleMainTabChange('data')}
                        className="h-7 gap-1 text-xs"
                      >
                        <Database className="h-3 w-3" />
                        <span>View Data</span>
                      </Button>
                    </>
                  ) : (
                    <Button
                      type="button"
                      variant="outline"
                      size="xs"
                      onClick={() => handleMainTabChange('executions')}
                      className="h-7 gap-1 text-xs"
                    >
                      <History className="h-3 w-3" />
                      <span>View Executions ({allRuns.length})</span>
                    </Button>
                  )}
                </div>
              </div>

              {blueprintView.isLoading ? (
                <Skeleton className="h-72 w-full rounded-xl" />
              ) : (
                <VisualStitchPipeline
                  stitch={stitch}
                  blueprint={blueprint}
                  stepRuns={activeRun?.steps}
                  selectedNodeKey={selectedNodeKey}
                  onSelectNode={setSelectedNodeKey}
                  onResetSelection={() => setSelectedNodeKey(null)}
                  onSelectStage={() => handleMainTabChange('data')}
                />
              )}
            </div>
          ) : null}

          {activeMainTab === 'executions' ? (
            <StitchExecutionsTable
              runs={allRuns}
              activeRunId={selectedRunId}
              isLoading={runsQuery.isLoading || traceRunsQuery.isLoading}
              onSelectRunId={setSelectedRunId}
              onInspectOnDag={(runId) => {
                setSelectedRunId(runId);
                handleMainTabChange('canvas');
              }}
              onOpenTrace={canReadTraces ? navigation.toTraceDetail : undefined}
              onOpenData={(traceId) => {
                const match = allRuns.find((r) => r.traceId === traceId);
                if (match) setSelectedRunId(match.runId);
                handleMainTabChange('data');
              }}
            />
          ) : null}

          {activeMainTab === 'data' ? (
            <div className="space-y-4">
              {!canReadCanonical ? (
                <IpAccessRestrictedCard
                  title="Canonical Record Inspection Restricted"
                  description="Viewing records for this Stitch requires canonical record read permissions in this tenant."
                  requiredCapability={IpCapability.RECORDS_CANONICAL_READ}
                />
              ) : stitchRecords.length === 0 && !normalizedQuery.isLoading ? (
                <div className="rounded-xl border border-dashed border-border bg-card/50 p-12 text-center">
                  <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-xl bg-muted/60 text-muted-foreground">
                    <Database className="h-6 w-6" />
                  </div>
                  <h4 className="text-sm font-semibold text-foreground">
                    No {entityDisplayName.toLowerCase()} records processed yet
                  </h4>
                  <p className="mx-auto mt-1 max-w-md text-xs text-muted-foreground">
                    When events trigger {displayName}, processed records will appear here.
                  </p>
                  {canWriteFlows ? (
                    <div className="mt-4">
                      <Button
                        type="button"
                        size="xs"
                        onClick={() => setDispatchOpen(true)}
                        className="gap-1.5"
                      >
                        <Send aria-hidden="true" className="h-3.5 w-3.5" />
                        <span>Test Dispatch</span>
                      </Button>
                    </div>
                  ) : null}
                </div>
              ) : (
                <NormalizedEntityDataTable
                  streamName={sourceHubEntity?.streamName || entityDisplayName}
                  canonicalEntityType={
                    stitch.sourceCanonicalType ?? stitch.canonicalEventType ?? null
                  }
                  records={stitchRecords}
                  outboundRecords={outboundQuery.data ?? []}
                  isLoading={normalizedQuery.isLoading}
                  from="stitch"
                  stitchId={stitch.id}
                  onRefresh={() => {
                    void normalizedQuery.refetch();
                    void outboundQuery.refetch();
                  }}
                />
              )}
            </div>
          ) : null}
        </>
      )}

      {canWriteFlows && stitch ? (
        <>
          <DispatchCanonicalEventSheet
            open={dispatchOpen}
            onOpenChange={setDispatchOpen}
            onOpenRun={(runId) => navigation.toStitchRun(runId)}
            defaultStitchId={stitch.id}
          />
          <DeleteStitchDialog
            open={deleteOpen}
            onOpenChange={setDeleteOpen}
            stitch={stitch}
            blueprintName={blueprint?.name}
            onDeleted={() => navigation.toStitches()}
          />
        </>
      ) : null}
    </div>
  );
}
