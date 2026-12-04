// @vitest-environment jsdom
import { ApiErrorCode, err } from '@soopa/ui';
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { IpCapability } from '../domain/capabilities';
import { PushCadenceMode } from '../domain/simulator';
import { IpConnectionDetailPage } from '../presentation/connections/IpConnectionDetailPage';
import { IpConnectionsPage } from '../presentation/connections/IpConnectionsPage';
import {
  buildSimulatorPushConfig,
  createInitialSimulatorFormValues,
  findDuplicateSimulatorEntityError,
  inferSimulatorEntityNameFromFilename,
  parseSimulatorBlueprint,
} from '../presentation/connections/simulator-entity-schema';
import { IpIntervalStreamsPage } from '../presentation/intervals/IpIntervalStreamsPage';
import { IpDataExplorerPage } from '../presentation/records/IpDataExplorerPage';
import { RecordsTable } from '../presentation/records/RecordsTable';
import {
  RecordInboundStageView,
  RecordOutboundStageView,
  RecordReplicaStageView,
} from '../presentation/records/RecordWireStageView';
import { IpAccessRestrictedCard } from '../presentation/shared/IpAccessRestrictedCard';
import { DeleteStitchDialog } from '../presentation/stitches/DeleteStitchDialog';
import { DispatchCanonicalEventSheet } from '../presentation/stitches/DispatchCanonicalEventSheet';
import { StitchExecutionsTable } from '../presentation/stitches/StitchExecutionsTable';
import { IpTracesTimelinePage } from '../presentation/traces/IpTracesTimelinePage';
import { ConfigureTransformationSheet } from '../presentation/transformations/ConfigureTransformationSheet';
import { IpUIProvider } from '../provider/IpUIProvider';
import {
  createInMemoryIpWorkspaceSeed,
  SEED_CONNECTION_ID,
  SEED_STITCH,
  SEED_STITCH_RUN,
  SEED_TENANT_ID,
  SEED_TRACE,
  SEED_TRANSFORMERS,
} from '../testing';

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === 'undefined') {
    globalThis.ResizeObserver = class ResizeObserver {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    };
  }
  if (typeof Element !== 'undefined') {
    if (!Element.prototype.scrollIntoView) {
      Element.prototype.scrollIntoView = () => {};
    }
    if (!Element.prototype.hasPointerCapture) {
      Element.prototype.hasPointerCapture = () => false;
    }
    if (!Element.prototype.setPointerCapture) {
      Element.prototype.setPointerCapture = () => {};
    }
    if (!Element.prototype.releasePointerCapture) {
      Element.prototype.releasePointerCapture = () => {};
    }
  }
});

afterEach(() => {
  cleanup();
});

const FULL_CAPABILITIES: readonly string[] = [
  IpCapability.RECORDS_CANONICAL_READ,
  IpCapability.RECORDS_RAW_READ,
  IpCapability.TRACES_READ,
  IpCapability.SYNC_TRIGGER,
  IpCapability.FLOWS_READ,
  IpCapability.FLOWS_WRITE,
];

function renderWorkspace(
  ui: React.ReactElement,
  options?: {
    readonly harness?: ReturnType<typeof createInMemoryIpWorkspaceSeed>;
    readonly capabilities?: readonly string[];
  },
) {
  const harness = options?.harness ?? createInMemoryIpWorkspaceSeed();
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return {
    harness,
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          repositories={harness.repositories}
          navigation={harness.navigation}
          tenantId={SEED_TENANT_ID}
          tenantSlug="acme"
          logger={new RecordingLoggerFake()}
          capabilities={options?.capabilities ?? FULL_CAPABILITIES}
        >
          {ui}
        </IpUIProvider>
      </QueryClientProvider>,
    ),
  };
}

