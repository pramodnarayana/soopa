import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useUcpApiClient } from '@/contexts/UcpApiClientContext';
import { type Subscription, tenantSubscriptionsQueryKey } from './queries';

export const useSubscribeTenant = () => {
  const queryClient = useQueryClient();
  const apiClient = useUcpApiClient();

  return useMutation({
    mutationFn: ({ tenantId, appId }: { tenantId: string; appId: string }) =>
      apiClient.post<Subscription>(`/tenants/${tenantId}/subscriptions`, { appId }),
    onSuccess: (created, variables) => {
      queryClient.setQueryData<Subscription[]>(
        tenantSubscriptionsQueryKey(variables.tenantId),
        (old = []) => [
          ...old.filter((sub) => sub.appId !== variables.appId),
          created && created.appId
            ? { ...created, status: 'active' as const }
            : {
                id: `${variables.tenantId}_${variables.appId}`,
                appId: variables.appId,
                tenantId: variables.tenantId,
                status: 'active' as const,
              },
        ],
      );
    },
    onSettled: (_data, _err, variables) => {
      void queryClient.invalidateQueries({
        queryKey: tenantSubscriptionsQueryKey(variables.tenantId),
      });
      void queryClient.invalidateQueries({ queryKey: ['tenants'] });
    },
  });
};

export const useUnsubscribeTenant = () => {
  const queryClient = useQueryClient();
  const apiClient = useUcpApiClient();

  return useMutation({
    mutationFn: ({ tenantId, appId }: { tenantId: string; appId: string }) =>
      apiClient.delete(`/tenants/${tenantId}/subscriptions/${appId}`),
    onSuccess: (_data, variables) => {
      queryClient.setQueryData<Subscription[]>(
        tenantSubscriptionsQueryKey(variables.tenantId),
        (old = []) =>
          old.map((sub) =>
            sub.appId === variables.appId ? { ...sub, status: 'inactive' as const } : sub,
          ),
      );
    },
    onSettled: (_data, _err, variables) => {
      void queryClient.invalidateQueries({
        queryKey: tenantSubscriptionsQueryKey(variables.tenantId),
      });
      void queryClient.invalidateQueries({ queryKey: ['tenants'] });
    },
  });
};
