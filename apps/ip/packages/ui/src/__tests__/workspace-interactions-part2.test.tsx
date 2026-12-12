// @vitest-environment jsdom
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { IpCapability } from '../domain/capabilities';
import { TraceStatus } from '../domain/enums';
import { ConnectionEntitiesSyncTab } from '../presentation/connections/ConnectionEntitiesSyncTab';
import { ConnectionOverviewTab } from '../presentation/connections/ConnectionOverviewTab';
import { IpConnectionsPage } from '../presentation/connections/IpConnectionsPage';
import { DailyCompletenessRibbonPanel } from '../presentation/intervals/DailyCompletenessRibbonPanel';
import { IpIntervalStreamsPage } from '../presentation/intervals/IpIntervalStreamsPage';
import { IpOverviewPage } from '../presentation/overview/IpOverviewPage';
import { NormalizedEntityDataTable } from '../presentation/records/NormalizedEntityDataTable';
import { DestinationSchemaSheet } from '../presentation/stitch-mapper/DestinationSchemaSheet';
import { IpStitchRunPage } from '../presentation/stitches/IpStitchRunPage';
import { IpTracesTimelinePage } from '../presentation/traces/IpTracesTimelinePage';
import { IpTraceWaterfallPage } from '../presentation/traces/IpTraceWaterfallPage';
import { IpUIProvider } from '../provider/IpUIProvider';
import {
  createInMemoryIpWorkspaceSeed,
  SEED_CONNECTION,
  SEED_CONNECTION_ID,
  SEED_DAILY_TOU_ROLLUPS,
  SEED_DASHBOARD_SUMMARY,
  SEED_INTERVAL_COMPLETENESS,
  SEED_SERVICE_DATE,
  SEED_STITCH_RUN,
  SEED_TENANT_ID,
  SEED_TRACE_ID,
} from '../testing';

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === 'undefined') {
    globalThis.ResizeObserver = class ResizeObserver {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    };
  }
  if (typeof Element !== 'undefined' && !Element.prototype.scrollIntoView) {
    Element.prototype.scrollIntoView = () => {};
  }
});

afterEach(() => {
  cleanup();
});

const ALL_CAPS: readonly string[] = [
  IpCapability.RECORDS_CANONICAL_READ,
  IpCapability.RECORDS_RAW_READ,
  IpCapability.TRACES_READ,
  IpCapability.SYNC_TRIGGER,
  IpCapability.FLOWS_READ,
  IpCapability.FLOWS_WRITE,
];

function renderWorkspace(ui: React.ReactElement, harness = createInMemoryIpWorkspaceSeed()) {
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
          capabilities={ALL_CAPS}
        >
          {ui}
        </IpUIProvider>
      </QueryClientProvider>,
    ),
  };
}

describe('Connections with entities sync interactive flows', () => {
  it('filters entities, toggles active switch, resets checkpoint, removes entity in ConnectionEntitiesSyncTab', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const updateSpy = vi.spyOn(harness.repositories.entities, 'updateEntity');
    const resetSpy = vi.spyOn(harness.repositories.entities, 'resetCheckpoint');
    const removeSpy = vi.spyOn(harness.repositories.entities, 'removeEntity');

    renderWorkspace(
      <ConnectionEntitiesSyncTab
        connectionId={SEED_CONNECTION_ID}
        connection={SEED_CONNECTION}
        onProblem={() => undefined}
      />,
      harness,
    );

    await screen.findByRole('button', { name: /Inspect records_alpha/i }, { timeout: 5000 });

    const searchInput = screen.getByLabelText(/Search subscribed entities/i);
    await user.type(searchInput, 'records_alpha');
    await user.clear(searchInput);

    const activeSwitch = screen.getByRole('switch', {
      name: /Toggle sync for records_alpha/i,
    });
    await user.click(activeSwitch);
    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith(SEED_TENANT_ID, SEED_CONNECTION_ID, 'records_alpha', {
        isEnabled: false,
      });
    });

    const moreMenuBtn = screen.getByRole('button', {
      name: /More actions for records_alpha/i,
    });
    await user.click(moreMenuBtn);
    const resetItem = await screen.findByRole('menuitem', { name: /Reset Checkpoint/i });
    await user.click(resetItem);
    const confirmReset = await screen.findByRole('button', { name: /Reset Checkpoint/i });
    await user.click(confirmReset);
    await waitFor(() => {
      expect(resetSpy).toHaveBeenCalledTimes(1);
    });

    await user.click(screen.getByRole('button', { name: /More actions for records_alpha/i }));
    const removeItem = await screen.findByRole('menuitem', { name: /Remove Entity/i });
    await user.click(removeItem);
    const confirmRemove = await screen.findByRole('button', { name: /Remove Entity/i });
    await user.click(confirmRemove);
    await waitFor(() => {
      expect(removeSpy).toHaveBeenCalledTimes(1);
    });
  }, 30000);

  it('saves updated connection name in ConnectionOverviewTab', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const updateSpy = vi.spyOn(harness.repositories.connections, 'updateConnection');

    renderWorkspace(
      <ConnectionOverviewTab
        connection={SEED_CONNECTION}
        onProblem={() => undefined}
        onDeactivated={() => undefined}
      />,
      harness,
    );

    const nameInput = await screen.findByLabelText(/^Name$/i);
    await user.clear(nameInput);
    await user.type(nameInput, 'Renamed Grid Source');

    await user.click(screen.getByRole('button', { name: /Save Changes/i }));
    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('connects a catalog app before deleting an active connection on IpConnectionsPage', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const deleteSpy = vi.spyOn(harness.repositories.connections, 'deleteConnection');

    renderWorkspace(<IpConnectionsPage />, harness);

    await screen.findByRole('heading', { name: /Connections/i });
    const connectBtns = await screen.findAllByRole('button', { name: /Connect|Add Another/i });
    await user.click(connectBtns[0]!);
    expect(harness.navigation.visited.some((v) => v.includes('/connections/new'))).toBe(true);

    await user.click(screen.getByRole('tab', { name: /Active Connections/i }));
    await screen.findByText(SEED_CONNECTION.name);

    await user.click(screen.getByRole('button', { name: `Delete ${SEED_CONNECTION.name}` }));
    const confirmDelete = await screen.findByRole('button', { name: /^Delete Connection$/i });
    await user.click(confirmDelete);
    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledTimes(1);
    });
  });
});

