// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { IpCapability } from '../domain/capabilities';
import {
  GemMatchStatus,
  ReplayStage,
  StitchRoutingOutcome,
  SyncRunKind,
  SyncRunStatus,
  TraceStatus,
} from '../domain/enums';
import type { IpTrace, NormalizedRecord } from '../domain/trace';
import { EntityInspectorTab } from '../presentation/connections/connection-entities-types';
import { IpConnectionEntityDetailPage } from '../presentation/connections/IpConnectionEntityDetailPage';
import { DataExplorer } from '../presentation/records/DataExplorer';
import { EntityRecordDetailPage } from '../presentation/records/EntityRecordDetailPage';
import { NormalizedEntityDataTable } from '../presentation/records/NormalizedEntityDataTable';
import {
  getRecordFailureInfo,
  partitionRecordAttributes,
  resolveDefaultPipelineStage,
  resolveRecordDisplayTitle,
} from '../presentation/records/record-detail-model';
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

const ALL_CAPS: readonly string[] = Object.values(IpCapability);

const SAMPLE_RECORD: NormalizedRecord = {
  id: 'norm_rec_001',
  tenantId: SEED_TENANT_ID,
  traceId: 'trace_rec_001',
  correlationId: 'corr_rec_001',
  parentTraceId: null,
  originalTraceId: null,
  replayCount: 0,
  connectionId: SEED_CONNECTION_ID,
  canonicalType: 'records_alpha',
  sourceId: '0d13697054f5adfe91c8094cb9350abab50059ca610922131007d07e7c09deea',
  canonicalData: {
    status: 'ACTIVE',
    record_id: '0d13697054f5adfe91c8094cb9350abab50059ca610922131007d07e7c09deea',
    score: 94.5,
    tags: ['priority', 'verified'],
    party_profile: {
      display_name: 'Acme Holdings',
      region: 'US-WEST',
    },
    entries: [
      { code: 'ENT-01', quantity: 3, amount: 150 },
      { code: 'ENT-02', quantity: 1, amount: 50 },
    ],
  },
  normalizedAt: '2026-12-05T10:00:00Z',
};

const SAMPLE_FAILED_TRACE: IpTrace = {
  traceId: 'trace_rec_001',
  tenantId: SEED_TENANT_ID,
  correlationId: 'corr_rec_001',
  originalTraceId: 'trace_rec_001',
  parentTraceId: null,
  replayCount: 0,
  status: TraceStatus.FAILED,
  inboundRecord: {
    id: 'inb_001',
    tenantId: SEED_TENANT_ID,
    traceId: 'trace_rec_001',
    correlationId: 'corr_rec_001',
    parentTraceId: null,
    originalTraceId: null,
    replayCount: 0,
    connectionId: SEED_CONNECTION_ID,
    appId: 'acme_source',
    streamName: 'records_alpha',
    ingestionMode: 'PULL',
    syncRunId: 'run_001',
    generationId: 1,
    externalEventId: null,
    requestHeaders: {},
    requestBody: { record_id: SAMPLE_RECORD.sourceId },
    requestS3Key: null,
    requestSizeBytes: 128,
    requestSha256: 'abc123',
    responseStatusCode: 200,
    responseHeaders: null,
    responseBody: null,
    responseS3Key: null,
    durationMs: 42,
    receivedAt: '2026-12-05T09:59:55Z',
  },
  replicaRecords: [],
  replicaRejections: [],
  canonicalRefs: [
    {
      canonicalType: SAMPLE_RECORD.canonicalType,
      recordId: SAMPLE_RECORD.id,
      replicaRecordId: 'rep_001',
      normalizerId: 'norm_alpha',
      outcome: 'NORMALIZED',
      traceId: SAMPLE_RECORD.traceId,
      correlationId: SAMPLE_RECORD.correlationId ?? null,
      createdAt: SAMPLE_RECORD.normalizedAt ?? null,
    },
  ],
  normalizationRejections: [],
  entityMappings: [
    {
      id: 'gem_001',
      tenantId: SEED_TENANT_ID,
      traceId: 'trace_rec_001',
      correlationId: 'corr_rec_001',
      parentTraceId: null,
      originalTraceId: null,
      replayCount: 0,
      entityDomain: 'canonical.record_alpha',
      canonicalId: 'can_001',
      sourceConnectionId: SEED_CONNECTION_ID,
      sourceEntityId: 'SRC-REC-001',
      destConnectionId: 'conn_dest_01',
      destEntityId: 'DST-REC-001',
      naturalKey: 'NK-001',
      matchStatus: GemMatchStatus.CONFIRMED,
      createdAt: '2026-12-05T10:00:01Z',
      updatedAt: '2026-12-05T10:00:01Z',
    },
  ],
  stitchRoutingDecisions: [
    {
      id: 'dec_001',
      tenantId: SEED_TENANT_ID,
      traceId: 'trace_rec_001',
      correlationId: 'corr_rec_001',
      stitchId: 'stitch_alpha',
      canonicalEventType: 'records_alpha',
      outcome: StitchRoutingOutcome.MATCHED,
      reason: null,
      workflowRunId: 'wf_run_001',
      createdAt: '2026-12-05T10:00:02Z',
    },
  ],
  outboundRecords: [
    {
      id: 'out_001',
      tenantId: SEED_TENANT_ID,
      traceId: 'trace_rec_001',
      correlationId: 'corr_rec_001',
      parentTraceId: null,
      originalTraceId: null,
      replayCount: 0,
      connectionId: 'conn_dest_01',
      appId: 'target_system',
      streamName: 'records_alpha',
      operation: 'UPSERT',
      idempotencyKey: 'idem_001',
      externalRecordId: null,
      targetUrl: 'https://target.example.test/records',
      httpMethod: 'POST',
      requestHeaders: {},
      requestBody: { id: 'DST-REC-001' },
      requestS3Key: null,
      requestSizeBytes: 64,
      requestSha256: 'def456',
      status: TraceStatus.FAILED,
      responseStatusCode: 503,
      responseHeaders: null,
      responseBody: { error: 'upstream_unavailable' },
      responseS3Key: null,
      durationMs: 210,
      attemptNumber: 3,
      failureCategory: 'TRANSIENT_HTTP',
      retryAfterSeconds: 30,
      errorMessage: 'Upstream target returned 503 Service Unavailable',
      sentAt: '2026-12-05T10:00:05Z',
    },
  ],
  traceEvents: [
    {
      id: 'ev_001',
      tenantId: SEED_TENANT_ID,
      traceId: 'trace_rec_001',
      eventType: 'DELIVERY_FAILED',
      actor: 'delivery-worker',
      correlationId: 'corr_rec_001',
      createdAt: '2026-12-05T10:00:05Z',
      metadata: { status_code: 503 },
    },
  ],
};

