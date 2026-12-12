import { ApiErrorCode, type ApiProblem, err, ok, type Result } from '@soopa/ui';
import type { AppSpec, CatalogAppSummary, CatalogAppsFilter } from '../domain/catalog';
import type {
  CheckConnectionInput,
  Connection,
  ConnectionCheckResult,
  CreateConnectionInput,
  DiscoveredCatalog,
  RelinkConnectionInput,
  UpdateConnectionInput,
} from '../domain/connection';
import type {
  AddConnectionEntityInput,
  ConnectionEntity,
  UpdateConnectionEntityInput,
} from '../domain/connection-entity';
import type { IpDashboardSummary, IpDashboardWindow } from '../domain/dashboard';
import {
  ConnectionHandshakeStatus,
  ConnectionStatus,
  EntitySyncFrom,
  EntitySyncSchedule,
  type JsonRecord,
  PipelineLayer,
  ReplayDispatchStatus,
  type ReplayStageValue,
  StitchRunStatus,
  StitchStatus,
  SyncRunKind,
  SyncRunStatus,
  TraceStatus,
  UNIVERSAL_SIMULATOR_APP_ID,
} from '../domain/enums';
import type {
  ConfirmGemMatchInput,
  ListGemEntriesFilter,
  ReconcileGemCrosswalkInput,
  ReconcileGemCrosswalkResult,
} from '../domain/gem';
import type {
  BatchManifestSummary,
  BatchReconciliationOverview,
  DailyTouRollup,
  IntervalLineageTrace,
  IntervalWindowCompleteness,
} from '../domain/intervals';
import {
  type ListMappingSpecsFilter,
  type MappingSpec,
  MappingSpecRuleType,
  type PreviewMappingSpecInput,
  type PreviewMappingSpecResult,
  type SaveMappingSpecInput,
} from '../domain/mapping-spec';
import type {
  IpConnectionEntityDetailTab,
  IpDataExplorerSearchParams,
  IpEntityRecordSearchParams,
  IpTraceDetailSearchParams,
  IpTracesSearchParams,
} from '../domain/search-params';
import {
  type CreateSimulatorEntityInput,
  PushCadenceMode,
  SIMULATOR_STREAM_LIMITS,
  type SimulatePushInput,
  type SimulatePushResult,
  type SimulatorCanonicalPreset,
  type SimulatorEntity,
  SimulatorVelocityMode,
  type UpdateSimulatorEntityInput,
} from '../domain/simulator';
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
} from '../domain/stitch';
import type { SyncRun, TriggerSyncRunInput } from '../domain/sync-run';
import type {
  BulkReplayResult,
  GlobalEntityMapEntry,
  InboundRecord,
  IpTrace,
  IpTraceLineageItem,
  ListRecentTracesFilter,
  NormalizedRecord,
  OutboundRecord,
  ReplayTransactionResult,
  ReplicaRecord,
} from '../domain/trace';
import type { CatalogRepositoryPort } from '../ports/catalog-repository.port';
import type { ConnectionEntityRepositoryPort } from '../ports/connection-entity-repository.port';
import type { ConnectionRepositoryPort } from '../ports/connection-repository.port';
import type { DashboardRepositoryPort } from '../ports/dashboard-repository.port';
import type { GemRepositoryPort } from '../ports/gem-repository.port';
import type {
  GetCompletenessParams,
  GetDailyTouRollupsParams,
  GetReconciliationParams,
  IntervalRepositoryPort,
} from '../ports/interval-repository.port';
import type { MappingSpecRepositoryPort } from '../ports/mapping-spec-repository.port';
import type {
  ListGemRecordsFilter,
  ListInboundRecordsFilter,
  ListNormalizedRecordsFilter,
  ListOutboundRecordsFilter,
  ListReplicaRecordsFilter,
  RecordRepositoryPort,
} from '../ports/record-repository.port';
import type { SimulatorRepositoryPort } from '../ports/simulator-repository.port';
import type { StitchRepositoryPort } from '../ports/stitch-repository.port';
import type { SyncRunRepositoryPort } from '../ports/sync-run-repository.port';
import type { TraceRepositoryPort } from '../ports/trace-repository.port';
import type {
  IpNavigationPort,
  IpRepositoriesBundle,
  StitchDetailNavParams,
  StitchMapperParams,
} from '../provider/IpRepositoriesContext';
import {
  SEED_BLUEPRINT,
  SEED_BLUEPRINTS,
  SEED_CATALOG_APPS,
  SEED_CONNECTION,
  SEED_CONNECTION_ENTITY,
  SEED_DAILY_TOU_ROLLUPS,
  SEED_DASHBOARD_SUMMARY,
  SEED_DISCOVERED_CATALOG,
  SEED_INTERVAL_COMPLETENESS,
  SEED_INTERVAL_LINEAGE_TRACE,
  SEED_RECONCILIATION_OVERVIEW,
  SEED_SIMULATOR_APP_SPEC,
  SEED_SIMULATOR_ENTITY,
  SEED_SOURCE_APP_SPEC,
  SEED_STITCH,
  SEED_STITCH_RUN,
  SEED_SYNC_RUN,
  SEED_TENANT_HUB_ENTITIES,
  SEED_TRACE,
  SEED_TRACE_LINEAGE,
} from './seed-fixtures';

function notFoundProblem(message: string): ApiProblem {
  return {
    code: ApiErrorCode.NOT_FOUND,
    status: 404,
    message,
  };
}

function conflictProblem(message: string): ApiProblem {
  return {
    code: ApiErrorCode.CONFLICT,
    status: 409,
    message,
  };
}

