import { type PlatformResultQueryView, projectPlatformResultQuery } from '@soopa/ui';
import { useQuery } from '@tanstack/react-query';
import type { IpDashboardSummary, IpDashboardWindow } from '../domain/dashboard';
import { useIpWorkspace } from '../provider/IpRepositoriesContext';
import { ipQueryKeys } from './query-keys';

export const IP_DASHBOARD_AUTO_REFRESH_MS = 30_000;

export interface UseIpDashboardQueryOptions {
  readonly autoRefresh?: boolean;
  readonly enabled?: boolean;
}

export function useIpDashboardQuery(
  window: IpDashboardWindow = '24h',
  options?: UseIpDashboardQueryOptions,
): PlatformResultQueryView<IpDashboardSummary> {
  const { tenantId, repositories } = useIpWorkspace();
  const autoRefresh = options?.autoRefresh ?? false;
  const enabled = options?.enabled ?? true;
  const query = useQuery({
    queryKey: ipQueryKeys.dashboard.summary(tenantId, window),
    queryFn: ({ signal }) => repositories.dashboard.getDashboardSummary(tenantId, window, signal),
    enabled: Boolean(tenantId) && enabled,
    refetchInterval: autoRefresh ? IP_DASHBOARD_AUTO_REFRESH_MS : false,
  });
  return projectPlatformResultQuery(query);
}