describe('record detail pure model', () => {
  it('places primary key attributes first in partitionRecordAttributes', () => {
    const partitioned = partitionRecordAttributes(
      SAMPLE_RECORD,
      [
        { name: 'record_id', dataType: 'string', nullable: false, description: null },
        { name: 'score', dataType: 'number', nullable: true, description: null },
      ],
      ['record_id'],
    );
    expect(partitioned.scalarFields[0]?.key).toBe('record_id');
    expect(partitioned.scalarFields[0]?.isPrimaryKey).toBe(true);
    expect(partitioned.scalarFields[0]?.dataType).toBe('string');
  });

  it('partitions nested objects with object arrays for clean record details', () => {
    const partitioned = partitionRecordAttributes(
      SAMPLE_RECORD,
      [],
      ['record_id'],
      [
        {
          id: 'rej_1',
          tenantId: SEED_TENANT_ID,
          replicaRecordId: 'rep_1',
          stream: 'records_alpha',
          normalizerId: 'norm_1',
          reasonCode: 'RANGE_INVALID',
          fieldPath: 'score',
          detail: 'Score out of bounds',
          traceId: 'trace_rec_001',
          correlationId: null,
          createdAt: '2026-12-05T10:00:00Z',
        },
      ],
    );
    expect(partitioned.nestedObjects).toHaveLength(1);
    expect(partitioned.nestedObjects[0]?.key).toBe('party_profile');
    expect(partitioned.objectArrays).toHaveLength(1);
    expect(partitioned.objectArrays[0]?.rows).toHaveLength(2);
    expect(partitioned.primitiveArrays).toHaveLength(1);
    const scoreField = partitioned.scalarFields.find((f) => f.key === 'score');
    expect(scoreField?.errors).toEqual(['[RANGE_INVALID] Score out of bounds']);
  });

  it('resolves human display title instead of long hex hash', () => {
    const title = resolveRecordDisplayTitle(SAMPLE_RECORD, ['record_id'], 'Records Alpha');
    expect(title).toBe('Records Alpha');

    const namedRecord: NormalizedRecord = {
      ...SAMPLE_RECORD,
      canonicalData: {
        serial_number: 'DEV-1042',
        status: 'ACTIVE',
      },
    };
    expect(resolveRecordDisplayTitle(namedRecord, ['serial_number'], 'Records Alpha')).toBe(
      'DEV-1042',
    );
  });

  it('extracts failure stage metadata for failed outbound delivery', () => {
    const failure = getRecordFailureInfo(SAMPLE_FAILED_TRACE);
    expect(failure?.recommendedReplayStage).toBe(ReplayStage.RETRY_DELIVER);
    expect(failure?.errorCode).toBe('HTTP 503');
  });

  it('auto-selects failed pipeline stage as default step', () => {
    expect(resolveDefaultPipelineStage(SAMPLE_FAILED_TRACE)).toBe('outbound');
    expect(resolveDefaultPipelineStage(undefined)).toBe('inbound');
  });
});

