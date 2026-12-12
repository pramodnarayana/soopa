import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEdiNetwork } from '../../../contexts/EdiNetworkContext';
import { useTenantId } from '../../../contexts/TenantContext';
import { localAs2ProfileKeys } from '../../local_as2_profiles/api/localAs2ProfileHooks';
import {
  type As2Connection,
  As2ConnectionSchema,
  type CreateAs2ConnectionPayload,
  type CreateSftpConnectionPayload,
  type CreateTradingPartnerPayload,
  type OnboardAs2FormValues,
  type OnboardAs2TradingPartnerResponse,
  OnboardAs2TradingPartnerResponseSchema,
  type RotateAs2ConnectionCertPayload,
  type SftpConnection,
  SftpConnectionSchema,
  type TestAs2ConnectionResponse,
  TestAs2ConnectionResponseSchema,
  type TestSftpConnectionResponse,
  TestSftpConnectionResponseSchema,
  type TradingPartner,
  TradingPartnerSchema,
  TradingPartnersArraySchema,
  type UpdateAs2ConnectionPayload,
  type UpdateSftpConnectionPayload,
  type UpdateTradingPartnerPayload,
} from '../types';

export const tradingPartnerKeys = {
  all: (tenantId: string | undefined) => ['trading-partners', tenantId] as const,
  detail: (tenantId: string | undefined, partnerId: string | null) =>
    ['trading-partners', tenantId, partnerId] as const,
  as2Connections: (tenantId: string | undefined) => ['as2-connections', tenantId] as const,
  sftpConnections: (tenantId: string | undefined) => ['sftp-connections', tenantId] as const,
};

export function useTradingPartnersQuery() {
  const api = useEdiNetwork();
  const tenantId = useTenantId();

  return useQuery({
    queryKey: tradingPartnerKeys.all(tenantId),
    queryFn: async (): Promise<TradingPartner[]> => {
      const res = await api.get('trading-partners');
      return TradingPartnersArraySchema.parse(res.data);
    },
    enabled: !!tenantId,
  });
}

export function useCreateTradingPartnerMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (payload: CreateTradingPartnerPayload): Promise<TradingPartner> => {
      const res = await api.post('trading-partners', payload);
      return TradingPartnerSchema.parse(res.data);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.all(tenantId) });
    },
  });
}

export function useUpdateTradingPartnerMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();
  const queryKey = tradingPartnerKeys.all(tenantId);
  const mutationKey = ['update-trading-partner', tenantId] as const;

  return useMutation({
    mutationKey,
    mutationFn: async ({
      partnerId,
      payload,
    }: {
      partnerId: string;
      payload: UpdateTradingPartnerPayload;
    }): Promise<TradingPartner> => {
      const res = await api.patch(`trading-partners/${partnerId}`, payload);
      return TradingPartnerSchema.parse(res.data);
    },
    onMutate: async ({ partnerId, payload }) => {
      await queryClient.cancelQueries({ queryKey });
      const current = queryClient.getQueryData<TradingPartner[]>(queryKey);
      const previousPartner = current?.find((p) => p.id === partnerId);
      if (current) {
        queryClient.setQueryData<TradingPartner[]>(
          queryKey,
          current.map((p) =>
            p.id === partnerId
              ? {
                  ...p,
                  ...(payload.name !== undefined ? { name: payload.name } : {}),
                  ...(payload.status !== undefined ? { status: payload.status } : {}),
                  ...(payload.contact_name !== undefined
                    ? { contact_name: payload.contact_name }
                    : {}),
                  ...(payload.contact_email !== undefined
                    ? { contact_email: payload.contact_email }
                    : {}),
                }
              : p,
          ),
        );
      }
      return { previousPartner };
    },
    onError: (_err, { partnerId }, ctx) => {
      if (ctx?.previousPartner) {
        const rollbackPartner = ctx.previousPartner;
        queryClient.setQueryData<TradingPartner[]>(queryKey, (current) =>
          current?.map((p) => (p.id === partnerId ? rollbackPartner : p)),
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

export function useDeleteTradingPartnerMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (partnerId: string): Promise<void> => {
      await api.delete(`trading-partners/${partnerId}`);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.all(tenantId) });
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.as2Connections(tenantId) });
      void queryClient.invalidateQueries({
        queryKey: tradingPartnerKeys.sftpConnections(tenantId),
      });
      void queryClient.invalidateQueries({ queryKey: ['destinations'] });
    },
  });
}

