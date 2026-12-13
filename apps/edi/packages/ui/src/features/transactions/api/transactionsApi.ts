import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEdiNetwork } from '../../../contexts/EdiNetworkContext';
import { useTenantId } from '../../../contexts/TenantContext';
import { useToast } from '../../../hooks/use-toast';
import {
  type BulkReplayResponse,
  BulkReplayResponseSchema,
  type ModifyAndReplayResponse,
  ModifyAndReplayResponseSchema,
  type ModifyPayloadFormat,
  type ReplayCheckpoint,
  type ReplayResponse,
  ReplayResponseSchema,
  TraceLineageArraySchema,
  type TraceLineageItem,
  type TransactionDetailResponse,
  TransactionDetailResponseSchema,
  type TransactionListParams,
  type TransactionListResponse,
  TransactionListResponseSchema,
} from '../types';
import {
  getDetailOverallStatus,
  getLineageAttemptOverallStatus,
} from '../utils/transactionFormatters';

export const transactionsKeys = {
  all: (tenantId: string | undefined) => ['edi-transactions', tenantId] as const,
  lists: (tenantId: string | undefined) => [...transactionsKeys.all(tenantId), 'list'] as const,
  list: (tenantId: string | undefined, params: TransactionListParams) =>
    [...transactionsKeys.lists(tenantId), params] as const,
  details: (tenantId: string | undefined) => [...transactionsKeys.all(tenantId), 'detail'] as const,
  detail: (tenantId: string | undefined, traceId: string) =>
    [...transactionsKeys.details(tenantId), traceId] as const,
  lineage: (tenantId: string | undefined, traceId: string) =>
    [...transactionsKeys.details(tenantId), traceId, 'lineage'] as const,
};

function buildTransactionsQueryString(params: TransactionListParams): string {
  const qs = new URLSearchParams();
  qs.set('limit', String(params.limit));
  qs.set('offset', String(params.offset));
  if (params.sortBy) qs.set('sort_by', params.sortBy);
  if (params.sortOrder) qs.set('sort_order', params.sortOrder);
  if (params.search && params.search.trim().length > 0) {
    qs.set('search', params.search.trim());
  }
  if (params.createdAfter) qs.set('created_after', params.createdAfter);
  if (params.createdBefore) qs.set('created_before', params.createdBefore);

  for (const dir of params.directions ?? []) {
    qs.append('direction', dir);
  }
  for (const status of params.statuses ?? []) {
    qs.append('status', status);
  }
  for (const partnerId of params.tradingPartnerIds ?? []) {
    qs.append('trading_partner_id', partnerId);
  }
  for (const accountId of params.partnerAccountIds ?? []) {
    qs.append('partner_account_id', accountId);
  }
  for (const docType of params.transactionTypes ?? []) {
    qs.append('transaction_type', docType);
  }
  for (const connType of params.connectionTypes ?? []) {
    qs.append('connection_type', connType);
  }

  return qs.toString();
}

export function useTransactionsQuery(
  params: TransactionListParams,
  options?: { readonly autoRefresh?: boolean },
) {
  const api = useEdiNetwork();
  const tenantId = useTenantId();
  const autoRefresh = options?.autoRefresh ?? true;

  return useQuery({
    queryKey: transactionsKeys.list(tenantId, params),
    enabled: Boolean(tenantId),
    queryFn: async (): Promise<TransactionListResponse> => {
      const qs = buildTransactionsQueryString(params);
      const response = await api.get(`transactions?${qs}`);
      return TransactionListResponseSchema.parse(response.data);
    },
    placeholderData: keepPreviousData,
    refetchInterval: autoRefresh ? 15_000 : false,
  });
}

export function useTransactionDetailQuery(traceId: string) {
  const api = useEdiNetwork();
  const tenantId = useTenantId();

  return useQuery({
    queryKey: transactionsKeys.detail(tenantId, traceId),
    enabled: Boolean(tenantId) && traceId.length > 0,
    queryFn: async (): Promise<TransactionDetailResponse> => {
      const response = await api.get(`transactions/${traceId}`);
      return TransactionDetailResponseSchema.parse(response.data);
    },
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return false;
      return getDetailOverallStatus(data) === 'IN_PROGRESS' ? 2_500 : false;
    },
  });
}

