import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEdiNetwork } from '../../../contexts/EdiNetworkContext';
import { useTenantId } from '../../../contexts/TenantContext';
import type { CreateEdiEnvelopePayload, EdiEnvelopeItem, UpdateEdiEnvelopePayload } from '../types';

export const useEdiEnvelopesQuery = (tradingPartnerId?: string) => {
  const api = useEdiNetwork();
  const tenantId = useTenantId();
  const queryKey = tradingPartnerId
    ? ['edi_envelopes', tenantId, tradingPartnerId]
    : ['edi_envelopes', tenantId];

  return useQuery({
    queryKey,
    queryFn: async (): Promise<EdiEnvelopeItem[]> => {
      const response = await api.get<EdiEnvelopeItem[]>('envelopes', {
        params: tradingPartnerId ? { trading_partner_id: tradingPartnerId } : undefined,
      });
      return response.data;
    },
    enabled: Boolean(tenantId),
  });
};

export const useCreateEdiEnvelopeMutation = () => {
  const queryClient = useQueryClient();
  const api = useEdiNetwork();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (payload: CreateEdiEnvelopePayload): Promise<EdiEnvelopeItem> => {
      const response = await api.post<EdiEnvelopeItem>('envelopes', payload);
      return response.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['edi_envelopes', tenantId] });
    },
  });
};

export const useUpdateEdiEnvelopeMutation = () => {
  const queryClient = useQueryClient();
  const api = useEdiNetwork();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async ({
      envelopeId,
      payload,
    }: {
      envelopeId: string;
      payload: UpdateEdiEnvelopePayload;
    }): Promise<EdiEnvelopeItem> => {
      const response = await api.patch<EdiEnvelopeItem>(`envelopes/${envelopeId}`, payload);
      return response.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['edi_envelopes', tenantId] });
    },
  });
};

export const useDeleteEdiEnvelopeMutation = () => {
  const queryClient = useQueryClient();
  const api = useEdiNetwork();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (envelopeId: string): Promise<void> => {
      await api.delete<void>(`envelopes/${envelopeId}`);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['edi_envelopes', tenantId] });
    },
  });
};