export function useOnboardAs2TradingPartnerMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (values: OnboardAs2FormValues): Promise<OnboardAs2TradingPartnerResponse> => {
      const body = {
        partner_name: values.partner_name.trim(),
        remote_as2_id: values.remote_as2_id.trim(),
        remote_url: values.remote_url.trim(),
        remote_signing_cert_pem: values.remote_signing_cert_pem?.trim() || null,
        contact_name: values.contact_name?.trim() || null,
        contact_email: values.contact_email?.trim() || null,
        connection_name: values.connection_name?.trim() || null,
        local_profile_id: values.local_profile_id || null,
        environment: values.environment,
        remote_encryption_cert_pem: values.remote_encryption_cert_pem?.trim() || null,
        encryption_algorithm: values.encryption_algorithm,
        signature_algorithm: values.signature_algorithm,
        mdn_mode: values.mdn_mode,
        mdn_signing_algorithm: values.mdn_signing_algorithm,
        async_mdn_url: values.async_mdn_url?.trim() || null,
        compression_enabled: values.compression_enabled,
        require_signed_inbound: values.require_signed_inbound,
        require_encrypted_inbound: values.require_encrypted_inbound,
        inbound_webhook_id: values.inbound_webhook_id || null,
        create_outbound_route: values.create_outbound_route,
      };
      const res = await api.post('trading-partners/onboard-as2', body);
      return OnboardAs2TradingPartnerResponseSchema.parse(res.data);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.all(tenantId) });
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.as2Connections(tenantId) });
      void queryClient.invalidateQueries({ queryKey: localAs2ProfileKeys.all(tenantId) });
      void queryClient.invalidateQueries({ queryKey: ['inbound-routes', tenantId] });
      void queryClient.invalidateQueries({ queryKey: ['outbound-routes', tenantId] });
      void queryClient.invalidateQueries({ queryKey: ['destinations'] });
    },
  });
}

export function useCreateAs2ConnectionMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (payload: CreateAs2ConnectionPayload): Promise<As2Connection> => {
      const res = await api.post('as2/connections', payload);
      return As2ConnectionSchema.parse(res.data);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.all(tenantId) });
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.as2Connections(tenantId) });
      void queryClient.invalidateQueries({ queryKey: ['destinations'] });
    },
  });
}

