import { type PlatformResultQueryView, projectPlatformResultQuery } from '@soopa/ui';
import { useQuery } from '@tanstack/react-query';
import { useMemo } from 'react';
import type { AppSpec, CatalogAppSummary, CatalogAppsFilter } from '../domain/catalog';
import { useIpWorkspace } from '../provider/IpRepositoriesContext';
import { ipQueryKeys } from './query-keys';

export function useCatalogAppsQuery(
  filter?: CatalogAppsFilter,
  enabled = true,
): PlatformResultQueryView<readonly CatalogAppSummary[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.catalog.apps(tenantId, filter),
    queryFn: ({ signal }) => repositories.catalog.listApps(tenantId, filter, signal),
    enabled: enabled && Boolean(tenantId && tenantId.trim().length > 0),
    staleTime: 60_000,
  });
  return projectPlatformResultQuery(query);
}

/**
 * Cached map of `appId -> CatalogAppSummary` backed by TanStack Query so secondary views
 * resolve custom connector `iconUrl`, `category`, and `runtimeArchitecture` consistently.
 */
export function useCatalogAppLookup(enabled = true): ReadonlyMap<string, CatalogAppSummary> {
  const catalogView = useCatalogAppsQuery(undefined, enabled);
  return useMemo(() => {
    const map = new Map<string, CatalogAppSummary>();
    for (const app of catalogView.data ?? []) {
      map.set(app.appId, app);
    }
    return map;
  }, [catalogView.data]);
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
