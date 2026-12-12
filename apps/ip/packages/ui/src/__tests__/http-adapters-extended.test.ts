import {
  ApiErrorCode,
  type ApiProblem,
  err,
  FetchHttpClientAdapter,
  ok,
  type Result,
} from '@soopa/ui';
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { describe, expect, it } from 'vitest';
import { z } from 'zod';
import {
  HttpConnectionEntityRepository,
  HttpConnectionRepository,
  HttpMappingSpecRepository,
  HttpRecordRepository,
  HttpSimulatorRepository,
  HttpStitchRepository,
} from '../adapters/http';
import {
  mapRelinkConnectionToWire,
  mapUpdateConnectionToWire,
} from '../adapters/http/mappers/connection.mapper';
import {
  mapAddConnectionEntityToWire,
  mapUpdateConnectionEntityToWire,
} from '../adapters/http/mappers/connection-entity.mapper';
import { mapIpDashboardSummaryFromWire } from '../adapters/http/mappers/dashboard.mapper';
import {
  mapMappingRuleFromWire,
  mapMappingSpecFromWire,
  mapSaveMappingSpecToWire,
} from '../adapters/http/mappers/mapping-spec.mapper';
import {
  mapCreateSimulatorEntityToWire,
  mapSimulatePushToWire,
  mapUpdateSimulatorEntityToWire,
} from '../adapters/http/mappers/simulator.mapper';
import {
  mapRegisterStitchToWire,
  mapStitchFromWire,
  mapTriggerStitchEventToWire,
  mapUpdateStitchToWire,
} from '../adapters/http/mappers/stitch.mapper';
import { parseAndMapResult } from '../adapters/http/parse-wire';
import { EntitySyncFrom, EntitySyncSchedule, SyncRunKind } from '../domain/enums';
import {
  PushCadenceMode,
  SimulatedPushDeliveryStyle,
  SimulatorVelocityMode,
} from '../domain/simulator';

function expectOk<T>(result: Result<T, ApiProblem>): T {
  expect(result.ok).toBe(true);
  if (!result.ok) {
    throw new Error(`Expected Ok, got ${result.error.code}: ${result.error.message}`);
  }
  return result.value;
}

