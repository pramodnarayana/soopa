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
  useSyncRunsQuery,
  useTriggerSyncRunMutation,
} from '../../application/use-sync-run-queries';
import {
  useBindStreamTransformationMutation,
  useConnectionTransformationsQuery,
} from '../../application/use-transformation-queries';
import { IpCapability } from '../../domain/capabilities';
import type { Connection } from '../../domain/connection';
import {
  ConnectionStatus,
  EntitySyncFrom,
  EntitySyncSchedule,
  SyncRunKind,
  type SyncRunKindValue,
  SyncRunStatus,
  TransformationMode,
} from '../../domain/enums';
import type { SyncRun } from '../../domain/sync-run';
import { IpWorkspaceContext } from '../../provider/IpRepositoriesContext';
import {
  type EntityRow,
  EntityRowLocalStatus,
  isEntitySyncFromValue,
  isEntitySyncScheduleValue,
  SCHEDULE_OPTIONS,
  SYNC_FROM_OPTIONS,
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
  readonly initialExpandedEntity?: string | null;
}

export function useConnectionEntitiesSyncController({
  connectionId,
  connection,
  onProblem,
  initialExpandedEntity,
}: UseConnectionEntitiesSyncControllerParams) {
  const workspace = useContext(IpWorkspaceContext);
  const canWriteFlows = workspace?.hasCapability(IpCapability.FLOWS_WRITE) ?? false;
  const canTriggerSync = workspace?.hasCapability(IpCapability.SYNC_TRIGGER) ?? false;
  const [search, setSearch] = useState('');
  const [isSyncingAll, setIsSyncingAll] = useState(false);
  const [expandedStreams, setExpandedStreams] = useState<Set<string>>(() =>
    initialExpandedEntity ? new Set([initialExpandedEntity]) : new Set(),
  );

  useEffect(() => {
    if (initialExpandedEntity) {
      setExpandedStreams((prev) => new Set([...prev, initialExpandedEntity]));
    }
  }, [initialExpandedEntity]);

  const isAuthPending = connection?.status === ConnectionStatus.PENDING_AUTH;

  const entitiesView = useConnectionEntitiesQuery(connectionId);
  const discoveredView = useDiscoveredStreamsQuery(canWriteFlows ? connectionId : '');
  const runsView = useSyncRunsQuery(connectionId, 40);
  const transformationsView = useConnectionTransformationsQuery(connectionId);

  const discoverMutation = useDiscoverCatalogMutation(connectionId);
  const addEntityMutation = useAddConnectionEntityMutation(connectionId);
  const bindStreamTransformationMutation = useBindStreamTransformationMutation();
  const updateEntityMutation = useUpdateConnectionEntityMutation(connectionId);
  const removeEntityMutation = useRemoveConnectionEntityMutation(connectionId);
  const resetCheckpointMutation = useResetConnectionEntityCheckpointMutation(connectionId);
  const triggerMutation = useTriggerSyncRunMutation(connectionId);

  const combinedQueryProblem =
    entitiesView.problem ??
    runsView.problem ??
    transformationsView.problem ??
    discoveredView.problem;

  useEffect(() => {
    if (combinedQueryProblem) {
      onProblem(combinedQueryProblem);
    }
  }, [combinedQueryProblem, onProblem]);

  const entityRows = useMemo<EntityRow[]>(() => {
    const latestRunByStream = new Map<string, SyncRun>();
    for (const run of runsView.data ?? []) {
      if (!latestRunByStream.has(run.streamName)) {
        latestRunByStream.set(run.streamName, run);
      }
    }

    return (entitiesView.data ?? []).map((entity) => {
      const latestRun = latestRunByStream.get(entity.streamName);
      const status = latestRun
        ? latestRun.status
        : entity.lastSyncedAt
          ? SyncRunStatus.SUCCEEDED
          : EntityRowLocalStatus.UNSYNCED;
      return {
        entityId: entity.entityId,
        streamName: entity.streamName,
        syncMode: entity.syncMode,
        schedule: entity.schedule,
        syncFrom: entity.syncFrom,
        syncFromAt: entity.syncFromAt,
        isEnabled: entity.isEnabled,
        primaryKey: entity.primaryKey,
        fields: entity.fields,
        status,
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
      setExpandedStreams(initialExpandedEntity ? new Set([initialExpandedEntity]) : new Set());
    }
  }, [connectionId, initialExpandedEntity]);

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
    setSelectedStreams((prev) => reconcileSelectedStreamNames(prev, activeStreamNames));
  }, [activeStreamNames]);

  const handleSelectDiscoveredEntity = useCallback(
    async (streamName: string): Promise<void> => {
      const trimmed = streamName.trim();
      if (!trimmed || activeStreamNames.has(trimmed)) return;
      onProblem(null);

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
      });
      if (!res.ok) {
        onProblem(res.error);
        return;
      }

      if (discoveredStream?.defaultTransformationId) {
        const alreadyBound = (transformationsView.data ?? []).some(
          (binding) => binding.stream === res.value.streamName,
        );
        if (!alreadyBound) {
          const bindRes = await bindStreamTransformationMutation.mutateAsync({
            connectionId,
            stream: res.value.streamName,
            input: {
              transformationId: discoveredStream.defaultTransformationId,
              transformationVersion: discoveredStream.defaultTransformationVersion ?? 1,
              mode: TransformationMode.ACTIVE,
            },
          });
          if (!bindRes.ok) {
            onProblem(bindRes.error);
          }
        }
      }

      setSelectedStreams((prev) => new Set([...prev, res.value.streamName]));
      toast.success(`Subscribed to "${res.value.streamName}".`);
    },
    [
      activeStreamNames,
      discoveredView.data?.streams,
      addEntityMutation,
      bindStreamTransformationMutation,
      connectionId,
      transformationsView.data,
      onProblem,
    ],
  );

  const filteredEntityRows = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return entityRows;
    return entityRows.filter((r) => r.streamName.toLowerCase().includes(q));
  }, [entityRows, search]);

  const allVisibleSelected =
    filteredEntityRows.length > 0 &&
    filteredEntityRows.every((r) => selectedStreams.has(r.streamName));

  const toggleSelectAll = useCallback(() => {
    const next = new Set(selectedStreams);
    for (const r of filteredEntityRows) {
      if (allVisibleSelected) {
        next.delete(r.streamName);
      } else {
        next.add(r.streamName);
      }
    }
    setSelectedStreams(next);
  }, [allVisibleSelected, filteredEntityRows, selectedStreams]);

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

  const toggleRowExpanded = useCallback((streamName: string) => {
    setExpandedStreams((prev) => {
      const next = new Set(prev);
      if (next.has(streamName)) {
        next.delete(streamName);
      } else {
        next.add(streamName);
      }
      return next;
    });
  }, []);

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

  const handleDiscoverDropdownOpenChange = (open: boolean): void => {
    if (!open || !canWriteFlows || isAuthPending || discoverMutation.isPending) {
      return;
    }
    onProblem(null);
    void discoverMutation
      .mutateAsync()
      .then((res) => {
        if (!res.ok) {
          onProblem(res.error);
        }
      })
      .catch((caught: unknown) => {
        onProblem({
          code: ApiErrorCode.SERVER_ERROR,
          status: 500,
          message:
            caught instanceof Error
              ? caught.message
              : 'Unexpected error while discovering connector streams.',
        });
      });
  };

  const handleTrigger = useCallback(
    async (streamName: string, forcedKind: SyncRunKindValue): Promise<void> => {
      const trimmed = streamName.trim();
      if (!trimmed) return;
      onProblem(null);
      const res = await triggerMutation.mutateAsync({ streamName: trimmed, forcedKind });
      if (!res.ok) {
        onProblem(res.error);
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
    const failedStreams: string[] = [];
    let lastProblem: ApiProblem | null = null;

    try {
      for (const streamName of selectedStreams) {
        const entityRow = entityRows.find((r) => r.streamName === streamName);
        const forcedKind =
          entityRow?.syncMode === SyncRunKind.FULL_REFRESH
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
      } else {
        toast.success(`Triggered sync for ${successCount} selected entity stream(s).`);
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

  const handleOpenMapper = useCallback(
    (streamName: string) => {
      if (workspace?.navigation?.toStitchMapper) {
        workspace.navigation.toStitchMapper({
          sourceConnectionId: connectionId,
          streamName,
        });
      } else if (workspace?.navigation?.toTransformations) {
        workspace.navigation.toTransformations(connectionId);
      }
    },
    [workspace?.navigation, connectionId],
  );

  return {
    canWriteFlows,
    canTriggerSync,
    search,
    setSearch,
    isSyncingAll,
    isAuthPending,
    entityRows,
    filteredEntityRows,
    activeStreamNames,
    selectedStreams,
    expandedStreams,
    allVisibleSelected,
    entitiesView,
    discoveredView,
    runsView,
    transformationsView,
    discoverMutation,
    addEntityMutation,
    bindStreamTransformationMutation,
    removeEntityMutation,
    resetCheckpointMutation,
    triggerMutation,
    toggleSelectAll,
    toggleStream,
    toggleRowExpanded,
    handleSelectDiscoveredEntity,
    handleSyncFromChange,
    handleCustomDateChange,
    handleScheduleChange,
    handleRemoveEntity,
    handleResetCheckpoint,
    handleDiscoverDropdownOpenChange,
    handleTrigger,
    handleSyncAllSelected,
    handleOpenMapper,
  };
}
