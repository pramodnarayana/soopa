// @vitest-environment jsdom
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { IpCapability } from '../domain/capabilities';
import { ConnectionOverviewTab } from '../presentation/connections/ConnectionOverviewTab';
import { CreateConnectionPage } from '../presentation/connections/CreateConnectionPage';
import { SimulatorEntityFormView } from '../presentation/connections/SimulatorEntityFormView';
import { RecordDetail } from '../presentation/records/RecordDetail';
import { RecordsTable } from '../presentation/records/RecordsTable';
import { IpStitchFieldMapperPage } from '../presentation/stitch-mapper/IpStitchFieldMapperPage';
import { CreateStitchPage } from '../presentation/stitches/CreateStitchPage';
import { EditStitchPage } from '../presentation/stitches/EditStitchPage';
import { IpStitchDefinitionPage } from '../presentation/stitches/IpStitchDefinitionPage';
import { IpTraceWaterfallPage } from '../presentation/traces/IpTraceWaterfallPage';
import { ConfigureTransformationSheet } from '../presentation/transformations/ConfigureTransformationSheet';
import { IpUIProvider } from '../provider/IpUIProvider';
import {
  createInMemoryIpWorkspaceSeed,
  SEED_CONNECTION,
  SEED_CONNECTION_ID,
  SEED_STITCH,
  SEED_TENANT_ID,
  SEED_TRACE,
  SEED_TRACE_ID,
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

const ALL_IP_CAPABILITIES: readonly string[] = [
  IpCapability.RECORDS_CANONICAL_READ,
  IpCapability.RECORDS_RAW_READ,
  IpCapability.TRACES_READ,
  IpCapability.SYNC_TRIGGER,
  IpCapability.FLOWS_READ,
  IpCapability.FLOWS_WRITE,
];

function renderInteractive(
  ui: React.ReactElement,
  options?: {
    readonly harness?: ReturnType<typeof createInMemoryIpWorkspaceSeed>;
    readonly capabilities?: readonly string[];
    readonly isPlatformAdmin?: boolean;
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
          tenantSlug="test-tenant"
          logger={new RecordingLoggerFake()}
          capabilities={options?.capabilities ?? ALL_IP_CAPABILITIES}
          isPlatformAdmin={options?.isPlatformAdmin}
        >
          {ui}
        </IpUIProvider>
      </QueryClientProvider>,
    ),
  };
}

