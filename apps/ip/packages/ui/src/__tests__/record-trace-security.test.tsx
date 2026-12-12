// @vitest-environment jsdom
import { ApiErrorCode, err, type HttpClientPort, ok } from '@soopa/ui';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { HttpRecordRepository } from '../adapters/http/repositories/http-record.repository';
import { HttpTraceRepository } from '../adapters/http/repositories/http-trace.repository';
import { ipQueryKeys } from '../application/query-keys';
import { IpCapability } from '../domain/capabilities';
import { PipelineLayer, ReplayDispatchStatus, ReplayStage, TraceStatus } from '../domain/enums';
import type { IpTrace, NormalizedRecord, OutboundRecord, ReplicaRecord } from '../domain/trace';
import { DiscoverEntitiesDialog } from '../presentation/connections/DiscoverEntitiesDialog';
import { EntityRecordDetailPage } from '../presentation/records/EntityRecordDetailPage';
import { NormalizedEntityDataTable } from '../presentation/records/NormalizedEntityDataTable';
import {
  getRecordFailureInfo,
  resolveOverallRecordStatus,
  scopeTraceToRecord,
} from '../presentation/records/record-detail-model';
import { formatLayerLabel } from '../presentation/shared/status-mapping';
import { IpTracesTimelinePage } from '../presentation/traces/IpTracesTimelinePage';
import { IpTraceWaterfallPage } from '../presentation/traces/IpTraceWaterfallPage';
import { IpUIProvider } from '../provider/IpUIProvider';
import { createInMemoryIpWorkspaceSeed, SEED_CONNECTION_ID, SEED_TENANT_ID } from '../testing';

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === 'undefined') {
    globalThis.ResizeObserver = class ResizeObserver {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    };
  }
});

afterEach(() => {
  cleanup();
});

const ALL_CAPABILITIES = [
  IpCapability.FLOWS_READ,
  IpCapability.FLOWS_WRITE,
  IpCapability.TRACES_READ,
  IpCapability.RECORDS_CANONICAL_READ,
  IpCapability.RECORDS_RAW_READ,
  IpCapability.SYNC_TRIGGER,
];

function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
}

function makeNormalized(overrides: Partial<NormalizedRecord> = {}): NormalizedRecord {
  return {
    id: 'norm_rec_a',
    tenantId: SEED_TENANT_ID,
    connectionId: SEED_CONNECTION_ID,
    canonicalType: 'records_alpha',
    sourceId: 'SRC-A',
    canonicalData: {
      record_code: 'REC-A',
      status: 'ACTIVE',
      amount: 100,
    },
    traceId: 'trc_batch_01',
    correlationId: 'corr_rec_a',
    parentTraceId: null,
    originalTraceId: 'trc_batch_01',
    replayCount: 0,
    normalizedAt: '2026-12-05T10:00:00Z',
    ...overrides,
  };
}

function makeReplica(overrides: Partial<ReplicaRecord> = {}): ReplicaRecord {
  return {
    id: 'rep_rec_a',
    tenantId: SEED_TENANT_ID,
    connectionId: SEED_CONNECTION_ID,
    stream: 'records_alpha',
    recordKey: 'SRC-A',
    primaryKeyValues: ['SRC-A'],
    cursorValue: '2026-12-05T10:00:00Z',
    cursorKind: 'ISO_TIMESTAMP',
    data: { secret_raw_field: 'SENSITIVE-PAYLOAD-A' },
    dataHash: 'hash_a',
    version: 1,
    generationId: 1,
    lastSeenGeneration: 1,
    firstSeenAt: '2026-12-05T10:00:00Z',
    extractedAt: '2026-12-05T10:00:00Z',
    updatedAt: '2026-12-05T10:00:00Z',
    deletedAt: null,
    sourceInboundRecordId: 'inb_batch_01',
    traceId: 'trc_batch_01',
    correlationId: 'corr_rec_a',
    parentTraceId: null,
    originalTraceId: 'trc_batch_01',
    replayCount: 0,
    ...overrides,
  };
}

