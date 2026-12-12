import { ok } from '@soopa/ui';
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ipQueryKeys } from '../application/query-keys';
import { EntitySyncSchedule, SyncRunKind, SyncRunStatus } from '../domain/enums';
import { ConnectionEntitiesSyncTab } from '../presentation/connections/ConnectionEntitiesSyncTab';
import {
  EntityInspectorTab,
  formatNextSyncLabel,
  formatRunDuration,
} from '../presentation/connections/connection-entities-types';
import { IpConnectionEntityDetailPage } from '../presentation/connections/IpConnectionEntityDetailPage';
import { SimulatorEntityFormView } from '../presentation/connections/SimulatorEntityFormView';
import { NormalizedEntityDataTable } from '../presentation/records/NormalizedEntityDataTable';
import { IpUIProvider } from '../provider/IpUIProvider';
import {
  createInMemoryIpWorkspaceSeed,
  type InMemoryIpWorkspaceHarness,
  SEED_CONNECTION,
  SEED_CONNECTION_ENTITY,
  SEED_CONNECTION_ID,
  SEED_SYNC_RUN,
  SEED_TENANT_ID,
} from '../testing';

function renderWithProvider(
  node: React.ReactNode,
  queryClient: QueryClient,
  harness: InMemoryIpWorkspaceHarness = createInMemoryIpWorkspaceSeed(),
  capabilities?: readonly string[],
): string {
  const logger = new RecordingLoggerFake();
  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <IpUIProvider
        baseUrl="https://api.soopa.local"
        tenantId={SEED_TENANT_ID}
        tenantSlug="acme-tenant"
        repositories={harness.repositories}
        logger={logger}
        navigation={harness.navigation}
        capabilities={capabilities}
        isPlatformAdmin={capabilities === undefined}
      >
        {node}
      </IpUIProvider>
    </QueryClientProvider>,
  );
}