function validationProblem(message: string): ApiProblem {
  return {
    code: ApiErrorCode.VALIDATION_ERROR,
    status: 400,
    message,
  };
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export class InMemoryDashboardRepository implements DashboardRepositoryPort {
  public summary: IpDashboardSummary;

  constructor(summary: IpDashboardSummary = SEED_DASHBOARD_SUMMARY) {
    this.summary = summary;
  }

  public async getDashboardSummary(
    _tenantId: string,
    window: IpDashboardWindow = '24h',
  ): Promise<Result<IpDashboardSummary, ApiProblem>> {
    return ok({
      ...this.summary,
      window,
    });
  }
}

export class InMemorySimulatorRepository implements SimulatorRepositoryPort {
  public readonly entities: SimulatorEntity[];
  public readonly canonicalPresets: SimulatorCanonicalPreset[];
  private nextEntityIndex = 1;

  constructor(
    entities: readonly SimulatorEntity[] = [SEED_SIMULATOR_ENTITY],
    canonicalPresets: readonly SimulatorCanonicalPreset[] = [
      {
        canonicalType: 'CANONICAL_ALPHA_RECORD',
        displayName: 'Canonical Alpha Records (Source)',
        domain: 'alpha',
        tableName: 'canonical_alpha_records',
        streamName: 'alpha_records',
        primaryKey: 'record_id',
        cursorField: 'recorded_at',
        description: 'Typed canonical records for source alpha telemetry.',
        samplePayload: {
          record_id: 'ALP-1001',
          external_device_id: 'DEV-9001',
          account_ref: 'ACC-1001',
          recorded_at: '2026-12-05T10:00:00Z',
          metric_value: 14.75,
          quality_flag: 'VALIDATED',
        },
      },
      {
        canonicalType: 'CANONICAL_BETA_SETTLEMENT',
        displayName: 'Canonical Beta Settlements (Target)',
        domain: 'alpha',
        tableName: 'canonical_beta_settlements',
        streamName: 'beta_settlements',
        primaryKey: 'settlement_id',
        cursorField: 'settled_at',
        description: 'Typed canonical settlement records for downstream delivery.',
        samplePayload: {
          settlement_id: 'SET-2001',
          external_device_id: 'DEV-9001',
          account_ref: 'ACC-1001',
          settled_at: '2026-12-05T10:00:00Z',
          metric_value: 14.75,
          quality_flag: 'VALIDATED',
        },
      },
    ],
  ) {
    this.entities = [...entities];
    this.canonicalPresets = [...canonicalPresets];
  }

  public async listCanonicalPresets(): Promise<
    Result<readonly SimulatorCanonicalPreset[], ApiProblem>
  > {
    return ok([...this.canonicalPresets]);
  }

  public async listEntities(
    tenantId: string,
    connectionId: string,
  ): Promise<Result<readonly SimulatorEntity[], ApiProblem>> {
    return ok(
      this.entities.filter((e) => e.tenantId === tenantId && e.connectionId === connectionId),
    );
  }

  public async createEntity(
    tenantId: string,
    connectionId: string,
    input: CreateSimulatorEntityInput,
  ): Promise<Result<SimulatorEntity, ApiProblem>> {
    const cleanName = input.entityName.trim();
    if (
      this.entities.some(
        (e) =>
          e.tenantId === tenantId &&
          e.connectionId === connectionId &&
          e.entityName.toLowerCase() === cleanName.toLowerCase(),
      )
    ) {
      return err(
        conflictProblem(`Entity "${cleanName}" already exists in connection ${connectionId}.`),
      );
    }
    const idx = this.nextEntityIndex++;
    const candidate =
      Array.isArray(input.sampleBlueprint) && input.sampleBlueprint.length > 0
        ? input.sampleBlueprint[0]
        : input.sampleBlueprint;
    const sampleObj: Record<string, unknown> = isPlainObject(candidate) ? candidate : {};
    const inferredProps: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(sampleObj)) {
      inferredProps[k] = { type: typeof v === 'number' ? 'number' : 'string' };
    }
    const entity: SimulatorEntity = {
      id: `sim_ent_${String(idx).padStart(24, '0')}`,
      tenantId,
      connectionId,
      entityName: cleanName,
      primaryKeyField: input.primaryKeyField?.trim() || 'id',
      cursorField: input.cursorField?.trim() || SIMULATOR_STREAM_LIMITS.DEFAULT_CURSOR_FIELD,
      pushMode: input.pushMode ?? PushCadenceMode.RANDOM_BURST,
      pushConfig: input.pushConfig ? JSON.parse(JSON.stringify(input.pushConfig)) : {},
      recordsPerPull: input.recordsPerPull ?? SIMULATOR_STREAM_LIMITS.DEFAULT_RECORDS_PER_PULL,
      cursorStepSeconds:
        input.cursorStepSeconds ?? SIMULATOR_STREAM_LIMITS.DEFAULT_CURSOR_STEP_SECONDS,
      velocityMode: input.velocityMode ?? SimulatorVelocityMode.ENTITY_TRANSACTIONAL,
      sampleBlueprint: input.sampleBlueprint,
      inferredJsonSchema: {
        type: 'object',
        properties: inferredProps,
      },
      chaosPolicy: input.chaosPolicy ?? {},
      version: 1,
      createdAt: '2026-11-11T10:05:00Z',
      updatedAt: '2026-11-11T10:05:00Z',
    };
    this.entities.push(entity);
    return ok(entity);
  }

  public async updateEntity(
    tenantId: string,
    connectionId: string,
    entityId: string,
    input: UpdateSimulatorEntityInput,
  ): Promise<Result<SimulatorEntity, ApiProblem>> {
    const idx = this.entities.findIndex(
      (e) => e.tenantId === tenantId && e.connectionId === connectionId && e.id === entityId,
    );
    const existing = this.entities[idx];
    if (idx < 0 || !existing) {
      return err(notFoundProblem(`Entity ${entityId} not found`));
    }
    const nextName = input.entityName?.trim() || existing.entityName;
    if (
      nextName !== existing.entityName &&
      this.entities.some(
        (e) =>
          e.tenantId === tenantId &&
          e.connectionId === connectionId &&
          e.entityName.toLowerCase() === nextName.toLowerCase(),
      )
    ) {
      return err(
        conflictProblem(`Entity "${nextName}" already exists in connection ${connectionId}.`),
      );
    }
    const effectivePushMode =
      input.pushMode !== undefined ? (input.pushMode ?? existing.pushMode) : existing.pushMode;
    const effectivePushConfig =
      input.pushConfig !== undefined
        ? input.pushConfig
          ? (JSON.parse(JSON.stringify(input.pushConfig)) as Record<string, unknown>)
          : {}
        : existing.pushConfig;

    if (
      effectivePushMode === PushCadenceMode.RANDOM_BURST &&
      effectivePushConfig &&
      typeof (effectivePushConfig as Record<string, unknown>).min_batch === 'number' &&
      Number((effectivePushConfig as Record<string, unknown>).min_batch) < 1
    ) {
      return err(validationProblem('min_batch must be a positive integer.'));
    }

    const updated: SimulatorEntity = {
      ...existing,
      entityName: nextName,
      sampleBlueprint: input.sampleBlueprint ?? existing.sampleBlueprint,
      primaryKeyField: input.primaryKeyField?.trim() || existing.primaryKeyField,
      cursorField: input.cursorField?.trim() || existing.cursorField,
      pushMode: effectivePushMode,
      pushConfig: effectivePushConfig,
      recordsPerPull: input.recordsPerPull ?? existing.recordsPerPull,
      cursorStepSeconds: input.cursorStepSeconds ?? existing.cursorStepSeconds,
      velocityMode: input.velocityMode ?? existing.velocityMode,
      chaosPolicy: input.chaosPolicy ?? existing.chaosPolicy,
      version: existing.version + 1,
      updatedAt: '2026-11-11T10:10:00Z',
    };
    this.entities[idx] = updated;
    return ok(updated);
  }

  public async deleteEntity(
    tenantId: string,
    connectionId: string,
    entityId: string,
  ): Promise<Result<void, ApiProblem>> {
    const idx = this.entities.findIndex(
      (e) => e.tenantId === tenantId && e.connectionId === connectionId && e.id === entityId,
    );
    if (idx < 0) {
      return err(notFoundProblem(`Entity ${entityId} not found`));
    }
    this.entities.splice(idx, 1);
    return ok(undefined);
  }

  public async simulatePush(
    tenantId: string,
    connectionId: string,
    input: SimulatePushInput,
  ): Promise<Result<SimulatePushResult, ApiProblem>> {
    const found = this.entities.find(
      (e) =>
        e.tenantId === tenantId &&
        e.connectionId === connectionId &&
        e.entityName === input.streamName,
    );
    if (!found) {
      return err(notFoundProblem(`Simulator entity ${input.streamName} not found`));
    }
    const count = Math.max(1, input.count ?? 1);
    return ok({
      connectionId,
      streamName: input.streamName,
      recordsPushed: count,
      recordIds: Array.from({ length: count }, (_, i) => `SIM-${String(i + 1).padStart(6, '0')}`),
      traceIds: Array.from(
        { length: count },
        (_, i) => `trc_sim_${String(i + 1).padStart(3, '0')}`,
      ),
      status: 'ACCEPTED',
    });
  }
}

export class InMemoryCatalogRepository implements CatalogRepositoryPort {
  private readonly apps: CatalogAppSummary[];
  private readonly specs: Map<string, AppSpec>;

  constructor(
    apps: readonly CatalogAppSummary[] = SEED_CATALOG_APPS,
    specs: readonly AppSpec[] = [SEED_SOURCE_APP_SPEC, SEED_SIMULATOR_APP_SPEC],
  ) {
    this.apps = [...apps];
    this.specs = new Map(specs.map((spec) => [spec.appId, spec]));
  }

  public async listApps(
    _tenantId: string,
    filter?: CatalogAppsFilter,
  ): Promise<Result<readonly CatalogAppSummary[], ApiProblem>> {
    const searchLower = filter?.search?.toLowerCase();
    const filtered = this.apps.filter((app) => {
      const categoryOk = !filter?.category || app.category === filter.category;
      const searchOk =
        !searchLower ||
        app.displayName.toLowerCase().includes(searchLower) ||
        app.appId.toLowerCase().includes(searchLower);
      return categoryOk && searchOk;
    });
    return ok(filtered);
  }

  public async getAppSpec(_tenantId: string, appId: string): Promise<Result<AppSpec, ApiProblem>> {
    const spec = this.specs.get(appId);
    return spec ? ok(spec) : err(notFoundProblem(`AppSpec ${appId} not found`));
  }
}

export interface InMemoryConnectorDiscoveryPlugin {
  checkConnection?(
    tenantId: string,
    input: CheckConnectionInput,
  ): Promise<Result<ConnectionCheckResult, ApiProblem>>;
  discoverCatalog(
    tenantId: string,
    connection: Connection,
  ): Promise<Result<DiscoveredCatalog, ApiProblem>>;
}

export class InMemoryConnectionRepository implements ConnectionRepositoryPort {
  public readonly items: Connection[];
  private readonly catalogs: Map<string, DiscoveredCatalog>;
  private readonly plugins: ReadonlyMap<string, InMemoryConnectorDiscoveryPlugin>;

  constructor(
    initial: readonly Connection[] = [SEED_CONNECTION],
    catalogs: readonly DiscoveredCatalog[] = [SEED_DISCOVERED_CATALOG],
    plugins: ReadonlyMap<string, InMemoryConnectorDiscoveryPlugin> = new Map(),
  ) {
    this.items = [...initial];
    this.catalogs = new Map(catalogs.map((cat) => [cat.connectionId, cat]));
    this.plugins = plugins;
  }

  public async listConnections(
    tenantId: string,
    status?: string,
  ): Promise<Result<readonly Connection[], ApiProblem>> {
    return ok(
      this.items.filter(
        (conn) => conn.tenantId === tenantId && (!status || conn.status === status),
      ),
    );
  }

  public async getConnection(
    tenantId: string,
    connectionId: string,
  ): Promise<Result<Connection, ApiProblem>> {
    const found = this.items.find((c) => c.tenantId === tenantId && c.id === connectionId);
    return found ? ok(found) : err(notFoundProblem(`Connection ${connectionId} not found`));
  }

  public async checkConnection(
    tenantId: string,
    input: CheckConnectionInput,
  ): Promise<Result<ConnectionCheckResult, ApiProblem>> {
    const plugin = this.plugins.get(input.appId);
    if (plugin?.checkConnection) {
      return plugin.checkConnection(tenantId, input);
    }
    const hasSecret = Object.keys(input.rawCredentials).length > 0;
    return ok({
      success: hasSecret,
      status: hasSecret
        ? ConnectionHandshakeStatus.VERIFIED
        : ConnectionHandshakeStatus.AUTH_FAILED,
      message: hasSecret ? 'Handshake verified' : 'Missing credentials',
      errorCode: hasSecret ? null : 'MISSING_SECRET',
    });
  }

  private nextConnectionIndex = 1;

