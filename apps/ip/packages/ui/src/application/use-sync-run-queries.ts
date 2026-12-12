import {
  type PlatformResultQueryView,
  projectPlatformResultQuery,
  recordPlatformMutationOutcome,
} from '@soopa/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { SyncRunStatus } from '../domain/enums';
import type { SyncRun, TriggerSyncRunInput } from '../domain/sync-run';
import { useIpWorkspace } from '../provider/IpRepositoriesContext';
import { ipQueryKeys } from './query-keys';

const ACTIVE_SYNC_POLL_MS = 2_000;
const SCHEDULED_SYNC_POLL_MS = 15_000;

function isActiveSyncRunStatus(status: string): boolean {
  return status === SyncRunStatus.PENDING || status === SyncRunStatus.RUNNING;
}

function collectActiveRunIds(runs: readonly SyncRun[]): Set<string> {
  const ids = new Set<string>();
  for (const run of runs) {
    if (isActiveSyncRunStatus(run.status)) {
      ids.add(run.runId);
    }
  }
  return ids;
}

export function useSyncRunsQuery(
  connectionId: string,
  limit = 50,
  hasScheduledEntities = false,
  enabled = true,
): PlatformResultQueryView<readonly SyncRun[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const queryClient = useQueryClient();
  const prevSnapshotRef = useRef<{
    key: string;
    activeIds: Set<string>;
    terminalIds: Set<string>;
  }>({
    key: '',
    activeIds: new Set(),
    terminalIds: new Set(),
  });

  const query = useQuery({
    queryKey: ipQueryKeys.syncRuns.list(tenantId, connectionId, limit),
    queryFn: ({ signal }) =>
      repositories.syncRuns.listSyncRuns(tenantId, connectionId, limit, signal),
    enabled: Boolean(tenantId && connectionId) && enabled,
    refetchInterval: (q) => {
      const res = q.state.data;
      if (res && res.ok && collectActiveRunIds(res.value).size > 0) {
        return ACTIVE_SYNC_POLL_MS;
      }
      return hasScheduledEntities ? SCHEDULED_SYNC_POLL_MS : false;
    },
  });

  useEffect(() => {
    if (!tenantId || !connectionId) return;
    if (!query.data || !query.data.ok) return;

    const scopeKey = `${tenantId}:${connectionId}`;
    const currentActiveIds = collectActiveRunIds(query.data.value);
    const currentTerminalIds = new Set<string>();
    for (const run of query.data.value) {
      if (!isActiveSyncRunStatus(run.status)) {
        currentTerminalIds.add(run.runId);
      }
    }
    const prev = prevSnapshotRef.current;

    if (prev.key === scopeKey) {
      let activeFinished = false;
      for (const prevId of prev.activeIds) {
        if (!currentActiveIds.has(prevId)) {
          activeFinished = true;
          break;
        }
      }
      let newTerminalObserved = false;
      if (!activeFinished) {
        for (const terminalId of currentTerminalIds) {
          if (!prev.terminalIds.has(terminalId)) {
            newTerminalObserved = true;
            break;
          }
        }
      }
      if (activeFinished || newTerminalObserved) {
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.connections.entities(tenantId, connectionId),
        });
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.records.all(tenantId),
        });
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.traces.all(tenantId),
        });
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.dashboard.all(tenantId),
        });
      }
    }
    prevSnapshotRef.current = {
      key: scopeKey,
      activeIds: currentActiveIds,
      terminalIds: currentTerminalIds,
    };
  }, [query.data, queryClient, tenantId, connectionId]);

  return projectPlatformResultQuery(query);
}

export function useTriggerSyncRunMutation(connectionId: string) {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: TriggerSyncRunInput) =>
      repositories.syncRuns.triggerSyncRun(tenantId, connectionId, input),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_sync_run.trigger', res, {
          connection_id: connectionId,
          stream_name: variables.streamName,
          forced_kind: variables.forcedKind,
        })
      ) {
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.syncRuns.all(tenantId, connectionId),
        });
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.connections.entities(tenantId, connectionId),
        });
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.connections.detail(tenantId, connectionId),
        });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.dashboard.all(tenantId) });
      }
    },
  });
}

export function useCancelSyncRunMutation(connectionId: string) {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ runId, reason }: { readonly runId: string; readonly reason?: string }) =>
      repositories.syncRuns.cancelSyncRun(tenantId, connectionId, runId, reason),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_sync_run.cancel', res, {
          connection_id: connectionId,
          run_id: variables.runId,
        })
      ) {
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.syncRuns.all(tenantId, connectionId),
        });
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.connections.entities(tenantId, connectionId),
        });
      }
    },
  });
}