describe('NormalizedEntityDataTable unified data grid', () => {
  it('opens flat record detail route on row click with delivery status badge', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    vi.spyOn(harness.repositories.records, 'listNormalizedRecords').mockResolvedValue({
      ok: true,
      value: [SAMPLE_RECORD],
    });
    vi.spyOn(harness.repositories.records, 'listOutboundRecords').mockResolvedValue({
      ok: true,
      value: SAMPLE_FAILED_TRACE.outboundRecords,
    });
    const toRecordDetail = vi.spyOn(harness.navigation, 'toRecordDetail');
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    const { container } = render(
      <QueryClientProvider client={queryClient}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPS}
        >
          <NormalizedEntityDataTable
            connectionId={SEED_CONNECTION_ID}
            streamName="records_alpha"
            canonicalEntityType="records_alpha"
            primaryKey={['record_id']}
          />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    const statusBadge = await screen.findByText(/503 FAILED \(TARGET SYSTEM\)/i);
    expect(container.innerHTML).toContain('border-separate');
    expect(screen.queryByRole('button', { name: /^JSON$/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Trace$/i })).toBeNull();

    await user.click(statusBadge);
    expect(toRecordDetail).toHaveBeenCalledWith('norm_rec_001', {
      connectionId: SEED_CONNECTION_ID,
      stream: 'records_alpha',
      canonicalType: 'records_alpha',
      traceId: 'trace_rec_001',
      from: 'entity',
      entity: undefined,
      stitchId: undefined,
    });
  });
});

describe('EntityRecordDetailPage', () => {
  it('renders two tabs with FormSection entity fields on the Data tab', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    harness.records.normalizedRecords.push(SAMPLE_RECORD);
    vi.spyOn(harness.repositories.traces, 'getTrace').mockResolvedValue({
      ok: true,
      value: SAMPLE_FAILED_TRACE,
    });
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPS}
        >
          <EntityRecordDetailPage
            recordId="norm_rec_001"
            connectionId={SEED_CONNECTION_ID}
            streamName="records_alpha"
            traceId="trace_rec_001"
          />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    const heading = await screen.findByRole('heading', { level: 1 });
    expect(heading.textContent).toBe('Records Alpha');

    const tabs = screen.getAllByRole('tab');
    expect(tabs.map((t) => t.textContent?.trim())).toEqual(['Data', 'Pipeline']);
    expect(screen.queryByRole('button', { name: /Copy JSON/i })).toBeNull();
    expect(screen.queryByText(/Identity/i)).toBeNull();

    expect(screen.getByText('Acme Holdings')).toBeTruthy();
    expect(screen.getByText('ENT-01')).toBeTruthy();
  });

  it('renders Pipeline Step Bar focusing failed Outbound Request Response sections', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    harness.records.normalizedRecords.push(SAMPLE_RECORD);
    vi.spyOn(harness.repositories.traces, 'getTrace').mockResolvedValue({
      ok: true,
      value: SAMPLE_FAILED_TRACE,
    });
    const replaySpy = vi.spyOn(harness.repositories.traces, 'replayTransaction').mockResolvedValue({
      ok: true,
      value: {
        status: 'QUEUED',
        originalTraceId: 'trace_rec_001',
        parentTraceId: 'trace_rec_001',
        newTraceId: 'trace_rec_002',
        stage: ReplayStage.RETRY_DELIVER,
        replayCount: 1,
        correlationId: 'corr_rec_001',
      },
    });
    const onStageChange = vi.fn();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPS}
        >
          <EntityRecordDetailPage
            recordId="norm_rec_001"
            connectionId={SEED_CONNECTION_ID}
            streamName="records_alpha"
            traceId="trace_rec_001"
            onStageChange={onStageChange}
          />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    await screen.findByRole('heading', { level: 1 });
    await user.click(screen.getByRole('tab', { name: /^Pipeline$/i }));

    // Auto-selects failed Outbound stage with Overview, Request, Response sections
    await screen.findByText('Outbound Overview');
    expect(screen.getByText('https://target.example.test/records')).toBeTruthy();
    expect(screen.getByText('DST-REC-001')).toBeTruthy();
    expect(screen.getByText('Request')).toBeTruthy();
    expect(screen.getByText('Response')).toBeTruthy();
    expect(screen.getByText(/upstream_unavailable/)).toBeTruthy();

    // Retry Delivery dispatches RETRY_DELIVER
    await user.click(screen.getByRole('button', { name: /^Retry Delivery$/i }));
    await waitFor(() => {
      expect(replaySpy).toHaveBeenCalledWith(
        SEED_TENANT_ID,
        'trace_rec_001',
        ReplayStage.RETRY_DELIVER,
      );
    });

    // Switching Step Bar to Inbound shows Inbound Overview, Request, Response
    await user.click(screen.getByRole('button', { name: /1\.\s*Inbound/i }));
    expect(onStageChange).toHaveBeenCalledWith('inbound');
    await screen.findByText('Inbound Overview');
    expect(screen.getByText('Request')).toBeTruthy();
    expect(screen.getByText('Response')).toBeTruthy();

    // Switching Step Bar to Stitch Routing shows routing decision
    await user.click(screen.getByRole('button', { name: /2\.\s*Stitch Routing/i }));
    expect(onStageChange).toHaveBeenCalledWith('stitch');
    await screen.findByText('wf_run_001');
  });
});