  public async createConnection(
    tenantId: string,
    input: CreateConnectionInput,
  ): Promise<Result<Connection, ApiProblem>> {
    const uniqueId = `conn_created_${Date.now()}_${this.nextConnectionIndex++}`;
    const created: Connection = {
      id: uniqueId,
      tenantId,
      appId: input.appId,
      name: input.name,
      authType: input.authType,
      publicConfig: input.publicConfig,
      status: ConnectionStatus.ACTIVE,
      connectionFingerprint: `fp_${input.appId}_${input.endpointForFingerprint ?? uniqueId}`,
      tokenExpiresAt: null,
      lastRefreshedAt: '2026-10-29T09:00:00Z',
      lastErrorCode: null,
      lastErrorMessage: null,
      createdAt: '2026-10-29T09:00:00Z',
      updatedAt: '2026-10-29T09:00:00Z',
      deactivatedAt: null,
    };
    this.items.push(created);
    return ok(created);
  }

  public async discoverCatalog(
    tenantId: string,
    connectionId: string,
    _signal?: AbortSignal,
  ): Promise<Result<DiscoveredCatalog, ApiProblem>> {
    const conn = this.items.find((c) => c.tenantId === tenantId && c.id === connectionId);
    if (!conn) {
      return err(notFoundProblem(`Connection ${connectionId} not found`));
    }
    const plugin = this.plugins.get(conn.appId);
    if (plugin) {
      const pluginRes = await plugin.discoverCatalog(tenantId, conn);
      if (pluginRes.ok) {
        this.catalogs.set(connectionId, pluginRes.value);
      }
      return pluginRes;
    }
    const catalog = this.catalogs.get(connectionId);
    if (catalog) {
      return ok(catalog);
    }
    const sampleNames =
      conn.appId === 'stripe'
        ? ['customers', 'invoices', 'charges']
        : conn.appId === 'salesforce'
          ? ['contacts', 'accounts', 'opportunities']
          : conn.appId === 'hubspot'
            ? ['contacts', 'companies', 'deals']
            : ['posts', 'users', 'comments'];
    const generated: DiscoveredCatalog = {
      connectionId,
      catalogHash: `hash_${connectionId}`,
      discoveredAt: '2026-11-05T12:00:00Z',
      streams: sampleNames.map((name) => ({
        name,
        primaryKey: ['id'],
        cursorField: 'updated_at',
        supportedSyncModes: [SyncRunKind.INCREMENTAL, SyncRunKind.FULL_REFRESH],
        fields: [{ name: 'id', dataType: 'string', nullable: false, description: 'Identifier' }],
      })),
    };
    this.catalogs.set(connectionId, generated);
    return ok(generated);
  }

  public async updateConnection(
    tenantId: string,
    connectionId: string,
    input: UpdateConnectionInput,
  ): Promise<Result<Connection, ApiProblem>> {
    const idx = this.items.findIndex((c) => c.tenantId === tenantId && c.id === connectionId);
    const existing = this.items[idx];
    if (idx < 0 || !existing) {
      return err(notFoundProblem(`Connection ${connectionId} not found`));
    }
    const updated: Connection = {
      ...existing,
      name: input.newName ?? existing.name,
      publicConfig: input.updatedPublicConfig
        ? { ...existing.publicConfig, ...input.updatedPublicConfig }
        : existing.publicConfig,
      updatedAt: '2026-10-29T09:10:00Z',
    };
    this.items[idx] = updated;
    return ok(updated);
  }

  public async relinkConnection(
    tenantId: string,
    connectionId: string,
    input: RelinkConnectionInput,
  ): Promise<Result<Connection, ApiProblem>> {
    const idx = this.items.findIndex((c) => c.tenantId === tenantId && c.id === connectionId);
    const existing = this.items[idx];
    if (idx < 0 || !existing) {
      return err(notFoundProblem(`Connection ${connectionId} not found`));
    }
    const updated: Connection = {
      ...existing,
      name: input.newName ?? existing.name,
      publicConfig: input.updatedPublicConfig
        ? { ...existing.publicConfig, ...input.updatedPublicConfig }
        : existing.publicConfig,
      status: ConnectionStatus.ACTIVE,
      updatedAt: '2026-10-29T09:10:00Z',
    };
    this.items[idx] = updated;
    return ok(updated);
  }

  public async deactivateConnection(
    tenantId: string,
    connectionId: string,
  ): Promise<Result<Connection, ApiProblem>> {
    const idx = this.items.findIndex((c) => c.tenantId === tenantId && c.id === connectionId);
    const existing = this.items[idx];
    if (idx < 0 || !existing) {
      return err(notFoundProblem(`Connection ${connectionId} not found`));
    }
    const updated: Connection = {
      ...existing,
      status: ConnectionStatus.DEACTIVATED,
      deactivatedAt: '2026-10-29T09:15:00Z',
    };
    this.items[idx] = updated;
    return ok(updated);
  }

  public async deleteConnection(
    tenantId: string,
    connectionId: string,
  ): Promise<Result<void, ApiProblem>> {
    const idx = this.items.findIndex((c) => c.tenantId === tenantId && c.id === connectionId);
    if (idx < 0) {
      return err(notFoundProblem(`Connection ${connectionId} not found`));
    }
    this.items.splice(idx, 1);
    return ok(undefined);
  }
}

export class InMemoryConnectionEntityRepository implements ConnectionEntityRepositoryPort {
  public readonly items: ConnectionEntity[];
  private readonly connections?: ConnectionRepositoryPort;
  private nextEntityIndex = 1;

  constructor(
    initial: readonly ConnectionEntity[] = [SEED_CONNECTION_ENTITY],
    connections?: ConnectionRepositoryPort,
  ) {
    this.items = [...initial];
    this.connections = connections;
  }

  public async listEntities(
    tenantId: string,
    connectionId: string,
  ): Promise<Result<readonly ConnectionEntity[], ApiProblem>> {
    if (this.connections) {
      const connRes = await this.connections.getConnection(tenantId, connectionId);
      if (!connRes.ok) {
        return err(connRes.error);
      }
    }
    return ok(
      this.items.filter(
        (entity) => entity.tenantId === tenantId && entity.connectionId === connectionId,
      ),
    );
  }

  public async addEntity(
    tenantId: string,
    connectionId: string,
    input: AddConnectionEntityInput,
  ): Promise<Result<ConnectionEntity, ApiProblem>> {
    if (this.connections) {
      const connRes = await this.connections.getConnection(tenantId, connectionId);
      if (!connRes.ok) {
        return err(connRes.error);
      }
    }
    const cleanStream = input.streamName.trim();
    if (!cleanStream) {
      return err(validationProblem('stream_name cannot be empty.'));
    }
    const syncFrom = input.syncFrom ?? EntitySyncFrom.ALL;
    const syncFromAt = syncFrom === EntitySyncFrom.CUSTOM ? (input.syncFromAt ?? null) : null;
    if (syncFrom === EntitySyncFrom.CUSTOM && !syncFromAt) {
      return err(validationProblem("sync_from_at is required when sync_from is 'custom'."));
    }

    const existingIdx = this.items.findIndex(
      (entity) =>
        entity.tenantId === tenantId &&
        entity.connectionId === connectionId &&
        entity.streamName === cleanStream,
    );
    const existing = this.items[existingIdx];
    let saved: ConnectionEntity;
    if (existingIdx >= 0 && existing) {
      saved = {
        ...existing,
        primaryKey:
          input.primaryKey && input.primaryKey.length > 0 ? input.primaryKey : existing.primaryKey,
        fields: input.fields && input.fields.length > 0 ? input.fields : existing.fields,
        cursorField: input.cursorField !== undefined ? input.cursorField : existing.cursorField,
        canonicalEntityType:
          input.canonicalEntityType !== undefined
            ? input.canonicalEntityType
            : existing.canonicalEntityType,
        syncMode: input.syncMode ?? existing.syncMode,
        updatedAt: '2026-11-12T10:00:00Z',
      };
      this.items[existingIdx] = saved;
    } else {
      const idx = this.nextEntityIndex++;
      saved = {
        entityId: `ip_cent_${String(idx).padStart(24, '0')}`,
        tenantId,
        connectionId,
        streamName: cleanStream,
        syncMode: input.syncMode ?? SyncRunKind.INCREMENTAL,
        schedule: input.schedule ?? EntitySyncSchedule.MANUAL,
        syncFrom,
        syncFromAt,
        isEnabled: input.isEnabled ?? true,
        primaryKey: input.primaryKey ?? [],
        fields: input.fields ?? [],
        cursorField: input.cursorField ?? null,
        cursorValue: null,
        canonicalEntityType: input.canonicalEntityType ?? null,
        recordsSyncedCount: 0,
        lastSyncedAt: null,
        createdAt: '2026-11-12T10:00:00Z',
        updatedAt: '2026-11-12T10:00:00Z',
      };
      this.items.push(saved);
    }

    return ok(saved);
  }

  public async updateEntity(
    tenantId: string,
    connectionId: string,
    streamName: string,
    input: UpdateConnectionEntityInput,
  ): Promise<Result<ConnectionEntity, ApiProblem>> {
    const idx = this.items.findIndex(
      (entity) =>
        entity.tenantId === tenantId &&
        entity.connectionId === connectionId &&
        entity.streamName === streamName,
    );
    const existing = this.items[idx];
    if (idx < 0 || !existing) {
      return err(notFoundProblem(`ConnectionEntity ${streamName} not found`));
    }
    const nextSyncFrom = input.syncFrom ?? existing.syncFrom;
    const nextSyncFromAt =
      nextSyncFrom === EntitySyncFrom.CUSTOM ? (input.syncFromAt ?? existing.syncFromAt) : null;
    if (nextSyncFrom === EntitySyncFrom.CUSTOM && !nextSyncFromAt) {
      return err(validationProblem("sync_from_at is required when sync_from is 'custom'."));
    }
    const updated: ConnectionEntity = {
      ...existing,
      syncMode: input.syncMode ?? existing.syncMode,
      schedule: input.schedule ?? existing.schedule,
      syncFrom: nextSyncFrom,
      syncFromAt: nextSyncFromAt,
      isEnabled: input.isEnabled ?? existing.isEnabled,
      updatedAt: '2026-11-12T10:05:00Z',
    };
    this.items[idx] = updated;
    return ok(updated);
  }

