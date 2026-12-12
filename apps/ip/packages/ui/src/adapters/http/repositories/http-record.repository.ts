import type { ApiProblem, FrontendLoggerPort, HttpClientPort, Result } from '@soopa/ui';
import type {
  GlobalEntityMapEntry,
  InboundRecord,
  NormalizedRecord,
  OutboundRecord,
  ReplicaRecord,
} from '../../../domain/trace';
import type {
  ListGemRecordsFilter,
  ListInboundRecordsFilter,
  ListNormalizedRecordsFilter,
  ListOutboundRecordsFilter,
  ListReplicaRecordsFilter,
  RecordRepositoryPort,
} from '../../../ports/record-repository.port';
import {
  mapGlobalEntityMapFromWire,
  mapInboundFromWire,
  mapNormalizedFromWire,
  mapOutboundFromWire,
  mapReplicaFromWire,
} from '../mappers/trace.mapper';
import { parseAndMapResult } from '../parse-wire';
import {
  GlobalEntityMapListWireSchema,
  InboundRecordListWireSchema,
  NormalizedRecordListWireSchema,
  NormalizedRecordWireSchema,
  OutboundRecordListWireSchema,
  ReplicaRecordListWireSchema,
  ReplicaRecordWireSchema,
} from '../schemas/trace.schema';

export class HttpRecordRepository implements RecordRepositoryPort {
  private readonly httpClient: HttpClientPort;
  private readonly logger?: FrontendLoggerPort;

  constructor(httpClient: HttpClientPort, logger?: FrontendLoggerPort) {
    this.httpClient = httpClient;
    this.logger = logger;
  }

  public async getNormalizedRecord(
    tenantId: string,
    recordId: string,
    canonicalType?: string,
    signal?: AbortSignal,
  ): Promise<Result<NormalizedRecord, ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/records/normalized/${encodeURIComponent(recordId)}`,
      {
        params: {
          canonical_type: canonicalType,
        },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      NormalizedRecordWireSchema,
      mapNormalizedFromWire,
      `GET /ip/records/normalized/${recordId}`,
      this.logger,
    );
  }

  public async getReplicaRecord(
    tenantId: string,
    recordId: string,
    signal?: AbortSignal,
  ): Promise<Result<ReplicaRecord, ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/records/replica/${encodeURIComponent(recordId)}`,
      { signal },
    );
    return parseAndMapResult(
      raw,
      ReplicaRecordWireSchema,
      mapReplicaFromWire,
      `GET /ip/records/replica/${recordId}`,
      this.logger,
    );
  }

  public async listNormalizedRecords(
    tenantId: string,
    filter?: ListNormalizedRecordsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly NormalizedRecord[], ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/records/normalized`,
      {
        params: {
          connection_id: filter?.connectionId,
          canonical_type: filter?.canonicalType,
          trace_id: filter?.traceId,
          limit: filter?.limit ?? 50,
          offset: filter?.offset ?? 0,
        },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      NormalizedRecordListWireSchema,
      (items) => items.map(mapNormalizedFromWire),
      'GET /ip/records/normalized',
      this.logger,
    );
  }

  public async listGemRecords(
    tenantId: string,
    filter?: ListGemRecordsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly GlobalEntityMapEntry[], ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/records/gem`,
      {
        params: {
          source_connection_id: filter?.sourceConnectionId,
          entity_domain: filter?.entityDomain,
          limit: filter?.limit ?? 50,
          offset: filter?.offset ?? 0,
        },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      GlobalEntityMapListWireSchema,
      (items) => items.map(mapGlobalEntityMapFromWire),
      'GET /ip/records/gem',
      this.logger,
    );
  }

  public async listReplicaRecords(
    tenantId: string,
    filter?: ListReplicaRecordsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly ReplicaRecord[], ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/records/replica`,
      {
        params: {
          connection_id: filter?.connectionId,
          stream: filter?.stream,
          limit: filter?.limit ?? 50,
          offset: filter?.offset ?? 0,
        },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      ReplicaRecordListWireSchema,
      (items) => items.map(mapReplicaFromWire),
      'GET /ip/records/replica',
      this.logger,
    );
  }

  public async listInboundRecords(
    tenantId: string,
    filter?: ListInboundRecordsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly InboundRecord[], ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/records/inbound`,
      {
        params: {
          connection_id: filter?.connectionId,
          stream_name: filter?.streamName,
          limit: filter?.limit ?? 50,
          offset: filter?.offset ?? 0,
          hydrate_payloads: filter?.hydratePayloads ?? false,
        },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      InboundRecordListWireSchema,
      (items) => items.map(mapInboundFromWire),
      'GET /ip/records/inbound',
      this.logger,
    );
  }

  public async listOutboundRecords(
    tenantId: string,
    filter?: ListOutboundRecordsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly OutboundRecord[], ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/records/outbound`,
      {
        params: {
          connection_id: filter?.connectionId,
          app_id: filter?.appId,
          stream_name: filter?.streamName,
          status: filter?.status,
          limit: filter?.limit ?? 50,
          offset: filter?.offset ?? 0,
          hydrate_payloads: filter?.hydratePayloads ?? false,
        },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      OutboundRecordListWireSchema,
      (items) => items.map(mapOutboundFromWire),
      'GET /ip/records/outbound',
      this.logger,
    );
  }
}
