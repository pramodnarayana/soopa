// @vitest-environment jsdom
import { ok } from '@soopa/ui';
import { RecordingLoggerFake } from '@soopa/ui/testing';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import React from 'react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { HttpDashboardRepository } from '../adapters/http/repositories/http-dashboard.repository';
import { IpCapability } from '../domain/capabilities';
import { IpOverviewPage } from '../presentation/overview/IpOverviewPage';
import { IpUIProvider } from '../provider/IpUIProvider';
import { createInMemoryIpWorkspaceSeed, SEED_DASHBOARD_SUMMARY, SEED_TENANT_ID } from '../testing';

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

function renderWithWorkspace(
  ui: React.ReactElement,
  overrides?: {
    readonly harness?: ReturnType<typeof createInMemoryIpWorkspaceSeed>;
    readonly capabilities?: readonly string[];
  },
) {
  const harness = overrides?.harness ?? createInMemoryIpWorkspaceSeed();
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
          capabilities={
            overrides?.capabilities ?? [
              IpCapability.TRACES_READ,
              IpCapability.FLOWS_READ,
              IpCapability.RECORDS_CANONICAL_READ,
            ]
          }
        >
          {ui}
        </IpUIProvider>
      </QueryClientProvider>,
    ),
  };
}

describe('HttpDashboardRepository contract', () => {
  it('maps /api/v1/tenants/{tenantId}/ip/dashboard wire response', async () => {
    const getSpy = vi.fn().mockResolvedValue(
      ok({
        window: '24h',
        granularity: 'hour',
        window_start: SEED_DASHBOARD_SUMMARY.windowStart,
        window_end: SEED_DASHBOARD_SUMMARY.windowEnd,
        stalled_threshold_minutes: 15,
        kpis: {
          total_traces: 42,
          succeeded_traces: 38,
          failed_traces: 3,
          in_progress_traces: 1,
          stalled_traces: 0,
          replayed_traces: 2,
          success_rate_pct: 90.5,
          active_connections: 4,
          attention_connections: 1,
          active_stitches: 6,
          failed_by_stage: {
            ingest: 1,
            replica: 0,
            normalize: 1,
            hydrate: 0,
            dispatch: 1,
          },
        },
        volume_series: [
          {
            bucket_start: SEED_DASHBOARD_SUMMARY.windowStart,
            bucket_end: SEED_DASHBOARD_SUMMARY.windowEnd,
            total: 42,
            succeeded: 38,
            failed: 3,
            in_progress: 1,
            by_entity_type: [{ entity_type: 'invoice', count: 42 }],
          },
        ],
        entity_type_breakdown: [
          {
            entity_type: 'invoice',
            total_count: 42,
            succeeded_count: 38,
            failed_count: 3,
            in_progress_count: 1,
          },
        ],
        attention_traces: [],
        recent_traces: [],
      }),
    );

    const repo = new HttpDashboardRepository(
      {
        request: vi.fn(),
        get: getSpy,
        post: vi.fn(),
        put: vi.fn(),
        patch: vi.fn(),
        delete: vi.fn(),
      },
      new RecordingLoggerFake(),
    );

    const res = await repo.getDashboardSummary('tnt_demo', '7d');
    expect(getSpy).toHaveBeenCalledWith(
      '/api/v1/tenants/tnt_demo/ip/dashboard',
      expect.objectContaining({ params: { window: '7d' } }),
    );
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.value.kpis.totalTraces).toBe(42);
      expect(res.value.kpis.failedByStage.dispatch).toBe(1);
      expect(res.value.volumeSeries[0]?.byEntityType[0]?.entityType).toBe('invoice');
    }
  });
});

describe('IpOverviewPage interactive workflows', () => {
  it('loads KPI summary while switching time windows', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();
    const getDashboardSpy = vi.spyOn(harness.repositories.dashboard, 'getDashboardSummary');

    renderWithWorkspace(<IpOverviewPage />, { harness });

    await waitFor(() => {
      expect(screen.getByText('IP Overview')).toBeTruthy();
      expect(screen.getByText('Traces (24h)')).toBeTruthy();
    });

    await user.click(screen.getByText(/^7d$/i));
    await waitFor(() => {
      expect(getDashboardSpy).toHaveBeenCalledWith(SEED_TENANT_ID, '7d', expect.anything());
    });
  });

  it('toggles live auto-refresh on IpOverviewPage', async () => {
    const user = userEvent.setup();
    renderWithWorkspace(<IpOverviewPage />);

    const autoRefreshButton = await screen.findByRole('button', { name: /Paused/i });
    expect(autoRefreshButton.getAttribute('aria-pressed')).toBe('false');
    await user.click(autoRefreshButton);
    expect(screen.getByRole('button', { name: /Live/i }).getAttribute('aria-pressed')).toBe('true');
  });

  it('switches from Needs Attention to Recent activity tab', async () => {
    const user = userEvent.setup();
    renderWithWorkspace(<IpOverviewPage />);

    const recentTab = await screen.findByRole('tab', { name: /Recent/i });
    await user.click(recentTab);
    expect(recentTab.getAttribute('aria-selected')).toBe('true');
  });

  it('navigates when clicking KPI summary cards', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();

    renderWithWorkspace(<IpOverviewPage />, { harness });

    await waitFor(() => {
      expect(screen.getByText('Connections & Stitches')).toBeTruthy();
    });

    await user.click(screen.getByText('Connections & Stitches'));
    expect(harness.navigation.visited).toContain('/tenant/ip/connections');
  });
});

describe('CommandPalette interactive workflows', () => {
  it('opens via Cmd+K shortcut inside IpUIProvider to execute instant trace jump', async () => {
    const user = userEvent.setup();
    const harness = createInMemoryIpWorkspaceSeed();

    renderWithWorkspace(<div>Workspace Body</div>, { harness });

    fireEvent.keyDown(window, { key: 'k', metaKey: true });

    const searchInput = await screen.findByPlaceholderText(/Search business correlation ID/i);
    await user.type(searchInput, 'ip_trc_demo99');

    await waitFor(() => {
      expect(screen.getByText(/Open 5-Layer Waterfall/i)).toBeTruthy();
    });
    await user.click(screen.getByText(/Open 5-Layer Waterfall/i));
    expect(harness.navigation.visited).toContain('/tenant/ip/traces/ip_trc_demo99');
  });

  it('renders access restricted state on IpOverviewPage when traces read capability is missing', () => {
    renderWithWorkspace(<IpOverviewPage />, { capabilities: [] });
    expect(screen.getByText(/Pipeline Overview Restricted/i)).toBeTruthy();
  });

  it('toggles closed when Ctrl+K is pressed while open', async () => {
    renderWithWorkspace(<div>Workspace Body</div>);

    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(await screen.findByPlaceholderText(/Search business correlation ID/i)).toBeTruthy();

    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    await waitFor(() => {
      expect(screen.queryByPlaceholderText(/Search business correlation ID/i)).toBeNull();
    });
  });

  it('hides trace lookup actions in CommandPalette without traces read capability', async () => {
    const user = userEvent.setup();
    renderWithWorkspace(<div>Workspace Body</div>, { capabilities: [IpCapability.FLOWS_READ] });

    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    const searchInput = await screen.findByPlaceholderText(/Search business correlation ID/i);
    await user.type(searchInput, 'ip_trc_demo99');

    expect(screen.queryByText(/Open 5-Layer Waterfall/i)).toBeNull();
  });
});
