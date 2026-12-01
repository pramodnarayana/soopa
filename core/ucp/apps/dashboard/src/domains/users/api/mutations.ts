import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useUcpApiClient } from '@/contexts/UcpApiClientContext';
import type { Role } from '@/domains/roles/api/queries';
import type { TenantUser } from './queries';

export const useCreateTenantUser = () => {
  const queryClient = useQueryClient();
  const apiClient = useUcpApiClient();

  return useMutation({
    mutationFn: ({
      tenantId,
      firstName,
      lastName,
      email,
      role,
    }: {
      tenantId: string;
      firstName: string;
      lastName: string;
      email: string;
      role: string;
    }) => apiClient.post(`/tenants/${tenantId}/users`, { firstName, lastName, email, role }),
    onSuccess: (_, variables) => {
      void queryClient.invalidateQueries({ queryKey: ['tenants', variables.tenantId, 'users'] });
    },
  });
};

export const useUpdateTenantUser = () => {
  const queryClient = useQueryClient();
  const apiClient = useUcpApiClient();

  return useMutation({
    mutationFn: ({
      tenantId,
      userId,
      firstName,
      lastName,
      role,
    }: {
      tenantId: string;
      userId: string;
      firstName: string;
      lastName: string;
      role: string;
    }) => apiClient.patch(`/tenants/${tenantId}/users/${userId}`, { firstName, lastName, role }),
    onSuccess: (_, variables) => {
      const roles = queryClient.getQueryData<Role[]>(['roles']);
      const resolvedRoleName =
        roles?.find((item) => item.id === variables.role)?.name ?? variables.role;

      queryClient.setQueryData<TenantUser[]>(
        ['tenants', variables.tenantId, 'users'],
        (oldData) => {
          if (!oldData) return oldData;
          return oldData.map((user) => {
            if (user.id !== variables.userId) return user;
            const displayName = `${variables.firstName} ${variables.lastName}`.trim();
            return {
              ...user,
              firstName: variables.firstName,
              lastName: variables.lastName,
              displayName: displayName || user.displayName,
              role: resolvedRoleName,
            };
          });
        },
      );
      void queryClient.invalidateQueries({ queryKey: ['tenants', variables.tenantId, 'users'] });
    },
  });
};

export const useToggleTenantUserStatus = () => {
  const queryClient = useQueryClient();
  const apiClient = useUcpApiClient();

  return useMutation({
    mutationFn: ({
      tenantId,
      userId,
      action,
    }: {
      tenantId: string;
      userId: string;
      action: 'activate' | 'deactivate';
    }) => apiClient.patch(`/tenants/${tenantId}/users/${userId}/status`, { action }),
    onSuccess: (_, variables) => {
      queryClient.setQueryData<TenantUser[]>(
        ['tenants', variables.tenantId, 'users'],
        (oldData) => {
          if (!oldData) return oldData;
          return oldData.map((user) => {
            if (user.id === variables.userId) {
              return {
                ...user,
                state:
                  variables.action === 'activate' ? 'USER_STATE_ACTIVE' : 'USER_STATE_INACTIVE',
              };
            }
            return user;
          });
        },
      );
      void queryClient.invalidateQueries({ queryKey: ['tenants', variables.tenantId, 'users'] });
    },
  });
};

export const useDeleteTenantUser = () => {
  const queryClient = useQueryClient();
  const apiClient = useUcpApiClient();

  return useMutation({
    mutationFn: ({ tenantId, userId }: { tenantId: string; userId: string }) =>
      apiClient.delete(`/tenants/${tenantId}/users/${userId}`),
    onSuccess: (_, variables) => {
      queryClient.setQueryData<TenantUser[]>(['tenants', variables.tenantId, 'users'], (oldData) =>
        oldData?.filter((user) => user.id !== variables.userId),
      );
      void queryClient.invalidateQueries({ queryKey: ['tenants', variables.tenantId, 'users'] });
    },
  });
};