  public async removeEntity(
    tenantId: string,
    connectionId: string,
    streamName: string,
  ): Promise<Result<void, ApiProblem>> {
    const idx = this.items.findIndex(
      (entity) =>
        entity.tenantId === tenantId &&
        entity.connectionId === connectionId &&
        entity.streamName === streamName,
    );
    if (idx < 0) {
      return err(notFoundProblem(`ConnectionEntity ${streamName} not found`));
    }
    this.items.splice(idx, 1);
    return ok(undefined);
  }

  public async resetCheckpoint(
    tenantId: string,
    connectionId: string,
    streamName: string,
  ): Promise<Result<ConnectionEntity, ApiProblem>> {
    const idx = this.items.findIndex(
      (entity) =>
        entity.tenantId === tenantId &&
        entity.connectionId === connectionId &&
        entity.streamName === streamName,
    );
    const existing = this.items[idx];
    if (idx < 0 || !existing) {
      return err(notFoundProblem(`ConnectionEntity ${streamName} not found`));
    }
    const reset: ConnectionEntity = {
      ...existing,
      cursorValue: null,
      recordsSyncedCount: 0,
      lastSyncedAt: null,
      updatedAt: '2026-11-12T10:10:00Z',
    };
    this.items[idx] = reset;
    return ok(reset);
  }
}

export class InMemorySyncRunRepository implements SyncRunRepositoryPort {
  public readonly runs: SyncRun[];

  constructor(runs: readonly SyncRun[] = [SEED_SYNC_RUN]) {
    this.runs = [...runs];
  }

  public async listSyncRuns(
    tenantId: string,
    connectionId: string,
    limit = 50,
  ): Promise<Result<readonly SyncRun[], ApiProblem>> {
    return ok(
      this.runs
        .filter((r) => r.tenantId === tenantId && r.connectionId === connectionId)
        .slice(0, limit),
    );
  }

  public async getSyncRun(
    tenantId: string,
    connectionId: string,
    runId: string,
  ): Promise<Result<SyncRun, ApiProblem>> {
    const found = this.runs.find(
      (r) => r.tenantId === tenantId && r.connectionId === connectionId && r.runId === runId,
    );
    return found ? ok(found) : err(notFoundProblem(`SyncRun ${runId} not found`));
  }

  public async triggerSyncRun(
    tenantId: string,
    connectionId: string,
    input: TriggerSyncRunInput,
  ): Promise<Result<SyncRun, ApiProblem>> {
    const created: SyncRun = {
      runId: `sync_triggered_${this.runs.length + 1}`,
      tenantId,
      connectionId,
      streamName: input.streamName,
      kind: input.forcedKind ?? SyncRunKind.INCREMENTAL,
      generationId: this.runs.length + 1,
      status: SyncRunStatus.PENDING,
      startCheckpoint: null,
      endCheckpoint: null,
      pagesCount: 0,
      recordsCount: 0,
      bytesCount: 0,
      retryCount: 0,
      errorCode: null,
      errorMessage: null,
      traceId: `trc_sync_${this.runs.length + 1}`,
      startedAt: null,
      finishedAt: null,
      createdAt: '2026-10-29T09:20:00Z',
    };
    this.runs.unshift(created);
    return ok(created);
  }

  public async cancelSyncRun(
    tenantId: string,
    connectionId: string,
    runId: string,
    reason = 'Cancelled by user',
  ): Promise<Result<SyncRun, ApiProblem>> {
    const idx = this.runs.findIndex(
      (r) => r.tenantId === tenantId && r.connectionId === connectionId && r.runId === runId,
    );
    const existing = this.runs[idx];
    if (idx < 0 || !existing) {
      return err(notFoundProblem(`SyncRun ${runId} not found`));
    }
    const cancelled: SyncRun = {
      ...existing,
      status: SyncRunStatus.CANCELLED,
      errorMessage: reason,
      finishedAt: '2026-10-29T09:21:00Z',
    };
    this.runs[idx] = cancelled;
    return ok(cancelled);
  }
}

export class InMemoryGemRepository implements GemRepositoryPort {
  public readonly entries: GlobalEntityMapEntry[];

  constructor(entries: readonly GlobalEntityMapEntry[] = [...SEED_TRACE.entityMappings]) {
    this.entries = [...entries];
  }

  public async listGemEntries(
    tenantId: string,
    filter?: ListGemEntriesFilter,
  ): Promise<Result<readonly GlobalEntityMapEntry[], ApiProblem>> {
    const filtered = this.entries.filter(
      (item) =>
        item.tenantId === tenantId &&
        (!filter?.entityDomain || item.entityDomain === filter.entityDomain) &&
        (!filter?.sourceConnectionId || item.sourceConnectionId === filter.sourceConnectionId) &&
        (!filter?.destConnectionId || item.destConnectionId === filter.destConnectionId) &&
        (!filter?.matchStatus || (item.matchStatus ?? 'AUTO_MATCHED') === filter.matchStatus),
    );
    const offset = filter?.offset ?? 0;
    const limit = filter?.limit ?? 50;
    return ok(filtered.slice(offset, offset + limit));
  }

  public async reconcileGemCrosswalk(
    _tenantId: string,
    input: ReconcileGemCrosswalkInput,
  ): Promise<Result<ReconcileGemCrosswalkResult, ApiProblem>> {
    return ok({
      entityDomain: input.entityDomain,
      sourceConnectionId: input.sourceConnectionId,
      destConnectionId: input.destConnectionId,
      naturalKeyField: input.naturalKeyField,
      scannedSourceCount: this.entries.length,
      indexedDestCount: this.entries.filter((e) => Boolean(e.destEntityId)).length,
      autoMatchedCount: this.entries.filter((e) => Boolean(e.destEntityId)).length,
      unmatchedCount: this.entries.filter((e) => !e.destEntityId).length,
      alreadyConfirmedCount: this.entries.filter((e) => e.matchStatus === 'CONFIRMED').length,
    });
  }

  public async confirmGemMatch(
    tenantId: string,
    gemId: string,
    input: ConfirmGemMatchInput,
  ): Promise<Result<GlobalEntityMapEntry, ApiProblem>> {
    const idx = this.entries.findIndex((e) => e.id === gemId && e.tenantId === tenantId);
    if (idx < 0) {
      return err(notFoundProblem(`GEM entry '${gemId}' not found.`));
    }
    const existing = this.entries[idx];
    const updated: GlobalEntityMapEntry = {
      ...existing,
      destConnectionId: input.destConnectionId,
      destEntityId: input.destEntityId,
      matchStatus: 'CONFIRMED',
      updatedAt: new Date().toISOString(),
    };
    this.entries[idx] = updated;
    return ok(updated);
  }
}

export class InMemoryMappingSpecRepository implements MappingSpecRepositoryPort {
  public readonly specs: MappingSpec[];

  private nextSpecIndex = 1;

  constructor(specs: readonly MappingSpec[] = []) {
    this.specs = [...specs];
    this.nextSpecIndex = specs.length + 1;
  }

  public async saveMappingSpec(
    tenantId: string,
    input: SaveMappingSpecInput,
  ): Promise<Result<MappingSpec, ApiProblem>> {
    const existingIdx = input.mappingSpecId
      ? this.specs.findIndex((s) => s.id === input.mappingSpecId && s.tenantId === tenantId)
      : -1;

    const id = input.mappingSpecId ?? `ip_fmap_${this.nextSpecIndex++}`;
    const spec: MappingSpec = {
      id,
      tenantId,
      name: input.name,
      description: input.description ?? '',
      sourceType: input.sourceType,
      targetConnectionId: input.targetConnectionId,
      targetEntityName: input.targetEntityName,
      rules: input.rules,
      isActive: input.isActive ?? true,
    };

    if (existingIdx >= 0) {
      this.specs[existingIdx] = spec;
    } else {
      this.specs.push(spec);
    }
    return ok(spec);
  }

  public async getMappingSpec(
    tenantId: string,
    mappingSpecId: string,
  ): Promise<Result<MappingSpec, ApiProblem>> {
    const spec = this.specs.find((s) => s.id === mappingSpecId && s.tenantId === tenantId);
    if (!spec) {
      return err(notFoundProblem(`MappingSpec '${mappingSpecId}' not found.`));
    }
    return ok(spec);
  }

  public async listMappingSpecs(
    tenantId: string,
    filter?: ListMappingSpecsFilter,
  ): Promise<Result<readonly MappingSpec[], ApiProblem>> {
    return ok(
      this.specs.filter(
        (s) =>
          s.tenantId === tenantId &&
          (!filter?.sourceType || s.sourceType === filter.sourceType) &&
          (!filter?.targetConnectionId || s.targetConnectionId === filter.targetConnectionId),
      ),
    );
  }

  public async deleteMappingSpec(
    tenantId: string,
    mappingSpecId: string,
  ): Promise<Result<void, ApiProblem>> {
    const idx = this.specs.findIndex((s) => s.id === mappingSpecId && s.tenantId === tenantId);
    if (idx === -1) {
      return err(notFoundProblem(`MappingSpec '${mappingSpecId}' not found.`));
    }
    this.specs.splice(idx, 1);
    return ok(undefined);
  }

