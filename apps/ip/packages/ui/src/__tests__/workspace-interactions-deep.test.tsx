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
import { IpGemCrosswalkPanel } from '../presentation/gem/IpGemCrosswalkPanel';
import { IpIntervalStreamsPage } from '../presentation/intervals/IpIntervalStreamsPage';
import { DestinationSchemaMonacoEditor } from '../presentation/stitch-mapper/DestinationSchemaMonacoEditor';
import { IpStitchFieldMapperPage } from '../presentation/stitch-mapper/IpStitchFieldMapperPage';
import { IpStitchDetailPage } from '../presentation/stitches/IpStitchDetailPage';
import { IpStitchesPage } from '../presentation/stitches/IpStitchesPage';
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

describe('IpStitchesPage with IpStitchDetailPage workflows', () => {
  it('filters stitches by lifecycle state on IpStitchesPage', async () => {
    const user = userEvent.setup();
    renderDeep(<IpStitchesPage />);

    await screen.findByRole('heading', { name: /^Stitches$/i });
    await user.click(screen.getByRole('button', { name: /^Active \(/i }));
    await user.click(screen.getByRole('button', { name: /^Draft \(/i }));
    await user.click(screen.getByRole('button', { name: /^Paused \(/i }));
    await user.click(screen.getByRole('button', { name: /^All \(/i }));
    expect(screen.getByText(SEED_STITCH.name)).toBeTruthy();
  });

  it('navigates to stitch creation route from IpStitchesPage', async () => {
    const user = userEvent.setup();
    const { harness } = renderDeep(<IpStitchesPage />);

    await screen.findByRole('heading', { name: /^Stitches$/i });
    await user.click(screen.getByRole('button', { name: /Create Stitch/i }));
    expect(harness.navigation.visited).toContain('/tenant/ip/stitches/new');
  });

  it('navigates to field mapper route from IpStitchesPage', async () => {
    const user = userEvent.setup();
    const { harness } = renderDeep(<IpStitchesPage />);

    await screen.findByRole('heading', { name: /^Stitches$/i });
    await user.click(screen.getByRole('button', { name: /Field Mapper/i }));
    expect(harness.navigation.visited).toContain('/tenant/ip/stitches/mapper');
  });

  it('opens the test event dispatch sheet before switching to Execution Runs on IpStitchesPage', async () => {
    const user = userEvent.setup();
    renderDeep(<IpStitchesPage />);

    await screen.findByRole('heading', { name: /^Stitches$/i });
    await user.click(screen.getByRole('button', { name: /Test Dispatch/i }));
    await screen.findByRole('button', { name: /Dispatch Test Event/i });
    const closeBtns = screen.getAllByRole('button', { name: /Close/i });
    await user.click(closeBtns[0]!);

    await user.click(screen.getByRole('tab', { name: /Execution Runs/i }));
    await screen.findByLabelText(/Durable Stitch Runs/i);
  });

  it('switches tabs on IpStitchDetailPage (Pipeline, Executions, Data)', async () => {
    const user = userEvent.setup();
    const onTabChange = vi.fn();
    renderDeep(<IpStitchDetailPage stitchId={SEED_STITCH.id} onTabChange={onTabChange} />);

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

  it('activates ActiveConnectionCard detail view on link click', async () => {
    const user = userEvent.setup();
    const onOpenDetail = vi.fn();

    renderDeep(
      <ActiveConnectionCard
        connection={SEED_CONNECTION}
        catalogApp={SEED_CATALOG_APPS[0]}
        baseUrl="https://api.soopa.local"
        tenantSlug="acme"
        detailHref={`/tenant/ip/connections/${SEED_CONNECTION.id}`}
        onOpenDetail={onOpenDetail}
        onRequestDelete={vi.fn()}
      />,
    );

    await user.click(screen.getByRole('link', { name: SEED_CONNECTION.name }));
    expect(onOpenDetail).toHaveBeenCalledWith(SEED_CONNECTION.id);
  });

  it('activates ActiveConnectionCard detail view on keyboard Enter', () => {
    const onOpenDetail = vi.fn();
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
        baseUrl="https://api.soopa.local"
        tenantSlug="acme"
        detailHref={`/tenant/ip/connections/${SEED_CONNECTION.id}`}
        onOpenDetail={onOpenDetail}
        onRequestDelete={vi.fn()}
      />,
    );

    fireEvent.keyDown(screen.getByRole('article'), { key: 'Enter' });
    expect(onOpenDetail).toHaveBeenCalledWith(SEED_CONNECTION.id);
  });

  it('invokes delete callback on ActiveConnectionCard action button', async () => {
    const user = userEvent.setup();
    const onRequestDelete = vi.fn();

    renderDeep(
      <ActiveConnectionCard
        connection={SEED_CONNECTION}
        catalogApp={SEED_CATALOG_APPS[0]}
        baseUrl="https://api.soopa.local"
        tenantSlug="acme"
        detailHref={`/tenant/ip/connections/${SEED_CONNECTION.id}`}
        onOpenDetail={vi.fn()}
        onRequestDelete={onRequestDelete}
      />,
    );

    await user.click(screen.getByRole('button', { name: /Copy Webhook/i }));
    await user.click(screen.getByRole('button', { name: `Delete ${SEED_CONNECTION.name}` }));
    expect(onRequestDelete).toHaveBeenCalledWith(SEED_CONNECTION);
  });
});

describe('IpGemCrosswalkPanel workflows', () => {
  it('confirms an unmatched destination mapping inline inside IpGemCrosswalkPanel', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const confirmSpy = vi.spyOn(harness.repositories.gem, 'confirmGemMatch');

    renderDeep(<IpGemCrosswalkPanel />, { harness });

    await screen.findByText(/Global Entity Map \(GEM\) Crosswalk/i);
    const editBtn = await screen.findByRole('button', { name: /Confirm|Edit/i });
    await user.click(editBtn);

    const destInput = await screen.findByLabelText(/Destination entity ID for/i);
    await user.clear(destInput);
    await user.type(destInput, 'SAP-EQ-9001');

    const saveBtn = await screen.findByRole('button', { name: /^Save$/i });
    await user.click(saveBtn);

    await waitFor(() => {
      expect(confirmSpy).toHaveBeenCalledWith(
        SEED_TENANT_ID,
        expect.any(String),
        expect.objectContaining({ destEntityId: 'SAP-EQ-9001' }),
      );
    });
  });

  it('triggers crosswalk reconciliation when clicking Reconcile Crosswalk', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const destConnectionId = 'ip_conn_target_02';
    harness.connections.items.push({
      ...SEED_CONNECTION,
      id: destConnectionId,
      name: 'Target ERP Connection',
    });
    const reconcileSpy = vi.spyOn(harness.repositories.gem, 'reconcileGemCrosswalk');

    renderDeep(<IpGemCrosswalkPanel connectionId={SEED_CONNECTION_ID} />, { harness });

    const toggleBtn = await screen.findByRole('button', { name: /Reconcile Crosswalk/i });
    await user.click(toggleBtn);

    const domainInput = await screen.findByLabelText(/^Entity Domain$/i);
    await user.type(domainInput, 'device');

    const destTrigger = screen.getByLabelText(/^Target Connection$/i);
    await user.click(destTrigger);
    const destOption = await screen.findByRole('option', { name: /Target ERP Connection/i });
    await user.click(destOption);

    const keyInput = screen.getByLabelText(/^Natural Key Field$/i);
    await user.type(keyInput, 'serial_number');

    const runBtn = await screen.findByRole('button', { name: /Run Reconciliation/i });
    await user.click(runBtn);

    await waitFor(() => {
      expect(reconcileSpy).toHaveBeenCalledWith(
        SEED_TENANT_ID,
        expect.objectContaining({
          entityDomain: 'device',
          sourceConnectionId: SEED_CONNECTION_ID,
          destConnectionId,
          naturalKeyField: 'serial_number',
        }),
      );
    });
  });

  it('rejects crosswalk reconciliation when source equals target connection', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const reconcileSpy = vi.spyOn(harness.repositories.gem, 'reconcileGemCrosswalk');

    renderDeep(<IpGemCrosswalkPanel connectionId={SEED_CONNECTION_ID} />, { harness });

    const toggleBtn = await screen.findByRole('button', { name: /Reconcile Crosswalk/i });
    await user.click(toggleBtn);

    await user.type(await screen.findByLabelText(/^Entity Domain$/i), 'device');
    await user.click(screen.getByLabelText(/^Target Connection$/i));
    await user.click(await screen.findByRole('option', { name: new RegExp(SEED_CONNECTION.name) }));
    await user.type(screen.getByLabelText(/^Natural Key Field$/i), 'serial_number');

    await user.click(await screen.findByRole('button', { name: /Run Reconciliation/i }));
    expect(reconcileSpy).not.toHaveBeenCalled();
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
      expect(saveSpecSpy).toHaveBeenCalledWith(
        SEED_TENANT_ID,
        expect.objectContaining({
          targetConnectionId: SEED_CONNECTION_ID,
          targetEntityName: 'records_alpha',
          isActive: true,
        }),
      );
      expect(registerStitchSpy).toHaveBeenCalledWith(
        SEED_TENANT_ID,
        expect.objectContaining({
          blueprintId: 'platform.entity_destination_sync',
          bindings: { destination: [SEED_CONNECTION_ID] },
          mappingSpecId: expect.any(String),
          status: 'ACTIVE',
        }),
      );
    });
    expect(await screen.findByText(/Open Stitch/i)).toBeTruthy();
  });

  it('shows unresolved GEM banner after server preview in IpStitchFieldMapperPage', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const previewSpy = vi
      .spyOn(harness.repositories.mappingSpecs, 'previewMappingSpec')
      .mockResolvedValue({
        ok: true,
        value: {
          projectedPayload: { status: 'ACTIVE' },
          unresolvedGemFields: [
            {
              targetField: 'asset_ref',
              entityDomain: 'ASSET',
              sourceValue: 'SRC-01',
            },
          ],
        },
      });

    renderDeep(
      <IpStitchFieldMapperPage
        initialSourceConnectionId={SEED_CONNECTION_ID}
        initialStreamName="records_alpha"
        initialTargetConnectionId={SEED_CONNECTION_ID}
        initialTargetTopic="records_alpha"
      />,
      { harness },
    );

    const previewBtn = await screen.findByRole('button', { name: /Test Preview/i });
    await waitFor(() => {
      expect(previewBtn.hasAttribute('disabled')).toBe(false);
    });
    await user.click(previewBtn);

    await waitFor(() => {
      expect(previewSpy).toHaveBeenCalledWith(
        SEED_TENANT_ID,
        expect.objectContaining({
          sourceConnectionId: SEED_CONNECTION_ID,
          targetConnectionId: SEED_CONNECTION_ID,
        }),
      );
    });
    expect(await screen.findByText(/1 GEM lookup field\(s\) unresolved/i)).toBeTruthy();
    expect(screen.getByPlaceholderText(/Sample destination ID/i)).toBeTruthy();
  });

  it('triggers batch sync for selected entities in ConnectionEntitiesSyncTab', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const syncSpy = vi.spyOn(harness.repositories.syncRuns, 'triggerSyncRun');

    renderDeep(
      <ConnectionEntitiesSyncTab
        connectionId={SEED_CONNECTION_ID}
        connection={SEED_CONNECTION}
        onProblem={() => undefined}
      />,
      { harness },
    );

    await screen.findByRole('button', { name: /Inspect records_alpha/i });
    const syncBtn = await screen.findByRole('button', { name: /Sync Selected \(1\)/i });
    await user.click(syncBtn);
    await waitFor(() => {
      expect(syncSpy).toHaveBeenCalledWith(
        SEED_TENANT_ID,
        SEED_CONNECTION_ID,
        expect.objectContaining({
          streamName: 'records_alpha',
        }),
      );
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
