// @vitest-environment jsdom
import { type HttpClientPort, ok, StatusTone } from '@soopa/ui';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { HttpStitchRepository } from '../adapters/http/repositories/http-stitch.repository';
import { isNonTerminalRunStatus } from '../application/use-stitch-queries';
import { IpCapability } from '../domain/capabilities';
import {
  FilterOperator,
  PipelineLayer,
  StitchRoutingOutcome,
  StitchRunStatus,
  TraceStatus,
} from '../domain/enums';
import { formatStitchConditionSummary, type StitchCondition } from '../domain/stitch';
import { IpConnectionDetailPage } from '../presentation/connections/IpConnectionDetailPage';
import { IpDataExplorerPage } from '../presentation/records/IpDataExplorerPage';
import { RecordDetail } from '../presentation/records/RecordDetail';
import {
  mapStitchRoutingOutcomeTone,
  mapStitchRunStatusTone,
} from '../presentation/shared/status-mapping';
import {
  ConditionRuleBuilder,
  sanitizeConditionForWire,
} from '../presentation/stitches/ConditionRuleBuilder';
import { CreateStitchPage } from '../presentation/stitches/CreateStitchPage';
import { EditStitchPage } from '../presentation/stitches/EditStitchPage';
import { IpStitchDefinitionPage } from '../presentation/stitches/IpStitchDefinitionPage';
import { IpTraceWaterfallPage } from '../presentation/traces/IpTraceWaterfallPage';
import { IpUIProvider } from '../provider/IpUIProvider';
import {
  createInMemoryIpWorkspaceSeed,
  SEED_CONNECTION_ID,
  SEED_HANDLERS,
  SEED_RUN_ID,
  SEED_STITCH,
  SEED_TENANT_ID,
  SEED_TRACE,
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

const ALL_CAPABILITIES = Object.values(IpCapability);

function renderWithProvider(
  ui: React.ReactElement,
  harness = createInMemoryIpWorkspaceSeed(),
  capabilities?: readonly string[],
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return {
    harness,
    ...render(
      <QueryClientProvider client={queryClient}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          repositories={harness.repositories}
          navigation={harness.navigation}
          tenantId={SEED_TENANT_ID}
          tenantSlug="test-tenant"
          capabilities={capabilities ?? ALL_CAPABILITIES}
          isPlatformAdmin={!capabilities}
        >
          {ui}
        </IpUIProvider>
      </QueryClientProvider>,
    ),
  };
}

describe('Phase 4 Stitch UI Alignment', () => {
  it('fetches registered handlers from GET /ip/handlers via HttpStitchRepository', async () => {
    const getSpy = vi.fn().mockResolvedValue(
      ok([
        {
          id: 'workflow.sync_alpha_to_sink',
          name: 'Sync Alpha to Globex Sink',
          description: 'Dispatches canonical alpha records.',
          priority: 'REALTIME',
          timeout_seconds: 120,
          tags: ['ip.gem'],
        },
      ]),
    );
    const fakeClient: HttpClientPort = {
      request: vi.fn(),
      get: getSpy,
      post: vi.fn(),
      put: vi.fn(),
      patch: vi.fn(),
      delete: vi.fn(),
    };
    const repo = new HttpStitchRepository(fakeClient);
    const res = await repo.listHandlers(SEED_TENANT_ID);

    expect(getSpy).toHaveBeenCalledWith(
      `/api/v1/tenants/${encodeURIComponent(SEED_TENANT_ID)}/ip/handlers`,
      { signal: undefined },
    );
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.value).toHaveLength(1);
      expect(res.value[0]?.id).toBe('workflow.sync_alpha_to_sink');
      expect(res.value[0]?.timeoutSeconds).toBe(120);
      expect(res.value[0]?.tags).toEqual(['ip.gem']);
    }
  });

  it('builds recursive ConditionGroup rules in ConditionRuleBuilder', async () => {
    const user = userEvent.setup();
    let latest: StitchCondition | null = null;

    function ControlledBuilder() {
      const [val, setVal] = React.useState<StitchCondition | null>(null);
      return (
        <ConditionRuleBuilder
          value={val}
          onChange={(next) => {
            latest = next;
            setVal(next);
          }}
        />
      );
    }

    render(<ControlledBuilder />);
    await user.click(screen.getByRole('button', { name: /Add Filter Condition/i }));

    const fieldInput = screen.getByLabelText('Condition field 1');
    const valueInput = screen.getByLabelText('Condition value 1');
    await user.type(fieldInput, 'status');
    await user.type(valueInput, 'APPROVED');

    await user.click(screen.getByRole('button', { name: /Add Group/i }));
    const nestedFields = screen.getAllByLabelText('Condition field 1');
    const nestedValues = screen.getAllByLabelText('Condition value 1');
    await user.type(nestedFields[1] as HTMLElement, 'amount');
    await user.type(nestedValues[1] as HTMLElement, '500');

    const cleaned = sanitizeConditionForWire(latest);
    expect(cleaned).toEqual({
      all: [
        { field: 'status', op: FilterOperator.EQ, value: 'APPROVED' },
        { any: [{ field: 'amount', op: FilterOperator.EQ, value: 500 }] },
      ],
    });
    expect(formatStitchConditionSummary(cleaned)).toBe('status EQ APPROVED AND (amount EQ 500)');
  });

  it('registers a Stitch using handler catalog with routing rule', async () => {
    const user = userEvent.setup();
    const onCreated = vi.fn();
    renderWithProvider(<CreateStitchPage onCreated={onCreated} />);

    await screen.findByText(SEED_HANDLERS[0]!.description);
    await user.type(screen.getByLabelText(/Pipeline Name/i), 'Conditional Alpha Sync');
    await user.click(screen.getByRole('button', { name: /Add Filter Condition/i }));
    await user.type(screen.getByLabelText('Condition field 1'), 'status');
    await user.type(screen.getByLabelText('Condition value 1'), 'APPROVED');

    await user.click(screen.getByRole('button', { name: /Register Stitch/i }));

    await waitFor(() => {
      expect(onCreated).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'Conditional Alpha Sync',
          workflowId: SEED_HANDLERS[0]!.id,
          condition: {
            all: [{ field: 'status', op: FilterOperator.EQ, value: 'APPROVED' }],
          },
        }),
      );
    });
  });

  it('clears routing condition on EditStitchPage preserving target connection', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    harness.stitches.stitches[0] = {
      ...SEED_STITCH,
      name: 'Alpha Sync Pipeline',
      targetConnectionId: SEED_CONNECTION_ID,
      condition: { all: [{ field: 'status', op: FilterOperator.EQ, value: 'APPROVED' }] },
    };
    const onSaved = vi.fn();

    renderWithProvider(<EditStitchPage stitchId={SEED_STITCH.id} onSaved={onSaved} />, harness);

    await screen.findByText('status EQ APPROVED');
    await user.click(screen.getByRole('button', { name: /Clear Filter/i }));
    await user.click(screen.getByRole('button', { name: /Save Changes/i }));

    await waitFor(() => {
      expect(onSaved).toHaveBeenCalledWith(
        expect.objectContaining({
          id: SEED_STITCH.id,
          targetConnectionId: SEED_CONNECTION_ID,
          condition: null,
        }),
      );
    });
  });

  it('renders Stitch routing decisions with filtered reasons on Trace Waterfall', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const openRunSpy = vi.spyOn(harness.navigation, 'toStitchRun');

    renderWithProvider(<IpTraceWaterfallPage traceId={SEED_TRACE_ID} />, harness);

    const l4Tab = await screen.findByRole('tab', { name: /Stitch \/ Workflow/i });
    await user.click(l4Tab);

    expect(await screen.findByText(/Stitch Routing Decisions \(2\)/i)).toBeTruthy();
    expect(screen.getByText('MATCHED')).toBeTruthy();
    expect(screen.getByText('FILTERED')).toBeTruthy();
    expect(screen.getByText('attachments.length > 0 evaluated to false')).toBeTruthy();

    await user.click(screen.getByRole('button', { name: /Open Run/i }));
    expect(openRunSpy).toHaveBeenCalledWith(SEED_RUN_ID);
  });

  it('maps WAITING_ON_DEPENDENCY, SKIPPED, StitchRoutingOutcome tones cleanly', () => {
    expect(mapStitchRunStatusTone(StitchRunStatus.WAITING_ON_DEPENDENCY)).toBe(StatusTone.WARNING);
    expect(mapStitchRunStatusTone(StitchRunStatus.SKIPPED)).toBe(StatusTone.NEUTRAL);
    expect(mapStitchRoutingOutcomeTone(StitchRoutingOutcome.MATCHED)).toBe(StatusTone.HEALTHY);
    expect(mapStitchRoutingOutcomeTone(StitchRoutingOutcome.FILTERED)).toBe(StatusTone.WARNING);
    expect(mapStitchRoutingOutcomeTone(StitchRoutingOutcome.FAILED)).toBe(StatusTone.CRITICAL);
  });

  it('preserves comma-separated IN list typing with decimal numbers in ConditionRuleBuilder', async () => {
    const user = userEvent.setup();
    let latest: StitchCondition | null = {
      all: [
        { field: 'region', op: FilterOperator.IN, value: [] },
        { field: 'amount', op: FilterOperator.GT, value: '' },
      ],
    };

    function ControlledListBuilder() {
      const [val, setVal] = React.useState<StitchCondition | null>(latest);
      return (
        <ConditionRuleBuilder
          value={val}
          onChange={(next) => {
            latest = next;
            setVal(next);
          }}
        />
      );
    }

    render(<ControlledListBuilder />);
    const regionInput = screen.getByLabelText('Condition value 1') as HTMLInputElement;
    const amountInput = screen.getByLabelText('Condition value 2') as HTMLInputElement;

    await user.type(regionInput, 'US, CA, UK');
    await user.type(amountInput, '12.5');

    expect(regionInput.value).toBe('US, CA, UK');
    expect(amountInput.value).toBe('12.5');
    expect(sanitizeConditionForWire(latest)).toEqual({
      all: [
        { field: 'region', op: FilterOperator.IN, value: ['US', 'CA', 'UK'] },
        { field: 'amount', op: FilterOperator.GT, value: 12.5 },
      ],
    });
  });

  it('wraps sibling rules cleanly when switching ALL group to NOT', async () => {
    const user = userEvent.setup();
    let latest: StitchCondition | null = {
      all: [
        { field: 'status', op: FilterOperator.EQ, value: 'VOID' },
        { field: 'amount', op: FilterOperator.LT, value: 0 },
      ],
    };

    function ControlledNotBuilder() {
      const [val, setVal] = React.useState<StitchCondition | null>(latest);
      return (
        <ConditionRuleBuilder
          value={val}
          onChange={(next) => {
            latest = next;
            setVal(next);
          }}
        />
      );
    }

    render(<ControlledNotBuilder />);
    await user.click(screen.getByLabelText('Condition group combinator depth 0'));
    await user.click(await screen.findByRole('option', { name: /NOT \(Negate\)/i }));

    expect(sanitizeConditionForWire(latest)).toEqual({
      not: {
        all: [
          { field: 'status', op: FilterOperator.EQ, value: 'VOID' },
          { field: 'amount', op: FilterOperator.LT, value: 0 },
        ],
      },
    });
  });

  it('hides Open Run actions on Trace Waterfall without flows read capability', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <IpUIProvider
          baseUrl="http://localhost:8000"
          repositories={harness.repositories}
          navigation={harness.navigation}
          tenantId={SEED_TENANT_ID}
          tenantSlug="test-tenant"
          capabilities={[IpCapability.TRACES_READ]}
          isPlatformAdmin={false}
        >
          <IpTraceWaterfallPage traceId={SEED_TRACE_ID} />
        </IpUIProvider>
      </QueryClientProvider>,
    );

    const l4Tab = await screen.findByRole('tab', { name: /Stitch \/ Workflow/i });
    await user.click(l4Tab);

    expect(await screen.findByText(/Stitch Routing Decisions \(2\)/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Open Run/i })).toBeNull();
    expect(screen.queryByRole('button', { name: /Inspect Durable Stitch Runs/i })).toBeNull();
  });

  it('keeps numeric STARTS_WITH prefixes with leading-zero codes as strings', async () => {
    const user = userEvent.setup();
    let latest: StitchCondition | null = {
      all: [
        { field: 'phone', op: FilterOperator.STARTS_WITH, value: '' },
        { field: 'postal_code', op: FilterOperator.EQ, value: '' },
      ],
    };

    function ControlledStringBuilder() {
      const [val, setVal] = React.useState<StitchCondition | null>(latest);
      return (
        <ConditionRuleBuilder
          value={val}
          onChange={(next) => {
            latest = next;
            setVal(next);
          }}
        />
      );
    }

    render(<ControlledStringBuilder />);
    await user.type(screen.getByLabelText('Condition value 1'), '415');
    await user.type(screen.getByLabelText('Condition value 2'), '02138');

    expect(sanitizeConditionForWire(latest)).toEqual({
      all: [
        { field: 'phone', op: FilterOperator.STARTS_WITH, value: '415' },
        { field: 'postal_code', op: FilterOperator.EQ, value: '02138' },
      ],
    });
  });

  it('resyncs draft input text cleanly when deleting preceding predicate row', async () => {
    const user = userEvent.setup();
    let latest: StitchCondition | null = {
      all: [
        { field: 'region', op: FilterOperator.IN, value: ['US'] },
        { field: 'country', op: FilterOperator.IN, value: ['US'] },
      ],
    };

    function ControlledDeleteBuilder() {
      const [val, setVal] = React.useState<StitchCondition | null>(latest);
      return (
        <ConditionRuleBuilder
          value={val}
          onChange={(next) => {
            latest = next;
            setVal(next);
          }}
        />
      );
    }

    render(<ControlledDeleteBuilder />);
    const firstValueInput = screen.getByLabelText('Condition value 1') as HTMLInputElement;
    await user.type(firstValueInput, ',');
    expect(firstValueInput.value).toBe('US,');

    await user.click(screen.getByLabelText('Remove condition rule 1'));

    const remainingValueInput = screen.getByLabelText('Condition value 1') as HTMLInputElement;
    expect(remainingValueInput.value).toBe('US');
  });

  it('renders inline Stitch routing decisions inside RecordDetail', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const traceSpy = vi.spyOn(harness.navigation, 'toTraceDetail');
    const normalizedRecord = SEED_TRACE.normalizedRecords[0]!;

    renderWithProvider(<RecordDetail record={normalizedRecord} entityName="Orders" />, harness);

    const routingBtn = await screen.findByRole('button', { name: /Routing \(2\)/i });
    await user.click(routingBtn);

    expect(await screen.findByText(/Stitch Routing Decisions \(2\)/i)).toBeTruthy();
    expect(screen.getByText('attachments.length > 0 evaluated to false')).toBeTruthy();

    await user.click(screen.getByRole('button', { name: /Pipeline & Replay/i }));
    expect(traceSpy).toHaveBeenCalledWith(normalizedRecord.traceId);
  });

  it('renders interval rollups seamlessly when selecting Interval Readings in DataExplorer', async () => {
    renderWithProvider(
      <IpDataExplorerPage
        initialConnectionId={SEED_CONNECTION_ID}
        initialEntityKey="Interval Readings"
      />,
    );

    expect(await screen.findByText(/Time-of-Use Rollups/i)).toBeTruthy();
    expect(screen.queryByRole('heading', { name: /^Interval Streams$/i })).toBeNull();
  });

  it('renders embedded Transformations tab inside IpConnectionDetailPage', async () => {
    const user = userEvent.setup();
    renderWithProvider(<IpConnectionDetailPage connectionId={SEED_CONNECTION_ID} />);

    const transformTab = await screen.findByRole('tab', { name: /^Transformations$/i });
    await user.click(transformTab);

    expect(await screen.findByText(/^Stream Transformations$/i)).toBeTruthy();
    expect(screen.queryByRole('heading', { name: /^Transformations$/i })).toBeNull();
  });

  it('treats READY with WAITING_ON_DEPENDENCY as non-terminal polling statuses', () => {
    expect(isNonTerminalRunStatus(StitchRunStatus.PENDING)).toBe(true);
    expect(isNonTerminalRunStatus(StitchRunStatus.READY)).toBe(true);
    expect(isNonTerminalRunStatus(StitchRunStatus.RUNNING)).toBe(true);
    expect(isNonTerminalRunStatus(StitchRunStatus.WAITING)).toBe(true);
    expect(isNonTerminalRunStatus(StitchRunStatus.WAITING_ON_DEPENDENCY)).toBe(true);
    expect(isNonTerminalRunStatus(StitchRunStatus.SUCCEEDED)).toBe(false);
    expect(isNonTerminalRunStatus(StitchRunStatus.FAILED)).toBe(false);
    expect(isNonTerminalRunStatus(StitchRunStatus.SKIPPED)).toBe(false);
    expect(isNonTerminalRunStatus(StitchRunStatus.CANCELLED)).toBe(false);
  });

  it('gates connection queries in IpDataExplorerPage for viewer capability profile', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const listConnectionsSpy = vi.spyOn(harness.repositories.connections, 'listConnections');

    renderWithProvider(<IpDataExplorerPage />, harness, [
      IpCapability.RECORDS_CANONICAL_READ,
      IpCapability.TRACES_READ,
    ]);

    expect(await screen.findByText('Data Explorer')).toBeTruthy();
    expect(listConnectionsSpy).not.toHaveBeenCalled();
    expect(screen.queryByLabelText('Filter by connection')).toBeNull();
  });

  it('gates stitch queries in RecordDetail for viewer capability profile', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const listStitchesSpy = vi.spyOn(harness.repositories.stitches, 'listStitches');
    const listRunsSpy = vi.spyOn(harness.repositories.stitches, 'listRuns');

    renderWithProvider(
      <RecordDetail record={SEED_TRACE.normalizedRecords[0]!} entityName="Orders" />,
      harness,
      [IpCapability.RECORDS_CANONICAL_READ, IpCapability.TRACES_READ],
    );

    expect(await screen.findByText(/Trace ID:/i)).toBeTruthy();
    expect(listStitchesSpy).not.toHaveBeenCalled();
    expect(listRunsSpy).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: /Workflow \(Stitches\)/i })).toBeNull();
  });

  it('surfaces failed traces inline inside DataExplorer with trace navigation', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const traceSpy = vi.spyOn(harness.navigation, 'toTraceDetail');
    harness.traces.lineageItems.push({
      traceId: 'ip_trc_failed_pre_norm',
      correlationId: 'CORR-FAIL-01',
      status: TraceStatus.FAILED,
      primaryLayer: PipelineLayer.L1_INGEST,
      createdAt: '2027-01-01T12:00:00Z',
      replayCount: 0,
      parentTraceId: null,
      originalTraceId: null,
    });

    renderWithProvider(<IpDataExplorerPage />, harness);

    const reviewBtn = await screen.findByRole('button', { name: /Review Failed Events/i });
    await user.click(reviewBtn);

    expect(await screen.findByText(/CORR-FAIL-01/i)).toBeTruthy();
    await user.click(screen.getAllByRole('button', { name: /Inspect & Replay/i })[0]!);
    expect(traceSpy).toHaveBeenCalledWith('ip_trc_failed_pre_norm');
  });

  it('navigates from IpConnectionDetailPage Explore Data button to DataExplorer', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const explorerSpy = vi.spyOn(harness.navigation, 'toDataExplorer');

    renderWithProvider(<IpConnectionDetailPage connectionId={SEED_CONNECTION_ID} />, harness);

    const exploreBtn = await screen.findByRole('button', { name: /Explore Data/i });
    await user.click(exploreBtn);

    expect(explorerSpy).toHaveBeenCalledWith(SEED_CONNECTION_ID);
  });

  it('displays Handler metadata inside IpStitchDefinitionPage', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const primaryHandler = SEED_HANDLERS[0]!;

    renderWithProvider(<IpStitchDefinitionPage workflowId={SEED_STITCH.workflowId} />, harness);

    expect(await screen.findByText(`Priority ${primaryHandler.priority}`)).toBeTruthy();
    expect(screen.getByText(primaryHandler.description)).toBeTruthy();
  });

  it('skips handler queries in CreateStitchPage when write capability is absent', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const handlersSpy = vi.spyOn(harness.repositories.stitches, 'listHandlers');
    const connectionsSpy = vi.spyOn(harness.repositories.connections, 'listConnections');
    const specsSpy = vi.spyOn(harness.repositories.mappingSpecs, 'listMappingSpecs');

    renderWithProvider(<CreateStitchPage />, harness, [IpCapability.FLOWS_READ]);

    expect(screen.getByText(/Stitch Registration Restricted/i)).toBeTruthy();
    expect(handlersSpy).not.toHaveBeenCalled();
    expect(connectionsSpy).not.toHaveBeenCalled();
    expect(specsSpy).not.toHaveBeenCalled();
  });

  it('skips stitch queries in EditStitchPage when write capability is absent', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const stitchesSpy = vi.spyOn(harness.repositories.stitches, 'listStitches');
    const connectionsSpy = vi.spyOn(harness.repositories.connections, 'listConnections');
    const specsSpy = vi.spyOn(harness.repositories.mappingSpecs, 'listMappingSpecs');

    renderWithProvider(<EditStitchPage stitchId={SEED_STITCH.id} />, harness, [
      IpCapability.FLOWS_READ,
    ]);

    expect(screen.getByText(/Stitch Modification Restricted/i)).toBeTruthy();
    expect(stitchesSpy).not.toHaveBeenCalled();
    expect(connectionsSpy).not.toHaveBeenCalled();
    expect(specsSpy).not.toHaveBeenCalled();
  });

  it('renders access restricted card in IpDataExplorerPage without canonical read capability', () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const normalizedSpy = vi.spyOn(harness.repositories.records, 'listNormalizedRecords');

    renderWithProvider(<IpDataExplorerPage />, harness, [IpCapability.FLOWS_READ]);

    expect(screen.getByText(/Data Explorer Restricted/i)).toBeTruthy();
    expect(normalizedSpy).not.toHaveBeenCalled();
  });

  it('clears URL entity search parameter from DataExplorer Choose Another Entity action', async () => {
    const user = userEvent.setup();
    const onEntityChange = vi.fn();
    const harness = createInMemoryIpWorkspaceSeed();
    harness.records.normalizedRecords = [];

    renderWithProvider(
      <IpDataExplorerPage initialEntityKey="Invoices" onEntityChange={onEntityChange} />,
      harness,
    );

    const chooseAnotherBtn = await screen.findByRole('button', { name: /Choose Another Entity/i });
    await user.click(chooseAnotherBtn);

    expect(onEntityChange).toHaveBeenCalledWith(undefined);
  });

  it('qualifies failed events banner as tenant-wide when filtered by connection', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    harness.traces.lineageItems.push({
      traceId: 'ip_trc_failed_scope_check',
      correlationId: 'CORR-SCOPE-01',
      status: TraceStatus.FAILED,
      primaryLayer: PipelineLayer.L1_INGEST,
      createdAt: '2027-01-02T12:00:00Z',
      replayCount: 0,
      parentTraceId: null,
      originalTraceId: null,
    });

    renderWithProvider(<IpDataExplorerPage initialConnectionId={SEED_CONNECTION_ID} />, harness);

    expect(await screen.findByText(/\(all connections\)/i)).toBeTruthy();
  });

  it('gates Data tab queries in IpStitchDefinitionPage without canonical read capability', async () => {
    const harness = createInMemoryIpWorkspaceSeed();
    const normalizedSpy = vi.spyOn(harness.repositories.records, 'listNormalizedRecords');

    renderWithProvider(
      <IpStitchDefinitionPage workflowId={SEED_STITCH.workflowId} initialTab="data" />,
      harness,
      [IpCapability.FLOWS_READ],
    );

    expect(await screen.findByText(/Canonical Record Inspection Restricted/i)).toBeTruthy();
    expect(normalizedSpy).not.toHaveBeenCalled();
  });
});