  public async previewMappingSpec(
    _tenantId: string,
    input: PreviewMappingSpecInput,
  ): Promise<Result<PreviewMappingSpecResult, ApiProblem>> {
    const projected: Record<string, unknown> = {};
    const unresolved: { targetField: string; entityDomain: string; sourceValue: string }[] = [];
    for (const rule of input.rules) {
      if (rule.ruleType === MappingSpecRuleType.IGNORE) continue;
      if (rule.ruleType === MappingSpecRuleType.CONSTANT) {
        projected[rule.targetField] = rule.constantValue ?? null;
        continue;
      }
      const key = rule.sourceField || rule.targetField;
      const raw = input.samplePayload[key];
      if (rule.ruleType === MappingSpecRuleType.GEM_LOOKUP) {
        const domain = rule.gemEntityDomain ?? '';
        const src = raw === undefined || raw === null ? '' : String(raw);
        const override =
          input.gemSampleOverrides?.[`${domain}:${src}`] ?? input.gemSampleOverrides?.[src];
        if (override) {
          projected[rule.targetField] = override;
        } else if (src) {
          unresolved.push({
            targetField: rule.targetField,
            entityDomain: domain,
            sourceValue: src,
          });
        }
        continue;
      }
      projected[rule.targetField] = raw ?? null;
    }
    return ok({ projectedPayload: projected, unresolvedGemFields: unresolved });
  }
}

export class InMemoryStitchRepository implements StitchRepositoryPort {
  public readonly blueprints: BlueprintSummary[];
  public readonly hubEntities: TenantHubEntity[];
  public readonly stitches: Stitch[];
  public readonly runs: StitchRun[];

  constructor(
    blueprints: readonly BlueprintSummary[] = SEED_BLUEPRINTS,
    stitches: readonly Stitch[] = [SEED_STITCH],
    runs: readonly StitchRun[] = [SEED_STITCH_RUN],
    hubEntities: readonly TenantHubEntity[] = SEED_TENANT_HUB_ENTITIES,
  ) {
    this.blueprints = [...blueprints];
    this.hubEntities = [...hubEntities];
    this.stitches = [...stitches];
    this.runs = [...runs];
  }

  public async listBlueprints(
    _tenantId: string,
    filter?: ListBlueprintsFilter,
  ): Promise<Result<readonly BlueprintSummary[], ApiProblem>> {
    const searchLower = filter?.search?.trim().toLowerCase();
    const matched = this.blueprints.filter((bp) => {
      if (filter?.category && bp.category.toLowerCase() !== filter.category.toLowerCase()) {
        return false;
      }
      if (filter?.processingLane && bp.processingLane !== filter.processingLane) {
        return false;
      }
      if (searchLower) {
        const hay =
          `${bp.name} ${bp.description} ${bp.category} ${bp.tags.join(' ')}`.toLowerCase();
        if (!hay.includes(searchLower)) {
          return false;
        }
      }
      return true;
    });
    return ok(matched);
  }

  public async getBlueprint(
    _tenantId: string,
    blueprintId: string,
  ): Promise<Result<BlueprintSummary, ApiProblem>> {
    const found = this.blueprints.find((bp) => bp.id === blueprintId);
    return found ? ok(found) : err(notFoundProblem(`Blueprint '${blueprintId}' not found.`));
  }

  public async listTenantHubEntities(
    _tenantId: string,
    filter?: ListTenantHubEntitiesFilter,
  ): Promise<Result<readonly TenantHubEntity[], ApiProblem>> {
    const matched = this.hubEntities.filter((ent) => {
      if (filter?.connectionId && ent.connectionId !== filter.connectionId) {
        return false;
      }
      if (filter?.enabledOnly && !ent.isEnabled) {
        return false;
      }
      return true;
    });
    return ok(matched);
  }

  public async listStitches(
    tenantId: string,
    filter?: ListStitchesFilter,
  ): Promise<Result<readonly Stitch[], ApiProblem>> {
    const matched = this.stitches.filter((s) => {
      if (s.tenantId !== tenantId) {
        return false;
      }
      if (filter?.blueprintId && s.blueprintId !== filter.blueprintId) {
        return false;
      }
      if (filter?.status && s.status !== filter.status) {
        return false;
      }
      if (filter?.connectionId) {
        const bound = Object.values(s.bindings).some((ids) => ids.includes(filter.connectionId!));
        if (!bound) {
          return false;
        }
      }
      return true;
    });
    return ok(matched);
  }

  public async getStitch(tenantId: string, stitchId: string): Promise<Result<Stitch, ApiProblem>> {
    const found = this.stitches.find((s) => s.id === stitchId && s.tenantId === tenantId);
    return found ? ok(found) : err(notFoundProblem(`Stitch '${stitchId}' not found.`));
  }

  private nextStitchIndex = 1;

  public async registerStitch(
    tenantId: string,
    input: RegisterStitchInput,
  ): Promise<Result<Stitch, ApiProblem>> {
    const blueprint = this.blueprints.find((bp) => bp.id === input.blueprintId);
    if (!blueprint) {
      return err(notFoundProblem(`Blueprint '${input.blueprintId}' not found.`));
    }
    const sourceEntity = input.sourceConnectionEntityId
      ? this.hubEntities.find((e) => e.entityId === input.sourceConnectionEntityId)
      : undefined;
    const status = input.status ?? StitchStatus.ACTIVE;
    const canonicalEventType =
      sourceEntity?.eventType ?? blueprint.eventRoutes[0]?.canonicalEventType ?? '';
    const created: Stitch = {
      id: `stc_reg_${this.nextStitchIndex++}`,
      tenantId,
      blueprintId: blueprint.id,
      blueprintVersion: blueprint.version,
      canonicalEventType,
      status,
      isActive: status === StitchStatus.ACTIVE,
      name: input.name ?? '',
      description: input.description ?? '',
      bindings: input.bindings,
      sourceConnectionEntityId: input.sourceConnectionEntityId ?? null,
      sourceCanonicalType: sourceEntity?.canonicalEntityType ?? null,
      mappingSpecId: input.mappingSpecId ?? null,
      condition: input.condition ?? null,
      config: input.config ?? {},
      idempotencyKeyField: blueprint.eventRoutes[0]?.idempotencyKeyField ?? 'id',
      concurrencyKeyField: blueprint.eventRoutes[0]?.concurrencyKeyField || null,
    };
    this.stitches.push(created);
    return ok(created);
  }

  public async updateStitch(
    tenantId: string,
    stitchId: string,
    input: UpdateStitchInput,
  ): Promise<Result<Stitch, ApiProblem>> {
    const idx = this.stitches.findIndex((s) => s.id === stitchId && s.tenantId === tenantId);
    if (idx === -1) {
      return err(notFoundProblem(`Stitch '${stitchId}' not found.`));
    }
    const current = this.stitches[idx];
    const nextStatus = input.status ?? current.status;
    const nextSourceEntityId =
      input.sourceConnectionEntityId !== undefined
        ? input.sourceConnectionEntityId
        : current.sourceConnectionEntityId;
    const sourceEntity = nextSourceEntityId
      ? this.hubEntities.find((e) => e.entityId === nextSourceEntityId)
      : undefined;
    const updated: Stitch = {
      ...current,
      name: input.name !== undefined ? input.name : current.name,
      description: input.description !== undefined ? input.description : current.description,
      bindings: input.bindings !== undefined ? input.bindings : current.bindings,
      sourceConnectionEntityId: nextSourceEntityId,
      sourceCanonicalType:
        input.sourceConnectionEntityId !== undefined
          ? (sourceEntity?.canonicalEntityType ?? null)
          : current.sourceCanonicalType,
      canonicalEventType:
        input.sourceConnectionEntityId !== undefined && sourceEntity
          ? sourceEntity.eventType
          : current.canonicalEventType,
      mappingSpecId:
        input.mappingSpecId !== undefined ? input.mappingSpecId : current.mappingSpecId,
      condition: input.condition !== undefined ? input.condition : current.condition,
      config: input.config !== undefined ? input.config : current.config,
      status: nextStatus,
      isActive: nextStatus === StitchStatus.ACTIVE,
    };
    this.stitches[idx] = updated;
    return ok(updated);
  }

  public async deleteStitch(tenantId: string, stitchId: string): Promise<Result<void, ApiProblem>> {
    const idx = this.stitches.findIndex((s) => s.id === stitchId && s.tenantId === tenantId);
    if (idx === -1) {
      return err(notFoundProblem(`Stitch '${stitchId}' not found.`));
    }
    this.stitches.splice(idx, 1);
    return ok(undefined);
  }

  public async dispatchEvent(
    tenantId: string,
    input: TriggerStitchEventInput,
  ): Promise<Result<TriggerStitchEventResult, ApiProblem>> {
    const targetStitch = input.stitchId
      ? this.stitches.find((s) => s.id === input.stitchId && s.tenantId === tenantId)
      : this.stitches.find(
          (s) =>
            s.tenantId === tenantId &&
            s.canonicalEventType === input.canonicalEventType &&
            s.isActive,
        );
    const runId = `run_dispatched_${this.runs.length + 1}`;
    this.runs.unshift({
      runId,
      tenantId,
      workflowId: targetStitch?.blueprintId ?? SEED_BLUEPRINT.id,
      workflowVersion: targetStitch?.blueprintVersion ?? 1,
      stitchId: targetStitch?.id ?? input.stitchId ?? null,
      status: StitchRunStatus.RUNNING,
      priority: 'NORMAL',
      concurrencyKey: input.correlationId ?? null,
      idempotencyKey: input.eventId ?? `idem_${runId}`,
      traceId: input.traceId ?? `trc_${runId}`,
      correlationId: input.correlationId ?? null,
      failureCode: null,
      failureDetail: null,
      createdAt: '2026-10-29T09:30:00Z',
      startedAt: '2026-10-29T09:30:00Z',
      finishedAt: null,
      steps: [],
    });
    return ok({
      startedRunIds: [runId],
      deduplicatedRunIds: [],
      signalledStepIds: [],
    });
  }

