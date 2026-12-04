import {
  type PlatformResultQueryView,
  projectPlatformResultQuery,
  recordPlatformMutationOutcome,
} from '@soopa/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type {
  ConfirmGemMatchInput,
  ListGemEntriesFilter,
  ReconcileGemCrosswalkInput,
} from '../domain/gem';
import type { GlobalEntityMapEntry } from '../domain/trace';
import { useIpWorkspace } from '../provider/IpRepositoriesContext';
import { ipQueryKeys } from './query-keys';

export function useGemEntriesQuery(
  filter?: ListGemEntriesFilter,
  enabled = true,
): PlatformResultQueryView<readonly GlobalEntityMapEntry[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.gem.list(tenantId, filter),
    queryFn: ({ signal }) => repositories.gem.listGemEntries(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useReconcileGemCrosswalkMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: ReconcileGemCrosswalkInput) =>
      repositories.gem.reconcileGemCrosswalk(tenantId, input),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_gem.reconcile', res, {
          entity_domain: variables.entityDomain,
          source_connection_id: variables.sourceConnectionId,
          dest_connection_id: variables.destConnectionId,
          natural_key_field: variables.naturalKeyField,
        }) &&
        res.ok
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.gem.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.records.all(tenantId) });
      }
    },
  });
}

export function useConfirmGemMatchMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({
      gemId,
      input,
    }: {
      readonly gemId: string;
      readonly input: ConfirmGemMatchInput;
    }) => repositories.gem.confirmGemMatch(tenantId, gemId, input),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_gem.confirm', res, {
          gem_id: variables.gemId,
          dest_connection_id: variables.input.destConnectionId,
          dest_entity_id: variables.input.destEntityId,
        }) &&
        res.ok
      ) {
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.gem.all(tenantId) });
        void queryClient.invalidateQueries({ queryKey: ipQueryKeys.records.all(tenantId) });
      }
    },
  });
}
