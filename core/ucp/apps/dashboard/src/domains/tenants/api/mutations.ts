import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useUcpApiClient } from '@/contexts/UcpApiClientContext';
import type { Tenant } from './queries';

export const TENANT_STATUS_MUTATION_KEY = ['tenant-status'] as const;

interface ProvisionTenantDto {
  name: string;
}

export const useProvisionTenant = () => {
  const queryClient = useQueryClient();
  const apiClient = useUcpApiClient();

  return useMutation({
    mutationFn: (data: ProvisionTenantDto) => apiClient.post<Tenant>('/tenants', data),
    onSuccess: (createdTenant) => {
      queryClient.setQueryData<Tenant[]>(['tenants'], (old) => {
        if (!old) return [createdTenant];
        return [createdTenant, ...old.filter((item) => item.id !== createdTenant.id)];
      });
      void queryClient.invalidateQueries({ queryKey: ['tenants'] });
    },
  });
};

export const useUpdateTenantName = () => {
  const queryClient = useQueryClient();
  const apiClient = useUcpApiClient();

  return useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) =>
      apiClient.patch<Tenant>(`/tenants/${id}/name`, { name }),
    onSuccess: (updatedTenant, variables) => {
      queryClient.setQueryData<Tenant[]>(['tenants'], (old) =>
        old?.map((item) =>
          item.id === variables.id
            ? { ...item, ...updatedTenant, name: updatedTenant?.name ?? variables.name }
            : item,
        ),
      );
      void queryClient.invalidateQueries({ queryKey: ['tenants'] });
    },
  });
};

export const useUpdateTenantStatus = () => {
  const queryClient = useQueryClient();
  const apiClient = useUcpApiClient();

  return useMutation({
    mutationKey: TENANT_STATUS_MUTATION_KEY,
    mutationFn: ({ id, status }: { id: string; status: 'active' | 'inactive' }) =>
      apiClient.patch<Tenant>(`/tenants/${id}/status`, { status }),
    onSuccess: (updatedTenant, variables) => {
      queryClient.setQueryData<Tenant[]>(['tenants'], (old) =>
        old?.map((item) =>
          item.id === variables.id
            ? { ...item, ...updatedTenant, status: updatedTenant?.status ?? variables.status }
            : item,
        ),
      );
      void queryClient.invalidateQueries({ queryKey: ['tenants'] });
    },
  });
};

export const useDeleteTenant = () => {
  const queryClient = useQueryClient();
  const apiClient = useUcpApiClient();

  return useMutation({
    mutationFn: (id: string) => apiClient.delete(`/tenants/${id}`),
    onSuccess: (_data, deletedId) => {
      queryClient.setQueryData<Tenant[]>(['tenants'], (old) =>
        old?.filter((item) => item.id !== deletedId),
      );
      void queryClient.invalidateQueries({ queryKey: ['tenants'] });
    },
  });
};
