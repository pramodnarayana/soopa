import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { EdiNetworkProvider } from '../../../contexts/EdiNetworkContext';
import { TenantProvider } from '../../../contexts/TenantContext';
import type { TransactionSummary } from '../../transactions/types';
import { ediDashboardKeys } from '../api/dashboardApi';
import { DashboardActivityTable } from '../components/DashboardActivityTable';
import { EdiDashboardPage } from '../components/EdiDashboardPage';
import type { EdiDashboardSummaryResponse } from '../types';

function makeTransaction(overrides: Partial<TransactionSummary>): TransactionSummary {
  return {
    trace_id: 'trc_recent_001',
    direction: 'INBOUND',
    overall_status: 'DELIVERED',
    ingest_status: 'COMPLETED',
    transform_status: 'COMPLETED',
    delivery_status: 'COMPLETED',
    failed_stage: null,
    transaction_type: '850',
    format_standard: 'X12',
    document_count: 1,
    business_reference: 'PO-10001',
    trading_partner_id: 'tp_1',
    trading_partner_name: 'Acme Logistics',
    partner_account_id: 'acc_1',
    account_id: 'ACME-01',
    account_name: 'Acme US',
    connection_type: 'AS2',
    sender_id: 'ACMESND',
    receiver_id: 'SOOPARCV',
    interchange_control_no: '000000101',
    file_name: null,
    http_status_code: 200,
    error_code: null,
    status_message: null,
    replay_count: 0,
    parent_trace_id: null,
    original_trace_id: null,
    created_at: '2026-12-01T08:00:00.000Z',
    updated_at: '2026-12-01T08:00:05.000Z',
    ...overrides,
  };
}

function makeDashboardSummary(
  overrides: Partial<EdiDashboardSummaryResponse> = {},
): EdiDashboardSummaryResponse {
  const recentTx = makeTransaction({
    trace_id: 'trc_recent_delivered',
    business_reference: 'PO-RECENT-OK',
    overall_status: 'DELIVERED',
  });
  const failedTx = makeTransaction({
    trace_id: 'trc_failed_only',
    business_reference: 'PO-FAILED-ERR',
    overall_status: 'FAILED',
    delivery_status: 'FAILED',
    failed_stage: 'DELIVERY',
    error_code: 'AS2_CONNECT_TIMEOUT',
    status_message: 'Partner AS2 endpoint timed out.',
  });

  return {
    window: '24h',
    granularity: 'hour',
    window_start: '2026-11-30T08:00:00.000Z',
    window_end: '2026-12-01T08:00:00.000Z',
    stalled_threshold_minutes: 15,
    kpis: {
      total_transactions: 12,
      delivered_count: 10,
      failed_count: 2,
      in_progress_count: 0,
      stalled_count: 0,
      inbound_count: 8,
      outbound_count: 4,
      replayed_count: 1,
      success_rate_pct: 83.3,
      failed_by_stage: { ingest: 0, transform: 1, delivery: 1 },
    },
    volume_series: [],
    document_types: [
      {
        transaction_type: '850',
        total_count: 12,
        inbound_count: 8,
        outbound_count: 4,
        delivered_count: 10,
        failed_count: 2,
        in_progress_count: 0,
      },
    ],
    attention_transactions: [failedTx],
    recent_transactions: [recentTx],
    ...overrides,
  };
}

function renderDashboardWithSummary(summary: EdiDashboardSummaryResponse): string {
  const tenantId = 'ten_test_01';
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  queryClient.setQueryData(ediDashboardKeys.summary(tenantId, '24h'), summary);

  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <TenantProvider tenantId={tenantId}>
        <EdiNetworkProvider baseUrl="http://localhost/api/v1/tenants/ten_test_01/edi">
          <EdiDashboardPage onViewTransactions={() => undefined} />
        </EdiNetworkProvider>
      </TenantProvider>
    </QueryClientProvider>,
  );
}

describe('EdiDashboardPage', () => {
  it('omits the top failure banner when failures exist while keeping the Failed summary card', () => {
    const html = renderDashboardWithSummary(makeDashboardSummary());

    expect(html).not.toContain('Inspect Failures');
    expect(html).not.toContain('Failure breakdown:');
    expect(html).toContain('Failed');
    expect(html).toContain('1 Delivery · 1 Transform');
    expect(html).toContain('--status-critical-fg');
  });

  it('renders the stalled alert banner when stalled transactions exceed threshold', () => {
    const summary = makeDashboardSummary();
    const html = renderDashboardWithSummary({
      ...summary,
      kpis: { ...summary.kpis, stalled_count: 2, in_progress_count: 2 },
    });

    expect(html).toContain('2 stalled transactions in progress for over 15 minutes');
    expect(html).toContain('Inspect Stalled');
    expect(html).toContain('--status-warning-border');
  });
});

describe('DashboardActivityTable', () => {
  it('defaults Live Transaction Feed to Recent Activity even when failures exist', () => {
    const recentTx = makeTransaction({
      trace_id: 'trc_live_recent',
      business_reference: 'PO-LIVE-RECENT',
    });
    const failedTx = makeTransaction({
      trace_id: 'trc_failed_hidden_until_tab_switch',
      business_reference: 'PO-ONLY-IN-FAILED-TAB',
      overall_status: 'FAILED',
      delivery_status: 'FAILED',
      failed_stage: 'DELIVERY',
    });

    const html = renderToStaticMarkup(
      <DashboardActivityTable
        attentionTransactions={[failedTx]}
        recentTransactions={[recentTx]}
        failedCount={1}
        stalledCount={0}
      />,
    );

    expect(html).toContain('PO-LIVE-RECENT');
    expect(html).not.toContain('PO-ONLY-IN-FAILED-TAB');
    expect(html.indexOf('Recent Activity')).toBeLessThan(html.indexOf('Failed'));
    expect(html).toContain('--status-critical-fg');
  });
});