describe('Data Plane Sync Schedules', () => {
  it('exposes 30s cadence option with Stop, Pause, Refresh controls on Entities tab', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });

    const pendingRun = {
      ...SEED_SYNC_RUN,
      runId: 'ip_sync_pending_01',
      status: SyncRunStatus.PENDING,
      kind: SyncRunKind.INCREMENTAL,
      finishedAt: null,
    };

    qc.setQueryData(
      ipQueryKeys.connections.entities(SEED_TENANT_ID, SEED_CONNECTION_ID),
      ok([{ ...SEED_CONNECTION_ENTITY, schedule: EntitySyncSchedule.EVERY_30S }]),
    );
    qc.setQueryData(
      ipQueryKeys.syncRuns.list(SEED_TENANT_ID, SEED_CONNECTION_ID, 50),
      ok([pendingRun]),
    );
    qc.setQueryData(
      ipQueryKeys.connections.discoveredStreams(SEED_TENANT_ID, SEED_CONNECTION_ID),
      ok({
        connectionId: SEED_CONNECTION_ID,
        catalogHash: 'hash-1',
        discoveredAt: '2026-12-05T10:00:00Z',
        streams: [],
      }),
    );

    const html = renderWithProvider(
      <ConnectionEntitiesSyncTab
        connectionId={SEED_CONNECTION_ID}
        connection={SEED_CONNECTION}
        onProblem={() => undefined}
      />,
      qc,
      harness,
    );

    expect(html).toContain('Every 30 seconds');
    expect(html).toContain('Refresh');
    expect(html).toContain('Pause');
    expect(html).toContain('Stop');
    expect(html).not.toContain('Sync Run History (Execution Log)');
  });

  it('renders Stop action for pending runs inside entity Sync Runs tab', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });

    const pendingRun = {
      ...SEED_SYNC_RUN,
      runId: 'ip_sync_pending_02',
      status: SyncRunStatus.PENDING,
      kind: SyncRunKind.INCREMENTAL,
      finishedAt: null,
    };

    qc.setQueryData(
      ipQueryKeys.connections.detail(SEED_TENANT_ID, SEED_CONNECTION_ID),
      ok(SEED_CONNECTION),
    );
    qc.setQueryData(
      ipQueryKeys.connections.entities(SEED_TENANT_ID, SEED_CONNECTION_ID),
      ok([SEED_CONNECTION_ENTITY]),
    );
    qc.setQueryData(
      ipQueryKeys.syncRuns.list(SEED_TENANT_ID, SEED_CONNECTION_ID, 50),
      ok([pendingRun]),
    );

    const html = renderWithProvider(
      <IpConnectionEntityDetailPage
        connectionId={SEED_CONNECTION_ID}
        streamName={SEED_CONNECTION_ENTITY.streamName}
        initialTab={EntityInspectorTab.RUNS}
      />,
      qc,
      harness,
    );

    expect(html).toContain('Refresh');
    expect(html).toContain('Pause');
    expect(html).toContain('Stop');
    expect(html).not.toContain('>Trace<');
  });

  it('cancels an active PENDING sync run through the in-memory repository', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const triggerRes = await harness.syncRuns.triggerSyncRun(SEED_TENANT_ID, SEED_CONNECTION_ID, {
      streamName: 'records_alpha',
    });
    expect(triggerRes.ok).toBe(true);
    if (!triggerRes.ok) return;
    expect(triggerRes.value.status).toBe(SyncRunStatus.PENDING);

    const cancelRes = await harness.syncRuns.cancelSyncRun(
      SEED_TENANT_ID,
      SEED_CONNECTION_ID,
      triggerRes.value.runId,
    );
    expect(cancelRes.ok).toBe(true);
    if (!cancelRes.ok) return;
    expect(cancelRes.value.status).toBe(SyncRunStatus.CANCELLED);
  });

  it('renders Target Normalized Entity preset selector in SimulatorEntityFormView', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });
    qc.setQueryData(
      ipQueryKeys.simulator.canonicalPresets(SEED_TENANT_ID, SEED_CONNECTION_ID),
      ok(harness.simulator.canonicalPresets),
    );

    const html = renderWithProvider(
      <SimulatorEntityFormView
        connectionId={SEED_CONNECTION_ID}
        onCancel={() => undefined}
        onEntitySaved={() => undefined}
        onProblem={() => undefined}
      />,
      qc,
      harness,
    );

    expect(html).toContain('Target Normalized Entity');
    expect(html).toContain('Tier B: Replica Only');
  });

  it('computes next-sync countdown labels accurately', () => {
    const nowMs = Date.parse('2026-12-05T12:00:10Z');
    expect(
      formatNextSyncLabel(
        {
          isEnabled: false,
          schedule: EntitySyncSchedule.EVERY_30S,
          lastSyncedAt: '2026-12-05T12:00:00Z',
          status: SyncRunStatus.SUCCEEDED,
        },
        nowMs,
      ),
    ).toBe('Paused');
    expect(
      formatNextSyncLabel(
        {
          isEnabled: true,
          schedule: EntitySyncSchedule.EVERY_30S,
          lastSyncedAt: '2026-12-05T12:00:00Z',
          status: SyncRunStatus.SUCCEEDED,
        },
        nowMs,
      ),
    ).toBe('Next in ~20s');
    expect(
      formatNextSyncLabel(
        {
          isEnabled: true,
          schedule: EntitySyncSchedule.MANUAL,
          lastSyncedAt: null,
          status: SyncRunStatus.SUCCEEDED,
        },
        nowMs,
      ),
    ).toBe('On demand');
  });

  it('formats run duration cleanly across milliseconds, seconds, minutes', () => {
    expect(formatRunDuration('2026-12-05T12:00:00.000Z', '2026-12-05T12:00:00.450Z')).toBe('450ms');
    expect(formatRunDuration('2026-12-05T12:00:00.000Z', '2026-12-05T12:00:01.400Z')).toBe('1.4s');
    expect(formatRunDuration('2026-12-05T12:00:00.000Z', '2026-12-05T12:02:05.000Z')).toBe('2m 5s');
  });

  it('renders dedicated IpConnectionEntityDetailPage with four tabs', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });
    qc.setQueryData(
      ipQueryKeys.connections.detail(SEED_TENANT_ID, SEED_CONNECTION_ID),
      ok(SEED_CONNECTION),
    );
    qc.setQueryData(
      ipQueryKeys.connections.entities(SEED_TENANT_ID, SEED_CONNECTION_ID),
      ok([SEED_CONNECTION_ENTITY]),
    );
    qc.setQueryData(
      ipQueryKeys.syncRuns.list(SEED_TENANT_ID, SEED_CONNECTION_ID, 50),
      ok([SEED_SYNC_RUN]),
    );

    const html = renderWithProvider(
      <IpConnectionEntityDetailPage
        connectionId={SEED_CONNECTION_ID}
        streamName={SEED_CONNECTION_ENTITY.streamName}
        initialTab={EntityInspectorTab.SETTINGS}
      />,
      qc,
      harness,
    );

    expect(html).toContain(SEED_CONNECTION_ENTITY.streamName);
    expect(html).toContain(`Back to ${SEED_CONNECTION.name}`);
    expect(html).toContain('Sync Now');
    expect(html).toContain('Data Plane Sync Watermark');
    expect(html).toContain('Reset Checkpoint');
  });

  it('gates IpConnectionEntityDetailPage on flow read permission', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });

    const html = renderWithProvider(
      <IpConnectionEntityDetailPage
        connectionId={SEED_CONNECTION_ID}
        streamName={SEED_CONNECTION_ENTITY.streamName}
      />,
      qc,
      harness,
      [],
    );

    expect(html).toContain('Entity inspection restricted');
  });

  it('gates Tier B NormalizedEntityDataTable on raw record read permission', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });

    const html = renderWithProvider(
      <NormalizedEntityDataTable
        connectionId={SEED_CONNECTION_ID}
        streamName="custom_replica_stream"
        canonicalEntityType={null}
      />,
      qc,
      harness,
      [],
    );

    expect(html).toContain('Replica Records Restricted');
  });
});