function makeOutbound(overrides: Partial<OutboundRecord> = {}): OutboundRecord {
  return {
    id: 'out_a',
    tenantId: SEED_TENANT_ID,
    connectionId: 'conn_dest_01',
    appId: 'target_erp',
    streamName: 'records_alpha',
    operation: 'UPSERT',
    externalRecordId: 'EXT-A',
    idempotencyKey: 'idem:norm_rec_a',
    httpMethod: 'POST',
    targetUrl: 'https://dest.example/v1/records',
    requestHeaders: { Authorization: 'Bearer secret-token', 'X-Trace': 'trc_batch_01' },
    requestBody: { code: 'REC-A' },
    requestS3Key: 's3://archive/out_a_req.json',
    requestSizeBytes: 512,
    requestSha256: 'sha256_a',
    responseStatusCode: 200,
    responseHeaders: { 'X-Backend-Node': 'node-7' },
    responseBody: { ok: true },
    responseS3Key: null,
    durationMs: 42,
    attemptNumber: 1,
    status: TraceStatus.DELIVERED,
    failureCategory: null,
    retryAfterSeconds: null,
    errorMessage: null,
    sentAt: '2026-12-05T10:00:02Z',
    traceId: 'trc_batch_01',
    correlationId: 'corr_rec_a',
    parentTraceId: null,
    originalTraceId: 'trc_batch_01',
    replayCount: 0,
    ...overrides,
  };
}

function makeMultiRecordBatchFixture(): {
  trace: IpTrace;
  normalizedRecords: readonly NormalizedRecord[];
} {
  const recA = makeNormalized();
  const recB = makeNormalized({
    id: 'norm_rec_b',
    sourceId: 'SRC-B',
    correlationId: 'corr_rec_b',
    canonicalData: { record_code: 'REC-B', status: 'FAILED', amount: 250 },
  });
  const repA = makeReplica();
  const repB = makeReplica({
    id: 'rep_rec_b',
    recordKey: 'SRC-B',
    primaryKeyValues: ['SRC-B'],
    correlationId: 'corr_rec_b',
    data: { secret_raw_field: 'SENSITIVE-PAYLOAD-B' },
  });
  const outA = makeOutbound();
  const outB = makeOutbound({
    id: 'out_b',
    externalRecordId: null,
    idempotencyKey: 'idem:norm_rec_b',
    correlationId: 'corr_rec_b',
    responseStatusCode: 502,
    status: TraceStatus.FAILED,
    failureCategory: 'UPSTREAM_5XX',
    errorMessage: 'Destination gateway timed out for REC-B',
  });

  const trace: IpTrace = {
    traceId: 'trc_batch_01',
    tenantId: SEED_TENANT_ID,
    correlationId: 'trc_batch_01',
    parentTraceId: null,
    originalTraceId: 'trc_batch_01',
    replayCount: 0,
    status: TraceStatus.FAILED,
    inboundRecord: {
      id: 'inb_batch_01',
      tenantId: SEED_TENANT_ID,
      connectionId: SEED_CONNECTION_ID,
      appId: 'acme_source',
      streamName: 'records_alpha',
      ingestionMode: 'PULL',
      syncRunId: 'srun_batch_01',
      generationId: 1,
      externalEventId: null,
      requestHeaders: { 'X-Api-Key': 'raw-inbound-secret-header' },
      requestBody: null,
      requestS3Key: 's3://archive/inb_batch_01.json',
      requestSizeBytes: 2048,
      requestSha256: 'sha256_inb',
      responseStatusCode: 200,
      responseHeaders: { 'X-Source-Server': 'internal-node' },
      responseBody: null,
      responseS3Key: null,
      durationMs: 120,
      receivedAt: '2026-12-05T10:00:00Z',
      traceId: 'trc_batch_01',
      correlationId: 'trc_batch_01',
      parentTraceId: null,
      originalTraceId: 'trc_batch_01',
      replayCount: 0,
    },
    replicaRecords: [repA, repB],
    replicaRejections: [],
    canonicalRefs: [
      {
        canonicalType: recA.canonicalType,
        recordId: recA.id,
        replicaRecordId: repA.id,
        normalizerId: 'norm_alpha',
        outcome: 'NORMALIZED',
        traceId: recA.traceId,
        correlationId: recA.correlationId ?? null,
        createdAt: recA.normalizedAt ?? null,
      },
      {
        canonicalType: recB.canonicalType,
        recordId: recB.id,
        replicaRecordId: repB.id,
        normalizerId: 'norm_alpha',
        outcome: 'NORMALIZED',
        traceId: recB.traceId,
        correlationId: recB.correlationId ?? null,
        createdAt: recB.normalizedAt ?? null,
      },
    ],
    normalizationRejections: [
      {
        id: 'nrej_b',
        tenantId: SEED_TENANT_ID,
        replicaRecordId: 'rep_rec_b',
        stream: 'records_alpha',
        normalizerId: 'norm_alpha',
        reasonCode: 'INVALID_AMOUNT',
        fieldPath: '$.amount',
        detail: 'Amount out of range for REC-B',
        traceId: 'trc_batch_01',
        correlationId: 'corr_rec_b',
        createdAt: '2026-12-05T10:00:01Z',
      },
    ],
    entityMappings: [],
    stitchRoutingDecisions: [],
    outboundRecords: [outA, outB],
    traceEvents: [],
  };

  return { trace, normalizedRecords: [recA, recB] };
}

