import {
  type PlatformResultQueryView,
  projectPlatformResultQuery,
  recordPlatformMutationOutcome,
} from '@soopa/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { StitchRunStatus } from '../domain/enums';
import type {
  BlueprintSummary,
  ListBlueprintsFilter,
  ListStitchesFilter,
  ListStitchRunsFilter,
  ListTenantHubEntitiesFilter,
  RegisterStitchInput,
  Stitch,
  StitchRun,
  TenantHubEntity,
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

export function useBlueprintsQuery(
  filter?: ListBlueprintsFilter,
  enabled = true,
): PlatformResultQueryView<readonly BlueprintSummary[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.blueprints(tenantId, filter),
    queryFn: ({ signal }) => repositories.stitches.listBlueprints(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
    staleTime: 60_000,
  });
  return projectPlatformResultQuery(query);
}

export function useBlueprintQuery(
  blueprintId: string,
  enabled = true,
): PlatformResultQueryView<BlueprintSummary> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.blueprint(tenantId, blueprintId),
    queryFn: ({ signal }) => repositories.stitches.getBlueprint(tenantId, blueprintId, signal),
    enabled: Boolean(tenantId && blueprintId) && enabled,
    staleTime: 60_000,
  });
  return projectPlatformResultQuery(query);
}

export function useTenantHubEntitiesQuery(
  filter?: ListTenantHubEntitiesFilter,
  enabled = true,
): PlatformResultQueryView<readonly TenantHubEntity[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.hubEntities(tenantId, filter),
    queryFn: ({ signal }) => repositories.stitches.listTenantHubEntities(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useStitchesQuery(
  filterOrEnabled?: ListStitchesFilter | boolean,
  enabledArg = true,
): PlatformResultQueryView<readonly Stitch[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const filter = typeof filterOrEnabled === 'object' ? filterOrEnabled : undefined;
  const enabled = typeof filterOrEnabled === 'boolean' ? filterOrEnabled : enabledArg;
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.list(tenantId, filter),
    queryFn: ({ signal }) => repositories.stitches.listStitches(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useStitchQuery(stitchId: string, enabled = true): PlatformResultQueryView<Stitch> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.stitches.detail(tenantId, stitchId),
    queryFn: ({ signal }) => repositories.stitches.getStitch(tenantId, stitchId, signal),
    enabled: Boolean(tenantId && stitchId) && enabled,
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
          blueprint_id: variables.blueprintId,
          status: variables.status,
        })
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.listAll(tenantId) });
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
          stitch_id: variables.stitchId,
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
          status: variables.input.status,
        })
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.listAll(tenantId) });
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
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.stitches.listAll(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.dashboard.all(tenantId) });
      }
    },
  });
}
