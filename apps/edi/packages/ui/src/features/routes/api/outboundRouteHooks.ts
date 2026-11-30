import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEdiNetwork } from '../../../contexts/EdiNetworkContext';
import { useTenantId } from '../../../contexts/TenantContext';
import type {
  CreateOutboundRoutePayload,
  OutboundRouteItem,
  UpdateOutboundRoutePayload,
} from '../types';

export function useOutboundRoutesQuery() {
  const api = useEdiNetwork();
  const tenantId = useTenantId();
  return useQuery({
    queryKey: ['outbound-routes', tenantId],
    queryFn: async (): Promise<OutboundRouteItem[]> => {
      const res = await api.get<OutboundRouteItem[]>('outbound-routes');
      return res.data;
    },
    enabled: Boolean(tenantId),
  });
}

export function useCreateOutboundRouteMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (payload: CreateOutboundRoutePayload) => {
      await api.post('outbound-routes', payload);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['outbound-routes', tenantId] });
    },
  });
}

export function useUpdateOutboundRouteMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();
  const queryKey = ['outbound-routes', tenantId] as const;
  const mutationKey = ['update-outbound-route', tenantId] as const;

  return useMutation({
    mutationKey,
    mutationFn: async ({
      routeId,
      payload,
    }: {
      routeId: string;
      payload: UpdateOutboundRoutePayload;
    }) => {
      await api.patch(`outbound-routes/${routeId}`, payload);
    },
    onMutate: async ({ routeId, payload }) => {
      await queryClient.cancelQueries({ queryKey });
      const current = queryClient.getQueryData<OutboundRouteItem[]>(queryKey);
      const previousRoute = current?.find((r) => r.route_id === routeId);
      if (current) {
        queryClient.setQueryData<OutboundRouteItem[]>(
          queryKey,
          current.map((r) =>
            r.route_id === routeId
              ? {
                  ...r,
                  ...(payload.active !== undefined ? { active: payload.active } : {}),
                  ...(payload.name !== undefined ? { name: payload.name } : {}),
                }
              : r,
          ),
        );
      }
      return { previousRoute };
    },
    onError: (_err, { routeId }, ctx) => {
      if (ctx?.previousRoute) {
        const rollbackRoute = ctx.previousRoute;
        queryClient.setQueryData<OutboundRouteItem[]>(queryKey, (current) =>
          current?.map((r) => (r.route_id === routeId ? rollbackRoute : r)),
        );
      }
    },
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey }) <= 1) {
        void queryClient.invalidateQueries({ queryKey });
      }
    },
  });
}

export function useDeleteOutboundRouteMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (routeId: string) => {
      await api.delete(`outbound-routes/${routeId}`);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['outbound-routes', tenantId] });
    },
  });
}