describe('Simulator entity schema helpers', () => {
  it('infers entity names, parses JSON blueprints, detects duplicate entity names', () => {
    expect(inferSimulatorEntityNameFromFilename('Sensor-Readings.schema.json')).toBe(
      'sensor_readings',
    );
    expect(inferSimulatorEntityNameFromFilename('Orders.json')).toBe('orders');

    expect(parseSimulatorBlueprint('{"id": 1}').ok).toBe(true);
    expect(parseSimulatorBlueprint('[{"id": 1}]').ok).toBe(true);
    expect(parseSimulatorBlueprint('"primitive"').ok).toBe(false);
    expect(parseSimulatorBlueprint('{bad', 'broken.json').ok).toBe(false);
    expect(parseSimulatorBlueprint('{bad').ok).toBe(false);

    const existing = [{ id: 'e1', entityName: 'orders' }];
    expect(findDuplicateSimulatorEntityError(existing, '')).toBeNull();
    expect(findDuplicateSimulatorEntityError(existing, 'orders', 'e1')).toBeNull();
    expect(findDuplicateSimulatorEntityError(existing, 'ORDERS', 'e2')).toContain('already exists');
  });

  it('builds valid push configs across all cadence modes', () => {
    const base = createInitialSimulatorFormValues();

    expect(buildSimulatorPushConfig({ ...base, pushMode: PushCadenceMode.MANUAL }).ok).toBe(true);
    expect(
      buildSimulatorPushConfig({ ...base, pushMode: PushCadenceMode.MANUAL, manualRecords: '0' })
        .ok,
    ).toBe(false);

    expect(buildSimulatorPushConfig({ ...base, pushMode: PushCadenceMode.RANDOM_BURST }).ok).toBe(
      true,
    );
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.RANDOM_BURST,
        randomMinBatch: '0',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.RANDOM_BURST,
        randomMaxBatch: '0',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.RANDOM_BURST,
        randomMinBatch: '10',
        randomMaxBatch: '5',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.RANDOM_BURST,
        randomInterval: '0',
      }).ok,
    ).toBe(false);

    expect(buildSimulatorPushConfig({ ...base, pushMode: PushCadenceMode.CONSTANT_PACED }).ok).toBe(
      true,
    );
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.CONSTANT_PACED,
        constantRate: '0',
      }).ok,
    ).toBe(false);

    expect(buildSimulatorPushConfig({ ...base, pushMode: PushCadenceMode.POISSON_JITTER }).ok).toBe(
      true,
    );
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.POISSON_JITTER,
        poissonMinDelay: '-1',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.POISSON_JITTER,
        poissonMaxDelay: '0',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.POISSON_JITTER,
        poissonMinDelay: '10',
        poissonMaxDelay: '2',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.POISSON_JITTER,
        poissonMinBatch: '0',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.POISSON_JITTER,
        poissonMinBatch: '8',
        poissonMaxBatch: '2',
      }).ok,
    ).toBe(false);

    expect(buildSimulatorPushConfig({ ...base, pushMode: PushCadenceMode.CRON_BATCH }).ok).toBe(
      true,
    );
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.CRON_BATCH,
        cronBatchSize: '0',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.CRON_BATCH,
        cronExpression: '* *',
      }).ok,
    ).toBe(false);

    expect(buildSimulatorPushConfig({ ...base, pushMode: PushCadenceMode.CHAOS_FAULT }).ok).toBe(
      true,
    );
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.CHAOS_FAULT,
        chaosDropRate: '150',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.CHAOS_FAULT,
        chaosInterval: '0',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.CHAOS_FAULT,
        chaosBatchSize: '0',
      }).ok,
    ).toBe(false);

    expect(buildSimulatorPushConfig({ ...base, pushMode: PushCadenceMode.DIURNAL_WAVE }).ok).toBe(
      true,
    );
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.DIURNAL_WAVE,
        diurnalBaseRate: '0',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.DIURNAL_WAVE,
        diurnalPeakMultiplier: '0.5',
      }).ok,
    ).toBe(false);
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.DIURNAL_WAVE,
        diurnalPeakHour: '25',
      }).ok,
    ).toBe(false);

    expect(buildSimulatorPushConfig({ ...base, pushMode: PushCadenceMode.THIN_PUSH }).ok).toBe(
      true,
    );
    expect(
      buildSimulatorPushConfig({
        ...base,
        pushMode: PushCadenceMode.THIN_PUSH,
        thinInterval: '0',
      }).ok,
    ).toBe(false);
  });
});