describe('Zero-modal full-page forms (CreateConnectionPage, CreateStitchPage, EditStitchPage, SimulatorEntityFormView)', () => {
  it('creates a connection end-to-end on CreateConnectionPage with pre-flight verification', async () => {
    const user = userEvent.setup();
    const onCreated = vi.fn();
    renderInteractive(<CreateConnectionPage initialAppId="acme_source" onCreated={onCreated} />);

    const nameInput = await screen.findByLabelText(/Connection Name/i);
    await user.clear(nameInput);
    await user.type(nameInput, 'North Grid AMI Primary');

    const secretInput = screen.getByLabelText(/Client Secret/i, { selector: 'input' });
    await user.type(secretInput, 'sk_test_123456789');

    await user.click(screen.getByRole('button', { name: /Test Connection/i }));
    await waitFor(() => {
      expect(screen.getByText(/Pre-Flight Passed/i)).toBeTruthy();
    });

    await user.click(screen.getByRole('button', { name: /Create Connection/i }));
    await waitFor(() => {
      expect(onCreated).toHaveBeenCalledTimes(1);
    });
  });

  it('validates before registering a Stitch on full-page CreateStitchPage', async () => {
    const user = userEvent.setup();
    const onCreated = vi.fn();
    const harness = createInMemoryIpWorkspaceSeed();

    renderInteractive(<CreateStitchPage onCreated={onCreated} />, { harness });

    const nameInput = await screen.findByLabelText(/Pipeline Name/i);
    await user.type(nameInput, 'Gold Standard Telemetry Sync');

    const canonicalInput = screen.getByLabelText(/L3 Canonical Event Type/i);
    await user.clear(canonicalInput);
    await user.click(screen.getByRole('button', { name: /Register Stitch/i }));
    await waitFor(() => {
      expect(screen.getByText(/L3 canonical event type is required/i)).toBeTruthy();
    });
    expect(onCreated).not.toHaveBeenCalled();

    await user.type(canonicalInput, 'telemetry.sensor_reading.v1');
    await user.click(screen.getByRole('button', { name: /Register Stitch/i }));
    await waitFor(() => {
      expect(onCreated).toHaveBeenCalledTimes(1);
    });
  });

  it('hydrates then updates an existing Stitch on full-page EditStitchPage', async () => {
    const user = userEvent.setup();
    const onSaved = vi.fn();
    const harness = createInMemoryIpWorkspaceSeed();

    renderInteractive(<EditStitchPage stitchId={SEED_STITCH.id} onSaved={onSaved} />, { harness });

    const editName = await screen.findByLabelText(/Pipeline Name/i);
    await user.clear(editName);
    await user.type(editName, 'Renamed Telemetry Sync');
    await user.click(screen.getByRole('button', { name: /Save Changes/i }));

    await waitFor(() => {
      expect(onSaved).toHaveBeenCalledWith(
        expect.objectContaining({ id: SEED_STITCH.id, name: 'Renamed Telemetry Sync' }),
      );
    });
  });

  it('validates before creating a Simulator entity on full-page SimulatorEntityFormView', async () => {
    const user = userEvent.setup();
    const onEntitySaved = vi.fn();
    const onCancel = vi.fn();

    renderInteractive(
      <SimulatorEntityFormView
        connectionId={SEED_CONNECTION_ID}
        onProblem={() => undefined}
        onCancel={onCancel}
        onEntitySaved={onEntitySaved}
      />,
    );

    await user.click(screen.getByRole('button', { name: /Create Entity/i }));
    await waitFor(() => {
      expect(screen.getByText(/Please enter an entity name/i)).toBeTruthy();
    });
    expect(onEntitySaved).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText(/Entity Name/i), 'meter_intervals');
    await user.click(screen.getByRole('button', { name: /Create Entity/i }));
    await waitFor(() => {
      expect(onEntitySaved).toHaveBeenCalledWith(
        expect.objectContaining({ entityName: 'meter_intervals' }),
      );
    });
  });
});

