import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEdiNetwork } from '../../../contexts/EdiNetworkContext';
import { useTenantId } from '../../../contexts/TenantContext';
import {
  type CreateLocalAs2ProfilePayload,
  type LocalAs2Profile,
  type LocalAs2ProfileExport,
  LocalAs2ProfileExportSchema,
  LocalAs2ProfileSchema,
  LocalAs2ProfilesArraySchema,
  type RotateLocalAs2ProfileCertPayload,
  type UpdateLocalAs2ProfilePayload,
} from '../types';

export const localAs2ProfileKeys = {
  all: (tenantId: string | undefined) => ['local-as2-profiles', tenantId] as const,
  exportSheet: (tenantId: string | undefined, profileId: string | null) =>
    ['local-as2-profiles', tenantId, 'export', profileId] as const,
};

export function useLocalAs2ProfilesQuery() {
  const api = useEdiNetwork();
  const tenantId = useTenantId();

  return useQuery({
    queryKey: localAs2ProfileKeys.all(tenantId),
    queryFn: async (): Promise<LocalAs2Profile[]> => {
      const res = await api.get('as2/profiles');
      return LocalAs2ProfilesArraySchema.parse(res.data);
    },
    enabled: !!tenantId,
  });
}

export function useExportLocalAs2ProfileQuery(profileId: string | null, enabled: boolean) {
  const api = useEdiNetwork();
  const tenantId = useTenantId();

  return useQuery({
    queryKey: localAs2ProfileKeys.exportSheet(tenantId, profileId),
    queryFn: async (): Promise<LocalAs2ProfileExport> => {
      const res = await api.get(`as2/profiles/${profileId}/export`);
      return LocalAs2ProfileExportSchema.parse(res.data);
    },
    enabled: !!tenantId && !!profileId && enabled,
  });
}

export function useInitializeAs2StationsMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (): Promise<LocalAs2Profile[]> => {
      const res = await api.post('as2/profiles/initialize');
      return LocalAs2ProfilesArraySchema.parse(res.data);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: localAs2ProfileKeys.all(tenantId) });
    },
  });
}

export function useCreateLocalAs2ProfileMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (payload: CreateLocalAs2ProfilePayload): Promise<LocalAs2Profile> => {
      const res = await api.post('as2/profiles', payload);
      return LocalAs2ProfileSchema.parse(res.data);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: localAs2ProfileKeys.all(tenantId) });
    },
  });
}

export function useUpdateLocalAs2ProfileMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async ({
      profileId,
      payload,
    }: {
      profileId: string;
      payload: UpdateLocalAs2ProfilePayload;
    }): Promise<LocalAs2Profile> => {
      const res = await api.patch(`as2/profiles/${profileId}`, payload);
      return LocalAs2ProfileSchema.parse(res.data);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: localAs2ProfileKeys.all(tenantId) });
    },
  });
}

export function useRotateLocalAs2ProfileCertMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async ({
      profileId,
      payload,
    }: {
      profileId: string;
      payload: RotateLocalAs2ProfileCertPayload;
    }): Promise<LocalAs2Profile> => {
      const res = await api.post(`as2/profiles/${profileId}/rotate-certificate`, payload);
      return LocalAs2ProfileSchema.parse(res.data);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: localAs2ProfileKeys.all(tenantId) });
    },
  });
}

export function useClearLocalAs2RolloverCertMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (profileId: string): Promise<LocalAs2Profile> => {
      const res = await api.delete(`as2/profiles/${profileId}/rollover-certificate`);
      return LocalAs2ProfileSchema.parse(res.data);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: localAs2ProfileKeys.all(tenantId) });
    },
  });
}

export function useDeleteLocalAs2ProfileMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();

  return useMutation({
    mutationFn: async (profileId: string): Promise<void> => {
      await api.delete(`as2/profiles/${profileId}`);
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: localAs2ProfileKeys.all(tenantId) });
    },
  });
}