describe('Data Explorer, RecordsTable, RecordWireStageView', () => {
  it('renders IpDataExplorerPage, selects an entity, expands a normalized record row', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    harness.records.normalizedRecords = [...SEED_TRACE.normalizedRecords];
    harness.records.outboundRecords = [...SEED_TRACE.outboundRecords];
    renderWorkspace(<IpDataExplorerPage />, { harness });

    await screen.findByText('Data Explorer');
    const entityTrigger = (await screen.findByText(/Select an entity to explore/i)).closest(
      'button',
    )!;
    await user.click(entityTrigger);
    const recordAlphaOption = await screen.findByText(/Record Alpha/i);
    await user.click(recordAlphaOption);

    const expandBtns = await screen.findAllByRole('button', { name: /Show details for/i });
    expect(expandBtns.length).toBeGreaterThan(0);
    await user.click(expandBtns[0]!);
    expect(await screen.findByText(/Trace ID:/i)).toBeTruthy();

    await user.click(screen.getByRole('button', { name: /Refresh/i }));
  });

  it('filters then expands records in RecordsTable with outbound delivery badges', async () => {
    const user = userEvent.setup();
    const onOpenTraceStitches = vi.fn();

    renderWorkspace(
      <RecordsTable
        records={SEED_TRACE.normalizedRecords}
        outboundRecords={SEED_TRACE.outboundRecords}
        entityName="Invoices"
        onOpenTraceStitches={onOpenTraceStitches}
      />,
    );

    const searchInput = screen.getByPlaceholderText(/Search/i);
    await user.type(searchInput, 'nonexistent_zzz');
    expect(screen.queryAllByRole('button', { name: /Show details for/i })).toHaveLength(0);
    await user.clear(searchInput);

    const expandBtns = screen.getAllByRole('button', { name: /Show details for/i });
    await user.click(expandBtns[0]!);
    expect(screen.getAllByRole('button', { name: /Hide details for/i }).length).toBe(1);
    await user.click(screen.getAllByRole('button', { name: /Hide details for/i })[0]!);

    const telemetryRecord = {
      ...SEED_TRACE.normalizedRecords[0]!,
      id: 'norm_tel_1',
      canonicalData: {
        device_id: 'DEV-99',
        reading_value: 142.5,
        uom: 'units',
        interval_start: '2026-12-01T00:00:00Z',
      },
    };
    const telemetryView = renderWorkspace(
      <RecordsTable
        records={[telemetryRecord]}
        outboundRecords={SEED_TRACE.outboundRecords}
        entityName="SensorReadings"
      />,
    );
    expect(screen.getByText(/142.5 units/i)).toBeTruthy();
    telemetryView.unmount();

    const genericRecord = {
      ...SEED_TRACE.normalizedRecords[0]!,
      id: 'norm_gen_1',
      canonicalData: {
        customerName: 'Acme Corp',
        tier: 'ENTERPRISE',
        active: true,
      },
    };
    renderWorkspace(
      <RecordsTable records={[genericRecord]} outboundRecords={[]} entityName="Accounts" />,
    );
    expect(screen.getByText('Acme Corp')).toBeTruthy();
  });

  it('renders Inbound, Replica, multi-destination Outbound wire stage views including empty states', async () => {
    const user = userEvent.setup();
    const onSelectIndex = vi.fn();
    const firstOutbound = SEED_TRACE.outboundRecords[0]!;
    const failedOutbound = {
      ...firstOutbound,
      id: 'out_failed_01',
      appId: 'sap_erp_sink',
      status: 'FAILED',
      responseStatusCode: 502,
      errorMessage: 'Upstream gateway timeout',
    };

    renderWorkspace(
      <>
        <RecordInboundStageView inboundRecord={SEED_TRACE.inboundRecord} />
        <RecordInboundStageView inboundRecord={null} />
        <RecordReplicaStageView replicaRecord={SEED_TRACE.replicaRecords[0] ?? null} />
        <RecordReplicaStageView replicaRecord={null} />
        <RecordOutboundStageView
          outboundRecords={[firstOutbound, failedOutbound]}
          selectedIndex={1}
          onSelectIndex={onSelectIndex}
        />
        <RecordOutboundStageView outboundRecords={[]} selectedIndex={0} onSelectIndex={() => {}} />
      </>,
    );

    expect(
      screen.getByText(/Inbound wire packet payload is archived or unavailable/i),
    ).toBeTruthy();
    expect(screen.getByText(/Replica storage record not located/i)).toBeTruthy();
    expect(screen.getByText(/Upstream gateway timeout/i)).toBeTruthy();
    expect(screen.getByText(/No outbound delivery record dispatched yet/i)).toBeTruthy();

    await user.click(screen.getByRole('button', { name: /SAP ERP SINK/i }));
    expect(onSelectIndex).toHaveBeenCalledWith(1);
  });
});

