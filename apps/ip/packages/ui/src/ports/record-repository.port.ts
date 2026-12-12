import type { ApiProblem, Result } from '@soopa/ui';
import type {
  GlobalEntityMapEntry,
  InboundRecord,
  NormalizedRecord,
  OutboundRecord,
  ReplicaRecord,
} from '../domain/trace';

export interface ListNormalizedRecordsFilter {
  readonly connectionId?: string;
  readonly canonicalType?: string;
  readonly traceId?: string;
  readonly limit?: number;
  readonly offset?: number;
}

export interface ListGemRecordsFilter {
  readonly sourceConnectionId?: string;
  readonly entityDomain?: string;
  readonly limit?: number;
  readonly offset?: number;
}

export interface ListReplicaRecordsFilter {
  readonly connectionId?: string;
  readonly stream?: string;
  readonly limit?: number;
  readonly offset?: number;
}

export interface ListInboundRecordsFilter {
  readonly connectionId?: string;
  readonly streamName?: string;
  readonly limit?: number;
  readonly offset?: number;
  readonly hydratePayloads?: boolean;
}

export interface ListOutboundRecordsFilter {
  readonly connectionId?: string;
  readonly appId?: string;
  readonly streamName?: string;
  readonly status?: string;
  readonly limit?: number;
  readonly offset?: number;
  readonly hydratePayloads?: boolean;
}

export interface RecordRepositoryPort {
  getNormalizedRecord(
    tenantId: string,
    recordId: string,
    canonicalType?: string,
    signal?: AbortSignal,
  ): Promise<Result<NormalizedRecord, ApiProblem>>;

  getReplicaRecord(
    tenantId: string,
    recordId: string,
    signal?: AbortSignal,
  ): Promise<Result<ReplicaRecord, ApiProblem>>;

  listNormalizedRecords(
    tenantId: string,
    filter?: ListNormalizedRecordsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly NormalizedRecord[], ApiProblem>>;

  listGemRecords(
    tenantId: string,
    filter?: ListGemRecordsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly GlobalEntityMapEntry[], ApiProblem>>;

  listReplicaRecords(
    tenantId: string,
    filter?: ListReplicaRecordsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly ReplicaRecord[], ApiProblem>>;

  listInboundRecords(
    tenantId: string,
    filter?: ListInboundRecordsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly InboundRecord[], ApiProblem>>;

  listOutboundRecords(
    tenantId: string,
    filter?: ListOutboundRecordsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly OutboundRecord[], ApiProblem>>;
}
