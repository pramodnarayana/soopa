import { useQuery } from '@tanstack/react-query';
import { useTenantId } from '../../../contexts/TenantContext';
import { useDashboardRepository } from './DashboardContext';

export type { DashboardData } from './IDashboardRepository';

export function useDashboardData() {
  const repository = useDashboardRepository();
  const tenantId = useTenantId();

  return useQuery({
    queryKey: ['dashboard_data', tenantId],
    queryFn: () => repository.getDashboardData(),
  });
}
