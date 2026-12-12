import { ok } from '@soopa/ui';
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { ipQueryKeys } from '../application/query-keys';
import {
  useDeleteStitchMutation,
  useRegisterStitchMutation,
  useStitchQuery,
  useUpdateStitchMutation,
} from '../application/use-stitch-queries';
import { IpCapability } from '../domain/capabilities';
import { StitchStatus } from '../domain/enums';
import type { Stitch } from '../domain/stitch';
import { ActiveStitchesTable, IpStitchesPage } from '../presentation/stitches/IpStitchesPage';
import { IpUIProvider } from '../provider/IpUIProvider';
import {
  createInMemoryIpWorkspaceSeed,
  InMemoryStitchRepository,
  SEED_BLUEPRINT,
  SEED_BLUEPRINTS,
  SEED_CONNECTION_ID,
  SEED_STITCH,
  SEED_STITCH_RUN,
  SEED_TENANT_ID,
} from '../testing';

const SAMPLE_STITCH: Stitch = {
  id: 'stc_device_sync_01',
  tenantId: SEED_TENANT_ID,
  blueprintId: SEED_BLUEPRINT.id,
  blueprintVersion: 1,
  canonicalEventType: 'telemetry.device_reading',
  status: StitchStatus.ACTIVE,
  isActive: true,
  name: 'Device Reading Pipeline',
  description: 'Routes device readings to sink',
  bindings: { destination: [SEED_CONNECTION_ID] },
  sourceConnectionEntityId: null,
  sourceCanonicalType: null,
  mappingSpecId: 'spec_device_to_sink',
  condition: null,
  config: {},
  idempotencyKeyField: 'id',
  concurrencyKeyField: 'device_id',
};

function createHydratedQueryClient(): QueryClient {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });

  qc.setQueryData(ipQueryKeys.stitches.blueprints(SEED_TENANT_ID), ok(SEED_BLUEPRINTS));
  qc.setQueryData(ipQueryKeys.stitches.list(SEED_TENANT_ID), ok([SAMPLE_STITCH, SEED_STITCH]));
  qc.setQueryData(ipQueryKeys.stitches.runs(SEED_TENANT_ID, { limit: 50 }), ok([SEED_STITCH_RUN]));

  return qc;
}

describe('Stitch CRUD Repository Operations', () => {
  it('performs full in-memory CRUD lifecycle', async () => {
    const repo = new InMemoryStitchRepository(SEED_BLUEPRINTS, [SAMPLE_STITCH], []);

    const getRes = await repo.getStitch(SEED_TENANT_ID, SAMPLE_STITCH.id);
    expect(getRes.ok).toBe(true);
    if (getRes.ok) {
      expect(getRes.value.name).toBe('Device Reading Pipeline');
      expect(getRes.value.status).toBe(StitchStatus.ACTIVE);
    }

    const regRes = await repo.registerStitch(SEED_TENANT_ID, {
      blueprintId: SEED_BLUEPRINT.id,
      name: 'Outage Restoration Pipeline',
      description: 'Handles outage alerts',
      bindings: { destination: [SEED_CONNECTION_ID] },
      status: StitchStatus.DRAFT,
    });
    expect(regRes.ok).toBe(true);
    if (!regRes.ok) return;
    const createdId = regRes.value.id;
    expect(regRes.value.name).toBe('Outage Restoration Pipeline');
    expect(regRes.value.status).toBe(StitchStatus.DRAFT);

    const listRes = await repo.listStitches(SEED_TENANT_ID, { status: StitchStatus.DRAFT });
    expect(listRes.ok).toBe(true);
    if (listRes.ok) {
      expect(listRes.value.map((s) => s.id)).toContain(createdId);
    }

    const updateRes = await repo.updateStitch(SEED_TENANT_ID, createdId, {
      name: 'Outage Restoration Pipeline v2',
      description: 'Updated SLA and priority',
      status: StitchStatus.ACTIVE,
    });
    expect(updateRes.ok).toBe(true);
    if (updateRes.ok) {
      expect(updateRes.value.name).toBe('Outage Restoration Pipeline v2');
      expect(updateRes.value.status).toBe(StitchStatus.ACTIVE);
      expect(updateRes.value.isActive).toBe(true);
    }

    const pauseRes = await repo.updateStitch(SEED_TENANT_ID, createdId, {
      status: StitchStatus.PAUSED,
    });
    expect(pauseRes.ok).toBe(true);
    if (pauseRes.ok) {
      expect(pauseRes.value.status).toBe(StitchStatus.PAUSED);
      expect(pauseRes.value.isActive).toBe(false);
    }

    const deleteRes = await repo.deleteStitch(SEED_TENANT_ID, createdId);
    expect(deleteRes.ok).toBe(true);

    const postDeleteGet = await repo.getStitch(SEED_TENANT_ID, createdId);
    expect(postDeleteGet.ok).toBe(false);
  });
});