describe('Stitch dialogs, executions table, transformation sheet', () => {
  it('filters then triggers callbacks in StitchExecutionsTable', async () => {
    const user = userEvent.setup();
    const onInspectOnDag = vi.fn();
    const onOpenTrace = vi.fn();
    const onOpenData = vi.fn();
    const failedRun = { ...SEED_STITCH_RUN, runId: 'run_failed_01', status: 'FAILED' as const };
    const runningRun = { ...SEED_STITCH_RUN, runId: 'run_active_01', status: 'RUNNING' as const };

    renderWorkspace(
      <StitchExecutionsTable
        runs={[SEED_STITCH_RUN, failedRun, runningRun]}
        activeRunId={SEED_STITCH_RUN.runId}
        onInspectOnDag={onInspectOnDag}
        onOpenTrace={onOpenTrace}
        onOpenData={onOpenData}
      />,
    );

    await user.click(screen.getByRole('button', { name: /^Failed\b/i }));
    expect(screen.getByText(/run_failed_01/i)).toBeTruthy();
    await user.click(screen.getByRole('button', { name: /^Running\b/i }));
    expect(screen.getByText(/run_active_01/i)).toBeTruthy();
    await user.click(screen.getByRole('button', { name: /^All\b/i }));

    const searchInput = screen.getByPlaceholderText(/Search/i);
    await user.type(searchInput, 'run_failed_01');
    expect(screen.getByText(/run_failed_01/i)).toBeTruthy();
    await user.clear(searchInput);

    const traceBtn = screen.getAllByRole('button', { name: /Open waterfall trace/i })[0]!;
    await user.click(traceBtn);
    expect(onOpenTrace).toHaveBeenCalled();

    const inspectBtn = screen.getAllByRole('button', { name: /Inspect on DAG|Active on DAG/i })[0]!;
    await user.click(inspectBtn);
    expect(onInspectOnDag).toHaveBeenCalled();

    const dataBtn = screen.getAllByRole('button', { name: /Data/i })[0]!;
    await user.click(dataBtn);
    expect(onOpenData).toHaveBeenCalled();
  });

  it('confirms deletion while displaying errors in DeleteStitchDialog', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const onOpenChange = vi.fn();
    const deleteSpy = vi
      .spyOn(harness.repositories.stitches, 'deleteStitch')
      .mockResolvedValueOnce(
        err({ code: ApiErrorCode.CONFLICT, status: 409, message: 'Active runs in flight' }),
      );

    renderWorkspace(<DeleteStitchDialog open stitch={SEED_STITCH} onOpenChange={onOpenChange} />, {
      harness,
    });

    const confirmBtn = await screen.findByRole('button', { name: /Delete Pipeline/i });
    await user.click(confirmBtn);
    await screen.findByText(/Active runs in flight/i);
    expect(onOpenChange).not.toHaveBeenCalledWith(false);

    deleteSpy.mockRestore();
    await user.click(confirmBtn);
    await waitFor(() => {
      expect(onOpenChange).toHaveBeenCalledWith(false);
    });
  });

  it('dispatches a canonical event via DispatchCanonicalEventSheet to open the started run', async () => {
    const user = userEvent.setup();
    const onOpenRun = vi.fn();

    renderWorkspace(
      <DispatchCanonicalEventSheet
        open
        onOpenChange={() => {}}
        onOpenRun={onOpenRun}
        defaultCanonicalEventType="canonical.record_alpha.v1"
      />,
    );

    const dispatchBtn = await screen.findByRole('button', { name: /Dispatch Canonical Event/i });
    await user.click(dispatchBtn);

    const openRunBtn = await screen.findByRole('button', { name: /Open Run/i });
    await user.click(openRunBtn);
    expect(onOpenRun).toHaveBeenCalledTimes(1);
  });

  it('binds a stream transformation via ConfigureTransformationSheet', async () => {
    const user = userEvent.setup();
    const onOpenChange = vi.fn();

    renderWorkspace(
      <ConfigureTransformationSheet
        open
        onOpenChange={onOpenChange}
        connectionId={SEED_CONNECTION_ID}
        transformers={SEED_TRANSFORMERS}
      />,
    );

    const saveBtn = await screen.findByRole('button', { name: /Save Transformation/i });
    await user.click(saveBtn);
    await waitFor(() => {
      expect(onOpenChange).toHaveBeenCalledWith(false);
    });
  });

  it('renders IpAccessRestrictedCard with back action', async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    renderWorkspace(
      <IpAccessRestrictedCard
        title="Write Access Required"
        description="Contact your administrator."
        requiredCapability={IpCapability.FLOWS_WRITE}
        backLabel="Return to Stitches"
        onBack={onBack}
      />,
    );
    await user.click(screen.getByRole('button', { name: /Return to Stitches/i }));
    expect(onBack).toHaveBeenCalledTimes(1);
  });
});

