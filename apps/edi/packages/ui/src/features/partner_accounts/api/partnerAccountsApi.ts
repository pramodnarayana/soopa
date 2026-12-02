import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEdiNetwork } from '../../../contexts/EdiNetworkContext';
import { useTenantId } from '../../../contexts/TenantContext';
import type {
  CreatePartnerAccountPayload,
  PartnerAccountItem,
  UpdatePartnerAccountPayload,
} from '../types';

export const usePartnerAccountsQuery = (tradingPartnerId?: string) => {
  const api = useEdiNetwork();
  const tenantId = useTenantId();
  const queryKey = tradingPartnerId
    ? ['partner_accounts', tenantId, tradingPartnerId]
    : ['partner_accounts', tenantId];

  return useQuery({
    queryKey,
    queryFn: async (): Promise<PartnerAccountItem[]> => {
      const response = await api.get<PartnerAccountItem[]>('accounts', {
        params: tradingPartnerId ? { trading_partner_id: tradingPartnerId } : undefined,
      });
      return response.data;
    },
    enabled: Boolean(tenantId),
  });
};

export const useCreatePartnerAccountMutation = () => {
  const queryClient = useQueryClient();
  const api = useEdiNetwork();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (payload: CreatePartnerAccountPayload): Promise<PartnerAccountItem> => {
      const response = await api.post<PartnerAccountItem>('accounts', payload);
      return response.data;
    },
    onSuccess: (created) => {
      queryClient.setQueryData<PartnerAccountItem[]>(
        ['partner_accounts', tenantId, created.trading_partner_id],
        (prev) => {
          const list = prev ?? [];
          return list.some((item) => item.id === created.id) ? list : [...list, created];
        },
      );
      void queryClient.invalidateQueries({ queryKey: ['partner_accounts', tenantId] });
    },
  });
};

export const useUpdatePartnerAccountMutation = () => {
  const queryClient = useQueryClient();
  const api = useEdiNetwork();
  const tenantId = useTenantId();
  const prefixKey = ['partner_accounts', tenantId] as const;
  const mutationKey = ['update-partner-account', tenantId] as const;

  return useMutation({
    mutationKey,
    mutationFn: async ({
      partnerAccountId,
      payload,
    }: {
      partnerAccountId: string;
      payload: UpdatePartnerAccountPayload;
    }): Promise<PartnerAccountItem> => {
      const response = await api.patch<PartnerAccountItem>(`accounts/${partnerAccountId}`, payload);
      return response.data;
    },
    onMutate: async ({ partnerAccountId, payload }) => {
      await queryClient.cancelQueries({ queryKey: prefixKey });
      const queries = queryClient.getQueriesData<PartnerAccountItem[]>({ queryKey: prefixKey });
      const previousAccount = queries
        .flatMap(([, items]) => items ?? [])
        .find((item) => item.id === partnerAccountId);
      queryClient.setQueriesData<PartnerAccountItem[]>({ queryKey: prefixKey }, (old) =>
        old?.map((item) =>
          item.id === partnerAccountId
            ? {
                ...item,
                ...(payload.status !== undefined ? { status: payload.status } : {}),
                ...(payload.name !== undefined ? { name: payload.name } : {}),
                ...(payload.account_id !== undefined ? { account_id: payload.account_id } : {}),
              }
            : item,
        ),
      );
      return { previousAccount };
    },
    onError: (_err, { partnerAccountId }, ctx) => {
      if (ctx?.previousAccount) {
        const rollbackAccount = ctx.previousAccount;
        queryClient.setQueriesData<PartnerAccountItem[]>({ queryKey: prefixKey }, (old) =>
          old?.map((item) => (item.id === partnerAccountId ? rollbackAccount : item)),
        );
      }
    },
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey }) <= 1) {
        void queryClient.invalidateQueries({ queryKey: prefixKey });
      }
    },
  });
};

export const useDeletePartnerAccountMutation = () => {
  const queryClient = useQueryClient();
  const api = useEdiNetwork();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (partnerAccountId: string): Promise<void> => {
      await api.delete<void>(`accounts/${partnerAccountId}`);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['partner_accounts', tenantId] });
    },
  });
};
