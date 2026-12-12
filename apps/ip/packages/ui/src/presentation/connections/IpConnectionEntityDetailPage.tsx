import {
  type ApiProblem,
  Button,
  ConfirmActionDialog,
  CopyableIdPill,
  DataTable,
  FormSection,
  formatRelativeTime,
  formatUtcTimestamp,
  Input,
  Label,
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
  TabsContent,
  TabsList,
  TabsTrigger,
} from '@soopa/ui';
import { useQueryClient } from '@tanstack/react-query';
import type { ColumnDef } from '@tanstack/react-table';
import {
  Database,
  History,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  SlidersHorizontal,
  Square,
  TableProperties,
  Trash2,
} from 'lucide-react';
import React, { useCallback, useId, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { ipQueryKeys } from '../../application/query-keys';
import {
  useConnectionEntitiesQuery,
  useRemoveConnectionEntityMutation,
  useResetConnectionEntityCheckpointMutation,
  useUpdateConnectionEntityMutation,
} from '../../application/use-connection-entity-queries';
import { useConnectionDetailQuery } from '../../application/use-connection-queries';
import {
  useCancelSyncRunMutation,
  useSyncRunsQuery,
  useTriggerSyncRunMutation,
} from '../../application/use-sync-run-queries';
import { IpCapability } from '../../domain/capabilities';
import {
  ConnectionStatus,
  EntitySyncFrom,
  EntitySyncSchedule,
  SyncRunKind,
  type SyncRunKindValue,
  SyncRunStatus,
} from '../../domain/enums';
import type { SyncRun } from '../../domain/sync-run';
import { useIpWorkspace } from '../../provider/IpRepositoriesContext';
import { NormalizedEntityDataTable } from '../records/NormalizedEntityDataTable';
import { ApiProblemBanner } from '../shared/ApiProblemBanner';
import { IpAccessRestrictedCard } from '../shared/IpAccessRestrictedCard';
import { ReadOnlyFieldGrid, type ReadOnlyFieldItem } from '../shared/ReadOnlyFieldGrid';
import { mapSyncRunStatusTone } from '../shared/status-mapping';
import { UNDERLINE_TAB_TRIGGER_CLASS } from '../shared/tab-styles';
import type { PendingEntityAction } from './connection-entities-columns';
import {
  EntityInspectorTab,
  type EntityInspectorTabValue,
  type EntityRow,
  EntityRowLocalStatus,
  formatNextSyncLabel,
  formatRunDuration,
  isEntityRunActive,
  isEntitySyncFromValue,
  isEntitySyncScheduleValue,
  isSyncModeValue,
  SCHEDULE_OPTIONS,
  SYNC_FROM_OPTIONS,
  SYNC_MODE_OPTIONS,
  useLiveClockMs,
} from './connection-entities-types';
import { SubscribedEntitySchemaPanel } from './SubscribedEntitySchemaPanel';

function EntityRunDurationCell({
  startedAt,
  finishedAt,
  isActive,
}: {
  readonly startedAt: string | null;
  readonly finishedAt: string | null;
  readonly isActive: boolean;
}): React.JSX.Element {
  const nowMs = useLiveClockMs(isActive ? 1_000 : null);
  return (
    <div className="font-mono text-[10px]">{formatRunDuration(startedAt, finishedAt, nowMs)}</div>
  );
}

export interface IpConnectionEntityDetailPageProps {
  readonly connectionId: string;
  readonly streamName: string;
  readonly initialTab?: EntityInspectorTabValue;
  readonly onTabChange?: (tab: EntityInspectorTabValue) => void;
  readonly onBack?: () => void;
}

export function IpConnectionEntityDetailPage({
  connectionId,
  streamName,
  initialTab = EntityInspectorTab.DATA,
  onTabChange,
  onBack,
}: IpConnectionEntityDetailPageProps): React.JSX.Element {
  const { tenantId, navigation, hasCapability } = useIpWorkspace();
  const queryClient = useQueryClient();
  const canReadFlows = hasCapability(IpCapability.FLOWS_READ);
  const canWriteFlows = hasCapability(IpCapability.FLOWS_WRITE);
  const canTriggerSync = hasCapability(IpCapability.SYNC_TRIGGER);
  const canReadTraces = hasCapability(IpCapability.TRACES_READ);

  const syncModeId = useId();
  const syncFromId = useId();
  const syncScheduleId = useId();

  const [actionProblem, setActionProblem] = useState<ApiProblem | null>(null);
  const [activeTab, setActiveTab] = useState<EntityInspectorTabValue>(initialTab);
  const [prevInitialTab, setPrevInitialTab] = useState<EntityInspectorTabValue>(initialTab);
  const [pendingAction, setPendingAction] = useState<PendingEntityAction | null>(null);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [isStoppingEntity, setIsStoppingEntity] = useState(false);

  if (initialTab !== prevInitialTab) {
    setPrevInitialTab(initialTab);
    setActiveTab(initialTab);
  }

  const connectionView = useConnectionDetailQuery(canReadFlows ? connectionId : '');
  const entitiesView = useConnectionEntitiesQuery(connectionId, canReadFlows);

  const entity = useMemo(
    () => (entitiesView.data ?? []).find((e) => e.streamName === streamName) ?? null,
    [entitiesView.data, streamName],
  );

  const isScheduled = Boolean(
    entity && entity.isEnabled && entity.schedule !== EntitySyncSchedule.MANUAL,
  );
  const runsView = useSyncRunsQuery(connectionId, 200, isScheduled, canReadFlows);

  const updateEntityMutation = useUpdateConnectionEntityMutation(connectionId);
  const removeEntityMutation = useRemoveConnectionEntityMutation(connectionId);
  const resetCheckpointMutation = useResetConnectionEntityCheckpointMutation(connectionId);
  const triggerMutation = useTriggerSyncRunMutation(connectionId);
  const cancelRunMutation = useCancelSyncRunMutation(connectionId);

  const entityRuns = useMemo(
    () => (runsView.data ?? []).filter((r) => r.streamName === streamName),
    [runsView.data, streamName],
  );

  const latestRun = entityRuns[0] ?? null;
  const activeRun = useMemo(
    () => entityRuns.find((r) => isEntityRunActive(r.status)) ?? null,
    [entityRuns],
  );

  const row = useMemo<EntityRow | null>(() => {
    if (!entity) return null;
    const status = activeRun
      ? activeRun.status
      : latestRun
        ? latestRun.status
        : entity.lastSyncedAt
          ? SyncRunStatus.SUCCEEDED
          : EntityRowLocalStatus.UNSYNCED;
    return {
      entityId: entity.entityId,
      streamName: entity.streamName,
      canonicalEntityType: entity.canonicalEntityType ?? null,
      syncMode: entity.syncMode,
      schedule: entity.schedule,
      syncFrom: entity.syncFrom,
      syncFromAt: entity.syncFromAt,
      isEnabled: entity.isEnabled,
      primaryKey: entity.primaryKey,
      fields: entity.fields,
      status,
      activeRunId: activeRun?.runId ?? null,
      latestErrorMessage:
        latestRun?.status === SyncRunStatus.FAILED ? latestRun.errorMessage : null,
      latestTraceId: latestRun?.traceId ?? null,
      cursorField: entity.cursorField,
      cursorValue: entity.cursorValue,
      recordsSyncedCount: entity.recordsSyncedCount,
      lastSyncedAt: entity.lastSyncedAt,
    };
  }, [activeRun, entity, latestRun]);

  const isRowActive = row ? isEntityRunActive(row.status) : false;
  const isFastSchedule =
    row?.isEnabled &&
    (row.schedule === EntitySyncSchedule.EVERY_30S || row.schedule === EntitySyncSchedule.EVERY_1M);
  const nowMs = useLiveClockMs(isRowActive || isFastSchedule ? 1_000 : isScheduled ? 15_000 : null);

  const connection = connectionView.data;
  const isAuthPending = connection?.status === ConnectionStatus.PENDING_AUTH;
  const forcedKind: SyncRunKindValue =
    row?.syncMode === SyncRunKind.FULL_REFRESH ? SyncRunKind.FULL_REFRESH : SyncRunKind.INCREMENTAL;

  const handleBack = useCallback(() => {
    if (onBack) {
      onBack();
      return;
    }
    navigation.toConnectionDetail(connectionId, 'entities');
  }, [connectionId, navigation, onBack]);

  const handleTabChange = (nextTab: string) => {
    const resolved: EntityInspectorTabValue =
      nextTab === EntityInspectorTab.SCHEMA ||
      nextTab === EntityInspectorTab.RUNS ||
      nextTab === EntityInspectorTab.SETTINGS
        ? nextTab
        : EntityInspectorTab.DATA;
    setActiveTab(resolved);
    onTabChange?.(resolved);
  };

  const handleToggleEnabled = async (nextEnabled: boolean) => {
    if (!row) return;
    setActionProblem(null);
    const res = await updateEntityMutation.mutateAsync({
      streamName: row.streamName,
      input: { isEnabled: nextEnabled },
    });
    if (!res.ok) {
      setActionProblem(res.error);
      toast.error(res.error.message);
      return;
    }
    toast.success(
      nextEnabled
        ? `Enabled sync for "${row.streamName}".`
        : `Paused sync for "${row.streamName}".`,
    );
  };

  const handleSyncModeChange = async (rawSyncMode: string) => {
    if (!row || !isSyncModeValue(rawSyncMode)) return;
    setActionProblem(null);
    const res = await updateEntityMutation.mutateAsync({
      streamName: row.streamName,
      input: { syncMode: rawSyncMode },
    });
    if (!res.ok) {
      setActionProblem(res.error);
      toast.error(res.error.message);
      return;
    }
    const match = SYNC_MODE_OPTIONS.find((opt) => opt.value === rawSyncMode);
    toast.success(`Sync mode set to ${match?.label ?? rawSyncMode}.`);
  };

  const handleSyncFromChange = async (rawSyncFrom: string) => {
    if (!row || !isEntitySyncFromValue(rawSyncFrom)) return;
    setActionProblem(null);
    const fallbackDateIso = `${new Date().toISOString().slice(0, 10)}T00:00:00Z`;
    const syncFromAt =
      rawSyncFrom === EntitySyncFrom.CUSTOM ? (row.syncFromAt ?? fallbackDateIso) : null;
    const res = await updateEntityMutation.mutateAsync({
      streamName: row.streamName,
      input: { syncFrom: rawSyncFrom, syncFromAt },
    });
    if (!res.ok) {
      setActionProblem(res.error);
      toast.error(res.error.message);
      return;
    }
    const match = SYNC_FROM_OPTIONS.find((opt) => opt.value === rawSyncFrom);
    toast.success(`Sync window set to ${match?.label ?? rawSyncFrom}.`);
  };

  const handleCustomDateChange = async (nextDate: string) => {
    if (!row || !nextDate) return;
    setActionProblem(null);
    const res = await updateEntityMutation.mutateAsync({
      streamName: row.streamName,
      input: { syncFrom: EntitySyncFrom.CUSTOM, syncFromAt: `${nextDate}T00:00:00Z` },
    });
    if (!res.ok) {
      setActionProblem(res.error);
      toast.error(res.error.message);
    }
  };

  const handleScheduleChange = async (rawSchedule: string) => {
    if (!row || !isEntitySyncScheduleValue(rawSchedule)) return;
    setActionProblem(null);
    const res = await updateEntityMutation.mutateAsync({
      streamName: row.streamName,
      input: { schedule: rawSchedule },
    });
    if (!res.ok) {
      setActionProblem(res.error);
      toast.error(res.error.message);
      return;
    }
    const match = SCHEDULE_OPTIONS.find((opt) => opt.value === rawSchedule);
    toast.success(`Schedule set to ${match?.label ?? rawSchedule}.`);
  };

  const handleTrigger = useCallback(
    async (kind: SyncRunKindValue) => {
      if (!row) return;
      setActionProblem(null);
      const res = await triggerMutation.mutateAsync({
        streamName: row.streamName,
        forcedKind: kind,
      });
      if (!res.ok) {
        setActionProblem(res.error);
        toast.error(res.error.message);
        return;
      }
      toast.success(
        `Triggered ${kind.toLowerCase().replace('_', ' ')} sync for "${row.streamName}".`,
      );
    },
    [row, triggerMutation],
  );

  const handleCancelRun = useCallback(
    async (runId: string) => {
      setActionProblem(null);
      const res = await cancelRunMutation.mutateAsync({ runId });
      if (!res.ok) {
        setActionProblem(res.error);
        toast.error(res.error.message);
        return;
      }
      toast.success(`Stopped sync run "${runId}".`);
    },
    [cancelRunMutation],
  );

  const hasActionableEntityRun = useMemo(
    () =>
      canTriggerSync &&
      entityRuns.some(
        (r) =>
          isEntityRunActive(r.status) ||
          (r.status === SyncRunStatus.FAILED && !isRowActive && Boolean(row?.isEnabled)),
      ),
    [canTriggerSync, entityRuns, isRowActive, row?.isEnabled],
  );

  const entityRunColumns = useMemo<readonly ColumnDef<SyncRun, unknown>[]>(() => {
    const baseCols: ColumnDef<SyncRun, unknown>[] = [
      {
        accessorKey: 'status',
        header: 'Status',
        cell: ({ row: runRow }) => {
          const run = runRow.original;
          return (
            <div className="space-y-0.5">
              <StatusBadge label={run.status} tone={mapSyncRunStatusTone(run.status)} />
              {run.errorCode || run.errorMessage ? (
                <p
                  title={run.errorMessage ?? run.errorCode ?? undefined}
                  className="max-w-sm truncate text-[11px] text-destructive"
                >
                  {run.errorCode ? `[${run.errorCode}] ` : ''}
                  {run.errorMessage ?? ''}
                </p>
              ) : null}
            </div>
          );
        },
      },
      {
        accessorKey: 'kind',
        header: 'Kind',
        cell: ({ row: runRow }) => (
          <span className="font-mono text-xs">{runRow.original.kind}</span>
        ),
      },
      {
        id: 'startedAndDuration',
        header: 'Started & Duration',
        cell: ({ row: runRow }) => {
          const run = runRow.original;
          const active = isEntityRunActive(run.status);
          return (
            <div
              className="text-xs text-muted-foreground"
              title={formatUtcTimestamp(run.startedAt ?? run.createdAt)}
            >
              <div>{formatRelativeTime(run.startedAt ?? run.createdAt)}</div>
              <EntityRunDurationCell
                startedAt={run.startedAt}
                finishedAt={run.finishedAt}
                isActive={active}
              />
            </div>
          );
        },
      },
      {
        accessorKey: 'recordsCount',
        header: 'Records',
        cell: ({ row: runRow }) => (
          <span className="font-mono text-xs tabular-nums">
            {runRow.original.recordsCount.toLocaleString()}
          </span>
        ),
      },
    ];

    if (!hasActionableEntityRun) {
      return baseCols;
    }

    return [
      ...baseCols,
      {
        id: 'actions',
        header: 'Actions',
        meta: { stopRowClick: true },
        cell: ({ row: runRow }) => {
          const run = runRow.original;
          const active = isEntityRunActive(run.status);
          const failed = run.status === SyncRunStatus.FAILED;
          const retryKind: SyncRunKindValue =
            run.kind === SyncRunKind.FULL_REFRESH
              ? SyncRunKind.FULL_REFRESH
              : SyncRunKind.INCREMENTAL;
          return (
            <div className="flex items-center gap-1.5">
              {active && canTriggerSync ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={
                    cancelRunMutation.isPending && cancelRunMutation.variables?.runId === run.runId
                  }
                  onClick={() => void handleCancelRun(run.runId)}
                  className="h-7 gap-1 border-destructive/40 text-xs text-destructive hover:bg-destructive/10 hover:text-destructive"
                >
                  <Square aria-hidden="true" className="h-2.5 w-2.5 fill-current" />
                  <span>
                    {cancelRunMutation.isPending && cancelRunMutation.variables?.runId === run.runId
                      ? 'Stopping...'
                      : 'Stop'}
                  </span>
                </Button>
              ) : null}
              {failed && canTriggerSync && !isRowActive && row?.isEnabled ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={triggerMutation.isPending}
                  onClick={() => void handleTrigger(retryKind)}
                  className="h-7 gap-1 text-xs text-muted-foreground hover:text-foreground"
                >
                  <RotateCcw aria-hidden="true" className="h-3 w-3" />
                  <span>Retry</span>
                </Button>
              ) : null}
            </div>
          );
        },
      },
    ];
  }, [
    canTriggerSync,
    cancelRunMutation.isPending,
    cancelRunMutation.variables?.runId,
    handleCancelRun,
    handleTrigger,
    hasActionableEntityRun,
    isRowActive,
    row?.isEnabled,
    triggerMutation.isPending,
  ]);

  const handleRefresh = () => {
    setActionProblem(null);
    void entitiesView.refetch();
    void runsView.refetch();
    void queryClient.invalidateQueries({ queryKey: ipQueryKeys.records.all(tenantId) });
  };

  const handleStopEntity = async () => {
    if (!row || isStoppingEntity) return;
    setActionProblem(null);
    setIsStoppingEntity(true);
    try {
      let didCancelRun = false;
      let didStopSchedule = false;

      if (row.activeRunId && canTriggerSync) {
        const cancelRes = await cancelRunMutation.mutateAsync({
          runId: row.activeRunId,
          reason: 'Stopped by user',
        });
        if (!cancelRes.ok) {
          setActionProblem(cancelRes.error);
          toast.error(cancelRes.error.message);
          return;
        }
        didCancelRun = true;
      }

      if (row.schedule !== EntitySyncSchedule.MANUAL && canWriteFlows) {
        const schedRes = await updateEntityMutation.mutateAsync({
          streamName: row.streamName,
          input: { schedule: EntitySyncSchedule.MANUAL },
        });
        if (!schedRes.ok) {
          setActionProblem(schedRes.error);
          toast.error(schedRes.error.message);
          return;
        }
        didStopSchedule = true;
      }

      if (didCancelRun && didStopSchedule) {
        toast.success(`Stopped active sync and cleared schedule for "${row.streamName}".`);
      } else if (didCancelRun) {
        toast.success(`Stopped active sync for "${row.streamName}".`);
      } else if (didStopSchedule) {
        toast.success(`Stopped scheduled sync for "${row.streamName}" (set to Manual).`);
      }
    } finally {
      setIsStoppingEntity(false);
    }
  };

  const handleConfirmPendingAction = async () => {
    if (!pendingAction) return;
    setConfirmError(null);
    setActionProblem(null);
    if (pendingAction.kind === 'reset') {
      const res = await resetCheckpointMutation.mutateAsync(pendingAction.streamName);
      if (!res.ok) {
        setConfirmError(res.error.message);
        setActionProblem(res.error);
        return;
      }
      toast.success(`Reset sync checkpoint for "${pendingAction.streamName}".`);
      setPendingAction(null);
      return;
    }
    const res = await removeEntityMutation.mutateAsync(pendingAction.streamName);
    if (!res.ok) {
      setConfirmError(res.error.message);
      setActionProblem(res.error);
      return;
    }
    toast.success(`Removed "${pendingAction.streamName}" from subscribed entities.`);
    setPendingAction(null);
    handleBack();
  };

  const renderStatusBadge = (target: EntityRow) => {
    if (!target.isEnabled) {
      return <StatusBadge label="PAUSED" tone={StatusTone.NEUTRAL} />;
    }
    if (target.status === EntityRowLocalStatus.UNSYNCED && target.recordsSyncedCount === 0) {
      return <StatusBadge label="READY" tone={StatusTone.NEUTRAL} />;
    }
    if (target.status === SyncRunStatus.PENDING) {
      return <StatusBadge label="PENDING" tone={StatusTone.WARNING} />;
    }
    if (target.status === SyncRunStatus.RUNNING) {
      return <StatusBadge label="SYNCING" tone={StatusTone.REPLAY} />;
    }
    return <StatusBadge label={target.status} tone={mapSyncRunStatusTone(target.status)} />;
  };

  const pageProblem =
    actionProblem ?? connectionView.problem ?? entitiesView.problem ?? runsView.problem;
  const isConfirmPending =
    pendingAction?.kind === 'reset'
      ? resetCheckpointMutation.isPending
      : pendingAction?.kind === 'remove'
        ? removeEntityMutation.isPending
        : false;

  const schemaOverviewItems = useMemo<readonly ReadOnlyFieldItem[]>(() => {
    if (!row) return [];
    return [
      {
        key: 'primary_key',
        label: 'Primary Key',
        value: (
          <span className="font-mono text-sm font-medium text-foreground">
            {row.primaryKey.length > 0 ? row.primaryKey.join(', ') : '—'}
          </span>
        ),
      },
      {
        key: 'cursor_field',
        label: 'Cursor Field',
        value: (
          <span className="font-mono text-sm font-medium text-foreground">
            {row.cursorField ?? '—'}
          </span>
        ),
      },
      {
        key: 'storage_tier',
        label: 'Storage Tier',
        value: (
          <span className="font-mono text-sm font-medium text-foreground">
            {row.canonicalEntityType
              ? `L3 Typed Canonical (${row.canonicalEntityType})`
              : 'L2 Replica Only (1-to-1)'}
          </span>
        ),
      },
    ];
  }, [row]);

  const watermarkItems = useMemo<readonly ReadOnlyFieldItem[]>(() => {
    if (!row) return [];
    return [
      {
        key: 'cursor_value',
        label: 'Current Cursor Value',
        value: row.cursorValue ? (
          <CopyableIdPill value={row.cursorValue} truncateLength={24} />
        ) : (
          <span className="font-mono text-sm text-muted-foreground">None (Initial)</span>
        ),
      },
      {
        key: 'last_synced_utc',
        label: 'Last Synced (UTC)',
        value: (
          <span className="font-mono text-sm tabular-nums text-foreground">
            {formatUtcTimestamp(row.lastSyncedAt)}
          </span>
        ),
      },
      {
        key: 'total_records_synced',
        label: 'Total Records Synced',
        value: (
          <span className="font-mono text-sm font-medium tabular-nums text-foreground">
            {row.recordsSyncedCount.toLocaleString()}
          </span>
        ),
      },
    ];
  }, [row]);

  const scheduleLabel = row
    ? (SCHEDULE_OPTIONS.find((opt) => opt.value === row.schedule)?.label ?? row.schedule)
    : '—';

  if (!canReadFlows) {
    return (
      <div className="space-y-6">
        <PageHeader
          title={streamName}
          backButton={{ label: 'Back to Connection', onClick: handleBack }}
        />
        <IpAccessRestrictedCard
          title="Entity inspection restricted"
          description="Inspecting connection entities, schemas, sync runs, and watermarks requires flow read permissions in this tenant."
          requiredCapability={IpCapability.FLOWS_READ}
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={streamName}
        backButton={{
          label: connection ? `Back to ${connection.name}` : 'Back to Connection',
          onClick: handleBack,
        }}
        actions={
          row ? (
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={entitiesView.isFetching || runsView.isFetching}
                onClick={handleRefresh}
                className="h-8 gap-1.5 text-xs"
              >
                <RefreshCw
                  aria-hidden="true"
                  className={`h-3.5 w-3.5 ${
                    entitiesView.isFetching || runsView.isFetching ? 'animate-spin' : ''
                  }`}
                />
                <span>Refresh</span>
              </Button>

              {canWriteFlows ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={updateEntityMutation.isPending}
                  aria-label={
                    row.isEnabled ? `Pause ${row.streamName}` : `Resume ${row.streamName}`
                  }
                  onClick={() => void handleToggleEnabled(!row.isEnabled)}
                  className="h-8 gap-1.5 text-xs"
                >
                  {row.isEnabled ? (
                    <>
                      <Pause aria-hidden="true" className="h-3.5 w-3.5" />
                      <span>Pause</span>
                    </>
                  ) : (
                    <>
                      <Play aria-hidden="true" className="h-3.5 w-3.5" />
                      <span>Resume</span>
                    </>
                  )}
                </Button>
              ) : null}

              {canTriggerSync || canWriteFlows ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={
                    isStoppingEntity ||
                    !(
                      (canTriggerSync && isRowActive && Boolean(row.activeRunId)) ||
                      (canWriteFlows && row.schedule !== EntitySyncSchedule.MANUAL)
                    )
                  }
                  aria-label={`Stop sync for ${row.streamName}`}
                  onClick={() => void handleStopEntity()}
                  className="h-8 gap-1.5 border-destructive/40 text-xs text-destructive hover:bg-destructive/10 hover:text-destructive disabled:border-border disabled:text-muted-foreground"
                >
                  <Square aria-hidden="true" className="h-3 w-3 fill-current" />
                  <span>{isStoppingEntity ? 'Stopping...' : 'Stop'}</span>
                </Button>
              ) : null}

              {canTriggerSync ? (
                <Button
                  type="button"
                  size="sm"
                  disabled={
                    isAuthPending || triggerMutation.isPending || isRowActive || !row.isEnabled
                  }
                  onClick={() => void handleTrigger(forcedKind)}
                  className="h-8 gap-1.5 text-xs"
                >
                  <Play aria-hidden="true" className="h-3.5 w-3.5 fill-current" />
                  <span>{isRowActive ? 'Syncing...' : 'Sync Now'}</span>
                </Button>
              ) : null}
            </div>
          ) : undefined
        }
      />

      <ApiProblemBanner problem={pageProblem} onRetry={handleRefresh} />

      {entitiesView.isLoading ? (
        <Skeleton className="h-80 w-full rounded-xl" />
      ) : !row ? (
        <div className="rounded-xl border border-dashed border-border p-10 text-center text-sm text-muted-foreground">
          Entity <span className="font-mono text-foreground">{streamName}</span> is not subscribed
          on this connection.
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-xl border border-border bg-card px-4 py-3">
              <span className="block text-[11px] text-muted-foreground">Status &amp; Tier</span>
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                {renderStatusBadge(row)}
                {row.canonicalEntityType ? (
                  <StatusBadge
                    tone={StatusTone.REPLAY}
                    label={`Canonical: ${row.canonicalEntityType}`}
                  />
                ) : (
                  <StatusBadge tone={StatusTone.NEUTRAL} label="Replica Only" />
                )}
              </div>
            </div>
            <div className="rounded-xl border border-border bg-card px-4 py-3">
              <span className="block text-[11px] text-muted-foreground">Records Synced</span>
              <span className="mt-1 block text-lg font-semibold font-mono tabular-nums text-foreground">
                {row.recordsSyncedCount.toLocaleString()}
              </span>
            </div>
            <div className="rounded-xl border border-border bg-card px-4 py-3">
              <span className="block text-[11px] text-muted-foreground">Last Synced</span>
              <span
                title={formatUtcTimestamp(row.lastSyncedAt)}
                className="mt-1 block text-sm font-semibold text-foreground"
              >
                {row.lastSyncedAt ? formatRelativeTime(row.lastSyncedAt) : 'Never synced'}
              </span>
            </div>
            <div className="rounded-xl border border-border bg-card px-4 py-3">
              <span className="block text-[11px] text-muted-foreground">Schedule</span>
              <span className="mt-1 block text-sm font-semibold text-foreground">
                {scheduleLabel}
              </span>
              <span className="block text-[11px] text-muted-foreground">
                {formatNextSyncLabel(row, nowMs)}
              </span>
            </div>
          </div>

          <Tabs value={activeTab} onValueChange={handleTabChange}>
            <TabsList className="h-auto w-full justify-start gap-8 rounded-none border-b border-border bg-transparent p-0">
              <TabsTrigger
                value={EntityInspectorTab.DATA}
                className={`${UNDERLINE_TAB_TRIGGER_CLASS} gap-1.5 px-1`}
              >
                <Database aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Data ({row.recordsSyncedCount.toLocaleString()})</span>
              </TabsTrigger>
              <TabsTrigger
                value={EntityInspectorTab.SCHEMA}
                className={`${UNDERLINE_TAB_TRIGGER_CLASS} gap-1.5 px-1`}
              >
                <TableProperties aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Schema ({row.fields.length})</span>
              </TabsTrigger>
              <TabsTrigger
                value={EntityInspectorTab.RUNS}
                className={`${UNDERLINE_TAB_TRIGGER_CLASS} gap-1.5 px-1`}
              >
                <History aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Sync Runs ({entityRuns.length})</span>
              </TabsTrigger>
              <TabsTrigger
                value={EntityInspectorTab.SETTINGS}
                className={`${UNDERLINE_TAB_TRIGGER_CLASS} gap-1.5 px-1`}
              >
                <SlidersHorizontal aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Settings &amp; Watermark</span>
              </TabsTrigger>
            </TabsList>

            <TabsContent value={EntityInspectorTab.DATA} className="pt-5">
              <NormalizedEntityDataTable
                key={row.streamName}
                connectionId={connectionId}
                streamName={row.streamName}
                canonicalEntityType={row.canonicalEntityType}
                fields={row.fields}
                primaryKey={row.primaryKey}
              />
            </TabsContent>

            <TabsContent value={EntityInspectorTab.SCHEMA} className="space-y-6 pt-5">
              <FormSection
                title="Schema Overview"
                description="Keying, incremental cursor, and Data Plane storage tier for this stream."
              >
                <ReadOnlyFieldGrid items={schemaOverviewItems} />
              </FormSection>
              <SubscribedEntitySchemaPanel primaryKey={row.primaryKey} fields={row.fields} />
            </TabsContent>

            <TabsContent value={EntityInspectorTab.RUNS} className="space-y-6 pt-5">
              <FormSection
                title="Sync Runs"
                description="Execution history for this entity stream. Click any run to inspect its batch records and pipeline."
              >
                <DataTable
                  variant="grid"
                  maxHeight="none"
                  data={entityRuns}
                  columns={entityRunColumns}
                  getRowId={(run) => run.runId}
                  ariaLabel={`${row.streamName} sync runs`}
                  emptyTitle={`No sync runs recorded for "${row.streamName}" yet.`}
                  pageSize={20}
                  onRowClick={
                    canReadTraces
                      ? (run) =>
                          navigation.toTraceDetail(run.traceId, {
                            from: 'entity',
                            connectionId,
                            stream: row.streamName,
                          })
                      : undefined
                  }
                  getRowHref={
                    canReadTraces && navigation.getTraceHref
                      ? (run) =>
                          navigation.getTraceHref?.(run.traceId, {
                            from: 'entity',
                            connectionId,
                            stream: row.streamName,
                          })
                      : undefined
                  }
                />
              </FormSection>
            </TabsContent>

            <TabsContent value={EntityInspectorTab.SETTINGS} className="space-y-6 pt-5">
              <FormSection
                title="Sync Configuration"
                description="Control how and when records are pulled from this entity stream."
              >
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <div className="space-y-1.5">
                    <Label htmlFor={syncModeId} className="text-xs font-medium text-foreground">
                      Sync Mode
                    </Label>
                    <Select
                      value={row.syncMode}
                      disabled={!canWriteFlows}
                      onValueChange={(val) => void handleSyncModeChange(val)}
                    >
                      <SelectTrigger id={syncModeId} className="h-9 text-xs">
                        <SelectValue>
                          {SYNC_MODE_OPTIONS.find((opt) => opt.value === row.syncMode)?.label ??
                            row.syncMode}
                        </SelectValue>
                      </SelectTrigger>
                      <SelectContent>
                        {SYNC_MODE_OPTIONS.map((opt) => (
                          <SelectItem key={opt.value} value={opt.value}>
                            {opt.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor={syncFromId} className="text-xs font-medium text-foreground">
                      Sync From
                    </Label>
                    <div className="flex items-center gap-2">
                      <Select
                        value={row.syncFrom}
                        disabled={!canWriteFlows}
                        onValueChange={(val) => void handleSyncFromChange(val)}
                      >
                        <SelectTrigger id={syncFromId} className="h-9 text-xs">
                          <SelectValue>
                            {SYNC_FROM_OPTIONS.find((opt) => opt.value === row.syncFrom)?.label ??
                              row.syncFrom}
                          </SelectValue>
                        </SelectTrigger>
                        <SelectContent>
                          {SYNC_FROM_OPTIONS.map((opt) => (
                            <SelectItem key={opt.value} value={opt.value}>
                              {opt.label}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      {row.syncFrom === EntitySyncFrom.CUSTOM ? (
                        <Input
                          type="date"
                          disabled={!canWriteFlows}
                          aria-label="Custom sync start date"
                          value={row.syncFromAt ? row.syncFromAt.slice(0, 10) : ''}
                          onChange={(e) => void handleCustomDateChange(e.target.value)}
                          className="h-9 w-36 text-xs"
                        />
                      ) : null}
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor={syncScheduleId} className="text-xs font-medium text-foreground">
                      Schedule
                    </Label>
                    <Select
                      value={row.schedule}
                      disabled={!canWriteFlows}
                      onValueChange={(val) => void handleScheduleChange(val)}
                    >
                      <SelectTrigger id={syncScheduleId} className="h-9 text-xs">
                        <SelectValue>{scheduleLabel}</SelectValue>
                      </SelectTrigger>
                      <SelectContent>
                        {SCHEDULE_OPTIONS.map((opt) => (
                          <SelectItem key={opt.value} value={opt.value}>
                            {opt.label}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                </div>
              </FormSection>

              <FormSection
                title="Data Plane Sync Watermark"
                description="Current incremental cursor and cumulative record totals in the tenant Data Plane."
              >
                <ReadOnlyFieldGrid items={watermarkItems} />
              </FormSection>

              {canTriggerSync || canWriteFlows ? (
                <FormSection
                  title="Maintenance Actions"
                  description="Trigger a full refresh, reset the incremental watermark, or unsubscribe this entity."
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      {canTriggerSync ? (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={
                            isAuthPending ||
                            triggerMutation.isPending ||
                            isRowActive ||
                            !row.isEnabled
                          }
                          onClick={() => void handleTrigger(SyncRunKind.FULL_REFRESH)}
                          className="h-8 gap-1.5 text-xs"
                        >
                          <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
                          <span>Run Full Refresh</span>
                        </Button>
                      ) : null}
                      {canWriteFlows ? (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={row.recordsSyncedCount === 0 && row.cursorValue === null}
                          onClick={() => {
                            setConfirmError(null);
                            setPendingAction({ kind: 'reset', streamName: row.streamName });
                          }}
                          className="h-8 gap-1.5 text-xs"
                        >
                          <RotateCcw aria-hidden="true" className="h-3.5 w-3.5" />
                          <span>Reset Checkpoint</span>
                        </Button>
                      ) : null}
                    </div>

                    {canWriteFlows ? (
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={isRowActive || removeEntityMutation.isPending}
                        onClick={() => {
                          setConfirmError(null);
                          setPendingAction({ kind: 'remove', streamName: row.streamName });
                        }}
                        className="h-8 gap-1.5 border-destructive/40 text-xs text-destructive hover:text-destructive"
                      >
                        <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
                        <span>Remove Entity</span>
                      </Button>
                    ) : null}
                  </div>
                </FormSection>
              ) : null}
            </TabsContent>
          </Tabs>
        </>
      )}

      <ConfirmActionDialog
        open={pendingAction !== null}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) {
            setConfirmError(null);
            setPendingAction(null);
          }
        }}
        title={
          pendingAction?.kind === 'reset'
            ? `Reset Checkpoint for "${pendingAction.streamName}"?`
            : `Remove Entity "${pendingAction?.streamName ?? ''}"?`
        }
        description={
          pendingAction?.kind === 'reset'
            ? 'This clears the saved Data Plane sync cursor so the next sync re-fetches historical records.'
            : 'This unsubscribes the entity stream from this connection and removes its Data Plane sync watermark.'
        }
        confirmLabel={pendingAction?.kind === 'reset' ? 'Reset Checkpoint' : 'Remove Entity'}
        pendingLabel={pendingAction?.kind === 'reset' ? 'Resetting...' : 'Removing...'}
        isPending={isConfirmPending}
        errorMessage={confirmError}
        onConfirm={() => void handleConfirmPendingAction()}
      />
    </div>
  );
}