  public async listRuns(
    tenantId: string,
    filter?: ListStitchRunsFilter,
  ): Promise<Result<readonly StitchRun[], ApiProblem>> {
    const limit = filter?.limit ?? 50;
    const matched = this.runs.filter(
      (r) =>
        r.tenantId === tenantId &&
        (!filter?.workflowId || r.workflowId === filter.workflowId) &&
        (!filter?.stitchId || r.stitchId === filter.stitchId) &&
        (!filter?.status || r.status === filter.status) &&
        (!filter?.traceId || r.traceId === filter.traceId),
    );
    return ok(matched.slice(0, limit));
  }

  public async getRun(tenantId: string, runId: string): Promise<Result<StitchRun, ApiProblem>> {
    const found = this.runs.find((r) => r.tenantId === tenantId && r.runId === runId);
    return found ? ok(found) : err(notFoundProblem(`StitchRun ${runId} not found`));
  }
}

export class InMemoryTraceRepository implements TraceRepositoryPort {
  public readonly traces: Map<string, IpTrace>;
  public readonly lineageItems: IpTraceLineageItem[];

  constructor(
    traces: readonly IpTrace[] = [SEED_TRACE],
    lineageItems: readonly IpTraceLineageItem[] = SEED_TRACE_LINEAGE,
  ) {
    this.traces = new Map(traces.map((t) => [t.traceId, t]));
    this.lineageItems = [...lineageItems];
  }

  public async listRecentTraces(
    _tenantId: string,
    filter?: ListRecentTracesFilter,
  ): Promise<Result<readonly IpTraceLineageItem[], ApiProblem>> {
    const limit = filter?.limit ?? 50;
    const filtered = this.lineageItems.filter(
      (item) =>
        (!filter?.status || item.status === filter.status) &&
        (filter?.minReplayCount === undefined || item.replayCount >= filter.minReplayCount),
    );
    return ok(filtered.slice(0, limit));
  }

  public async searchByCorrelation(
    _tenantId: string,
    correlationId: string,
    limit = 50,
  ): Promise<Result<readonly IpTraceLineageItem[], ApiProblem>> {
    return ok(
      this.lineageItems.filter((item) => item.correlationId === correlationId).slice(0, limit),
    );
  }

  public async getTrace(tenantId: string, traceId: string): Promise<Result<IpTrace, ApiProblem>> {
    const found = this.traces.get(traceId);
    return found && found.tenantId === tenantId
      ? ok(found)
      : err(notFoundProblem(`Trace ${traceId} not found`));
  }

  public async getTraceLineage(
    _tenantId: string,
    traceId: string,
  ): Promise<Result<readonly IpTraceLineageItem[], ApiProblem>> {
    return ok(
      this.lineageItems.filter(
        (item) => item.traceId === traceId || item.originalTraceId === traceId,
      ),
    );
  }

  public async replayTransaction(
    tenantId: string,
    traceId: string,
    stage: ReplayStageValue,
  ): Promise<Result<ReplayTransactionResult, ApiProblem>> {
    const existing = this.traces.get(traceId);
    if (!existing || existing.tenantId !== tenantId) {
      return err(notFoundProblem(`Trace ${traceId} not found`));
    }
    const newTraceId = `trc_replay_${this.lineageItems.length + 1}`;
    const replayCount = existing.replayCount + 1;
    const originalTraceId = existing.originalTraceId;
    this.lineageItems.push({
      traceId: newTraceId,
      correlationId: existing.correlationId,
      status: TraceStatus.INGESTED,
      primaryLayer: PipelineLayer.L5_DELIVER,
      createdAt: '2026-10-29T09:40:00Z',
      replayCount,
      parentTraceId: traceId,
      originalTraceId,
    });
    return ok({
      status: ReplayDispatchStatus.QUEUED,
      originalTraceId,
      parentTraceId: traceId,
      newTraceId,
      stage,
      replayCount,
      correlationId: existing.correlationId,
    });
  }

  public lastModifyAndReplayRequest: {
    readonly traceId: string;
    readonly stage: ReplayStageValue;
    readonly modifiedPayload: JsonRecord;
    readonly targetRecordId?: string;
  } | null = null;

  public async modifyAndReplayTransaction(
    tenantId: string,
    traceId: string,
    stage: ReplayStageValue,
    modifiedPayload: JsonRecord,
    targetRecordId?: string,
  ): Promise<Result<ReplayTransactionResult, ApiProblem>> {
    this.lastModifyAndReplayRequest = {
      traceId,
      stage,
      modifiedPayload,
      targetRecordId,
    };
    return this.replayTransaction(tenantId, traceId, stage);
  }

  public async bulkReplayTransactions(
    tenantId: string,
    traceIds: readonly string[],
    stage: ReplayStageValue,
  ): Promise<Result<BulkReplayResult, ApiProblem>> {
    const succeededTraceIds: string[] = [];
    const newTraceIds: string[] = [];
    const failedItems: {
      readonly traceId: string;
      readonly errorCode: string;
      readonly message: string;
    }[] = [];
    for (const id of traceIds) {
      const res = await this.replayTransaction(tenantId, id, stage);
      if (res.ok) {
        succeededTraceIds.push(id);
        newTraceIds.push(res.value.newTraceId);
      } else {
        failedItems.push({
          traceId: id,
          errorCode: res.error.code,
          message: res.error.message,
        });
      }
    }
    return ok({
      status:
        failedItems.length === 0 ? ReplayDispatchStatus.COMPLETED : ReplayDispatchStatus.PARTIAL,
      stage,
      replayedCount: newTraceIds.length,
      succeededTraceIds,
      newTraceIds,
      failedItems,
    });
  }
}

export class InMemoryRecordRepository implements RecordRepositoryPort {
  public normalizedRecords: NormalizedRecord[] = [];
  public gemRecords: GlobalEntityMapEntry[] = [];
  public replicaRecords: ReplicaRecord[] = [];
  public inboundRecords: InboundRecord[] = [];
  public outboundRecords: OutboundRecord[] = [];

  public async getNormalizedRecord(
    tenantId: string,
    recordId: string,
    canonicalType?: string,
  ): Promise<Result<NormalizedRecord, ApiProblem>> {
    const found = this.normalizedRecords.find(
      (r) =>
        r.tenantId === tenantId &&
        r.id === recordId &&
        (!canonicalType || r.canonicalType === canonicalType),
    );
    return found ? ok(found) : err(notFoundProblem(`Normalized record ${recordId} not found`));
  }

  public async getReplicaRecord(
    tenantId: string,
    recordId: string,
  ): Promise<Result<ReplicaRecord, ApiProblem>> {
    const found = this.replicaRecords.find((r) => r.tenantId === tenantId && r.id === recordId);
    return found ? ok(found) : err(notFoundProblem(`Replica record ${recordId} not found`));
  }

  public async listNormalizedRecords(
    tenantId: string,
    filter?: ListNormalizedRecordsFilter,
  ): Promise<Result<readonly NormalizedRecord[], ApiProblem>> {
    let res = this.normalizedRecords.filter((r) => r.tenantId === tenantId);
    if (filter?.connectionId) {
      res = res.filter((r) => r.connectionId === filter.connectionId);
    }
    if (filter?.canonicalType) {
      res = res.filter((r) => r.canonicalType === filter.canonicalType);
    }
    if (filter?.traceId) {
      res = res.filter((r) => r.traceId === filter.traceId);
    }
    const offset = filter?.offset ?? 0;
    const limit = filter?.limit ?? 50;
    return ok(res.slice(offset, offset + limit));
  }

  public async listGemRecords(
    tenantId: string,
    filter?: ListGemRecordsFilter,
  ): Promise<Result<readonly GlobalEntityMapEntry[], ApiProblem>> {
    let res = this.gemRecords.filter((r) => r.tenantId === tenantId);
    if (filter?.sourceConnectionId) {
      res = res.filter((r) => r.sourceConnectionId === filter.sourceConnectionId);
    }
    if (filter?.entityDomain) {
      res = res.filter((r) => r.entityDomain === filter.entityDomain);
    }
    const offset = filter?.offset ?? 0;
    const limit = filter?.limit ?? 50;
    return ok(res.slice(offset, offset + limit));
  }

  public async listReplicaRecords(
    tenantId: string,
    filter?: ListReplicaRecordsFilter,
  ): Promise<Result<readonly ReplicaRecord[], ApiProblem>> {
    let res = this.replicaRecords.filter((r) => r.tenantId === tenantId);
    if (filter?.connectionId) {
      res = res.filter((r) => r.connectionId === filter.connectionId);
    }
    if (filter?.stream) {
      res = res.filter((r) => r.stream === filter.stream);
    }
    const offset = filter?.offset ?? 0;
    const limit = filter?.limit ?? 50;
    return ok(res.slice(offset, offset + limit));
  }