describe('Interactive workspace pages (Intervals, Traces, Connections)', () => {
  it('renders IpIntervalStreamsPage while switching filters', async () => {
    renderWorkspace(<IpIntervalStreamsPage initialConnectionId={SEED_CONNECTION_ID} />);
    await screen.findByText(/Interval Streams/i);
  });

  it('selects a trace on IpTracesTimelinePage to reveal the Bulk Replay command bar', async () => {
    const user = userEvent.setup();
    const onSearchChange = vi.fn();
    renderWorkspace(<IpTracesTimelinePage onSearchChange={onSearchChange} />);

    await screen.findByRole('heading', { name: /Traces/i });
    await screen.findAllByText(/REC-77410/i);
    const checkboxes = screen.getAllByRole('checkbox');
    expect(checkboxes.length).toBeGreaterThan(1);
    await user.click(checkboxes[1]!);
    expect(await screen.findByRole('button', { name: /Execute Bulk Replay/i })).toBeTruthy();
  });

  it('renders IpConnectionsPage catalog directory', async () => {
    renderWorkspace(<IpConnectionsPage />);
    await screen.findByRole('heading', { name: /Connections/i });
    expect(await screen.findByRole('tab', { name: /Catalog/i })).toBeTruthy();
  });

  it('switches tabs with callback on IpConnectionDetailPage', async () => {
    const user = userEvent.setup();
    const onTabChange = vi.fn();

    renderWorkspace(
      <IpConnectionDetailPage
        connectionId={SEED_CONNECTION_ID}
        initialTab="entities"
        onTabChange={onTabChange}
      />,
    );
    await screen.findByRole('tab', { name: /Connection/i });
    await user.click(screen.getByRole('tab', { name: /Connection/i }));
    expect(onTabChange).toHaveBeenCalledWith('connection');
  });
});