describe('DataExplorer unified record inspection', () => {
  it('opens the flat record detail route when clicking a row in DataExplorer', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    vi.spyOn(harness.repositories.records, 'listNormalizedRecords').mockResolvedValue({
      ok: true,
      value: [SAMPLE_RECORD],
    });
    const toRecordDetail = vi.spyOn(harness.navigation, 'toRecordDetail');
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPS}
        >
          <DataExplorer connectionId={SEED_CONNECTION_ID} initialEntityKey="Records Alpha" />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    const rowCell = await screen.findByText('ACTIVE');
    await user.click(rowCell);
    expect(toRecordDetail).toHaveBeenCalledWith(
      'norm_rec_001',
      expect.objectContaining({
        connectionId: SEED_CONNECTION_ID,
        stream: 'records_alpha',
        canonicalType: 'records_alpha',
        traceId: 'trace_rec_001',
        from: 'explorer',
      }),
    );
  });
});

describe('Batch sync run drill-down', () => {
  it('opens single record detail when clicking a Synced Records row', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    harness.records.normalizedRecords.push(SAMPLE_RECORD);
    vi.spyOn(harness.repositories.traces, 'getTrace').mockResolvedValue({
      ok: true,
      value: SAMPLE_FAILED_TRACE,
    });
    const toRecordDetail = vi.spyOn(harness.navigation, 'toRecordDetail');
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPS}
        >
          <IpTraceWaterfallPage traceId="trace_rec_001" />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    const recordCell = await screen.findByText('ACTIVE');
    await user.click(recordCell);
    expect(toRecordDetail).toHaveBeenCalledWith(
      'norm_rec_001',
      expect.objectContaining({
        connectionId: SEED_CONNECTION_ID,
        stream: 'records_alpha',
        traceId: 'trace_rec_001',
      }),
    );
  });

  it('omits Trace column from IpConnectionEntityDetailPage Sync Runs tab while opening run on row click', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    harness.syncRuns.runs.push({
      runId: 'run_001',
      tenantId: SEED_TENANT_ID,
      connectionId: SEED_CONNECTION_ID,
      streamName: 'records_alpha',
      kind: SyncRunKind.INCREMENTAL,
      generationId: 1,
      status: SyncRunStatus.SUCCEEDED,
      startCheckpoint: null,
      endCheckpoint: null,
      pagesCount: 1,
      recordsCount: 42,
      bytesCount: 1024,
      retryCount: 0,
      errorCode: null,
      errorMessage: null,
      traceId: 'trace_rec_001',
      startedAt: '2026-12-05T10:00:00Z',
      finishedAt: '2026-12-05T10:00:05Z',
      createdAt: '2026-12-05T10:00:00Z',
    });
    const toTraceDetail = vi.spyOn(harness.navigation, 'toTraceDetail');
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    render(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="https://api.soopa.local"
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          repositories={harness.repositories}
          navigation={harness.navigation}
          capabilities={ALL_CAPS}
        >
          <IpConnectionEntityDetailPage
            connectionId={SEED_CONNECTION_ID}
            streamName="records_alpha"
            initialTab={EntityInspectorTab.RUNS}
          />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    const recordsCountCell = await screen.findByText('42');
    expect(screen.queryByRole('columnheader', { name: /^Trace$/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Trace$/i })).toBeNull();
    expect(screen.queryByRole('columnheader', { name: /^Actions$/i })).toBeNull();

    await user.click(recordsCountCell);
    expect(toTraceDetail).toHaveBeenCalledWith('trace_rec_001', {
      from: 'entity',
      connectionId: SEED_CONNECTION_ID,
      stream: 'records_alpha',
    });
  });
});
