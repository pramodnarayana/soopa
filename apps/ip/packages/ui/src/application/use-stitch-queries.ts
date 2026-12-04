import {
  type PlatformResultQueryView,
  projectPlatformResultQuery,
  recordPlatformMutationOutcome,
} from '@soopa/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { StitchRunStatus } from '../domain/enums';
import type {
  HandlerSpecSummary,
  ListStitchRunsFilter,
  RegisterStitchInput,
  Stitch,
  StitchDefinition,
  StitchRun,
  TriggerStitchEventInput,
  UpdateStitchInput,
} from '../domain/stitch';
import { useIpWorkspace } from '../provider/IpRepositoriesContext';
import { ipQueryKeys } from './query-keys';

const ACTIVE_STITCH_RUN_POLL_MS = 2_000;

export function isNonTerminalRunStatus(status: string): boolean {
  return (
    status === StitchRunStatus.PENDING ||
    status === StitchRunStatus.READY ||
    status === StitchRunStatus.RUNNING ||
    status === StitchRunStatus.WAITING ||
    status === StitchRunStatus.WAITING_ON_DEPENDENCY
  );
}

export function useHandlersQuery(
  enabled = true,
): PlatformResultQueryView<readonly HandlerSpecSummary[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.handlers(tenantId),
    queryFn: ({ signal }) => repositories.stitches.listHandlers(tenantId, signal),
    enabled: Boolean(tenantId) && enabled,
    staleTime: 60_000,
  });
  return projectPlatformResultQuery(query);
}

export function useHandlerQuery(handlerId: string): PlatformResultQueryView<HandlerSpecSummary> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.handler(tenantId, handlerId),
    queryFn: ({ signal }) => repositories.stitches.getHandler(tenantId, handlerId, signal),
    enabled: Boolean(tenantId && handlerId),
  });
  return projectPlatformResultQuery(query);
}

export function useStitchDefinitionsQuery(): PlatformResultQueryView<readonly StitchDefinition[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.definitions(tenantId),
    queryFn: ({ signal }) => repositories.stitches.listDefinitions(tenantId, signal),
    enabled: Boolean(tenantId),
    staleTime: 60_000,
  });
  return projectPlatformResultQuery(query);
}

export function useStitchDefinitionQuery(
  workflowId: string,
  version?: number,
): PlatformResultQueryView<StitchDefinition> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.definition(tenantId, workflowId, version),
    queryFn: ({ signal }) =>
      repositories.stitches.getDefinition(tenantId, workflowId, version, signal),
    enabled: Boolean(tenantId && workflowId),
  });
  return projectPlatformResultQuery(query);
}

export function useStitchesQuery(enabled = true): PlatformResultQueryView<readonly Stitch[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.list(tenantId),
    queryFn: ({ signal }) => repositories.stitches.listStitches(tenantId, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useStitchQuery(stitchId: string): PlatformResultQueryView<Stitch> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.detail(tenantId, stitchId),
    queryFn: ({ signal }) => repositories.stitches.getStitch(tenantId, stitchId, signal),
    enabled: Boolean(tenantId && stitchId),
  });
  return projectPlatformResultQuery(query);
}

export function useStitchRunsQuery(
  filter?: ListStitchRunsFilter,
  enabled = true,
): PlatformResultQueryView<readonly StitchRun[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.runs(tenantId, filter),
    queryFn: ({ signal }) => repositories.stitches.listRuns(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
    refetchInterval: (q) => {
      const res = q.state.data;
      return res && res.ok && res.value.some((run) => isNonTerminalRunStatus(run.status))
        ? ACTIVE_STITCH_RUN_POLL_MS
        : false;
    },
  });
  return projectPlatformResultQuery(query);
}

export function useStitchRunQuery(runId: string): PlatformResultQueryView<StitchRun> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.run(tenantId, runId),
    queryFn: ({ signal }) => repositories.stitches.getRun(tenantId, runId, signal),
    enabled: Boolean(tenantId && runId),
    refetchInterval: (q) => {
      const res = q.state.data;
      return res && res.ok && isNonTerminalRunStatus(res.value.status)
        ? ACTIVE_STITCH_RUN_POLL_MS
        : false;
    },
  });
  return projectPlatformResultQuery(query);
}

export function useRegisterStitchMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: RegisterStitchInput) =>
      repositories.stitches.registerStitch(tenantId, input),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_stitch.register', res, {
          workflow_id: variables.workflowId,
          canonical_event_type: variables.canonicalEventType,
        })
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.list(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.dashboard.all(tenantId) });
      }
    },
  });
}

export function useDispatchStitchEventMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: TriggerStitchEventInput) =>
      repositories.stitches.dispatchEvent(tenantId, input),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_stitch.dispatch_event', res, {
          canonical_event_type: variables.canonicalEventType,
          correlation_id: variables.correlationId,
        })
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.runsAll(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.dashboard.all(tenantId) });
      }
    },
  });
}

export function useUpdateStitchMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ stitchId, input }: { stitchId: string; input: UpdateStitchInput }) =>
      repositories.stitches.updateStitch(tenantId, stitchId, input),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_stitch.update', res, {
          stitch_id: variables.stitchId,
        })
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.list(tenantId) });
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.stitches.detail(tenantId, variables.stitchId),
        });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.dashboard.all(tenantId) });
      }
    },
  });
}

export function useToggleStitchStateMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ stitchId, isActive }: { stitchId: string; isActive: boolean }) =>
      repositories.stitches.toggleStitchState(tenantId, stitchId, isActive),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_stitch.toggle_state', res, {
          stitch_id: variables.stitchId,
          is_active: variables.isActive,
        })
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.list(tenantId) });
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.stitches.detail(tenantId, variables.stitchId),
        });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.dashboard.all(tenantId) });
      }
    },
  });
}

export function useDeleteStitchMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (stitchId: string) => repositories.stitches.deleteStitch(tenantId, stitchId),
    onSuccess: (res, stitchId) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_stitch.delete', res, {
          stitch_id: stitchId,
        })
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.list(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.dashboard.all(tenantId) });
      }
    },
  });
}
