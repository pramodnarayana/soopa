// @vitest-environment jsdom
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { IpCapability } from '../domain/capabilities';
import {
  ActiveConnectionCard,
  shouldActivateCardOnKeyDown,
} from '../presentation/connections/ActiveConnectionCard';
import { ConnectionEntitiesSyncTab } from '../presentation/connections/ConnectionEntitiesSyncTab';
import { SimulatorEntitiesSection } from '../presentation/connections/SimulatorEntitiesSection';
import { IpIntervalStreamsPage } from '../presentation/intervals/IpIntervalStreamsPage';
import { DestinationSchemaMonacoEditor } from '../presentation/stitch-mapper/DestinationSchemaMonacoEditor';
import { IpStitchFieldMapperPage } from '../presentation/stitch-mapper/IpStitchFieldMapperPage';
import { IpStitchDefinitionPage } from '../presentation/stitches/IpStitchDefinitionPage';
import { IpStitchesPage } from '../presentation/stitches/IpStitchesPage';
import { IpTransformationsPage } from '../presentation/transformations/IpTransformationsPage';
import { IpUIProvider } from '../provider/IpUIProvider';
import {
  createInMemoryIpWorkspaceSeed,
  SEED_CATALOG_APPS,
  SEED_CONNECTION,
  SEED_CONNECTION_ID,
  SEED_DAILY_TOU_ROLLUPS,
  SEED_SERVICE_DATE,
  SEED_STITCH,
  SEED_TENANT_ID,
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

function renderDeep(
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
          capabilities={options?.capabilities ?? ALL_CAPS}
        >
          {ui}
        </IpUIProvider>
      </QueryClientProvider>,
    ),
  };
}

