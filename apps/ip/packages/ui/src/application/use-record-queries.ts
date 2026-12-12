import { type PlatformResultQueryView, projectPlatformResultQuery } from '@soopa/ui';
import { useQuery } from '@tanstack/react-query';
import type {
  GlobalEntityMapEntry,
  InboundRecord,
  NormalizedRecord,
  OutboundRecord,
  ReplicaRecord,
} from '../domain/trace';
import type {
  ListGemRecordsFilter,
  ListInboundRecordsFilter,
  ListNormalizedRecordsFilter,
  ListOutboundRecordsFilter,
  ListReplicaRecordsFilter,
} from '../ports/record-repository.port';
import { useIpWorkspace } from '../provider/IpRepositoriesContext';
import { ipQueryKeys } from './query-keys';

export function useNormalizedRecordDetailQuery(
  recordId: string,
  canonicalType?: string,
  enabled = true,
): PlatformResultQueryView<NormalizedRecord> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.records.normalizedDetail(tenantId, recordId, canonicalType),
    queryFn: ({ signal }) =>
      repositories.records.getNormalizedRecord(tenantId, recordId, canonicalType, signal),
    enabled: Boolean(tenantId && recordId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useReplicaRecordDetailQuery(
  recordId: string,
  enabled = true,
): PlatformResultQueryView<ReplicaRecord> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.records.replicaDetail(tenantId, recordId),
    queryFn: ({ signal }) => repositories.records.getReplicaRecord(tenantId, recordId, signal),
    enabled: Boolean(tenantId && recordId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useNormalizedRecordsQuery(
  filter?: ListNormalizedRecordsFilter,
  enabled = true,
): PlatformResultQueryView<readonly NormalizedRecord[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.records.normalized(tenantId, filter),
    queryFn: ({ signal }) => repositories.records.listNormalizedRecords(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useGemRecordsQuery(
  filter?: ListGemRecordsFilter,
  enabled = true,
): PlatformResultQueryView<readonly GlobalEntityMapEntry[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.records.gem(tenantId, filter),
    queryFn: ({ signal }) => repositories.records.listGemRecords(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useReplicaRecordsQuery(
  filter?: ListReplicaRecordsFilter,
  enabled = true,
): PlatformResultQueryView<readonly ReplicaRecord[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.records.replica(tenantId, filter),
    queryFn: ({ signal }) => repositories.records.listReplicaRecords(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useInboundRecordsQuery(
  filter?: ListInboundRecordsFilter,
  enabled = true,
): PlatformResultQueryView<readonly InboundRecord[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.records.inbound(tenantId, filter),
    queryFn: ({ signal }) => repositories.records.listInboundRecords(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}

export function useOutboundRecordsQuery(
  filter?: ListOutboundRecordsFilter,
  enabled = true,
): PlatformResultQueryView<readonly OutboundRecord[]> {
  const { tenantId, repositories } = useIpWorkspace();
  const query = useQuery({
    queryKey: ipQueryKeys.records.outbound(tenantId, filter),
    queryFn: ({ signal }) => repositories.records.listOutboundRecords(tenantId, filter, signal),
    enabled: Boolean(tenantId) && enabled,
  });
  return projectPlatformResultQuery(query);
}
