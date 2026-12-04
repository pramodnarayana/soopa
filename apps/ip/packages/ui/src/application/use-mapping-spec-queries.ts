import {
  type ApiProblem,
  ok,
  type PlatformResultQueryView,
  projectPlatformResultQuery,
  type Result,
  recordPlatformMutationOutcome,
} from '@soopa/ui';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type {
  ListMappingSpecsFilter,
  MappingSpec,
  PreviewMappingSpecInput,
  SaveMappingSpecInput,
} from '../domain/mapping-spec';
import { useIpWorkspace } from '../provider/IpRepositoriesContext';
import { ipQueryKeys } from './query-keys';

export function useMappingSpecsQuery(
  filter?: ListMappingSpecsFilter,
  enabled = true,
): PlatformResultQueryView<readonly MappingSpec[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.mappingSpecs.list(tenantId, filter),
    queryFn: ({ signal }) => repositories.mappingSpecs.listMappingSpecs(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useMappingSpecQuery(
  mappingSpecId: string,
  enabled: boolean = true,
): PlatformResultQueryView<MappingSpec> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.mappingSpecs.detail(tenantId, mappingSpecId),
    queryFn: ({ signal }) =>
      repositories.mappingSpecs.getMappingSpec(tenantId, mappingSpecId, signal),
    enabled: Boolean(tenantId && mappingSpecId && enabled),
  });
  return projectPlatformResultQuery(query);
}

export function useSaveMappingSpecMutation() {
  const { tenantId, repositories, logger } = useIpWorkspace();
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (input: SaveMappingSpecInput) =>
      repositories.mappingSpecs.saveMappingSpec(tenantId, input),
    onSuccess: (res, variables) => {
      if (
        recordPlatformMutationOutcome(logger, 'ip_mapping_spec.save', res, {
          name: variables.name,
          target_connection_id: variables.targetConnectionId,
          target_entity_name: variables.targetEntityName,
        }) &&
        res.ok
      ) {
        queryClient.setQueryData<Result<MappingSpec, ApiProblem>>(
          ipQueryKeys.mappingSpecs.detail(tenantId, res.value.id),
          ok(res.value),
        );
        void queryClient.invalidateQueries({
          queryKey: ipQueryKeys.mappingSpecs.all(tenantId),
        });
      }
    },
  });
}

export function usePreviewMappingSpecMutation() {
  const { tenantId, repositories } = useIpWorkspace();

  return useMutation({
    mutationFn: (input: PreviewMappingSpecInput) =>
      repositories.mappingSpecs.previewMappingSpec(tenantId, input),
  });
}