export function useUpdateAs2ConnectionMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();
  const partnersKey = tradingPartnerKeys.all(tenantId);
  const connectionsKey = tradingPartnerKeys.as2Connections(tenantId);
  const mutationKey = ['update-as2-connection', tenantId] as const;

  return useMutation({
    mutationKey,
    mutationFn: async ({
      connectionId,
      payload,
    }: {
      connectionId: string;
      payload: UpdateAs2ConnectionPayload;
    }): Promise<As2Connection> => {
      const res = await api.patch(`as2/connections/${connectionId}`, payload);
      return As2ConnectionSchema.parse(res.data);
    },
    onMutate: async ({ connectionId, payload }) => {
      await queryClient.cancelQueries({ queryKey: partnersKey });
      await queryClient.cancelQueries({ queryKey: connectionsKey });
      const currentPartners = queryClient.getQueryData<TradingPartner[]>(partnersKey);
      const currentConnections = queryClient.getQueryData<As2Connection[]>(connectionsKey);
      const previousConnection =
        currentConnections?.find((c) => c.id === connectionId) ??
        currentPartners?.flatMap((p) => p.as2_connections).find((c) => c.id === connectionId);

      const patchConn = (c: As2Connection): As2Connection =>
        c.id === connectionId
          ? {
              ...c,
              ...(payload.active !== undefined ? { active: payload.active } : {}),
              ...(payload.name !== undefined ? { name: payload.name } : {}),
            }
          : c;

      if (currentPartners) {
        queryClient.setQueryData<TradingPartner[]>(
          partnersKey,
          currentPartners.map((p) => ({
            ...p,
            as2_connections: p.as2_connections.map(patchConn),
          })),
        );
      }
      if (currentConnections) {
        queryClient.setQueryData<As2Connection[]>(
          connectionsKey,
          currentConnections.map(patchConn),
        );
      }
      return { previousConnection };
    },
    onError: (_err, { connectionId }, ctx) => {
      if (ctx?.previousConnection) {
        const rollbackConn = ctx.previousConnection;
        queryClient.setQueryData<TradingPartner[]>(partnersKey, (current) =>
          current?.map((p) => ({
            ...p,
            as2_connections: p.as2_connections.map((c) =>
              c.id === connectionId ? rollbackConn : c,
            ),
          })),
        );
        queryClient.setQueryData<As2Connection[]>(connectionsKey, (current) =>
          current?.map((c) => (c.id === connectionId ? rollbackConn : c)),
        );
      }
    },
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey }) <= 1) {
        void queryClient.invalidateQueries({ queryKey: partnersKey });
        void queryClient.invalidateQueries({ queryKey: connectionsKey });
        void queryClient.invalidateQueries({ queryKey: ['destinations'] });
        void queryClient.invalidateQueries({ queryKey: ['inbound-routes', tenantId] });
        void queryClient.invalidateQueries({ queryKey: ['outbound-routes', tenantId] });
      }
    },
  });
}

export function useRotateAs2ConnectionCertMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async ({
      connectionId,
      payload,
    }: {
      connectionId: string;
      payload: RotateAs2ConnectionCertPayload;
    }): Promise<As2Connection> => {
      const res = await api.post(`as2/connections/${connectionId}/rotate-certificate`, payload);
      return As2ConnectionSchema.parse(res.data);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.all(tenantId) });
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.as2Connections(tenantId) });
      void queryClient.invalidateQueries({ queryKey: ['destinations'] });
      void queryClient.invalidateQueries({ queryKey: ['inbound-routes', tenantId] });
      void queryClient.invalidateQueries({ queryKey: ['outbound-routes', tenantId] });
    },
  });
}

export function useDeleteAs2ConnectionMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (connectionId: string): Promise<void> => {
      await api.delete(`as2/connections/${connectionId}`);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.all(tenantId) });
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.as2Connections(tenantId) });
      void queryClient.invalidateQueries({ queryKey: ['destinations'] });
    },
  });
}

export interface TestAs2ConnectionInput {
  readonly connectionId: string;
  readonly customPayload?: string;
}

export function useTestAs2ConnectionMutation() {
  const api = useEdiNetwork();

  return useMutation({
    mutationFn: async ({
      connectionId,
      customPayload,
    }: TestAs2ConnectionInput): Promise<TestAs2ConnectionResponse> => {
      const body =
        customPayload !== undefined && customPayload.trim().length > 0
          ? { custom_payload: customPayload }
          : {};
      const res = await api.post(`as2/connections/${connectionId}/test`, body);
      return TestAs2ConnectionResponseSchema.parse(res.data);
    },
  });
}

export function useCreateSftpConnectionMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (payload: CreateSftpConnectionPayload): Promise<SftpConnection> => {
      const res = await api.post('sftp/connections', payload);
      return SftpConnectionSchema.parse(res.data);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.all(tenantId) });
      void queryClient.invalidateQueries({
        queryKey: tradingPartnerKeys.sftpConnections(tenantId),
      });
      void queryClient.invalidateQueries({ queryKey: ['destinations'] });
    },
  });
}

export function useUpdateSftpConnectionMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();
  const partnersKey = tradingPartnerKeys.all(tenantId);
  const connectionsKey = tradingPartnerKeys.sftpConnections(tenantId);
  const mutationKey = ['update-sftp-connection', tenantId] as const;

  return useMutation({
    mutationKey,
    mutationFn: async ({
      connectionId,
      payload,
    }: {
      connectionId: string;
      payload: UpdateSftpConnectionPayload;
    }): Promise<SftpConnection> => {
      const res = await api.patch(`sftp/connections/${connectionId}`, payload);
      return SftpConnectionSchema.parse(res.data);
    },
    onMutate: async ({ connectionId, payload }) => {
      await queryClient.cancelQueries({ queryKey: partnersKey });
      await queryClient.cancelQueries({ queryKey: connectionsKey });
      const currentPartners = queryClient.getQueryData<TradingPartner[]>(partnersKey);
      const currentConnections = queryClient.getQueryData<SftpConnection[]>(connectionsKey);
      const previousConnection =
        currentConnections?.find((c) => c.id === connectionId) ??
        currentPartners?.flatMap((p) => p.sftp_connections).find((c) => c.id === connectionId);

      const patchConn = (c: SftpConnection): SftpConnection =>
        c.id === connectionId
          ? {
              ...c,
              ...(payload.active !== undefined ? { active: payload.active } : {}),
              ...(payload.name !== undefined ? { name: payload.name } : {}),
            }
          : c;

      if (currentPartners) {
        queryClient.setQueryData<TradingPartner[]>(
          partnersKey,
          currentPartners.map((p) => ({
            ...p,
            sftp_connections: p.sftp_connections.map(patchConn),
          })),
        );
      }
      if (currentConnections) {
        queryClient.setQueryData<SftpConnection[]>(
          connectionsKey,
          currentConnections.map(patchConn),
        );
      }
      return { previousConnection };
    },
    onError: (_err, { connectionId }, ctx) => {
      if (ctx?.previousConnection) {
        const rollbackConn = ctx.previousConnection;
        queryClient.setQueryData<TradingPartner[]>(partnersKey, (current) =>
          current?.map((p) => ({
            ...p,
            sftp_connections: p.sftp_connections.map((c) =>
              c.id === connectionId ? rollbackConn : c,
            ),
          })),
        );
        queryClient.setQueryData<SftpConnection[]>(connectionsKey, (current) =>
          current?.map((c) => (c.id === connectionId ? rollbackConn : c)),
        );
      }
    },
    onSettled: () => {
      if (queryClient.isMutating({ mutationKey }) <= 1) {
        void queryClient.invalidateQueries({ queryKey: partnersKey });
        void queryClient.invalidateQueries({ queryKey: connectionsKey });
        void queryClient.invalidateQueries({ queryKey: ['destinations'] });
        void queryClient.invalidateQueries({ queryKey: ['inbound-routes', tenantId] });
        void queryClient.invalidateQueries({ queryKey: ['outbound-routes', tenantId] });
      }
    },
  });
}

export function useDeleteSftpConnectionMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (connectionId: string): Promise<void> => {
      await api.delete(`sftp/connections/${connectionId}`);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: tradingPartnerKeys.all(tenantId) });
      void queryClient.invalidateQueries({
        queryKey: tradingPartnerKeys.sftpConnections(tenantId),
      });
      void queryClient.invalidateQueries({ queryKey: ['destinations'] });
    },
  });
}

export function useTestSftpConnectionMutation() {
  const api = useEdiNetwork();

  return useMutation({
    mutationFn: async (connectionId: string): Promise<TestSftpConnectionResponse> => {
      const res = await api.post(`sftp/connections/${connectionId}/test`, {});
      return TestSftpConnectionResponseSchema.parse(res.data);
    },
  });
}
