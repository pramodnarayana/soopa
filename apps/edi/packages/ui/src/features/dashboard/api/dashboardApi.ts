import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useEdiNetwork } from '../../../contexts/EdiNetworkContext';
import { useTenantId } from '../../../contexts/TenantContext';
import {
  type DashboardTimeWindow,
  type EdiDashboardSummaryResponse,
  EdiDashboardSummaryResponseSchema,
} from '../types';

export const ediDashboardKeys = {
  all: (tenantId: string | undefined) => ['edi-dashboard', tenantId] as const,
  summary: (tenantId: string | undefined, window: DashboardTimeWindow) =>
    [...ediDashboardKeys.all(tenantId), 'summary', window] as const,
};

export function useEdiDashboardQuery(
  window: DashboardTimeWindow,
  options?: { readonly autoRefresh?: boolean },
) {
  const api = useEdiNetwork();
  const tenantId = useTenantId();
  const autoRefresh = options?.autoRefresh ?? true;

  return useQuery({
    queryKey: ediDashboardKeys.summary(tenantId, window),
    enabled: Boolean(tenantId),
    queryFn: async (): Promise<EdiDashboardSummaryResponse> => {
      const response = await api.get(`dashboard?window=${encodeURIComponent(window)}`);
      return EdiDashboardSummaryResponseSchema.parse(response.data);
    },
    placeholderData: keepPreviousData,
    refetchInterval: autoRefresh ? 30_000 : false,
  });
}