describe('Traces timeline, waterfall stages, overview flows', () => {
  it('filters traces by correlation before executing bulk replay on selected trace', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const bulkReplaySpy = vi.spyOn(harness.repositories.traces, 'bulkReplayTransactions');

    renderWorkspace(<IpTracesTimelinePage />, harness);

    await screen.findByRole('heading', { name: /Traces/i });

    const searchInput = screen.getByLabelText(/Business Correlation Key/i);
    await user.type(searchInput, 'REC-77410{Enter}');
    await user.clear(searchInput);

    const checkboxes = await screen.findAllByRole('checkbox');
    expect(checkboxes.length).toBeGreaterThan(1);
    await user.click(checkboxes[1]!);

    const bulkBtn = await screen.findByRole('button', { name: /Execute Bulk Replay/i });
    await user.click(bulkBtn);

    const confirmBtn = await screen.findByRole('button', { name: /Dispatch Replay/i });
    await user.click(confirmBtn);
    await waitFor(() => {
      expect(bulkReplaySpy).toHaveBeenCalledTimes(1);
    });
  });

  it('switches across Records tab with Pipeline Step Bar stages on IpTraceWaterfallPage', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();

    renderWorkspace(<IpTraceWaterfallPage traceId={SEED_TRACE_ID} />, harness);
    await screen.findAllByText(/REC-77410/i);
    expect(screen.getByText('Run Summary')).toBeTruthy();
    expect(screen.getByText('Synced Records')).toBeTruthy();

    await user.click(screen.getByRole('tab', { name: /^Pipeline$/i }));

    await user.click(screen.getByRole('button', { name: /1\.\s*Inbound/i }));
    expect(screen.getByText('Inbound Overview')).toBeTruthy();
    expect(screen.getByText('Request')).toBeTruthy();
    expect(screen.getByText('Response')).toBeTruthy();

    await user.click(screen.getByRole('button', { name: /2\.\s*Stitch Routing/i }));
    expect(screen.getByText('MATCHED')).toBeTruthy();

    await user.click(screen.getByRole('button', { name: /3\.\s*Outbound/i }));
    expect(screen.getByText('Outbound Overview')).toBeTruthy();
    expect(screen.getByText('Request')).toBeTruthy();
    expect(screen.getByText('Response')).toBeTruthy();
  });

  it('navigates from IpOverviewPage stalled banner, failed KPI card, activity row action', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    vi.spyOn(harness.repositories.dashboard, 'getDashboardSummary').mockResolvedValue({
      ok: true,
      value: {
        ...SEED_DASHBOARD_SUMMARY,
        kpis: {
          ...SEED_DASHBOARD_SUMMARY.kpis,
          failedTraces: 3,
          stalledTraces: 2,
          failedByStage: {
            ingest: 1,
            replica: 0,
            normalize: 1,
            hydrate: 0,
            dispatch: 1,
          },
        },
      },
    });

    renderWorkspace(<IpOverviewPage />, harness);

    const stalledBtn = await screen.findByRole('button', { name: /Inspect Stalled/i });
    await user.click(stalledBtn);
    expect(harness.navigation.visited).toContain(`/tenant/ip/traces?status=${TraceStatus.PENDING}`);

    const failedCard = screen.getAllByText(/^Failed$/)[0]!;
    await user.click(failedCard);
    expect(harness.navigation.visited).toContain(`/tenant/ip/traces?status=${TraceStatus.FAILED}`);

    const inspectButtons = screen.getAllByRole('button', { name: /Inspect trace/i });
    await user.click(inspectButtons[0]!);
    expect(harness.navigation.visited.some((v) => v.startsWith('/tenant/ip/traces/'))).toBe(true);
  });
});