  public async listInboundRecords(
    tenantId: string,
    filter?: ListInboundRecordsFilter,
  ): Promise<Result<readonly InboundRecord[], ApiProblem>> {
    let res = this.inboundRecords.filter((r) => r.tenantId === tenantId);
    if (filter?.connectionId) {
      res = res.filter((r) => r.connectionId === filter.connectionId);
    }
    if (filter?.streamName) {
      res = res.filter((r) => r.streamName === filter.streamName);
    }
    const offset = filter?.offset ?? 0;
    const limit = filter?.limit ?? 50;
    const page = res.slice(offset, offset + limit);
    if (!filter?.hydratePayloads) {
      return ok(page.map((r) => (r.requestS3Key ? { ...r, requestBody: null } : r)));
    }
    return ok(page);
  }

  public async listOutboundRecords(
    tenantId: string,
    filter?: ListOutboundRecordsFilter,
  ): Promise<Result<readonly OutboundRecord[], ApiProblem>> {
    let res = this.outboundRecords.filter((r) => r.tenantId === tenantId);
    if (filter?.connectionId) {
      res = res.filter((r) => r.connectionId === filter.connectionId);
    }
    if (filter?.appId) {
      res = res.filter((r) => r.appId === filter.appId);
    }
    if (filter?.streamName) {
      res = res.filter((r) => r.streamName === filter.streamName);
    }
    if (filter?.status) {
      res = res.filter((r) => r.status === filter.status);
    }
    const offset = filter?.offset ?? 0;
    const limit = filter?.limit ?? 50;
    const page = res.slice(offset, offset + limit);
    if (!filter?.hydratePayloads) {
      return ok(page.map((r) => (r.requestS3Key ? { ...r, requestBody: null } : r)));
    }
    return ok(page);
  }
}

export class InMemoryIntervalRepository implements IntervalRepositoryPort {
  public overview: BatchReconciliationOverview;
  public completeness: IntervalWindowCompleteness[];
  public touRollups: DailyTouRollup[];
  public lineageTrace: IntervalLineageTrace;

  constructor(
    overview: BatchReconciliationOverview = SEED_RECONCILIATION_OVERVIEW,
    completeness: readonly IntervalWindowCompleteness[] = SEED_INTERVAL_COMPLETENESS,
    touRollups: readonly DailyTouRollup[] = SEED_DAILY_TOU_ROLLUPS,
    lineageTrace: IntervalLineageTrace = SEED_INTERVAL_LINEAGE_TRACE,
  ) {
    this.overview = overview;
    this.completeness = [...completeness];
    this.touRollups = [...touRollups];
    this.lineageTrace = lineageTrace;
  }

  public async getReconciliationOverview(
    tenantId: string,
    params?: GetReconciliationParams,
  ): Promise<Result<BatchReconciliationOverview, ApiProblem>> {
    if (tenantId !== this.overview.tenantId) {
      return ok({
        tenantId,
        connectionId: params?.connectionId ?? null,
        totalBatches: 0,
        completedBatches: 0,
        inFlightBatches: 0,
        failedBatches: 0,
        rawIngestedTotal: 0,
        duplicatesDroppedTotal: 0,
        validCanonicalTotal: 0,
        quarantinedHeldTotal: 0,
        inFlightReadingsTotal: 0,
        isZeroLossBalanced: true,
        recentBatches: [],
      });
    }

    const matchingBatches = params?.connectionId
      ? this.overview.recentBatches.filter((b) => b.connectionId === params.connectionId)
      : this.overview.recentBatches;

    const rawIngested = matchingBatches.reduce((sum, b) => sum + b.rawIngestedCount, 0);
    const duplicatesDropped = matchingBatches.reduce((sum, b) => sum + b.duplicatesDroppedCount, 0);
    const validCanonical = matchingBatches.reduce((sum, b) => sum + b.validCanonicalCount, 0);
    const quarantinedHeld = matchingBatches.reduce((sum, b) => sum + b.quarantinedHeldCount, 0);
    const totalBatches = matchingBatches.length;
    const completedBatches = matchingBatches.filter((b) => b.status === 'COMPLETED').length;
    const failedBatches = matchingBatches.filter((b) => b.status === 'FAILED').length;
    const inFlightBatches = totalBatches - completedBatches - failedBatches;
    const isZeroLossBalanced = rawIngested === validCanonical + duplicatesDropped + quarantinedHeld;

    return ok({
      tenantId,
      connectionId: params?.connectionId ?? this.overview.connectionId,
      totalBatches,
      completedBatches,
      inFlightBatches,
      failedBatches,
      rawIngestedTotal: rawIngested,
      duplicatesDroppedTotal: duplicatesDropped,
      validCanonicalTotal: validCanonical,
      quarantinedHeldTotal: quarantinedHeld,
      inFlightReadingsTotal: 0,
      isZeroLossBalanced,
      recentBatches: matchingBatches.slice(0, params?.recentLimit ?? 20),
    });
  }

  public async getDailyCompleteness(
    tenantId: string,
    params: GetCompletenessParams,
  ): Promise<Result<readonly IntervalWindowCompleteness[], ApiProblem>> {
    return ok(
      this.completeness.filter(
        (c) =>
          c.tenantId === tenantId &&
          c.connectionId === params.connectionId &&
          c.serviceDate === params.serviceDate &&
          (!params.streamName || c.streamName === params.streamName),
      ),
    );
  }

  public async getDailyTouRollups(
    tenantId: string,
    params: GetDailyTouRollupsParams,
  ): Promise<Result<readonly DailyTouRollup[], ApiProblem>> {
    return ok(
      this.touRollups.filter(
        (r) =>
          r.tenantId === tenantId &&
          r.serviceDate === params.serviceDate &&
          (!params.connectionId || r.connectionId === params.connectionId) &&
          (!params.feederId || r.feederId === params.feederId) &&
          (!params.sourceDeviceId || r.sourceDeviceId === params.sourceDeviceId),
      ),
    );
  }

  public async traceDeviceIntervals(
    tenantId: string,
    sourceDeviceId: string,
    serviceDate: string,
  ): Promise<Result<IntervalLineageTrace, ApiProblem>> {
    if (
      this.lineageTrace.tenantId === tenantId &&
      this.lineageTrace.sourceDeviceId === sourceDeviceId &&
      this.lineageTrace.serviceDate === serviceDate
    ) {
      return ok(this.lineageTrace);
    }
    return err(notFoundProblem(`Interval lineage for ${sourceDeviceId} not found`));
  }

  public async recordSettlementReceipt(
    tenantId: string,
    batchId: string,
    deliveryReceiptId: string,
  ): Promise<Result<BatchManifestSummary, ApiProblem>> {
    if (this.overview.tenantId !== tenantId) {
      return err(notFoundProblem(`Batch ${batchId} not found in tenant ${tenantId}`));
    }
    const existing = this.overview.recentBatches.find((b) => b.batchId === batchId);
    if (!existing) {
      return err(notFoundProblem(`Batch manifest ${batchId} not found`));
    }
    const updated: BatchManifestSummary = {
      ...existing,
      deliveryReceiptId,
    };
    this.overview = {
      ...this.overview,
      recentBatches: this.overview.recentBatches.map((b) => (b.batchId === batchId ? updated : b)),
    };
    this.touRollups = this.touRollups.map((r) =>
      r.latestBatchId === batchId && r.tenantId === tenantId ? { ...r, deliveryReceiptId } : r,
    );
    if (this.lineageTrace.tenantId === tenantId) {
      this.lineageTrace = {
        ...this.lineageTrace,
        intervals: this.lineageTrace.intervals.map((pt) =>
          pt.sourceBatchId === batchId ? { ...pt, deliveryReceiptId } : pt,
        ),
      };
    }
    return ok(updated);
  }
}

export class InMemoryNavigationFake implements IpNavigationPort {
  public readonly visited: string[] = [];

  public readonly toOverview = (): void => {
    this.visited.push('/tenant/ip');
  };

  public readonly toTraces = (queryOrParams?: string | IpTracesSearchParams): void => {
    if (!queryOrParams) {
      this.visited.push('/tenant/ip/traces');
      return;
    }
    if (typeof queryOrParams === 'string') {
      this.visited.push(`/tenant/ip/traces?q=${queryOrParams}`);
      return;
    }
    const query = new URLSearchParams();
    if (queryOrParams.q) query.set('q', queryOrParams.q);
    if (queryOrParams.status) query.set('status', queryOrParams.status);
    if (queryOrParams.replayedOnly !== undefined) {
      query.set('replayedOnly', String(queryOrParams.replayedOnly));
    }
    const qs = query.toString();
    this.visited.push(qs ? `/tenant/ip/traces?${qs}` : '/tenant/ip/traces');
  };

  public readonly toTraceDetail = (traceId: string, params?: IpTraceDetailSearchParams): void => {
    this.visited.push(this.getTraceHref(traceId, params));
  };

  public readonly toConnections = (): void => {
    this.visited.push('/tenant/ip/connections');
  };

  public readonly toCreateConnection = (appId?: string): void => {
    this.visited.push(
      appId ? `/tenant/ip/connections/new?appId=${appId}` : '/tenant/ip/connections/new',
    );
  };

  public readonly toConnectionDetail = (
    connectionId: string,
    tab?: 'connection' | 'entities',
  ): void => {
    this.visited.push(
      tab && tab !== 'connection'
        ? `/tenant/ip/connections/${connectionId}?tab=${tab}`
        : `/tenant/ip/connections/${connectionId}`,
    );
  };

