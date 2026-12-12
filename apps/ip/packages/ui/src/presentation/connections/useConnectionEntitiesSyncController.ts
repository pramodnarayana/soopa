import { ApiErrorCode, type ApiProblem } from '@soopa/ui';
import { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import {
  useAddConnectionEntityMutation,
  useConnectionEntitiesQuery,
  useRemoveConnectionEntityMutation,
  useResetConnectionEntityCheckpointMutation,
  useUpdateConnectionEntityMutation,
} from '../../application/use-connection-entity-queries';
import {
  useDiscoverCatalogMutation,
  useDiscoveredStreamsQuery,
} from '../../application/use-connection-queries';
import {
  useCancelSyncRunMutation,
  useSyncRunsQuery,
  useTriggerSyncRunMutation,
} from '../../application/use-sync-run-queries';
import { IpCapability } from '../../domain/capabilities';
import type { Connection } from '../../domain/connection';
import {
  ConnectionStatus,
  EntitySyncFrom,
  EntitySyncSchedule,
  SyncRunKind,
  type SyncRunKindValue,
  SyncRunStatus,
} from '../../domain/enums';
import type { SyncRun } from '../../domain/sync-run';
import { IpWorkspaceContext } from '../../provider/IpRepositoriesContext';
import {
  EntityInspectorTab,
  type EntityInspectorTabValue,
  type EntityRow,
  EntityRowLocalStatus,
  isEntitySyncFromValue,
  isEntitySyncScheduleValue,
  isSyncModeValue,
  SCHEDULE_OPTIONS,
  SYNC_FROM_OPTIONS,
  SYNC_MODE_OPTIONS,
} from './connection-entities-types';

export function reconcileSelectedStreamNames(
  previous: Set<string>,
  validStreamNames: ReadonlySet<string>,
  newlyAddedStreams: readonly string[] = [],
): Set<string> {
  let mutated = false;
  const next = new Set<string>();
  for (const name of previous) {
    if (validStreamNames.has(name)) {
      next.add(name);
    } else {
      mutated = true;
    }
  }
  for (const added of newlyAddedStreams) {
    if (validStreamNames.has(added) && !next.has(added)) {
      next.add(added);
      mutated = true;
    }
  }
  return mutated ? next : previous;
}

export interface UseConnectionEntitiesSyncControllerParams {
  readonly connectionId: string;
  readonly connection?: Connection;
  readonly onProblem: (problem: ApiProblem | null) => void;
}

export function useConnectionEntitiesSyncController({
  connectionId,
  connection,
  onProblem,
}: UseConnectionEntitiesSyncControllerParams) {
  const workspace = useContext(IpWorkspaceContext);
  const canReadFlows = workspace?.hasCapability(IpCapability.FLOWS_READ) ?? false;
  const canWriteFlows = workspace?.hasCapability(IpCapability.FLOWS_WRITE) ?? false;
  const canTriggerSync = workspace?.hasCapability(IpCapability.SYNC_TRIGGER) ?? false;
  const [search, setSearch] = useState('');
  const [isSyncingAll, setIsSyncingAll] = useState(false);
  const [isAddingBatch, setIsAddingBatch] = useState(false);
  const [isDiscoverOpen, setIsDiscoverOpen] = useState(false);
  const [discoveryProblem, setDiscoveryProblem] = useState<ApiProblem | null>(null);

  const isAuthPending = connection?.status === ConnectionStatus.PENDING_AUTH;

  const entitiesView = useConnectionEntitiesQuery(connectionId, canReadFlows);
  const hasScheduledEntities = useMemo(
    () =>
      (entitiesView.data ?? []).some(
        (entity) => entity.isEnabled && entity.schedule !== EntitySyncSchedule.MANUAL,
      ),
    [entitiesView.data],
  );
  const discoveredView = useDiscoveredStreamsQuery(canWriteFlows ? connectionId : '');
  const runsView = useSyncRunsQuery(connectionId, 50, hasScheduledEntities, canReadFlows);

  const discoverMutation = useDiscoverCatalogMutation(connectionId);
  const addEntityMutation = useAddConnectionEntityMutation(connectionId);
  const updateEntityMutation = useUpdateConnectionEntityMutation(connectionId);
  const removeEntityMutation = useRemoveConnectionEntityMutation(connectionId);
  const resetCheckpointMutation = useResetConnectionEntityCheckpointMutation(connectionId);
  const triggerMutation = useTriggerSyncRunMutation(connectionId);
  const cancelRunMutation = useCancelSyncRunMutation(connectionId);

  const combinedQueryProblem = entitiesView.problem ?? runsView.problem ?? discoveredView.problem;

  useEffect(() => {
    if (combinedQueryProblem) {
      onProblem(combinedQueryProblem);
    }
  }, [combinedQueryProblem, onProblem]);

  const entityRows = useMemo<EntityRow[]>(() => {
    const latestRunByStream = new Map<string, SyncRun>();
    const activeRunByStream = new Map<string, SyncRun>();
    for (const run of runsView.data ?? []) {
      if (!latestRunByStream.has(run.streamName)) {
        latestRunByStream.set(run.streamName, run);
      }
      if (
        !activeRunByStream.has(run.streamName) &&
        (run.status === SyncRunStatus.PENDING || run.status === SyncRunStatus.RUNNING)
      ) {
        activeRunByStream.set(run.streamName, run);
      }
    }

    return (entitiesView.data ?? []).map((entity) => {
      const latestRun = latestRunByStream.get(entity.streamName);
      const activeRun = activeRunByStream.get(entity.streamName);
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
    });
  }, [entitiesView.data, runsView.data]);

  const activeStreamNames = useMemo(() => {
    const set = new Set<string>();
    for (const row of entityRows) {
      set.add(row.streamName);
    }
    return set;
  }, [entityRows]);

  const selectableStreamNames = useMemo(() => {
    const set = new Set<string>();
    for (const row of entityRows) {
      if (row.isEnabled) {
        set.add(row.streamName);
      }
    }
    return set;
  }, [entityRows]);

  const [selectedStreams, setSelectedStreams] = useState<Set<string>>(() => {
    const initial = new Set<string>();
    for (const row of entityRows) {
      if (row.isEnabled) {
        initial.add(row.streamName);
      }
    }
    return initial;
  });

  const initializedForConnectionRef = useRef<string | null>(
    entityRows.length > 0 ? connectionId : null,
  );
  useEffect(() => {
    if (initializedForConnectionRef.current !== connectionId) {
      initializedForConnectionRef.current = null;
      setSelectedStreams(new Set());
    }
  }, [connectionId]);

  useEffect(() => {
    if (
      initializedForConnectionRef.current !== connectionId &&
      (entitiesView.data?.length ?? 0) > 0
    ) {
      initializedForConnectionRef.current = connectionId;
      setSelectedStreams((prev) => {
        const next = new Set(prev);
        for (const entity of entitiesView.data ?? []) {
          if (entity.isEnabled) {
            next.add(entity.streamName);
          }
        }
        return next;
      });
    }
  }, [connectionId, entitiesView.data]);

  useEffect(() => {
    setSelectedStreams((prev) => reconcileSelectedStreamNames(prev, selectableStreamNames));
  }, [selectableStreamNames]);

  const triggerDiscovery = useCallback(async (): Promise<boolean> => {
    if (!canWriteFlows || isAuthPending || discoverMutation.isPending) {
      return false;
    }
    onProblem(null);
    setDiscoveryProblem(null);
    try {
      const res = await discoverMutation.mutateAsync();
      if (!res.ok) {
        setDiscoveryProblem(res.error);
        onProblem(res.error);
        toast.error(res.error.message);
        return false;
      }
      return true;
    } catch (caught: unknown) {
      const errProblem: ApiProblem = {
        code: ApiErrorCode.SERVER_ERROR,
        status: 500,
        message:
          caught instanceof Error
            ? caught.message
            : 'Unexpected error while discovering connector streams.',
      };
      setDiscoveryProblem(errProblem);
      onProblem(errProblem);
      toast.error(errProblem.message);
      return false;
    }
  }, [canWriteFlows, isAuthPending, discoverMutation, onProblem]);

  const handleOpenDiscover = useCallback(() => {
    setDiscoveryProblem(null);
    setIsDiscoverOpen(true);
    void triggerDiscovery();
  }, [triggerDiscovery]);

  const handleRefreshSchema = useCallback(async (): Promise<void> => {
    const ok = await triggerDiscovery();
    if (ok) {
      toast.success('Refreshed upstream connector schema.');
    }
  }, [triggerDiscovery]);

  const handleAddDiscoveredEntities = useCallback(
    async (streamNames: readonly string[]): Promise<boolean> => {
      const targets = streamNames
        .map((s) => s.trim())
        .filter((s) => s.length > 0 && !activeStreamNames.has(s));
      if (targets.length === 0) return true;

      setIsAddingBatch(true);
      onProblem(null);
      const added: string[] = [];
      let lastProblem: ApiProblem | null = null;

      try {
        for (const trimmed of targets) {
          const discoveredStream = discoveredView.data?.streams.find((s) => s.name === trimmed);
          const supportsIncremental =
            discoveredStream === undefined ||
            discoveredStream.supportedSyncModes.length === 0 ||
            discoveredStream.supportedSyncModes.includes(SyncRunKind.INCREMENTAL);
          const syncMode = supportsIncremental ? SyncRunKind.INCREMENTAL : SyncRunKind.FULL_REFRESH;

          const res = await addEntityMutation.mutateAsync({
            streamName: trimmed,
            syncMode,
            schedule: EntitySyncSchedule.MANUAL,
            syncFrom: EntitySyncFrom.ALL,
            isEnabled: true,
            primaryKey: discoveredStream?.primaryKey ?? [],
            fields: discoveredStream?.fields ?? [],
            cursorField: discoveredStream?.cursorField ?? null,
            canonicalEntityType: discoveredStream?.canonicalEntityType ?? null,
          });
          if (res.ok) {
            added.push(res.value.streamName);
          } else {
            lastProblem = res.error;
          }
        }

        if (added.length > 0) {
          setSelectedStreams((prev) => new Set([...prev, ...added]));
        }
        if (lastProblem) {
          onProblem(lastProblem);
          toast.error(
            added.length > 0
              ? `Subscribed ${added.length} entity(ies), but some failed: ${lastProblem.message}`
              : lastProblem.message,
          );
          return false;
        }
        toast.success(
          added.length === 1
            ? `Subscribed to "${added[0]}".`
            : `Subscribed to ${added.length} entities.`,
        );
        return true;
      } finally {
        setIsAddingBatch(false);
      }
    },
    [activeStreamNames, discoveredView.data?.streams, addEntityMutation, onProblem],
  );

  const filteredEntityRows = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return entityRows;
    return entityRows.filter(
      (r) =>
        r.streamName.toLowerCase().includes(q) ||
        (r.canonicalEntityType?.toLowerCase().includes(q) ?? false),
    );
  }, [entityRows, search]);

  const selectableVisibleRows = useMemo(
    () => filteredEntityRows.filter((r) => r.isEnabled),
    [filteredEntityRows],
  );

  const allVisibleSelected =
    selectableVisibleRows.length > 0 &&
    selectableVisibleRows.every((r) => selectedStreams.has(r.streamName));

  const someVisibleSelected =
    selectableVisibleRows.some((r) => selectedStreams.has(r.streamName)) && !allVisibleSelected;

  const toggleSelectAll = useCallback(() => {
    const next = new Set(selectedStreams);
    for (const r of selectableVisibleRows) {
      if (allVisibleSelected) {
        next.delete(r.streamName);
      } else {
        next.add(r.streamName);
      }
    }
    setSelectedStreams(next);
  }, [allVisibleSelected, selectableVisibleRows, selectedStreams]);

  const toggleStream = useCallback((streamName: string) => {
    setSelectedStreams((prev) => {
      const next = new Set(prev);
      if (next.has(streamName)) {
        next.delete(streamName);
      } else {
        next.add(streamName);
      }
      return next;
    });
  }, []);

  const handleOpenInspector = useCallback(
    (streamName: string, activeTab: EntityInspectorTabValue = EntityInspectorTab.DATA) => {
      workspace?.navigation.toConnectionEntityDetail?.(connectionId, streamName, activeTab);
    },
    [connectionId, workspace],
  );

  const handleToggleEnabled = useCallback(
    async (streamName: string, nextEnabled: boolean): Promise<void> => {
      onProblem(null);
      const res = await updateEntityMutation.mutateAsync({
        streamName,
        input: { isEnabled: nextEnabled },
      });
      if (!res.ok) {
        onProblem(res.error);
        toast.error(res.error.message);
        return;
      }
      toast.success(
        nextEnabled ? `Enabled sync for "${streamName}".` : `Paused sync for "${streamName}".`,
      );
    },
    [updateEntityMutation, onProblem],
  );

  const handleSyncModeChange = useCallback(
    async (streamName: string, rawSyncMode: string): Promise<void> => {
      if (!isSyncModeValue(rawSyncMode)) return;
      onProblem(null);
      const res = await updateEntityMutation.mutateAsync({
        streamName,
        input: { syncMode: rawSyncMode },
      });
      if (!res.ok) {
        onProblem(res.error);
        toast.error(res.error.message);
        return;
      }
      const match = SYNC_MODE_OPTIONS.find((opt) => opt.value === rawSyncMode);
      toast.success(`Sync mode for "${streamName}" set to ${match?.label ?? rawSyncMode}.`);
    },
    [updateEntityMutation, onProblem],
  );

  const handleSyncFromChange = useCallback(
    async (row: EntityRow, rawSyncFrom: string): Promise<void> => {
      if (!isEntitySyncFromValue(rawSyncFrom)) return;
      onProblem(null);
      const fallbackDateIso = `${new Date().toISOString().slice(0, 10)}T00:00:00Z`;
      const syncFromAt =
        rawSyncFrom === EntitySyncFrom.CUSTOM ? (row.syncFromAt ?? fallbackDateIso) : null;

      const res = await updateEntityMutation.mutateAsync({
        streamName: row.streamName,
        input: { syncFrom: rawSyncFrom, syncFromAt },
      });
      if (!res.ok) {
        onProblem(res.error);
        toast.error(res.error.message);
        return;
      }
      const match = SYNC_FROM_OPTIONS.find((opt) => opt.value === rawSyncFrom);
      toast.success(`Sync from for "${row.streamName}" set to ${match?.label ?? rawSyncFrom}.`);
    },
    [updateEntityMutation, onProblem],
  );

  const handleCustomDateChange = useCallback(
    async (streamName: string, nextDate: string): Promise<void> => {
      if (!nextDate) return;
      onProblem(null);
      const res = await updateEntityMutation.mutateAsync({
        streamName,
        input: {
          syncFrom: EntitySyncFrom.CUSTOM,
          syncFromAt: `${nextDate}T00:00:00Z`,
        },
      });
      if (!res.ok) {
        onProblem(res.error);
        toast.error(res.error.message);
      }
    },
    [updateEntityMutation, onProblem],
  );

  const handleScheduleChange = useCallback(
    async (streamName: string, rawSchedule: string): Promise<void> => {
      if (!isEntitySyncScheduleValue(rawSchedule)) return;
      onProblem(null);
      const res = await updateEntityMutation.mutateAsync({
        streamName,
        input: { schedule: rawSchedule },
      });
      if (!res.ok) {
        onProblem(res.error);
        toast.error(res.error.message);
        return;
      }
      const match = SCHEDULE_OPTIONS.find((opt) => opt.value === rawSchedule);
      toast.success(`Sync schedule for "${streamName}" set to ${match?.label ?? rawSchedule}.`);
    },
    [updateEntityMutation, onProblem],
  );

  const handleRemoveEntity = useCallback(
    async (streamName: string): Promise<string | null> => {
      onProblem(null);
      const res = await removeEntityMutation.mutateAsync(streamName);
      if (!res.ok) {
        onProblem(res.error);
        return res.error.message;
      }
      toast.success(`Removed "${streamName}" from subscribed entities.`);
      return null;
    },
    [removeEntityMutation, onProblem],
  );

  const handleResetCheckpoint = useCallback(
    async (streamName: string): Promise<string | null> => {
      onProblem(null);
      const res = await resetCheckpointMutation.mutateAsync(streamName);
      if (!res.ok) {
        onProblem(res.error);
        return res.error.message;
      }
      toast.success(`Reset sync checkpoint for "${streamName}".`);
      return null;
    },
    [resetCheckpointMutation, onProblem],
  );

  const handleTrigger = useCallback(
    async (streamName: string, forcedKind: SyncRunKindValue): Promise<void> => {
      const trimmed = streamName.trim();
      if (!trimmed) return;
      onProblem(null);
      const res = await triggerMutation.mutateAsync({ streamName: trimmed, forcedKind });
      if (!res.ok) {
        onProblem(res.error);
        toast.error(res.error.message);
        return;
      }
      toast.success(`Triggered sync for "${trimmed}".`);
    },
    [triggerMutation, onProblem],
  );

  const handleSyncAllSelected = async (): Promise<void> => {
    if (isSyncingAll || !canTriggerSync || selectedStreams.size === 0) return;
    setIsSyncingAll(true);
    onProblem(null);
    let successCount = 0;
    let skippedActiveCount = 0;
    const failedStreams: string[] = [];
    let lastProblem: ApiProblem | null = null;

    try {
      for (const streamName of selectedStreams) {
        const entityRow = entityRows.find((r) => r.streamName === streamName);
        if (!entityRow || !entityRow.isEnabled) {
          continue;
        }
        if (
          entityRow.status === SyncRunStatus.PENDING ||
          entityRow.status === SyncRunStatus.RUNNING
        ) {
          skippedActiveCount += 1;
          continue;
        }
        const forcedKind =
          entityRow.syncMode === SyncRunKind.FULL_REFRESH
            ? SyncRunKind.FULL_REFRESH
            : SyncRunKind.INCREMENTAL;
        const res = await triggerMutation.mutateAsync({ streamName, forcedKind });
        if (res.ok) {
          successCount += 1;
        } else {
          failedStreams.push(streamName);
          lastProblem = res.error;
        }
      }

      if (failedStreams.length > 0) {
        if (lastProblem) {
          onProblem(lastProblem);
        }
        toast.error(
          `Sync triggered for ${successCount} stream(s), but failed for ${failedStreams.length}: ${failedStreams.join(', ')}`,
        );
      } else if (successCount > 0) {
        toast.success(
          skippedActiveCount > 0
            ? `Triggered sync for ${successCount} stream(s) (${skippedActiveCount} already running).`
            : `Triggered sync for ${successCount} selected entity stream(s).`,
        );
      } else if (skippedActiveCount > 0) {
        toast.info('All selected entities already have an active sync run.');
      }
    } catch (err) {
      const problem: ApiProblem = {
        code: ApiErrorCode.SERVER_ERROR,
        status: 500,
        message:
          err instanceof Error ? err.message : 'Unexpected execution error during batch sync.',
      };
      onProblem(problem);
      toast.error(problem.message);
    } finally {
      setIsSyncingAll(false);
    }
  };

  const [stoppingStreamName, setStoppingStreamName] = useState<string | null>(null);

  const handleStopEntity = useCallback(
    async (row: EntityRow): Promise<void> => {
      if (stoppingStreamName === row.streamName) return;
      onProblem(null);
      setStoppingStreamName(row.streamName);
      try {
        let didCancelRun = false;
        let didStopSchedule = false;

        if (row.activeRunId && canTriggerSync) {
          const cancelRes = await cancelRunMutation.mutateAsync({
            runId: row.activeRunId,
            reason: 'Stopped by user',
          });
          if (!cancelRes.ok) {
            onProblem(cancelRes.error);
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
            onProblem(schedRes.error);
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
        setStoppingStreamName(null);
      }
    },
    [
      canTriggerSync,
      canWriteFlows,
      cancelRunMutation,
      onProblem,
      stoppingStreamName,
      updateEntityMutation,
    ],
  );

  const handleRefreshStatus = useCallback(() => {
    onProblem(null);
    if (canReadFlows) {
      void entitiesView.refetch();
      void runsView.refetch();
    }
  }, [canReadFlows, entitiesView, onProblem, runsView]);

  return {
    canReadFlows,
    canWriteFlows,
    canTriggerSync,
    search,
    setSearch,
    isSyncingAll,
    isAddingBatch,
    isAuthPending,
    isDiscoverOpen,
    setIsDiscoverOpen,
    stoppingStreamName,
    discoveryProblem: discoveryProblem ?? discoveredView.problem,
    entityRows,
    filteredEntityRows,
    activeStreamNames,
    selectableStreamNames,
    selectedStreams,
    allVisibleSelected,
    someVisibleSelected,
    entitiesView,
    discoveredView,
    runsView,
    discoverMutation,
    addEntityMutation,
    updateEntityMutation,
    removeEntityMutation,
    resetCheckpointMutation,
    triggerMutation,
    cancelRunMutation,
    toggleSelectAll,
    toggleStream,
    handleOpenDiscover,
    handleRefreshSchema,
    handleAddDiscoveredEntities,
    handleOpenInspector,
    handleToggleEnabled,
    handleSyncModeChange,
    handleSyncFromChange,
    handleCustomDateChange,
    handleScheduleChange,
    handleRemoveEntity,
    handleResetCheckpoint,
    handleTrigger,
    handleStopEntity,
    handleRefreshStatus,
    handleSyncAllSelected,
  };
}