describe('Multi-record batch scoping', () => {
  it('isolates healthy record status from sibling failure in multi-record batch', () => {
    const { trace, normalizedRecords } = makeMultiRecordBatchFixture();
    const recA = normalizedRecords[0]!;
    const scopedA = scopeTraceToRecord(trace, recA);

    expect(scopedA.isMultiRecordBatch).toBe(true);
    expect(scopedA.matchedReplica?.id).toBe('rep_rec_a');
    expect(scopedA.normalizationRejections).toHaveLength(0);
    expect(scopedA.outboundRecords.map((o) => o.id)).toEqual(['out_a']);
    expect(getRecordFailureInfo(trace, scopedA)).toBeNull();
    expect(resolveOverallRecordStatus(trace, recA, scopedA)).toBe(TraceStatus.DELIVERED);
  });

  it('attributes sibling failure strictly to the failing record in multi-record batch', () => {
    const { trace, normalizedRecords } = makeMultiRecordBatchFixture();
    const recB = normalizedRecords[1]!;
    const scopedB = scopeTraceToRecord(trace, recB);

    expect(scopedB.matchedReplica?.id).toBe('rep_rec_b');
    expect(scopedB.normalizationRejections).toHaveLength(1);
    expect(scopedB.outboundRecords.map((o) => o.id)).toEqual(['out_b']);
    expect(getRecordFailureInfo(trace, scopedB)?.errorCode).toBe('INVALID_AMOUNT');
    expect(resolveOverallRecordStatus(trace, recB, scopedB)).toBe(TraceStatus.REJECTED);
  });

  it('renders independent delivery badges per record in IpTraceWaterfallPage', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const { trace, normalizedRecords } = makeMultiRecordBatchFixture();
    harness.traces.traces.set(trace.traceId, trace);
    harness.records.normalizedRecords.push(...normalizedRecords);
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPABILITIES}
        >
          <IpTraceWaterfallPage traceId={trace.traceId} />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText('DELIVERED', {}, { timeout: 5000 })).toBeTruthy();
    expect(screen.getByText('502 FAILED')).toBeTruthy();
  });

  it('passes trace source context on Synced Records row click in IpTraceWaterfallPage', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const { trace, normalizedRecords } = makeMultiRecordBatchFixture();
    harness.traces.traces.set(trace.traceId, trace);
    harness.records.normalizedRecords.push(...normalizedRecords);
    const toRecordDetail = vi.spyOn(harness.navigation, 'toRecordDetail');
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPABILITIES}
        >
          <IpTraceWaterfallPage traceId={trace.traceId} />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    const cell = await screen.findByText('REC-A', {}, { timeout: 5000 });
    await user.click(cell);
    expect(toRecordDetail).toHaveBeenCalledWith('norm_rec_a', {
      connectionId: SEED_CONNECTION_ID,
      stream: 'records_alpha',
      canonicalType: 'records_alpha',
      traceId: trace.traceId,
      from: 'trace',
    });
  });

  it('prevents batch outbound failure bleed in NormalizedEntityDataTable', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const { trace, normalizedRecords } = makeMultiRecordBatchFixture();
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPABILITIES}
        >
          <NormalizedEntityDataTable
            connectionId={SEED_CONNECTION_ID}
            streamName="records_alpha"
            records={normalizedRecords}
            outboundRecords={trace.outboundRecords}
          />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    expect(screen.getByText(/DELIVERED \(TARGET ERP\)/i)).toBeTruthy();
    expect(screen.getByText(/502 FAILED \(TARGET ERP\)/i)).toBeTruthy();
  });
});