export function useTransactionLineageQuery(traceId: string) {
  const api = useEdiNetwork();
  const tenantId = useTenantId();

  return useQuery({
    queryKey: transactionsKeys.lineage(tenantId, traceId),
    enabled: Boolean(tenantId) && traceId.length > 0,
    queryFn: async (): Promise<TraceLineageItem[]> => {
      const response = await api.get(`transactions/${traceId}/lineage`);
      return TraceLineageArraySchema.parse(response.data);
    },
    refetchInterval: (query) => {
      const items = query.state.data;
      if (!items || items.length === 0) return false;
      return items.some((item) => getLineageAttemptOverallStatus(item) === 'IN_PROGRESS')
        ? 2_500
        : false;
    },
  });
}

export function useReplayTransactionMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();
  const { toast } = useToast();

  return useMutation({
    mutationFn: async ({
      traceId,
      checkpoint,
    }: {
      readonly traceId: string;
      readonly checkpoint: ReplayCheckpoint;
    }): Promise<ReplayResponse> => {
      const response = await api.post(`transactions/${traceId}/replay`, {
        checkpoint,
      });
      return ReplayResponseSchema.parse(response.data);
    },
    onSuccess: () => {
      toast({
        title: 'Replay queued',
        description: 'A new execution attempt has been scheduled.',
        variant: 'success',
      });
      void queryClient.invalidateQueries({ queryKey: transactionsKeys.details(tenantId) });
      void queryClient.invalidateQueries({ queryKey: transactionsKeys.lists(tenantId) });
    },
    onError: (error: Error) => {
      toast({ title: 'Replay failed', description: error.message, variant: 'destructive' });
    },
  });
}

export function useModifyAndReplayMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();
  const { toast } = useToast();

  return useMutation({
    mutationFn: async ({
      traceId,
      modifiedPayload,
      payloadFormat = 'RAW_EDI',
      docIndex = 0,
    }: {
      readonly traceId: string;
      readonly modifiedPayload: string;
      readonly payloadFormat?: ModifyPayloadFormat;
      readonly docIndex?: number;
    }): Promise<ModifyAndReplayResponse> => {
      const response = await api.post(`transactions/${traceId}/modify-and-replay`, {
        modified_payload: modifiedPayload,
        payload_format: payloadFormat,
        doc_index: docIndex,
      });
      return ModifyAndReplayResponseSchema.parse(response.data);
    },
    onSuccess: () => {
      toast({
        title: 'Modified replay queued',
        description: 'A new trace has been created with your updated payload.',
        variant: 'success',
      });
      void queryClient.invalidateQueries({ queryKey: transactionsKeys.details(tenantId) });
      void queryClient.invalidateQueries({ queryKey: transactionsKeys.lists(tenantId) });
    },
    onError: (error: Error) => {
      toast({
        title: 'Modify & Replay failed',
        description: error.message,
        variant: 'destructive',
      });
    },
  });
}

export function useBulkReplayTransactionsMutation() {
  const api = useEdiNetwork();
  const queryClient = useQueryClient();
  const tenantId = useTenantId();
  const { toast } = useToast();

  return useMutation({
    mutationFn: async ({
      traceIds,
      checkpoint,
    }: {
      readonly traceIds: readonly string[];
      readonly checkpoint: ReplayCheckpoint;
    }): Promise<BulkReplayResponse> => {
      const response = await api.post('transactions/bulk-replay', {
        trace_ids: traceIds,
        checkpoint,
      });
      return BulkReplayResponseSchema.parse(response.data);
    },
    onSuccess: (data) => {
      const count = data.replayed_count;
      toast({
        title: 'Bulk replay queued',
        description: `${count} transaction${count === 1 ? '' : 's'} queued for ${
          count === 1 ? 'replay' : 'reprocessing'
        }.`,
        variant: 'success',
      });
      void queryClient.invalidateQueries({ queryKey: transactionsKeys.details(tenantId) });
      void queryClient.invalidateQueries({ queryKey: transactionsKeys.lists(tenantId) });
    },
    onError: (error: Error) => {
      toast({ title: 'Bulk replay failed', description: error.message, variant: 'destructive' });
    },
  });
}
