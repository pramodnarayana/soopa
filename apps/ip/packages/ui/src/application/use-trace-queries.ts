import {
  type PlatformResultQueryView,
  projectPlatformResultQuery,
  recordPlatformMutationOutcome,
} from '@soopa/ui';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { JsonRecord, ReplayStageValue } from '../domain/enums';
import type { IpTrace, IpTraceLineageItem, ListRecentTracesFilter } from '../domain/trace';
import { useIpWorkspace } from '../provider/IpRepositoriesContext';
import { ipQueryKeys } from './query-keys';

export function useRecentTracesQuery(
  filter?: ListRecentTracesFilter,
  enabled = true,
): PlatformResultQueryView<readonly IpTraceLineageItem[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.traces.recent(tenantId, filter),
    queryFn: ({ signal }) => repositories.traces.listRecentTraces(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useSearchTracesByCorrelationQuery(
  correlationId: string,
  limit = 50,
  enabled = true,
): PlatformResultQueryView<readonly IpTraceLineageItem[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const trimmed = correlationId.trim();
  const query = useQuery({
    queryKey: ipQueryKeys.traces.search(tenantId, trimmed, limit),
    queryFn: ({ signal }) =>
      repositories.traces.searchByCorrelation(tenantId, trimmed, limit, signal),
    enabled: Boolean(tenantId && trimmed.length > 0 && enabled),
  });
  return projectPlatformResultQuery(query);
}

export function useIpTraceQuery(
  traceId: string,
  hydratePayloads = false,
  enabled = true,
): PlatformResultQueryView<IpTrace> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.traces.detail(tenantId, traceId, hydratePayloads),
    queryFn: ({ signal }) =>
      repositories.traces.getTrace(tenantId, traceId, hydratePayloads, signal),
    enabled: Boolean(tenantId && traceId) && enabled,
    placeholderData: (previousData, previousQuery) =>
      previousQuery?.queryKey[2] === tenantId && previousQuery?.queryKey[5] === traceId
        ? keepPreviousData(previousData)
        : undefined,
  });
  return projectPlatformResultQuery(query);
}

export function useIpTraceLineageQuery(
  traceId: string,
  enabled = true,
): PlatformResultQueryView<readonly IpTraceLineageItem[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.traces.lineage(tenantId, traceId),
    queryFn: ({ signal }) => repositories.traces.getTraceLineage(tenantId, traceId, signal),
    enabled: Boolean(tenantId && traceId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useReplayTransactionMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (params: { traceId: string; stage: ReplayStageValue }) =>
      repositories.traces.replayTransaction(tenantId, params.traceId, params.stage),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_trace.replay', res, {
          trace_id: variables.traceId,
          stage: variables.stage,
        })
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.traces.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.records.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.dashboard.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.runsAll(tenantId) });
      }
    },
  });
}

export function useModifyAndReplayMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (params: {
      traceId: string;
      stage: ReplayStageValue;
      modifiedPayload: JsonRecord;
      targetRecordId?: string;
    }) =>
      repositories.traces.modifyAndReplayTransaction(
        tenantId,
        params.traceId,
        params.stage,
        params.modifiedPayload,
        params.targetRecordId,
      ),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_trace.modify_and_replay', res, {
          trace_id: variables.traceId,
          stage: variables.stage,
        })
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.traces.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.records.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.dashboard.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.runsAll(tenantId) });
      }
    },
  });
}

export function useBulkReplayMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (params: { traceIds: readonly string[]; stage: ReplayStageValue }) =>
      repositories.traces.bulkReplayTransactions(tenantId, params.traceIds, params.stage),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_trace.bulk_replay', res, {
          requested_count: variables.traceIds.length,
          stage: variables.stage,
        })
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.traces.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.records.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.dashboard.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.runsAll(tenantId) });
      }
    },
  });
}