describe('EntityRecordDetailPage RBAC single-record loading', () => {
  it('fetches single record via getNormalizedRecord without scanning list endpoint', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const rec = makeNormalized({ id: 'norm_direct_01', traceId: 'trc_batch_01' });
    harness.records.normalizedRecords.push(rec);
    const getSpy = vi.spyOn(harness.repositories.records, 'getNormalizedRecord');
    const listSpy = vi.spyOn(harness.repositories.records, 'listNormalizedRecords');
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPABILITIES}
        >
          <EntityRecordDetailPage recordId="norm_direct_01" />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByRole('heading', { name: 'REC-A' })).toBeTruthy();
    expect(getSpy).toHaveBeenCalledWith(
      SEED_TENANT_ID,
      'norm_direct_01',
      undefined,
      expect.anything(),
    );
    expect(listSpy).not.toHaveBeenCalled();
  });

  it('locks raw headers, bodies, archive keys when raw read capability is absent', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const { trace, normalizedRecords } = makeMultiRecordBatchFixture();
    harness.traces.traces.set(trace.traceId, trace);
    harness.records.normalizedRecords.push(normalizedRecords[0]!);
    const getTraceSpy = vi.spyOn(harness.repositories.traces, 'getTrace');
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={[IpCapability.RECORDS_CANONICAL_READ, IpCapability.TRACES_READ]}
          isPlatformAdmin={false}
        >
          <EntityRecordDetailPage
            recordId="norm_rec_a"
            traceId={trace.traceId}
            initialTab="pipeline"
          />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText('Inbound Overview')).toBeTruthy();
    expect(getTraceSpy).toHaveBeenCalledWith(
      SEED_TENANT_ID,
      trace.traceId,
      false,
      expect.anything(),
    );
    expect(screen.queryByText(/raw-inbound-secret-header/i)).toBeNull();
    expect(screen.queryByText(/s3:\/\/archive\/inb_batch_01\.json/i)).toBeNull();
    expect(
      screen.getAllByText(/Raw header inspection requires raw record read access/i).length,
    ).toBeGreaterThan(0);

    await user.click(screen.getByRole('button', { name: /3\.\s*Outbound/i }));
    expect(await screen.findByText('Outbound Overview')).toBeTruthy();
    expect(screen.queryByText(/Bearer secret-token/i)).toBeNull();
    expect(screen.queryByText(/s3:\/\/archive\/out_a_req\.json/i)).toBeNull();
  });

  it('hydrates S3 payloads lazily only when Load Full Payload is clicked', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const { trace, normalizedRecords } = makeMultiRecordBatchFixture();
    harness.traces.traces.set(trace.traceId, trace);
    harness.records.normalizedRecords.push(normalizedRecords[0]!);
    const getTraceSpy = vi.spyOn(harness.repositories.traces, 'getTrace');
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPABILITIES}
        >
          <EntityRecordDetailPage
            recordId="norm_rec_a"
            traceId={trace.traceId}
            initialTab="pipeline"
          />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    const hydrateBtn = await screen.findByRole('button', { name: /Load Full Payload/i });
    expect(getTraceSpy).toHaveBeenCalledWith(
      SEED_TENANT_ID,
      trace.traceId,
      false,
      expect.anything(),
    );

    await user.click(hydrateBtn);
    await waitFor(() => {
      expect(getTraceSpy).toHaveBeenCalledWith(
        SEED_TENANT_ID,
        trace.traceId,
        true,
        expect.anything(),
      );
    });
  });

  it('shows ApiProblemBanner without Record not found on 500 error', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    vi.spyOn(harness.repositories.records, 'getNormalizedRecord').mockResolvedValue(
      err({
        code: ApiErrorCode.SERVER_ERROR,
        status: 500,
        message: 'Data Plane shard unreachable',
      }),
    );
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={[IpCapability.RECORDS_CANONICAL_READ]}
          isPlatformAdmin={false}
        >
          <EntityRecordDetailPage recordId="norm_broken_01" />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/Data Plane shard unreachable/i)).toBeTruthy();
    expect(screen.queryByText('Record not found')).toBeNull();
  });

  it('gates IpTraceWaterfallPage when trace read capability is absent', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const getTraceSpy = vi.spyOn(harness.repositories.traces, 'getTrace');
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={[IpCapability.RECORDS_CANONICAL_READ]}
          isPlatformAdmin={false}
        >
          <IpTraceWaterfallPage traceId="trc_batch_01" />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    expect(screen.getByText('Trace inspection restricted')).toBeTruthy();
    expect(getTraceSpy).not.toHaveBeenCalled();
  });

  it('gates IpTracesTimelinePage when trace read capability is absent', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const listTracesSpy = vi.spyOn(harness.repositories.traces, 'listRecentTraces');
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={[IpCapability.RECORDS_CANONICAL_READ]}
          isPlatformAdmin={false}
        >
          <IpTracesTimelinePage />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    expect(screen.getByText('Trace inspection restricted')).toBeTruthy();
    expect(listTracesSpy).not.toHaveBeenCalled();
  });

  it('prefers explicit traceId URL param over record traceId after replay', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const rec = makeNormalized({ id: 'norm_replay_01', traceId: 'trc_batch_01' });
    const { trace: baseTrace } = makeMultiRecordBatchFixture();
    const replayTrace = {
      ...baseTrace,
      traceId: 'trc_replay_02',
      parentTraceId: 'trc_batch_01',
      replayCount: 1,
    };
    harness.records.normalizedRecords.push(rec);
    harness.traces.traces.set('trc_batch_01', baseTrace);
    harness.traces.traces.set('trc_replay_02', replayTrace);
    const getTraceSpy = vi.spyOn(harness.repositories.traces, 'getTrace');
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPABILITIES}
        >
          <EntityRecordDetailPage
            recordId="norm_replay_01"
            traceId="trc_replay_02"
            initialTab="pipeline"
          />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText('Inbound Overview')).toBeTruthy();
    expect(getTraceSpy).toHaveBeenCalledWith(
      SEED_TENANT_ID,
      'trc_replay_02',
      false,
      expect.anything(),
    );
  });
});

