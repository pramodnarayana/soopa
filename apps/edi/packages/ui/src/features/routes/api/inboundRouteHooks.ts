import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEdiNetwork } from '../../../contexts/EdiNetworkContext';
import { useTenantId } from '../../../contexts/TenantContext';
import type {
  CreateInboundRoutePayload,
  InboundRouteItem,
  UpdateInboundRoutePayload,
} from '../types';

export function useInboundRoutesQuery() {
  const api = useEdiNetwork();
  const tenantId = useTenantId();
  return useQuery({
    queryKey: ['inbound-routes', tenantId],
    queryFn: async (): Promise<InboundRouteItem[]> => {
      const res = await api.get<InboundRouteItem[]>('inbound-routes');
      return res.data;
    },
    enabled: Boolean(tenantId),
  });
}

export function useCreateInboundRouteMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (payload: CreateInboundRoutePayload) => {
      await api.post('inbound-routes', payload);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['inbound-routes', tenantId] });
    },
  });
}

export function useUpdateInboundRouteMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();
  const queryKey = ['inbound-routes', tenantId] as const;
  const mutationKey = ['update-inbound-route', tenantId] as const;

  return useMutation({
    mutationKey,
    mutationFn: async ({
      routeId,
      payload,
    }: {
      routeId: string;
      payload: UpdateInboundRoutePayload;
    }) => {
      await api.patch(`inbound-routes/${routeId}`, payload);
    },
    onMutate: async ({ routeId, payload }) => {
      await queryClient.cancelQueries({ queryKey });
      const current = queryClient.getQueryData<InboundRouteItem[]>(queryKey);
      const previousRoute = current?.find((r) => r.route_id === routeId);
      if (current) {
        queryClient.setQueryData<InboundRouteItem[]>(
          queryKey,
          current.map((r) =>
            r.route_id === routeId
              ? {
                  ...r,
                  ...(payload.active !== undefined ? { active: payload.active } : {}),
                  ...(payload.name !== undefined ? { name: payload.name } : {}),
                  ...(payload.webhook_payload_format !== undefined
                    ? { webhook_payload_format: payload.webhook_payload_format }
                    : {}),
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
        queryClient.setQueryData<InboundRouteItem[]>(queryKey, (current) =>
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

export function useDeleteInboundRouteMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (routeId: string) => {
      await api.delete(`inbound-routes/${routeId}`);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['inbound-routes', tenantId] });
    },
  });
}