function createRouteClient(routes: Readonly<Record<string, { status?: number; body: unknown }>>): {
  readonly client: FetchHttpClientAdapter;
  readonly logger: RecordingLoggerFake;
  readonly urls: string[];
} {
  const urls: string[] = [];
  const logger = new RecordingLoggerFake();
  const fetchImpl: typeof fetch = async (input, init) => {
    const method = init?.method ?? 'GET';
    const rawUrl =
      typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    urls.push(`${method} ${rawUrl}`);
    const parsed = new URL(rawUrl);
    const key = `${method} ${parsed.pathname}`;
    const route = routes[key];
    if (!route) {
      return new Response(JSON.stringify({ detail: `Unmapped ${key}` }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response(JSON.stringify(route.body), {
      status: route.status ?? 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };
  return {
    client: new FetchHttpClientAdapter({
      baseUrl: 'https://api.soopa.local',
      fetchImpl,
      logger,
    }),
    logger,
    urls,
  };
}

const WIRE_MAPPING_SPEC = {
  id: 'spec_01',
  tenant_id: 'ten_01',
  name: 'Sensor Readings Spec',
  description: '',
  source_type: 'canonical.sensor_reading.v1',
  target_connection_id: 'conn_sink_01',
  target_entity_name: 'sensor_topic',
  rules: [
    {
      target_field: 'sensorId',
      rule_type: 'DIRECT',
      source_field: 'source_id',
      constant_value: null,
      gem_entity_domain: null,
    },
    {
      target_field: 'sourceSystem',
      rule_type: 'constant',
      source_field: null,
      constant_value: 'SOOPA',
      gem_entity_domain: null,
    },
    {
      target_field: 'targetDeviceId',
      rule_type: 'GEM_LOOKUP',
      source_field: 'device_id',
      constant_value: null,
      gem_entity_domain: 'device',
    },
    {
      target_field: 'legacyField',
      rule_type: 'IGNORE',
      source_field: null,
      constant_value: null,
      gem_entity_domain: null,
    },
  ],
  is_active: true,
};

describe('HttpMappingSpecRepository mapping-spec mapper', () => {
  it('executes full mapping spec lifecycle including preview in HttpMappingSpecRepository', async () => {
    const { client, logger, urls } = createRouteClient({
      'POST /api/v1/tenants/ten_01/ip/mapping-specs': { body: WIRE_MAPPING_SPEC },
      'POST /api/v1/tenants/ten_01/ip/mapping-specs/preview': {
        body: {
          projected_payload: { sensorId: 'SRC-1', targetDeviceId: null },
          unresolved_gem_fields: [
            {
              target_field: 'targetDeviceId',
              entity_domain: 'device',
              source_value: 'DEV-1',
            },
          ],
        },
      },
      'GET /api/v1/tenants/ten_01/ip/mapping-specs/spec_01': { body: WIRE_MAPPING_SPEC },
      'GET /api/v1/tenants/ten_01/ip/mapping-specs': { body: [WIRE_MAPPING_SPEC] },
      'DELETE /api/v1/tenants/ten_01/ip/mapping-specs/spec_01': { body: {} },
    });
    const repo = new HttpMappingSpecRepository(client, logger);

    const saved = expectOk(
      await repo.saveMappingSpec('ten_01', {
        name: 'Sensor Readings Spec',
        sourceType: 'canonical.sensor_reading.v1',
        targetConnectionId: 'conn_sink_01',
        targetEntityName: 'sensor_topic',
        rules: [
          {
            targetField: 'sensorId',
            ruleType: 'DIRECT',
            sourceField: 'source_id',
            constantValue: null,
            gemEntityDomain: null,
          },
        ],
      }),
    );
    expect(saved.id).toBe('spec_01');
    expect(saved.description).toBe('');
    expect(saved.rules.map((r) => r.ruleType)).toEqual([
      'DIRECT',
      'CONSTANT',
      'GEM_LOOKUP',
      'IGNORE',
    ]);
    expect(saved.rules[2]?.gemEntityDomain).toBe('device');

    const previewed = expectOk(
      await repo.previewMappingSpec('ten_01', {
        rules: saved.rules,
        samplePayload: { source_id: 'SRC-1', device_id: 'DEV-1' },
      }),
    );
    expect(previewed.projectedPayload).toEqual({ sensorId: 'SRC-1', targetDeviceId: null });
    expect(previewed.unresolvedGemFields).toEqual([
      {
        targetField: 'targetDeviceId',
        entityDomain: 'device',
        sourceValue: 'DEV-1',
      },
    ]);

    const fetched = expectOk(await repo.getMappingSpec('ten_01', 'spec_01'));
    expect(fetched.targetEntityName).toBe('sensor_topic');

    const unfiltered = expectOk(await repo.listMappingSpecs('ten_01'));
    expect(unfiltered).toHaveLength(1);

    const filtered = expectOk(
      await repo.listMappingSpecs('ten_01', {
        sourceType: 'canonical.sensor_reading.v1',
        targetConnectionId: 'conn_sink_01',
      }),
    );
    expect(filtered).toHaveLength(1);
    expect(
      urls.some((u) =>
        u.includes('source_type=canonical.sensor_reading.v1&target_connection_id=conn_sink_01'),
      ),
    ).toBe(true);

    const deleted = await repo.deleteMappingSpec('ten_01', 'spec_01');
    expect(deleted.ok).toBe(true);

    const deleteFail = await repo.deleteMappingSpec('ten_01', 'missing_spec');
    expect(deleteFail.ok).toBe(false);
  });

  it('normalizes unknown rule types to DIRECT while serializing explicit save inputs', () => {
    const mapped = mapMappingRuleFromWire({
      target_field: 'x',
      rule_type: 'UNKNOWN_RULE',
      source_field: 'a',
      constant_value: null,
      gem_entity_domain: null,
    });
    expect(mapped.ruleType).toBe('DIRECT');

    const wire = mapSaveMappingSpecToWire({
      mappingSpecId: 'spec_99',
      name: 'Explicit Spec',
      description: 'desc',
      sourceType: 'canonical.order.v1',
      targetConnectionId: 'conn_1',
      targetEntityName: 'orders',
      isActive: false,
      rules: [
        {
          targetField: 'id',
          ruleType: 'GEM_LOOKUP',
          sourceField: 'order_id',
          constantValue: null,
          gemEntityDomain: 'order',
        },
      ],
    });
    expect(wire.mapping_spec_id).toBe('spec_99');
    expect(wire.is_active).toBe(false);
    const wireRules = wire.rules as ReadonlyArray<Record<string, unknown>>;
    expect(wireRules[0]?.gem_entity_domain).toBe('order');
    expect(mapMappingSpecFromWire({ ...WIRE_MAPPING_SPEC, description: 'Full' }).description).toBe(
      'Full',
    );
  });
});

describe('HttpRecordRepository contract', () => {
  it('lists normalized, GEM, replica, inbound, outbound records with default or explicit filters', async () => {
    const { client, logger, urls } = createRouteClient({
      'GET /api/v1/tenants/ten_01/ip/records/normalized': {
        body: [
          {
            id: 'norm_01',
            tenant_id: 'ten_01',
            trace_id: 'trc_01',
            correlation_id: 'CORR-1',
            connection_id: 'conn_01',
            canonical_type: 'canonical.invoice.v1',
            source_id: 'INV-1',
            canonical_data: { total: 100 },
            normalized_at: '2026-12-01T00:00:00Z',
          },
        ],
      },
      'GET /api/v1/tenants/ten_01/ip/records/gem': {
        body: [
          {
            id: 'gem_01',
            tenant_id: 'ten_01',
            trace_id: 'trc_01',
            correlation_id: 'CORR-1',
            entity_domain: 'invoice',
            canonical_id: 'GLX-1',
            source_connection_id: 'conn_01',
            source_entity_id: 'INV-1',
            created_at: '2026-12-01T00:00:00Z',
          },
        ],
      },
      'GET /api/v1/tenants/ten_01/ip/records/replica': {
        body: [
          {
            id: 'rep_01',
            tenant_id: 'ten_01',
            trace_id: 'trc_01',
            correlation_id: 'CORR-1',
            connection_id: 'conn_01',
            stream: 'invoices',
            record_key: 'INV-1',
            primary_key_values: ['INV-1'],
            data: { id: 'INV-1' },
            data_hash: 'sha256_abc',
            version: 1,
            generation_id: 1,
            last_seen_generation: 1,
            first_seen_at: '2026-12-01T00:00:00Z',
            extracted_at: '2026-12-01T00:00:00Z',
            updated_at: '2026-12-01T00:00:00Z',
            source_inbound_record_id: 'inb_01',
          },
        ],
      },
      'GET /api/v1/tenants/ten_01/ip/records/inbound': {
        body: [
          {
            id: 'inb_01',
            tenant_id: 'ten_01',
            trace_id: 'trc_01',
            correlation_id: 'CORR-1',
            connection_id: 'conn_01',
            app_id: 'acme',
            stream_name: 'invoices',
            ingestion_mode: 'WEBHOOK',
            request_headers: { 'content-type': 'application/json' },
            request_body: { id: 'INV-1' },
            request_size_bytes: 15,
            request_sha256: 'sha256_inb',
            response_status_code: 202,
            received_at: '2026-12-01T00:00:00Z',
          },
        ],
      },
      'GET /api/v1/tenants/ten_01/ip/records/outbound': {
        body: [
          {
            id: 'out_01',
            tenant_id: 'ten_01',
            trace_id: 'trc_01',
            correlation_id: 'CORR-1',
            connection_id: 'conn_02',
            app_id: 'sink',
            stream_name: 'invoices_out',
            operation: 'UPSERT',
            target_url: 'https://sink.example/invoices',
            http_method: 'POST',
            request_headers: {},
            request_body: { sent: true },
            request_size_bytes: 16,
            request_sha256: 'sha256_out',
            status: 'DELIVERED',
            response_status_code: 200,
            attempt_number: 1,
            sent_at: '2026-12-01T00:00:00Z',
          },
        ],
      },
    });
    const repo = new HttpRecordRepository(client, logger);

    expect(expectOk(await repo.listNormalizedRecords('ten_01'))).toHaveLength(1);
    expect(
      expectOk(
        await repo.listNormalizedRecords('ten_01', {
          connectionId: 'conn_01',
          canonicalType: 'canonical.invoice.v1',
          limit: 10,
          offset: 5,
        }),
      ),
    ).toHaveLength(1);

    expect(expectOk(await repo.listGemRecords('ten_01'))).toHaveLength(1);
    expect(
      expectOk(
        await repo.listGemRecords('ten_01', {
          sourceConnectionId: 'conn_01',
          entityDomain: 'invoice',
          limit: 20,
          offset: 2,
        }),
      ),
    ).toHaveLength(1);

    expect(expectOk(await repo.listReplicaRecords('ten_01'))).toHaveLength(1);
    expect(
      expectOk(
        await repo.listReplicaRecords('ten_01', {
          connectionId: 'conn_01',
          stream: 'invoices',
          limit: 15,
          offset: 0,
        }),
      ),
    ).toHaveLength(1);

    expect(expectOk(await repo.listInboundRecords('ten_01'))).toHaveLength(1);
    expect(
      expectOk(
        await repo.listInboundRecords('ten_01', {
          connectionId: 'conn_01',
          streamName: 'invoices',
          limit: 10,
          offset: 0,
          hydratePayloads: true,
        }),
      ),
    ).toHaveLength(1);

    expect(expectOk(await repo.listOutboundRecords('ten_01'))).toHaveLength(1);
    expect(
      expectOk(
        await repo.listOutboundRecords('ten_01', {
          connectionId: 'conn_02',
          appId: 'sink',
          streamName: 'invoices_out',
          status: 'DELIVERED',
          limit: 10,
          offset: 1,
          hydratePayloads: true,
        }),
      ),
    ).toHaveLength(1);

    expect(urls.some((u) => u.includes('hydrate_payloads=true'))).toBe(true);
  });
});

describe('HTTP repository error branches mapper edge cases', () => {
  it('propagates delete errors across connection, entity, simulator, stitch repositories', async () => {
    const { client, logger } = createRouteClient({
      'PATCH /api/v1/tenants/ten_01/ip/connections/conn_01': {
        body: {
          id: 'conn_01',
          tenant_id: 'ten_01',
          app_id: 'acme',
          name: 'Updated Name',
          auth_type: 'API_KEY',
          public_config: {},
          status: 'ACTIVE',
          connection_fingerprint: 'fp_1',
          token_expires_at: null,
          last_refreshed_at: null,
          last_error_code: null,
          last_error_message: null,
          created_at: '2026-12-01T00:00:00Z',
          updated_at: '2026-12-01T00:00:00Z',
          deactivated_at: null,
        },
      },
    });

    const connRepo = new HttpConnectionRepository(client, logger);
    const updated = expectOk(
      await connRepo.updateConnection('ten_01', 'conn_01', { newName: 'Updated Name' }),
    );
    expect(updated.name).toBe('Updated Name');
    expect((await connRepo.deleteConnection('ten_01', 'missing')).ok).toBe(false);

    const entityRepo = new HttpConnectionEntityRepository(client, logger);
    expect((await entityRepo.removeEntity('ten_01', 'conn_01', 'missing')).ok).toBe(false);

    const simRepo = new HttpSimulatorRepository(client, logger);
    expect((await simRepo.deleteEntity('ten_01', 'conn_01', 'missing')).ok).toBe(false);

    const stitchRepo = new HttpStitchRepository(client, logger);
    expect((await stitchRepo.deleteStitch('ten_01', 'missing')).ok).toBe(false);
  });

  it('handles parseAndMapResult passthrough error with root-level schema drift', () => {
    const logger = new RecordingLoggerFake();
    const passthrough = parseAndMapResult(
      err({ code: ApiErrorCode.NOT_FOUND, status: 404, message: 'Not found' }),
      z.string(),
      (s) => s,
      'GET /missing',
      logger,
    );
    expect(passthrough.ok).toBe(false);

    const rootDrift = parseAndMapResult(ok(123), z.string(), (s) => s, 'GET /root', logger);
    expect(rootDrift.ok).toBe(false);
    if (!rootDrift.ok) {
      expect(rootDrift.error.code).toBe(ApiErrorCode.SCHEMA_DRIFT);
      expect(rootDrift.error.message).toContain('<root>');
    }
  });

  it('maps optional wire serialization fields across connection, entity, simulator, stitch, dashboard mappers', () => {
    expect(mapRelinkConnectionToWire({})).toEqual({
      new_name: null,
      updated_raw_credentials: null,
      updated_public_config: null,
    });
    expect(
      mapUpdateConnectionToWire({
        newName: 'Renamed',
        updatedRawCredentials: { api_key: 'k' },
        updatedPublicConfig: { region: 'us' },
      }),
    ).toEqual({
      new_name: 'Renamed',
      updated_raw_credentials: { api_key: 'k' },
      updated_public_config: { region: 'us' },
    });

    expect(
      mapAddConnectionEntityToWire({
        streamName: 'orders',
        syncMode: SyncRunKind.FULL_REFRESH,
        schedule: EntitySyncSchedule.HOURLY,
        syncFrom: EntitySyncFrom.CUSTOM,
        syncFromAt: '2026-01-01T00:00:00Z',
        isEnabled: false,
        primaryKey: ['id'],
        fields: [{ name: 'id', dataType: 'string', nullable: false, description: 'pk' }],
        cursorField: 'updated_at',
      }),
    ).toMatchObject({
      stream_name: 'orders',
      sync_mode: SyncRunKind.FULL_REFRESH,
      is_enabled: false,
    });
    expect(mapAddConnectionEntityToWire({ streamName: 'minimal' })).toMatchObject({
      stream_name: 'minimal',
      sync_mode: SyncRunKind.INCREMENTAL,
      is_enabled: true,
    });
    expect(
      mapUpdateConnectionEntityToWire({
        syncMode: SyncRunKind.INCREMENTAL,
        schedule: EntitySyncSchedule.DAILY,
        syncFrom: EntitySyncFrom.ALL,
        syncFromAt: null,
        isEnabled: true,
      }),
    ).toEqual({
      sync_mode: SyncRunKind.INCREMENTAL,
      schedule: EntitySyncSchedule.DAILY,
      sync_from: EntitySyncFrom.ALL,
      sync_from_at: null,
      is_enabled: true,
    });
    expect(mapUpdateConnectionEntityToWire({})).toEqual({});

    expect(
      mapCreateSimulatorEntityToWire({
        entityName: 'sensors',
        sampleBlueprint: { id: 'm1' },
      }),
    ).toMatchObject({
      entity_name: 'sensors',
      push_mode: 'RANDOM_BURST',
    });
    expect(
      mapUpdateSimulatorEntityToWire({
        entityName: 'sensors_v2',
        sampleBlueprint: { id: 'm2' },
        primaryKeyField: 'id',
        cursorField: 'ts',
        pushMode: PushCadenceMode.CONSTANT_PACED,
        pushConfig: { messages_per_second: 15 },
        recordsPerPull: 50,
        cursorStepSeconds: 300,
        velocityMode: SimulatorVelocityMode.TIMESERIES_COLUMNAR,
        chaosPolicy: { drop_rate: 0.1 },
      }),
    ).toMatchObject({
      entity_name: 'sensors_v2',
      records_per_pull: 50,
      cursor_step_seconds: 300,
    });
    expect(mapUpdateSimulatorEntityToWire({})).toEqual({});
    expect(mapSimulatePushToWire({ streamName: 'sensors' })).toMatchObject({
      stream_name: 'sensors',
      count: 1,
      delivery_style: SimulatedPushDeliveryStyle.FULL_PAYLOAD,
      correlation_id: null,
    });

    const stitchDomain = mapStitchFromWire({
      id: 'stc_1',
      tenant_id: 'ten_01',
      blueprint_id: 'wf_fallback',
      blueprint_version: 1,
      canonical_event_type: 'canonical.sensor.v1',
      status: 'ACTIVE',
      is_active: true,
      name: '',
      description: '',
      bindings: { destination: ['ip_conn_1'] },
      source_connection_entity_id: null,
      source_canonical_type: null,
      mapping_spec_id: null,
      condition: { field: 'region', op: 'EQ', value: 'us' },
      config: {},
      idempotency_key_field: '',
      concurrency_key_field: null,
    });
    expect(stitchDomain.blueprintId).toBe('wf_fallback');
    expect(stitchDomain.bindings).toEqual({ destination: ['ip_conn_1'] });
    expect(stitchDomain.condition).toEqual({ field: 'region', op: 'EQ', value: 'us' });

    expect(
      mapRegisterStitchToWire({
        blueprintId: 'wf_1',
        bindings: { destination: ['ip_conn_1'] },
        status: 'ACTIVE',
      }),
    ).toMatchObject({
      blueprint_id: 'wf_1',
      bindings: { destination: ['ip_conn_1'] },
      mapping_spec_id: null,
      status: 'ACTIVE',
    });
    expect(
      mapTriggerStitchEventToWire({
        stitchId: 'stc_1',
        payload: { id: '1' },
      }),
    ).toMatchObject({ stitch_id: 'stc_1', event_id: null, trace_id: null, correlation_id: null });
    expect(
      mapUpdateStitchToWire({
        name: 'n',
        description: 'd',
        bindings: { destination: ['ip_conn_2'] },
        mappingSpecId: 'm',
        condition: { field: 'region', op: 'EQ', value: 'us' },
        status: 'PAUSED',
      }),
    ).toEqual({
      name: 'n',
      description: 'd',
      bindings: { destination: ['ip_conn_2'] },
      mapping_spec_id: 'm',
      condition: { field: 'region', op: 'EQ', value: 'us' },
      status: 'PAUSED',
    });
    expect(mapUpdateStitchToWire({})).toEqual({});

    const summary = mapIpDashboardSummaryFromWire({
      window: '24h',
      granularity: 'hour',
      window_start: '2026-12-01T00:00:00Z',
      window_end: '2026-12-02T00:00:00Z',
      stalled_threshold_minutes: 30,
      kpis: {
        total_traces: 10,
        succeeded_traces: 8,
        failed_traces: 1,
        in_progress_traces: 1,
        stalled_traces: 0,
        replayed_traces: 1,
        success_rate_pct: 80,
        active_connections: 2,
        attention_connections: 0,
        active_stitches: 1,
        failed_by_stage: { ingest: 0, replica: 0, normalize: 1, hydrate: 0, dispatch: 0 },
      },
      volume_series: [],
      entity_types: [
        {
          entity_type: 'invoice',
          total_count: 10,
          succeeded_count: 8,
          failed_count: 1,
          in_progress_count: 1,
        },
      ],
      attention_traces: [],
      recent_traces: [],
    });
    expect(summary.entityTypes[0]?.entityType).toBe('invoice');
  });
});