  public readonly toConnectionEntityDetail = (
    connectionId: string,
    streamName: string,
    tab?: IpConnectionEntityDetailTab,
  ): void => {
    this.visited.push(this.getConnectionEntityHref(connectionId, streamName, tab));
  };

  public readonly getConnectionEntityHref = (
    connectionId: string,
    streamName: string,
    tab?: IpConnectionEntityDetailTab,
  ): string => {
    const encoded = encodeURIComponent(streamName);
    return tab && tab !== 'data'
      ? `/tenant/ip/connections/${encodeURIComponent(connectionId)}/entities/${encoded}?tab=${tab}`
      : `/tenant/ip/connections/${encodeURIComponent(connectionId)}/entities/${encoded}`;
  };

  public readonly toRecordDetail = (
    recordId: string,
    params?: IpEntityRecordSearchParams,
  ): void => {
    this.visited.push(this.getRecordDetailHref(recordId, params));
  };

  public readonly getRecordDetailHref = (
    recordId: string,
    params?: IpEntityRecordSearchParams,
  ): string => {
    const query = new URLSearchParams();
    if (params?.tab && params.tab !== 'data') query.set('tab', params.tab);
    if (params?.stage) query.set('stage', params.stage);
    if (params?.connectionId) query.set('connectionId', params.connectionId);
    if (params?.stream) query.set('stream', params.stream);
    if (params?.canonicalType) query.set('canonicalType', params.canonicalType);
    if (params?.traceId) query.set('traceId', params.traceId);
    if (params?.from) query.set('from', params.from);
    if (params?.entity) query.set('entity', params.entity);
    if (params?.stitchId) query.set('stitchId', params.stitchId);
    const qs = query.toString();
    const base = `/tenant/ip/records/${encodeURIComponent(recordId)}`;
    return qs ? `${base}?${qs}` : base;
  };

  public readonly toStitches = (): void => {
    this.visited.push('/tenant/ip/stitches');
  };

  public readonly toCreateStitch = (): void => {
    this.visited.push('/tenant/ip/stitches/new');
  };

  public readonly toEditStitch = (stitchId: string): void => {
    this.visited.push(`/tenant/ip/stitches/${stitchId}/edit`);
  };

  public readonly toStitchDetail = (stitchId: string, search?: StitchDetailNavParams): void => {
    this.visited.push(this.getStitchDetailHref(stitchId, search));
  };

  public readonly getStitchDetailHref = (
    stitchId: string,
    search?: StitchDetailNavParams,
  ): string => {
    const query = new URLSearchParams();
    if (search?.traceId) query.set('traceId', search.traceId);
    if (search?.runId) query.set('runId', search.runId);
    if (search?.tab) query.set('tab', search.tab);
    const qs = query.toString();
    return qs
      ? `/tenant/ip/stitches/${encodeURIComponent(stitchId)}?${qs}`
      : `/tenant/ip/stitches/${encodeURIComponent(stitchId)}`;
  };

  public readonly toStitchRun = (runId: string): void => {
    this.visited.push(`/tenant/ip/stitches/runs/${runId}`);
  };

  public readonly toDataExplorer = (
    connectionIdOrParams?: string | IpDataExplorerSearchParams,
  ): void => {
    const query = new URLSearchParams();
    if (typeof connectionIdOrParams === 'string') {
      if (connectionIdOrParams) query.set('connectionId', connectionIdOrParams);
    } else if (connectionIdOrParams) {
      if (connectionIdOrParams.connectionId) {
        query.set('connectionId', connectionIdOrParams.connectionId);
      }
      if (connectionIdOrParams.entity) query.set('entity', connectionIdOrParams.entity);
      if (connectionIdOrParams.tab) query.set('tab', connectionIdOrParams.tab);
    }
    const qs = query.toString();
    this.visited.push(qs ? `/tenant/ip/data-explorer?${qs}` : '/tenant/ip/data-explorer');
  };

  public readonly toIntervals = (connectionId?: string): void => {
    this.visited.push(
      connectionId ? `/tenant/ip/intervals?connectionId=${connectionId}` : '/tenant/ip/intervals',
    );
  };

  public readonly toStitchMapper = (params?: StitchMapperParams): void => {
    const query = new URLSearchParams();
    if (params?.sourceConnectionId) query.set('sourceConnectionId', params.sourceConnectionId);
    if (params?.streamName) query.set('stream', params.streamName);
    if (params?.targetConnectionId) query.set('targetConnectionId', params.targetConnectionId);
    if (params?.targetTopic) query.set('targetTopic', params.targetTopic);
    const qs = query.toString();
    this.visited.push(qs ? `/tenant/ip/stitches/mapper?${qs}` : '/tenant/ip/stitches/mapper');
  };

  public readonly getTraceHref = (traceId: string, params?: IpTraceDetailSearchParams): string => {
    const query = new URLSearchParams();
    if (params?.tab && params.tab !== 'records') query.set('tab', params.tab);
    if (params?.stage) query.set('stage', params.stage);
    if (params?.from) query.set('from', params.from);
    if (params?.connectionId) query.set('connectionId', params.connectionId);
    if (params?.stream) query.set('stream', params.stream);
    const qs = query.toString();
    const base = `/tenant/ip/traces/${encodeURIComponent(traceId)}`;
    return qs ? `${base}?${qs}` : base;
  };

  public readonly getStitchRunHref = (runId: string): string =>
    `/tenant/ip/stitches/runs/${encodeURIComponent(runId)}`;

  public readonly getConnectionHref = (connectionId: string): string =>
    `/tenant/ip/connections/${encodeURIComponent(connectionId)}`;
}

export interface InMemoryIpWorkspaceHarness {
  readonly repositories: IpRepositoriesBundle;
  readonly dashboard: InMemoryDashboardRepository;
  readonly catalog: InMemoryCatalogRepository;
  readonly connections: InMemoryConnectionRepository;
  readonly entities: InMemoryConnectionEntityRepository;
  readonly syncRuns: InMemorySyncRunRepository;
  readonly gem: InMemoryGemRepository;
  readonly mappingSpecs: InMemoryMappingSpecRepository;
  readonly stitches: InMemoryStitchRepository;
  readonly traces: InMemoryTraceRepository;
  readonly records: InMemoryRecordRepository;
  readonly intervals: InMemoryIntervalRepository;
  readonly simulator: InMemorySimulatorRepository;
  readonly navigation: InMemoryNavigationFake;
}

export function createSimulatorDiscoveryPlugin(
  simulator: SimulatorRepositoryPort,
): InMemoryConnectorDiscoveryPlugin {
  return {
    async checkConnection(): Promise<Result<ConnectionCheckResult, ApiProblem>> {
      return ok({
        success: true,
        status: ConnectionHandshakeStatus.VERIFIED,
        message: 'Universal Schema Simulator connection ready.',
        errorCode: null,
      });
    },
    async discoverCatalog(
      tenantId: string,
      connection: Connection,
    ): Promise<Result<DiscoveredCatalog, ApiProblem>> {
      const entitiesRes = await simulator.listEntities(tenantId, connection.id);
      if (!entitiesRes.ok) {
        return err(entitiesRes.error);
      }
      return ok({
        connectionId: connection.id,
        catalogHash: `hash_sim_${connection.id}_${entitiesRes.value.length}`,
        discoveredAt: '2026-11-11T10:15:00Z',
        streams: entitiesRes.value.map((ent) => {
          const schemaProps = isPlainObject(ent.inferredJsonSchema.properties)
            ? ent.inferredJsonSchema.properties
            : {};
          return {
            name: ent.entityName,
            primaryKey: [ent.primaryKeyField],
            cursorField: ent.cursorField,
            supportedSyncModes: [SyncRunKind.INCREMENTAL, SyncRunKind.FULL_REFRESH],
            fields: Object.keys(schemaProps).map((fieldName) => ({
              name: fieldName,
              dataType: 'string',
              nullable: fieldName !== ent.primaryKeyField,
              description: null,
            })),
          };
        }),
      });
    },
  };
}

export function createInMemoryIpWorkspaceSeed(): InMemoryIpWorkspaceHarness {
  const dashboard = new InMemoryDashboardRepository();
  const catalog = new InMemoryCatalogRepository();
  const simulator = new InMemorySimulatorRepository();
  const plugins = new Map<string, InMemoryConnectorDiscoveryPlugin>([
    [UNIVERSAL_SIMULATOR_APP_ID, createSimulatorDiscoveryPlugin(simulator)],
  ]);
  const connections = new InMemoryConnectionRepository(
    [SEED_CONNECTION],
    [SEED_DISCOVERED_CATALOG],
    plugins,
  );
  const gem = new InMemoryGemRepository();
  const mappingSpecs = new InMemoryMappingSpecRepository();
  const entities = new InMemoryConnectionEntityRepository([SEED_CONNECTION_ENTITY], connections);
  const syncRuns = new InMemorySyncRunRepository();
  const stitches = new InMemoryStitchRepository();
  const traces = new InMemoryTraceRepository();
  const records = new InMemoryRecordRepository();
  const intervals = new InMemoryIntervalRepository();
  const navigation = new InMemoryNavigationFake();

  return {
    repositories: {
      dashboard,
      catalog,
      connections,
      entities,
      syncRuns,
      gem,
      mappingSpecs,
      stitches,
      traces,
      records,
      intervals,
      simulator,
    },
    dashboard,
    catalog,
    connections,
    entities,
    syncRuns,
    gem,
    mappingSpecs,
    stitches,
    traces,
    records,
    intervals,
    simulator,
    navigation,
  };
}
