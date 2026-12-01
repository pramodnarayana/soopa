import { useQuery } from '@tanstack/react-query';
import { useUcpApiClient } from '@/contexts/UcpApiClientContext';

const TENANTS_PAGE_LIMIT = 1000;
const MAX_TENANT_PAGES = 20;

export interface Tenant {
  id: string;
  name: string;
  slug: string;
  status: 'active' | 'inactive';
  createdAt: string;
  updatedAt: string;
  idpRealmName: string | null;
  isolationMode: string;
  subscriptions: string[];
}

export interface PaginatedTenants {
  items: Tenant[];
  total: number;
  page: number;
  limit: number;
}

export const useGetTenants = () => {
  const apiClient = useUcpApiClient();

  return useQuery({
    queryKey: ['tenants'],
    queryFn: async () => {
      const firstPage = await apiClient.get<PaginatedTenants>(
        `/tenants?page=1&limit=${TENANTS_PAGE_LIMIT}`,
      );
      const items = [...(firstPage.items ?? [])];
      let page = 2;
      while (items.length < firstPage.total && page <= MAX_TENANT_PAGES) {
        const nextPage = await apiClient.get<PaginatedTenants>(
          `/tenants?page=${page}&limit=${TENANTS_PAGE_LIMIT}`,
        );
        if (!nextPage.items?.length) break;
        items.push(...nextPage.items);
        page += 1;
      }
      return items;
    },
  });
};

export const useGetTenant = (tenantId?: string) => {
  const apiClient = useUcpApiClient();

  return useQuery({
    queryKey: ['tenant', tenantId],
    queryFn: () => apiClient.get<Tenant>(`/tenants/${tenantId}`),
    enabled: !!tenantId,
  });
};
