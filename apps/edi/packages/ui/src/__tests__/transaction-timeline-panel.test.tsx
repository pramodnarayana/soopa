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

  it('omits duplicate outcome banner for single-attempt traces and titles panel Audit Log', () => {
    const singleAttemptSummary = summarizeLineageAttempts([
      {
        trace_id: 'trc_single_1',
        correlation_id: null,
        status: 'DELIVERED',
        primary_layer: 'EDI_MESSAGE',
        created_at: '2026-12-01T05:04:00.000Z',
        updated_at: '2026-12-01T05:04:05.000Z',
        replay_count: 0,
        parent_trace_id: null,
        original_trace_id: 'trc_single_1',
        overall_status: 'DELIVERED',
        ingest_status: 'COMPLETED',
        transform_status: 'COMPLETED',
        delivery_status: 'COMPLETED',
        failed_stage: null,
        error_code: null,
        status_message: null,
        http_status_code: null,
        mdn_id: '<mdn-sync-100>',
        mdn_mode: 'SYNC',
        replay_trigger: 'ORIGINAL',
        events: [
          {
            id: 'ev_single_1',
            trace_id: 'trc_single_1',
            event_type: 'DELIVERY_SUCCESSFUL',
            actor: 'DELIVERY_WORKER',
            metadata: { mdn_id: '<mdn-sync-100>' },
            created_at: '2026-12-01T05:04:05.000Z',
          },
        ],
      },
    ]);

    const html = renderToStaticMarkup(
      <TransactionTimelinePanel
        traceId="trc_single_1"
        overallStatus="DELIVERED"
        summary={singleAttemptSummary}
        fallbackEvents={[]}
      />,
    );

    expect(html).toContain('Audit Log');
    expect(html).not.toContain('AS2 SYNC MDN confirmed (&lt;mdn-sync-100&gt;)');
    expect(html).toContain('Delivery Succeeded');
  });

  it('renders fallback events and processingTimeMs when lineage is empty', () => {
    const emptySummary = summarizeLineageAttempts([]);
    const html = renderToStaticMarkup(
      <TransactionTimelinePanel
        traceId="trc_empty_1"
        overallStatus="DELIVERED"
        summary={emptySummary}
        processingTimeMs={420}
        fallbackEvents={[
          {
            id: 'ev_fallback',
            trace_id: 'trc_empty_1',
            event_type: 'INGEST_COMPLETED',
            actor: 'AS2_SERVER',
            metadata: {},
            created_at: '2026-12-01T05:04:00.000Z',
          },
        ]}
      />,
    );

    expect(html).toContain('Audit Log');
    expect(html).toContain('420 ms');
    expect(html).toContain('trc_empty_1');
    expect(html).toContain('AS2_SERVER');
  });

  it('uses current trace fallback props when traceId is absent from lineage', () => {
    const html = renderToStaticMarkup(
      <TransactionTimelinePanel
        traceId="trc_unindexed_3"
        overallStatus="FAILED"
        summary={summary}
        processingTimeMs={185}
        fallbackEvents={[
          {
            id: 'ev_unindexed',
            trace_id: 'trc_unindexed_3',
            event_type: 'TRANSFORM_FAILED',
            actor: 'EDI_WORKER',
            metadata: {},
            created_at: '2026-12-01T05:10:00.000Z',
          },
        ]}
      />,
    );

    expect(html).toContain('trc_unindexed_3');
    expect(html).toContain('185 ms');
    expect(html).toContain('Transform Failed');
    expect(html).not.toContain('AS2 SYNC MDN confirmed (&lt;mdn-sync-99&gt;)');
  });

  it('tracks active traceId prop directly without falling back to older attempts', () => {
    const html = renderToStaticMarkup(
      <TransactionTimelinePanel
        traceId="trc_failed_1"
        overallStatus="FAILED"
        summary={summary}
        fallbackEvents={[]}
      />,
    );

    expect(html).toContain('Attempt 1 · Original');
    expect(html).toContain('trc_failed_1');
    expect(html).not.toContain('trc_ok_2');
  });
});