describe('ConfirmActionDialog PDP capability gating', () => {
  it('requires explicit confirmation before deactivating or deleting a connection', async () => {
    const user = userEvent.setup();
    const onDeactivated = vi.fn();
    const onDeleted = vi.fn();

    renderInteractive(
      <ConnectionOverviewTab
        connection={SEED_CONNECTION}
        onProblem={() => undefined}
        onDeactivated={onDeactivated}
        onDeleted={onDeleted}
      />,
    );

    await user.click(screen.getByRole('button', { name: /Deactivate Connection/i }));
    expect(onDeactivated).not.toHaveBeenCalled();

    const confirmButtons = await screen.findAllByRole('button', { name: /Deactivate Connection/i });
    await user.click(confirmButtons[confirmButtons.length - 1]!);
    await waitFor(() => {
      expect(onDeactivated).toHaveBeenCalledTimes(1);
    });
  });

  it('hides L1/L2 wire stages in RecordDetail without ip:records:raw:read', async () => {
    renderInteractive(
      <RecordDetail record={SEED_TRACE.normalizedRecords[0]!} entityName="Invoice" />,
      {
        capabilities: [IpCapability.RECORDS_CANONICAL_READ],
        isPlatformAdmin: false,
      },
    );

    await waitFor(() => {
      expect(screen.getByText('Outbound')).toBeTruthy();
    });

    expect(screen.queryByRole('button', { name: /^Inbound$/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Replica$/i })).toBeNull();
  });

  it('hides replay controls in loaded IpTraceWaterfallPage without ip:flows:write', async () => {
    renderInteractive(<IpTraceWaterfallPage traceId={SEED_TRACE_ID} />, {
      capabilities: [IpCapability.TRACES_READ],
      isPlatformAdmin: false,
    });

    // Wait for the waterfall trace to finish loading before asserting controls are hidden.
    const matches = await screen.findAllByText(/REC-77410/i);
    expect(matches.length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /Deterministic Replay/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Modify & Replay/i })).toBeNull();
  });

  it('renders fail-closed restricted state on write routes when ip:flows:write is absent', () => {
    const readOnly = { capabilities: [IpCapability.FLOWS_READ], isPlatformAdmin: false };

    const createConn = renderInteractive(<CreateConnectionPage />, readOnly);
    expect(screen.getByText(/Required capability:/i)).toBeTruthy();
    expect(screen.getByText(IpCapability.FLOWS_WRITE)).toBeTruthy();
    createConn.unmount();

    const createStitch = renderInteractive(<CreateStitchPage />, readOnly);
    expect(screen.getByText(/Required capability:/i)).toBeTruthy();
    expect(screen.getByText(IpCapability.FLOWS_WRITE)).toBeTruthy();
    createStitch.unmount();

    const editStitch = renderInteractive(<EditStitchPage stitchId={SEED_STITCH.id} />, readOnly);
    expect(screen.getByText(/Required capability:/i)).toBeTruthy();
    expect(screen.getByText(IpCapability.FLOWS_WRITE)).toBeTruthy();
    editStitch.unmount();

    renderInteractive(<IpStitchFieldMapperPage />, readOnly);
    expect(screen.getByText(/Required capability:/i)).toBeTruthy();
    expect(screen.getByText(IpCapability.FLOWS_WRITE)).toBeTruthy();
  });

  it('requires ConfirmActionDialog before triggering deterministic replay when authorized', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const replaySpy = vi.spyOn(harness.repositories.traces, 'replayTransaction');

    renderInteractive(<IpTraceWaterfallPage traceId={SEED_TRACE_ID} />, {
      harness,
      capabilities: [
        IpCapability.TRACES_READ,
        IpCapability.RECORDS_RAW_READ,
        IpCapability.FLOWS_WRITE,
      ],
    });

    const triggerBtn = await screen.findByRole('button', { name: /Deterministic Replay/i });
    await user.click(triggerBtn);
    expect(replaySpy).not.toHaveBeenCalled();

    const confirmBtn = await screen.findByRole('button', { name: /Confirm Replay/i });
    await user.click(confirmBtn);
    await waitFor(() => {
      expect(replaySpy).toHaveBeenCalledTimes(1);
    });
  });

  it('opens the ModifyAndReplaySheet drawer to dispatch a replay with overrides', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const replaySpy = vi.spyOn(harness.repositories.traces, 'replayTransaction');

    renderInteractive(<IpTraceWaterfallPage traceId={SEED_TRACE_ID} />, {
      harness,
      capabilities: [
        IpCapability.TRACES_READ,
        IpCapability.RECORDS_RAW_READ,
        IpCapability.FLOWS_WRITE,
      ],
    });

    const modifyBtn = await screen.findByRole('button', { name: /Modify & Replay/i });
    await user.click(modifyBtn);

    const dialogTitle = await screen.findByText(/Modify & Replay Payload Studio/i);
    expect(dialogTitle).toBeTruthy();

    const executeBtn = screen.getByRole('button', { name: /Execute Modified Replay/i });
    await user.click(executeBtn);
    await waitFor(() => {
      expect(replaySpy).toHaveBeenCalledTimes(1);
    });
  });

  it('requires explicit confirmation before permanently deleting a connection', async () => {
    const user = userEvent.setup();
    const onDeleted = vi.fn();

    renderInteractive(
      <ConnectionOverviewTab
        connection={SEED_CONNECTION}
        onProblem={() => undefined}
        onDeactivated={() => undefined}
        onDeleted={onDeleted}
      />,
    );

    await user.click(screen.getByRole('button', { name: /Delete Connection/i }));
    expect(onDeleted).not.toHaveBeenCalled();

    const confirmButtons = await screen.findAllByRole('button', { name: /Delete Connection/i });
    await user.click(confirmButtons[confirmButtons.length - 1]!);
    await waitFor(() => {
      expect(onDeleted).toHaveBeenCalledTimes(1);
    });
  });

  it('omits RETRY_INGEST from ModifyAndReplaySheet when ip:records:raw:read is absent', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();

    renderInteractive(<IpTraceWaterfallPage traceId={SEED_TRACE_ID} />, {
      harness,
      capabilities: [IpCapability.TRACES_READ, IpCapability.FLOWS_WRITE],
      isPlatformAdmin: false,
    });

    await screen.findAllByText(/REC-77410/i);
    const modifyBtn = await screen.findByRole('button', { name: /Modify & Replay/i });
    await user.click(modifyBtn);

    await screen.findByText(/Modify & Replay Payload Studio/i);
    expect(screen.queryByText(/Re-run Inbound/i)).toBeNull();
  });

  it('does not request hydrated raw trace payloads in RecordDetail without ip:records:raw:read', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const getTraceSpy = vi.spyOn(harness.repositories.traces, 'getTrace');

    renderInteractive(
      <RecordDetail record={SEED_TRACE.normalizedRecords[0]!} entityName="Invoice" />,
      {
        harness,
        capabilities: [IpCapability.RECORDS_CANONICAL_READ, IpCapability.TRACES_READ],
        isPlatformAdmin: false,
      },
    );

    await waitFor(() => {
      expect(getTraceSpy).toHaveBeenCalled();
    });
    expect(getTraceSpy).toHaveBeenCalledWith(
      SEED_TENANT_ID,
      SEED_TRACE.normalizedRecords[0]!.traceId,
      false,
      expect.anything(),
    );
  });

  it('selects v2 of a duplicate-ID transformer in ConfigureTransformationSheet to bind version 2', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const bindSpy = vi.spyOn(harness.repositories.transformations, 'bindStreamTransformation');
    const onOpenChange = vi.fn();

    renderInteractive(
      <ConfigureTransformationSheet
        open
        onOpenChange={onOpenChange}
        connectionId={SEED_CONNECTION_ID}
        transformers={SEED_TRANSFORMERS}
      />,
      { harness },
    );

    const transformerTrigger = await screen.findByRole('combobox', {
      name: /Select code transformer/i,
    });
    await user.click(transformerTrigger);
    const v2Option = await screen.findByRole('option', {
      name: /acme\.record_alpha\.to_gem \(v2\)/i,
    });
    await user.click(v2Option);

    await user.click(screen.getByRole('button', { name: /Save Transformation/i }));
    await waitFor(() => {
      expect(bindSpy).toHaveBeenCalledWith(
        SEED_TENANT_ID,
        SEED_CONNECTION_ID,
        'events',
        expect.objectContaining({
          transformationId: 'acme.record_alpha.to_gem',
          transformationVersion: 2,
        }),
      );
    });
  });

  it('stays in Blueprint mode after clicking Reset to Blueprint on IpStitchDefinitionPage with initialTraceId', async () => {
    const user = userEvent.setup();
    renderInteractive(
      <IpStitchDefinitionPage workflowId={SEED_STITCH.workflowId} initialTraceId={SEED_TRACE_ID} />,
    );

    const resetBtn = await screen.findByRole('button', { name: /Reset to Blueprint/i });
    await user.click(resetBtn);

    await waitFor(() => {
      expect(screen.queryByRole('button', { name: /Reset to Blueprint/i })).toBeNull();
    });
    expect(screen.getByRole('button', { name: /View All Executions/i })).toBeTruthy();
  });

  it('keeps the correct expanded record attached by stable row ID when filtering RecordsTable', async () => {
    const user = userEvent.setup();
    const recOne = {
      ...SEED_TRACE.normalizedRecords[0]!,
      id: 'norm_row_alpha',
      sourceId: 'INV-ALPHA',
      canonicalData: { invoiceNumber: 'INV-ALPHA', total: 100, currency: 'USD' },
    };
    const recTwo = {
      ...SEED_TRACE.normalizedRecords[0]!,
      id: 'norm_row_beta',
      sourceId: 'INV-BETA',
      canonicalData: { invoiceNumber: 'INV-BETA', total: 200, currency: 'USD' },
    };

    renderInteractive(<RecordsTable records={[recOne, recTwo]} entityName="Invoices" />);

    await user.click(screen.getByRole('button', { name: /Show details for INV-BETA/i }));
    expect(screen.getByRole('button', { name: /Hide details for INV-BETA/i })).toBeTruthy();

    const searchInput = screen.getByLabelText(/Search invoices/i);
    await user.type(searchInput, 'INV-BETA');

    expect(screen.getByRole('button', { name: /Hide details for INV-BETA/i })).toBeTruthy();
    expect(screen.getAllByText(/INV-BETA/i).length).toBeGreaterThan(0);
  });
});
