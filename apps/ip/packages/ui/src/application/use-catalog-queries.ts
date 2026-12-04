import { type PlatformResultQueryView, projectPlatformResultQuery } from '@soopa/ui';
import { useQuery } from '@tanstack/react-query';
import type { AppSpec, CatalogAppSummary, CatalogAppsFilter } from '../domain/catalog';
import { useIpWorkspace } from '../provider/IpRepositoriesContext';
import { ipQueryKeys } from './query-keys';

export function useCatalogAppsQuery(
  filter?: CatalogAppsFilter,
): PlatformResultQueryView<readonly CatalogAppSummary[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.catalog.apps(tenantId, filter),
    queryFn: ({ signal }) => repositories.catalog.listApps(tenantId, filter, signal),
    enabled: Boolean(tenantId && tenantId.trim().length > 0),
    staleTime: 60_000,
  });
  return projectPlatformResultQuery(query);
}

export function useCatalogAppSpecQuery(appId: string | null): PlatformResultQueryView<AppSpec> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.catalog.spec(tenantId, appId ?? ''),
    queryFn: ({ signal }) => repositories.catalog.getAppSpec(tenantId, appId ?? '', signal),
    enabled: Boolean(tenantId && tenantId.trim().length > 0 && appId && appId.trim().length > 0),
    staleTime: 120_000,
  });
  return projectPlatformResultQuery(query);
}
