import type { ApiProblem, FrontendLoggerPort, HttpClientPort, Result } from '@soopa/ui';
import type {
  BlueprintSummary,
  ListBlueprintsFilter,
  ListStitchesFilter,
  ListStitchRunsFilter,
  ListTenantHubEntitiesFilter,
  RegisterStitchInput,
  Stitch,
  StitchRun,
  TenantHubEntity,
  TriggerStitchEventInput,
  TriggerStitchEventResult,
  UpdateStitchInput,
} from '../../../domain/stitch';
import type { StitchRepositoryPort } from '../../../ports/stitch-repository.port';
import {
  mapBlueprintFromWire,
  mapRegisterStitchToWire,
  mapStitchFromWire,
  mapStitchRunFromWire,
  mapTenantHubEntityFromWire,
  mapTriggerStitchEventFromWire,
  mapTriggerStitchEventToWire,
  mapUpdateStitchToWire,
} from '../mappers/stitch.mapper';
import { parseAndMapResult } from '../parse-wire';
import {
  BlueprintListWireSchema,
  BlueprintWireSchema,
  StitchListWireSchema,
  StitchRunListWireSchema,
  StitchRunWireSchema,
  StitchWireSchema,
  TenantHubEntityListWireSchema,
  TriggerStitchEventWireSchema,
} from '../schemas/stitch.schema';

export class HttpStitchRepository implements StitchRepositoryPort {
  private readonly httpClient: HttpClientPort;
  private readonly logger?: FrontendLoggerPort;

  constructor(httpClient: HttpClientPort, logger?: FrontendLoggerPort) {
    this.httpClient = httpClient;
    this.logger = logger;
  }

  public async listBlueprints(
    tenantId: string,
    filter?: ListBlueprintsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly BlueprintSummary[], ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/blueprints`,
      {
        params: {
          category: filter?.category,
          processing_lane: filter?.processingLane,
          search: filter?.search,
        },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      BlueprintListWireSchema,
      (items) => items.map(mapBlueprintFromWire),
      'GET /ip/blueprints',
      this.logger,
    );
  }

  public async getBlueprint(
    tenantId: string,
    blueprintId: string,
    signal?: AbortSignal,
  ): Promise<Result<BlueprintSummary, ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/blueprints/${encodeURIComponent(blueprintId)}`,
      { signal },
    );
    return parseAndMapResult(
      raw,
      BlueprintWireSchema,
      mapBlueprintFromWire,
      `GET /ip/blueprints/${blueprintId}`,
      this.logger,
    );
  }

  public async listTenantHubEntities(
    tenantId: string,
    filter?: ListTenantHubEntitiesFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly TenantHubEntity[], ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/entities`,
      {
        params: {
          connection_id: filter?.connectionId,
          enabled_only: filter?.enabledOnly,
        },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      TenantHubEntityListWireSchema,
      (items) => items.map(mapTenantHubEntityFromWire),
      'GET /ip/entities',
      this.logger,
    );
  }

  public async listStitches(
    tenantId: string,
    filter?: ListStitchesFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly Stitch[], ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/stitches`,
      {
        params: {
          connection_id: filter?.connectionId,
          blueprint_id: filter?.blueprintId,
          status: filter?.status,
        },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      StitchListWireSchema,
      (items) => items.map(mapStitchFromWire),
      'GET /ip/stitches',
      this.logger,
    );
  }

  public async getStitch(
    tenantId: string,
    stitchId: string,
    signal?: AbortSignal,
  ): Promise<Result<Stitch, ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/stitches/${encodeURIComponent(stitchId)}`,
      { signal },
    );
    return parseAndMapResult(
      raw,
      StitchWireSchema,
      mapStitchFromWire,
      `GET /ip/stitches/${stitchId}`,
      this.logger,
    );
  }

  public async registerStitch(
    tenantId: string,
    input: RegisterStitchInput,
  ): Promise<Result<Stitch, ApiProblem>> {
    const raw = await this.httpClient.post<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/stitches`,
      mapRegisterStitchToWire(input),
    );
    return parseAndMapResult(
      raw,
      StitchWireSchema,
      mapStitchFromWire,
      'POST /ip/stitches',
      this.logger,
    );
  }

  public async updateStitch(
    tenantId: string,
    stitchId: string,
    input: UpdateStitchInput,
  ): Promise<Result<Stitch, ApiProblem>> {
    const raw = await this.httpClient.patch<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/stitches/${encodeURIComponent(stitchId)}`,
      mapUpdateStitchToWire(input),
    );
    return parseAndMapResult(
      raw,
      StitchWireSchema,
      mapStitchFromWire,
      `PATCH /ip/stitches/${stitchId}`,
      this.logger,
    );
  }

  public async deleteStitch(tenantId: string, stitchId: string): Promise<Result<void, ApiProblem>> {
    const raw = await this.httpClient.delete<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/stitches/${encodeURIComponent(stitchId)}`,
    );
    if (!raw.ok) {
      return raw;
    }
    return { ok: true, value: undefined };
  }

  public async dispatchEvent(
    tenantId: string,
    input: TriggerStitchEventInput,
  ): Promise<Result<TriggerStitchEventResult, ApiProblem>> {
    const raw = await this.httpClient.post<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/stitches/dispatch`,
      mapTriggerStitchEventToWire(input),
    );
    return parseAndMapResult(
      raw,
      TriggerStitchEventWireSchema,
      mapTriggerStitchEventFromWire,
      'POST /ip/stitches/dispatch',
      this.logger,
    );
  }

  public async listRuns(
    tenantId: string,
    filter?: ListStitchRunsFilter,
    signal?: AbortSignal,
  ): Promise<Result<readonly StitchRun[], ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/stitches/runs`,
      {
        params: {
          workflow_id: filter?.workflowId,
          stitch_id: filter?.stitchId,
          status: filter?.status,
          trace_id: filter?.traceId,
          limit: filter?.limit ?? 50,
        },
        signal,
      },
    );
    return parseAndMapResult(
      raw,
      StitchRunListWireSchema,
      (items) => items.map(mapStitchRunFromWire),
      'GET /ip/stitches/runs',
      this.logger,
    );
  }

  public async getRun(
    tenantId: string,
    runId: string,
    signal?: AbortSignal,
  ): Promise<Result<StitchRun, ApiProblem>> {
    const raw = await this.httpClient.get<unknown>(
      `/api/v1/tenants/${encodeURIComponent(tenantId)}/ip/stitches/runs/${encodeURIComponent(runId)}`,
      { signal },
    );
    return parseAndMapResult(
      raw,
      StitchRunWireSchema,
      mapStitchRunFromWire,
      `GET /ip/stitches/runs/${runId}`,
      this.logger,
    );
  }
}
