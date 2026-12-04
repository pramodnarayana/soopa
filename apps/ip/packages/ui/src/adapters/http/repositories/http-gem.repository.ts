import type { ApiProblem, FrontendLoggerPort, HttpClientPort, Result } from '@soopa/ui';
import type {
  ConfirmGemMatchInput,
  ListGemEntriesFilter,
  ReconcileGemCrosswalkInput,
  ReconcileGemCrosswalkResult,
} from '../../../domain/gem';
import type { GlobalEntityMapEntry } from '../../../domain/trace';
import type { GemRepositoryPort } from '../../../ports/gem-repository.port';
import {
  mapConfirmGemMatchToWire,
  mapReconcileGemFromWire,
  mapReconcileGemToWire,
} from '../mappers/gem.mapper';
import { mapGlobalEntityMapFromWire } from '../mappers/trace.mapper';
import { parseAndMapResult } from '../parse-wire';
import { GemEntryListWireSchema, ReconcileGemResultWireSchema } from '../schemas/gem.schema';
import { GlobalEntityMapWireSchema } from '../schemas/trace.schema';

export class HttpGemRepository implements GemRepositoryPort {
  private readonly httpClient: HttpClientPort;
  private readonly logger?: FrontendLoggerPort;

  constructor(httpClient: HttpClientPort, logger?: FrontendLoggerPort) {
    this.httpClient = httpClient;
    this.logger = logger;
  }

  public async listGemEntries(
    tenantId: string,
    filter?: ListGemEntriesFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly GlobalEntityMapEntry[], ApiProblem>> {
    const params = new URLSearchParams();
    if (filter?.entityDomain) params.set('entity_domain', filter.entityDomain);
    if (filter?.sourceConnectionId) params.set('source_connection_id', filter.sourceConnectionId);
    if (filter?.destConnectionId) params.set('dest_connection_id', filter.destConnectionId);
    if (filter?.matchStatus) params.set('match_status', filter.matchStatus);
    if (filter?.limit !== undefined) params.set('limit', String(filter.limit));
    if (filter?.offset !== undefined) params.set('offset', String(filter.offset));
    const query = params.toString() ? `?${params.toString()}` : '';

    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/gem${query}`,
      { signal },
    );
    return parseAndMapResult(
      raw,
      GemEntryListWireSchema,
      (list) => list.map(mapGlobalEntityMapFromWire),
      'GET /ip/gem',
      this.logger,
    );
  }

  public async reconcileGemCrosswalk(
    tenantId: string,
    input: ReconcileGemCrosswalkInput,
    signal?: AbortSignal,
  ): Promise<Result<ReconcileGemCrosswalkResult, ApiProblem>> {
    const raw = await this.httpClient.post<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/gem/reconcile`,
      mapReconcileGemToWire(input),
      { signal },
    );
    return parseAndMapResult(
      raw,
      ReconcileGemResultWireSchema,
      mapReconcileGemFromWire,
      'POST /ip/gem/reconcile',
      this.logger,
    );
  }

  public async confirmGemMatch(
    tenantId: string,
    gemId: string,
    input: ConfirmGemMatchInput,
    signal?: AbortSignal,
  ): Promise<Result<GlobalEntityMapEntry, ApiProblem>> {
    const raw = await this.httpClient.put<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/gem/${encodeURIComponent(gemId)}/confirm`,
      mapConfirmGemMatchToWire(input),
      { signal },
    );
    return parseAndMapResult(
      raw,
      GlobalEntityMapWireSchema,
      mapGlobalEntityMapFromWire,
      'PUT /ip/gem/:id/confirm',
      this.logger,
    );
  }
}