describe('DiscoverEntitiesDialog interaction', () => {
  it('submits newly selected streams from DiscoverEntitiesDialog', async () => {
    const user = userEvent.setup();
    const onAddStreams = vi.fn(async () => true);

    render(
      <DiscoverEntitiesDialog
        open
        onOpenChange={() => undefined}
        streams={[
          {
            name: 'records_alpha',
            primaryKey: ['record_id'],
            cursorField: 'updated_at',
            supportedSyncModes: ['INCREMENTAL'],
            canonicalEntityType: 'CANONICAL_ALPHA',
            fields: [{ name: 'record_id', dataType: 'string', nullable: false, description: null }],
          },
          {
            name: 'records_beta',
            primaryKey: ['beta_id'],
            cursorField: null,
            supportedSyncModes: ['FULL_REFRESH'],
            fields: [{ name: 'beta_id', dataType: 'string', nullable: false, description: null }],
          },
        ]}
        subscribedStreamNames={new Set(['records_alpha'])}
        isDiscovering={false}
        isAdding={false}
        onRefreshDiscovery={async () => undefined}
        onAddStreams={onAddStreams}
      />,
    );

    expect(screen.getByText('records_alpha')).toBeTruthy();
    expect(screen.getByText(/Subscribed/i)).toBeTruthy();
    expect(screen.getByText('records_beta')).toBeTruthy();

    await user.click(screen.getByText('records_beta'));
    await user.click(screen.getByRole('button', { name: /Add Selected \(1\)/i }));
    await waitFor(() => {
      expect(onAddStreams).toHaveBeenCalledWith(['records_beta']);
    });
  });

  it('omits zero min_replay_count from recent trace query params', async () => {
    const getMock = vi.fn(async () => ok([]));
    const httpClient: HttpClientPort = {
      request: vi.fn() as HttpClientPort['request'],
      get: getMock as HttpClientPort['get'],
      post: vi.fn() as HttpClientPort['post'],
      put: vi.fn() as HttpClientPort['put'],
      patch: vi.fn() as HttpClientPort['patch'],
      delete: vi.fn() as HttpClientPort['delete'],
    };

    const traceRepo = new HttpTraceRepository(httpClient);
    await traceRepo.listRecentTraces(SEED_TENANT_ID, { minReplayCount: 0, limit: 25 });
    expect(getMock).toHaveBeenCalledWith(
      `/api/v1/tenants/${SEED_TENANT_ID}/ip/traces`,
      expect.objectContaining({
        params: expect.objectContaining({ min_replay_count: undefined, limit: 25 }),
      }),
    );
  });

  it('defaults getTrace hydrate_payloads to false', async () => {
    const getMock = vi.fn(async () => ok({}));
    const httpClient: HttpClientPort = {
      request: vi.fn() as HttpClientPort['request'],
      get: getMock as HttpClientPort['get'],
      post: vi.fn() as HttpClientPort['post'],
      put: vi.fn() as HttpClientPort['put'],
      patch: vi.fn() as HttpClientPort['patch'],
      delete: vi.fn() as HttpClientPort['delete'],
    };

    const traceRepo = new HttpTraceRepository(httpClient);
    await traceRepo.getTrace(SEED_TENANT_ID, 'trc_01');
    expect(getMock).toHaveBeenCalledWith(
      `/api/v1/tenants/${SEED_TENANT_ID}/ip/traces/trc_01`,
      expect.objectContaining({
        params: { hydrate_payloads: false, stage_limit: 200 },
      }),
    );
  });

  it('requests single normalized record endpoint on getNormalizedRecord', async () => {
    const getMock = vi.fn(async () => ok({}));
    const httpClient: HttpClientPort = {
      request: vi.fn() as HttpClientPort['request'],
      get: getMock as HttpClientPort['get'],
      post: vi.fn() as HttpClientPort['post'],
      put: vi.fn() as HttpClientPort['put'],
      patch: vi.fn() as HttpClientPort['patch'],
      delete: vi.fn() as HttpClientPort['delete'],
    };

    const recordRepo = new HttpRecordRepository(httpClient);
    await recordRepo.getNormalizedRecord(SEED_TENANT_ID, 'norm_01', 'records_alpha');
    expect(getMock).toHaveBeenCalledWith(
      `/api/v1/tenants/${SEED_TENANT_ID}/ip/records/normalized/norm_01`,
      expect.objectContaining({
        params: { canonical_type: 'records_alpha' },
      }),
    );
  });

  it('maps L4_HYDRATE layer label to Stitch / Workflow', () => {
    expect(formatLayerLabel(PipelineLayer.L4_HYDRATE)).toBe('Stitch / Workflow');
  });

  it('exposes ACCEPTED in ReplayDispatchStatus enum', () => {
    expect(ReplayDispatchStatus.ACCEPTED).toBe('ACCEPTED');
  });

  it('produces distinct normalized record query keys per traceId', () => {
    const keyA = ipQueryKeys.records.normalized(SEED_TENANT_ID, {
      traceId: 'trc_alpha',
      limit: 200,
    });
    const keyB = ipQueryKeys.records.normalized(SEED_TENANT_ID, {
      traceId: 'trc_beta',
      limit: 200,
    });
    expect(keyA).not.toEqual(keyB);
  });

  it('scopes normalization rejections via matchedRef replicaRecordId for canonical-only users', () => {
    const { trace, normalizedRecords } = makeMultiRecordBatchFixture();
    const canonicalOnlyTrace: IpTrace = {
      ...trace,
      replicaRecords: [],
      normalizationRejections: [
        {
          id: 'nrej_b',
          tenantId: SEED_TENANT_ID,
          replicaRecordId: 'rep_rec_b',
          stream: 'records_alpha',
          normalizerId: 'acme.records',
          reasonCode: 'INVALID_VALUE',
          fieldPath: 'amount',
          detail: 'Must be positive',
          traceId: trace.traceId,
          correlationId: 'corr_rec_b',
          createdAt: '2026-10-29T08:00:01Z',
        },
      ],
    };
    const scopedA = scopeTraceToRecord(canonicalOnlyTrace, normalizedRecords[0]);
    const scopedB = scopeTraceToRecord(canonicalOnlyTrace, normalizedRecords[1]);
    expect(scopedA.isMultiRecordBatch).toBe(true);
    expect(scopedA.normalizationRejections).toHaveLength(0);
    expect(scopedB.normalizationRejections).toHaveLength(1);
    expect(scopedB.normalizationRejections[0]?.id).toBe('nrej_b');
  });

  it('preserves outbound scoping for the last record when trace correlationId matches it', () => {
    const { trace, normalizedRecords } = makeMultiRecordBatchFixture();
    const traceWithLastRecordCorr: IpTrace = {
      ...trace,
      correlationId: 'corr_rec_b',
      inboundRecord: trace.inboundRecord
        ? { ...trace.inboundRecord, correlationId: 'BATCH-CORR' }
        : null,
    };
    const scopedB = scopeTraceToRecord(traceWithLastRecordCorr, normalizedRecords[1]);
    expect(scopedB.outboundRecords).toHaveLength(1);
    expect(scopedB.outboundRecords[0]?.correlationId).toBe('corr_rec_b');
    expect(scopedB.isBatchSharedOutbound).toBe(false);
  });

  it('passes explicit canonicalType hint rather than explorer label in EntityRecordDetailPage', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const getNormSpy = vi.spyOn(harness.repositories.records, 'getNormalizedRecord');
    const qc = createQueryClient();

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          token="tok"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPABILITIES}
        >
          <EntityRecordDetailPage
            recordId="norm_rec_001"
            entity="Interval Readings"
            canonicalType="records_alpha"
          />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(getNormSpy).toHaveBeenCalledWith(
        SEED_TENANT_ID,
        'norm_rec_001',
        'records_alpha',
        expect.anything(),
      );
    });
  });

  it('forwards target_record_id in modifyAndReplayTransaction request body', async () => {
    const postMock = vi.fn(async () =>
      ok({
        status: 'QUEUED',
        original_trace_id: 'trc_01',
        parent_trace_id: 'trc_01',
        new_trace_id: 'trc_02',
        stage: ReplayStage.RETRY_STITCH,
        replay_count: 1,
        correlation_id: null,
      }),
    );
    const httpClient: HttpClientPort = {
      request: vi.fn() as HttpClientPort['request'],
      get: vi.fn() as HttpClientPort['get'],
      post: postMock as HttpClientPort['post'],
      put: vi.fn() as HttpClientPort['put'],
      patch: vi.fn() as HttpClientPort['patch'],
      delete: vi.fn() as HttpClientPort['delete'],
    };

    const traceRepo = new HttpTraceRepository(httpClient);
    await traceRepo.modifyAndReplayTransaction(
      SEED_TENANT_ID,
      'trc_01',
      ReplayStage.RETRY_STITCH,
      { status: 'OK' },
      'ip_rec_target_01',
    );
    expect(postMock).toHaveBeenCalledWith(
      `/api/v1/tenants/${SEED_TENANT_ID}/ip/traces/trc_01/modify-and-replay`,
      {
        stage: ReplayStage.RETRY_STITCH,
        modified_payload: { status: 'OK' },
        target_record_id: 'ip_rec_target_01',
      },
    );
  });
});