describe('Intervals, schema sheet, record views, stitch run page', () => {
  it('inspects 96-slot curve drawer then submits settlement receipt on IpIntervalStreamsPage', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    vi.spyOn(harness.repositories.intervals, 'getDailyTouRollups').mockResolvedValue({
      ok: true,
      value: [
        {
          ...SEED_DAILY_TOU_ROLLUPS[0]!,
          connectionId: SEED_CONNECTION_ID,
          deliveryReceiptId: null,
        },
      ],
    });
    const receiptSpy = vi.spyOn(harness.repositories.intervals, 'recordSettlementReceipt');

    renderWorkspace(
      <IpIntervalStreamsPage
        initialConnectionId={SEED_CONNECTION_ID}
        initialServiceDate={SEED_SERVICE_DATE}
      />,
      harness,
    );

    await screen.findByText(/Time-of-Use Rollups/i);

    const curveBtns = await screen.findAllByRole('button', { name: /Inspect 96-Slot Curve/i });
    await user.click(curveBtns[0]!);
    await screen.findByText(/Device 96-Slot Load Curve/i);

    const closeBtns = screen.getAllByRole('button', { name: /Close/i });
    await user.click(closeBtns[closeBtns.length - 1]!);

    const receiptBtns = await screen.findAllByRole('button', { name: /Record Receipt/i });
    await user.click(receiptBtns[0]!);
    const submitBtn = await screen.findByRole('button', { name: /Save Receipt/i });
    await user.click(submitBtn);
    await waitFor(() => {
      expect(receiptSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('toggles feeder selection in DailyCompletenessRibbonPanel', async () => {
    const user = userEvent.setup();
    const onSelectFeeder = vi.fn();
    const firstFeederId = SEED_INTERVAL_COMPLETENESS[0]!.feederId;

    renderWorkspace(
      <DailyCompletenessRibbonPanel
        items={SEED_INTERVAL_COMPLETENESS}
        selectedFeederId={firstFeederId}
        onSelectFeeder={onSelectFeeder}
        serviceDate={SEED_SERVICE_DATE}
      />,
    );

    await user.click(screen.getByRole('button', { name: /Clear Feeder Filter/i }));
    expect(onSelectFeeder).toHaveBeenCalledWith(null);
  });

  it('renders pipeline steps on IpStitchRunPage', async () => {
    renderWorkspace(<IpStitchRunPage runId={SEED_STITCH_RUN.runId} />);
    await screen.findByText(/Validate Canonical Record/i);
    expect(screen.getByText(/All Step Runs/i)).toBeTruthy();
  });

  it('updates topic then invokes apply callback in DestinationSchemaSheet', async () => {
    const user = userEvent.setup();
    const onApply = vi.fn().mockResolvedValue(undefined);
    const onTopicChange = vi.fn();

    renderWorkspace(
      <DestinationSchemaSheet
        open
        onOpenChange={() => undefined}
        pendingCustomTopic="billing_events"
        onPendingCustomTopicChange={onTopicChange}
        customContractJson='{"id":"1"}'
        onCustomContractJsonChange={() => undefined}
        onClearCustomContract={() => undefined}
        isSaving={false}
        onApplyAndSelect={onApply}
      />,
    );

    await user.type(screen.getByLabelText(/Destination Entity/i), '_v2');
    expect(onTopicChange).toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: /Apply & Select/i }));
    expect(onApply).toHaveBeenCalledTimes(1);
  });

  it('filters normalized records in NormalizedEntityDataTable', async () => {
    const user = userEvent.setup();
    renderWorkspace(
      <NormalizedEntityDataTable
        connectionId={SEED_CONNECTION_ID}
        streamName="records_alpha"
        primaryKey={['source_id']}
      />,
    );
    const tableSearch = (await screen.findByPlaceholderText(/Search/i)) as HTMLInputElement;
    await waitFor(() => {
      expect(tableSearch.disabled).toBe(false);
    });
    await user.type(tableSearch, 'REC');
    expect(tableSearch.value).toBe('REC');
    await user.clear(tableSearch);
  });
});