describe('Stitch CRUD Application Mutations', () => {
  it('executes CRUD mutations via workspace provider', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const queryClient = createHydratedQueryClient();
    const logger = new RecordingLoggerFake();

    interface CapturedHooks {
      readonly register: ReturnType<typeof useRegisterStitchMutation>;
      readonly update: ReturnType<typeof useUpdateStitchMutation>;
      readonly deleteStitch: ReturnType<typeof useDeleteStitchMutation>;
      readonly stitchDetail: ReturnType<typeof useStitchQuery>;
    }

    let captured: CapturedHooks | undefined;

    function HooksProbe() {
      captured = {
        register: useRegisterStitchMutation(),
        update: useUpdateStitchMutation(),
        deleteStitch: useDeleteStitchMutation(),
        stitchDetail: useStitchQuery(SAMPLE_STITCH.id),
      };
      return React.createElement('div', null, 'probe');
    }

    renderToStaticMarkup(
      React.createElement(
        QueryClientProvider,
        { client: queryClient },
        React.createElement(IpUIProvider, {
          baseUrl: 'https://api.soopa.local',
          tenantId: SEED_TENANT_ID,
          repositories: harness.repositories,
          logger,
          navigation: harness.navigation,
          children: React.createElement(HooksProbe),
        }),
      ),
    );

    expect(captured).toBeDefined();
    if (!captured) return;

    const regRes = await captured.register.mutateAsync({
      blueprintId: SEED_BLUEPRINT.id,
      name: 'Probe Pipeline',
      bindings: { destination: [SEED_CONNECTION_ID] },
      status: StitchStatus.ACTIVE,
    });
    expect(regRes.ok).toBe(true);
    if (!regRes.ok) return;

    const updateRes = await captured.update.mutateAsync({
      stitchId: regRes.value.id,
      input: { name: 'Probe Pipeline Renamed', status: StitchStatus.PAUSED },
    });
    expect(updateRes.ok).toBe(true);

    const delRes = await captured.deleteStitch.mutateAsync(regRes.value.id);
    expect(delRes.ok).toBe(true);
  });
});

describe('Stitch CRUD UI Presentation', () => {
  it('renders ActiveStitchesTable with configured pipeline rows', () => {
    const blueprintsById = new Map(SEED_BLUEPRINTS.map((bp) => [bp.id, bp]));
    const html = renderToStaticMarkup(
      <ActiveStitchesTable
        stitches={[SAMPLE_STITCH, SEED_STITCH]}
        blueprintsById={blueprintsById}
        isLoading={false}
        canWriteFlows
        onOpenStitch={() => {}}
        onEditStitch={() => {}}
        onDeleteStitch={() => {}}
        onToggleState={() => {}}
        onDispatchEvent={() => {}}
      />,
    );

    expect(html).toContain('Device Reading Pipeline');
    expect(html).toContain(SEED_BLUEPRINT.name);
    expect(html).toContain('All events');
    expect(html).toContain('ACTIVE');
    expect(html).toContain('Actions');
  });

  it('renders IpStitchesPage header with primary actions when authorized', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const qc = createHydratedQueryClient();

    const html = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          repositories={harness.repositories}
          navigation={harness.navigation}
          tenantId={SEED_TENANT_ID}
          tenantSlug="test-tenant"
          logger={new RecordingLoggerFake()}
          capabilities={[IpCapability.FLOWS_READ, IpCapability.FLOWS_WRITE]}
        >
          <IpStitchesPage />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Stitches');
    expect(html).toContain('Create Stitch');
    expect(html).toContain('Field Mapper');
    expect(html).toContain('Test Dispatch');
    expect(html).toContain('Active Stitches');
  });

  it('hides write actions on IpStitchesPage when ip:flows:write is absent', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const qc = createHydratedQueryClient();

    const html = renderToStaticMarkup(
      <QueryClientProvider client={qc}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          repositories={harness.repositories}
          navigation={harness.navigation}
          tenantId={SEED_TENANT_ID}
          tenantSlug="test-tenant"
          logger={new RecordingLoggerFake()}
          capabilities={[IpCapability.FLOWS_READ]}
        >
          <IpStitchesPage />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    expect(html).toContain('Stitches');
    expect(html).not.toContain('Create Stitch');
    expect(html).not.toContain('Field Mapper');
    expect(html).not.toContain('Test Dispatch');
  });
});
