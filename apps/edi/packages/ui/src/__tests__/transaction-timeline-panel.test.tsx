import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { TransactionTimelinePanel } from '../features/transactions/components/TransactionTimelinePanel';
import { summarizeLineageAttempts } from '../features/transactions/utils/transactionFormatters';

describe('TransactionTimelinePanel', () => {
  const summary = summarizeLineageAttempts([
    {
      trace_id: 'trc_failed_1',
      correlation_id: null,
      status: 'FAILED',
      primary_layer: 'EDI_MESSAGE',
      created_at: '2026-12-01T05:00:00.000Z',
      updated_at: '2026-12-01T05:01:00.000Z',
      replay_count: 0,
      parent_trace_id: null,
      original_trace_id: 'trc_failed_1',
      overall_status: 'FAILED',
      ingest_status: 'COMPLETED',
      transform_status: 'COMPLETED',
      delivery_status: 'FAILED',
      failed_stage: 'DELIVERY',
      error_code: 'AS2_KEY_OUTSIDE_NAMESPACE',
      status_message: 'Secret reference was outside configured edi namespace.',
      http_status_code: null,
      mdn_id: null,
      mdn_mode: null,
      replay_trigger: 'ORIGINAL',
      events: [
        {
          id: 'ev_1',
          trace_id: 'trc_failed_1',
          event_type: 'DELIVERY_FAILED',
          actor: 'DELIVERY_WORKER',
          metadata: { partner: 'Acme Logistics', error_code: 'AS2_KEY_OUTSIDE_NAMESPACE' },
          created_at: '2026-12-01T05:01:00.000Z',
        },
      ],
    },
    {
      trace_id: 'trc_ok_2',
      correlation_id: null,
      status: 'DELIVERED',
      primary_layer: 'EDI_MESSAGE',
      created_at: '2026-12-01T05:04:00.000Z',
      updated_at: '2026-12-01T05:04:05.000Z',
      replay_count: 1,
      parent_trace_id: 'trc_failed_1',
      original_trace_id: 'trc_failed_1',
      overall_status: 'DELIVERED',
      ingest_status: 'COMPLETED',
      transform_status: 'COMPLETED',
      delivery_status: 'COMPLETED',
      failed_stage: null,
      error_code: null,
      status_message: null,
      http_status_code: null,
      mdn_id: '<mdn-sync-99>',
      mdn_mode: 'SYNC',
      replay_trigger: 'DELIVERY',
      events: [
        {
          id: 'ev_2_retry',
          trace_id: 'trc_ok_2',
          event_type: 'DELIVERY_ATTEMPT_FAILED',
          actor: 'DELIVERY_WORKER',
          metadata: {
            error_code: 'TRANSIENT_TIMEOUT',
            failure_reason: 'Temporary socket timeout',
          },
          created_at: '2026-12-01T05:04:02.000Z',
        },
        {
          id: 'ev_2',
          trace_id: 'trc_ok_2',
          event_type: 'DELIVERY_SUCCESSFUL',
          actor: 'DELIVERY_WORKER',
          metadata: { mdn_id: '<mdn-sync-99>', failure_reason: 'should be hidden' },
          created_at: '2026-12-01T05:04:05.000Z',
        },
      ],
    },
  ]);

  it('renders borderless arrow-separated Attempt tabs with green Succeeded state and zero failure details', () => {
    const html = renderToStaticMarkup(
      <TransactionTimelinePanel
        traceId="trc_ok_2"
        overallStatus="DELIVERED"
        summary={summary}
        fallbackEvents={[]}
      />,
    );

    expect(html).toContain('role="tablist"');
    expect(html).toContain('Attempt 1');
    expect(html).toContain('Attempt 2');
    expect(html).not.toMatch(/role="tab"[^>]*rounded-md border/);
    expect(html).toContain('--status-healthy-fg');
    expect(html).toContain('AS2 SYNC MDN confirmed (&lt;mdn-sync-99&gt;)');
    expect(html).toContain('Delivery Succeeded');
    expect(html).not.toContain('Delivery Attempt Retrying');
    expect(html).not.toContain('TRANSIENT_TIMEOUT');
    expect(html).not.toContain('Temporary socket timeout');
    expect(html).not.toContain('should be hidden');
  });

  it('renders failure diagnostics and events when viewing a FAILED attempt inside Timeline', () => {
    const html = renderToStaticMarkup(
      <TransactionTimelinePanel
        traceId="trc_failed_1"
        overallStatus="FAILED"
        summary={summary}
        fallbackEvents={[]}
      />,
    );

    expect(html).toContain('Attempt 1');
    expect(html).toContain('Failed at Delivery');
    expect(html).toContain('AS2_KEY_OUTSIDE_NAMESPACE');
    expect(html).toContain('Secret reference was outside configured edi namespace.');
    expect(html).toContain('Delivery Failed');
    expect(html).not.toContain('Delivery Succeeded');
  });
});