describe('IpStitchesPage with IpStitchDefinitionPage workflows', () => {
  it('filters stitches by state while navigating to creation or mapper routes on IpStitchesPage', async () => {
    const user = userEvent.setup();
    const { harness } = renderDeep(<IpStitchesPage />);

    await screen.findByRole('heading', { name: /^Stitches$/i });
    await user.click(screen.getByRole('button', { name: /^Active \(/i }));
    await user.click(screen.getByRole('button', { name: /^Paused \(/i }));
    await user.click(screen.getByRole('button', { name: /^All \(/i }));

    await user.click(screen.getByRole('button', { name: /Register Stitch/i }));
    expect(harness.navigation.visited).toContain('/tenant/ip/stitches/new');

    await user.click(screen.getByRole('button', { name: /Stitch & Field Mapper/i }));
    expect(harness.navigation.visited).toContain('/tenant/ip/stitches/mapper');
  });

  it('opens the test event dispatch sheet before switching to Execution Runs on IpStitchesPage', async () => {
    const user = userEvent.setup();
    renderDeep(<IpStitchesPage />);

    await screen.findByRole('heading', { name: /^Stitches$/i });
    await user.click(screen.getByRole('button', { name: /Test Event Dispatch/i }));
    await screen.findByRole('button', { name: /Dispatch Canonical Event/i });
    const closeBtns = screen.getAllByRole('button', { name: /Close/i });
    await user.click(closeBtns[0]!);

    await user.click(screen.getByRole('tab', { name: /Execution Runs/i }));
    await screen.findByLabelText(/Durable Stitch Runs/i);
  });

  it('switches tabs on IpStitchDefinitionPage (Canvas, Executions, Data)', async () => {
    const user = userEvent.setup();
    const onTabChange = vi.fn();
    renderDeep(
      <IpStitchDefinitionPage workflowId={SEED_STITCH.workflowId} onTabChange={onTabChange} />,
    );

    const execTab = await screen.findByRole('tab', { name: /Executions/i });
    await user.click(execTab);
    expect(onTabChange).toHaveBeenCalledWith('executions');

    const dataTab = screen.getByRole('tab', { name: /Data/i });
    await user.click(dataTab);
    expect(onTabChange).toHaveBeenCalledWith('data');
  });
});

describe('SimulatorEntitiesSection with ActiveConnectionCard workflows', () => {
  it('triggers simulated data push for a simulator entity', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const created = await harness.repositories.simulator.createEntity(
      SEED_TENANT_ID,
      SEED_CONNECTION_ID,
      {
        entityName: 'meter_events',
        sampleBlueprint: { id: 'm1', watts: 120 },
      },
    );
    expect(created.ok).toBe(true);
    const pushSpy = vi.spyOn(harness.repositories.simulator, 'simulatePush');

    renderDeep(
      <SimulatorEntitiesSection connectionId={SEED_CONNECTION_ID} onProblem={() => undefined} />,
      { harness },
    );

    await screen.findByText('meter_events');
    await user.click(screen.getAllByRole('button', { name: /Simulate Data/i })[0]!);
    await waitFor(() => {
      expect(pushSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('opens simulator entity edit view before confirming entity deletion', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const created = await harness.repositories.simulator.createEntity(
      SEED_TENANT_ID,
      SEED_CONNECTION_ID,
      {
        entityName: 'meter_events',
        sampleBlueprint: { id: 'm1', watts: 120 },
      },
    );
    expect(created.ok).toBe(true);
    const deleteSpy = vi.spyOn(harness.repositories.simulator, 'deleteEntity');

    renderDeep(
      <SimulatorEntitiesSection connectionId={SEED_CONNECTION_ID} onProblem={() => undefined} />,
      { harness },
    );

    await screen.findByText('meter_events');
    await user.click(screen.getAllByRole('button', { name: /^Edit$/i })[0]!);
    await screen.findByRole('button', { name: /Save Entity/i });
    await user.click(screen.getByRole('button', { name: /Cancel/i }));

    await screen.findByText('meter_events');
    await user.click(screen.getAllByRole('button', { name: /^Delete$/i })[0]!);
    const confirmDeleteBtn = await screen.findByRole('button', { name: /Delete Entity/i });
    await user.click(confirmDeleteBtn);
    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('activates ActiveConnectionCard via link click, keyboard Enter, copy webhook, delete callback', async () => {
    const user = userEvent.setup();
    const onOpenDetail = vi.fn();
    const onRequestDelete = vi.fn();

    expect(shouldActivateCardOnKeyDown({ key: 'Enter', target: 'a', currentTarget: 'a' })).toBe(
      true,
    );
    expect(shouldActivateCardOnKeyDown({ key: 'Enter', target: 'a', currentTarget: 'b' })).toBe(
      false,
    );

    renderDeep(
      <ActiveConnectionCard
        connection={SEED_CONNECTION}
        catalogApp={SEED_CATALOG_APPS[0]}
        appIcon={<span>A</span>}
        baseUrl="https://api.soopa.local"
        tenantSlug="acme"
        detailHref={`/tenant/ip/connections/${SEED_CONNECTION.id}`}
        onOpenDetail={onOpenDetail}
        onRequestDelete={onRequestDelete}
      />,
    );

    await user.click(screen.getByRole('link', { name: SEED_CONNECTION.name }));
    expect(onOpenDetail).toHaveBeenCalledWith(SEED_CONNECTION.id);

    fireEvent.keyDown(screen.getByRole('article'), { key: 'Enter' });
    expect(onOpenDetail).toHaveBeenCalledTimes(2);

    await user.click(screen.getByRole('button', { name: /Copy Webhook/i }));
    await user.click(screen.getByRole('button', { name: `Delete ${SEED_CONNECTION.name}` }));
    expect(onRequestDelete).toHaveBeenCalledWith(SEED_CONNECTION);
  });
});

describe('IpTransformationsPage workflows', () => {
  it('promotes a shadow transformer candidate after explicit confirmation', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const promoteSpy = vi.spyOn(harness.repositories.transformations, 'promoteShadowVersion');

    renderDeep(<IpTransformationsPage initialConnectionId={SEED_CONNECTION_ID} />, { harness });

    const promoteBtn = await screen.findByRole('button', { name: /Promote v2/i });
    await user.click(promoteBtn);

    const confirmBtn = await screen.findByRole('button', { name: /Promote Version/i });
    await user.click(confirmBtn);
    await waitFor(() => {
      expect(promoteSpy).toHaveBeenCalledWith(SEED_TENANT_ID, SEED_CONNECTION_ID, 'records_alpha');
    });
  });

  it('executes a dry-run preview in TransformationWorkbenchPanel', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const previewSpy = vi.spyOn(harness.repositories.transformations, 'previewTransformation');

    renderDeep(<IpTransformationsPage initialConnectionId={SEED_CONNECTION_ID} />, { harness });

    await screen.findByRole('button', { name: /Configure Stream Transformation/i });
    const previewBtn = await screen.findByRole('button', { name: /Run Dry-Run Preview/i });
    await user.click(previewBtn);
    await waitFor(() => {
      expect(previewSpy).toHaveBeenCalledTimes(1);
    });
  });
});

describe('Stitch Field Mapper, Sync Batch Trigger, Settlement Receipt workflows', () => {
  it('formats then clears JSON in DestinationSchemaMonacoEditor', async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const onClear = vi.fn();

    renderDeep(
      <DestinationSchemaMonacoEditor
        value='{"orderId":"O-1"}'
        onChange={onChange}
        onClear={onClear}
      />,
    );

    await user.click(screen.getByRole('button', { name: /Format/i }));
    expect(onChange).toHaveBeenCalledWith('{\n  "orderId": "O-1"\n}');
    await user.click(screen.getByRole('button', { name: /Clear/i }));
    expect(onClear).toHaveBeenCalledTimes(1);
  });

  it('persists mapping spec before registering stitch when deploying from IpStitchFieldMapperPage', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const saveSpecSpy = vi.spyOn(harness.repositories.mappingSpecs, 'saveMappingSpec');
    const registerStitchSpy = vi.spyOn(harness.repositories.stitches, 'registerStitch');

    renderDeep(
      <IpStitchFieldMapperPage
        initialSourceConnectionId={SEED_CONNECTION_ID}
        initialStreamName="records_alpha"
        initialTargetConnectionId={SEED_CONNECTION_ID}
        initialTargetTopic="records_alpha"
      />,
      { harness },
    );

    const autoMapBtn = await screen.findByRole('button', { name: /Auto-Map/i });
    await waitFor(() => {
      expect(autoMapBtn.hasAttribute('disabled')).toBe(false);
    });
    await user.click(autoMapBtn);

    const deployBtn = screen.getByRole('button', { name: /Deploy & Activate Stitch/i });
    await waitFor(() => {
      expect(deployBtn.hasAttribute('disabled')).toBe(false);
    });
    await user.click(deployBtn);

    await waitFor(() => {
      expect(saveSpecSpy).toHaveBeenCalledTimes(1);
      expect(registerStitchSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('triggers batch sync for selected entities in ConnectionEntitiesSyncTab', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const syncSpy = vi.spyOn(harness.repositories.syncRuns, 'triggerSyncRun');

    renderDeep(
      <ConnectionEntitiesSyncTab
        connectionId={SEED_CONNECTION_ID}
        connection={SEED_CONNECTION}
        onOpenTrace={() => undefined}
        onProblem={() => undefined}
      />,
      { harness },
    );

    await screen.findByText('records_alpha');
    const syncBtn = await screen.findByRole('button', { name: /Sync Selected \(1\)/i });
    await user.click(syncBtn);
    await waitFor(() => {
      expect(syncSpy).toHaveBeenCalledTimes(1);
    });
  });

  it('records a downstream settlement receipt on an unsettled TOU rollup', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    vi.spyOn(harness.repositories.intervals, 'getDailyTouRollups').mockResolvedValue({
      ok: true,
      value: [
        {
          ...SEED_DAILY_TOU_ROLLUPS[0]!,
          connectionId: SEED_CONNECTION_ID,
          latestBatchId: SEED_DAILY_TOU_ROLLUPS[0]!.latestBatchId ?? 'bat_unsettled_01',
          deliveryReceiptId: null,
        },
      ],
    });
    const receiptSpy = vi.spyOn(harness.repositories.intervals, 'recordSettlementReceipt');

    renderDeep(
      <IpIntervalStreamsPage
        initialConnectionId={SEED_CONNECTION_ID}
        initialServiceDate={SEED_SERVICE_DATE}
      />,
      { harness },
    );

    const receiptBtn = await screen.findByRole('button', { name: /Record Receipt/i });
    await user.click(receiptBtn);

    const receiptInput = await screen.findByLabelText(/Settlement Receipt ID/i);
    await user.clear(receiptInput);
    await user.type(receiptInput, 'RCPT-9001');

    const saveBtn = screen.getByRole('button', { name: /Save Receipt/i });
    await user.click(saveBtn);
    await waitFor(() => {
      expect(receiptSpy).toHaveBeenCalledWith(SEED_TENANT_ID, expect.any(String), 'RCPT-9001');
    });
  });
});
