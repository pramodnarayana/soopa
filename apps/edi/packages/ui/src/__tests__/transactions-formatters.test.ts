import { describe, expect, it } from 'vitest';
import type { TraceLineageItem, TransactionDetailResponse } from '../features/transactions/types';
import {
  computeTimeRangeAfter,
  deriveDetailPipelineStages,
  extractBusinessReferenceFromMetadata,
  extractPublicBusinessMetadata,
  filterVisibleTimelineEvents,
  formatByteSize,
  formatDurationMs,
  formatRelativeTime,
  formatReplayTriggerLabel,
  formatTraceEventLabel,
  getDetailDirection,
  getDetailFailureInfo,
  getDetailHeaderTitle,
  getDetailOverallStatus,
  getEditableArtifact,
  getLineageAttemptOverallStatus,
  resolveSlotEditTargetTab,
  summarizeLineageAttempts,
} from '../features/transactions/utils/transactionFormatters';

const BASE_TS = '2026-11-30T05:00:00.000Z';

function makeInboundDeliveredDetail(): TransactionDetailResponse {
  return {
    trading_partner_id: 'tp_1',
    trading_partner_name: 'Acme Logistics',
    edi_message: {
      id: 'msg_1',
      trace_id: 'trc_1',
      direction: 'INBOUND',
      connection_type: 'AS2',
      sender_id: 'ACME_ISA',
      receiver_id: 'SOOPA_ISA',
      gs_sender_id: 'ACME_GS',
      gs_receiver_id: 'SOOPA_GS',
      status: 'TRANSFORMED',
      edi_data: 'ISA*00*...~',
      interchange_control_no: '000000101',
      format_standard: 'x12',
      created_at: BASE_TS,
      updated_at: BASE_TS,
      replay_count: 0,
      parent_trace_id: null,
      original_trace_id: 'trc_1',
    },
    edi_json: [
      {
        id: 'json_1',
        trace_id: 'trc_1',
        direction: 'INBOUND',
        status: 'DELIVERED',
        transaction_type: '204',
        account_id: 'acme-west',
        account_name: 'Acme West',
        business_metadata: {
          _routing: { trading_partner_id: 'tp_1' },
          shipment_id: 'LOAD-88412',
          po_number: 'PO-1042',
        },
        payload: { ST: { ST01: '204' } },
        created_at: BASE_TS,
        updated_at: BASE_TS,
        replay_count: 0,
        parent_trace_id: null,
        original_trace_id: 'trc_1',
      },
    ],
    business_json: [],
    api_gateway: [
      {
        id: 'gw_1',
        trace_id: 'trc_1',
        status: 'SUCCESS',
        webhook_url: 'https://erp.example.com/edi',
        http_status_code: 200,
        payload: { ok: true },
        response: '{"received":true}',
        created_at: BASE_TS,
        updated_at: BASE_TS,
        replay_count: 0,
        parent_trace_id: null,
        original_trace_id: 'trc_1',
      },
    ],
    trace_events: [],
    ack_receipts: [],
    overall_status: 'DELIVERED',
    ingest_status: 'COMPLETED',
    transform_status: 'COMPLETED',
    delivery_status: 'COMPLETED',
    failed_stage: null,
    error_code: null,
    status_message: null,
    processing_time_ms: null,
    stage_timings: null,
  };
}

describe('extractBusinessReferenceFromMetadata', () => {
  it('prefers priority business keys over generic metadata', () => {
    expect(
      extractBusinessReferenceFromMetadata({
        _routing: { trading_partner_id: 'tp_1' },
        invoice_number: 'INV-22',
        load_number: 'LOAD-88412',
      }),
    ).toBe('LOAD-88412');
  });

  it('returns null when only internal metadata is present', () => {
    expect(extractBusinessReferenceFromMetadata({ _routing: { a: 1 } })).toBeNull();
  });
});

describe('extractPublicBusinessMetadata', () => {
  it('formats non-internal metadata fields into readable labels', () => {
    const entries = extractPublicBusinessMetadata({
      _idempotency_key: 'secret',
      shipment_id: 'LOAD-1',
      stops: ['DAL', 'LAX'],
    });
    expect(entries).toEqual([
      { key: 'shipment_id', label: 'Shipment Id', value: 'LOAD-1' },
      { key: 'stops', label: 'Stops', value: 'DAL, LAX' },
    ]);
  });
});

describe('deriveDetailPipelineStages', () => {
  it('marks all 4 stages completed for a delivered inbound transaction', () => {
    const detail = makeInboundDeliveredDetail();
    const stages = deriveDetailPipelineStages(detail);
    expect(stages.map((s) => s.state)).toEqual([
      'COMPLETED',
      'COMPLETED',
      'COMPLETED',
      'COMPLETED',
    ]);
    expect(getDetailOverallStatus(detail)).toBe('DELIVERED');
    expect(getDetailFailureInfo(detail)).toBeNull();
    expect(getDetailHeaderTitle(detail, 'trc_1')).toBe('204 · Load Tender · LOAD-88412');
  });

  it('uses backend-derived overall DELIVERED status when an earlier delivery attempt failed', () => {
    const base = makeInboundDeliveredDetail();
    const detail: TransactionDetailResponse = {
      ...base,
      overall_status: 'DELIVERED',
      delivery_status: 'COMPLETED',
      failed_stage: null,
      error_code: null,
      status_message: null,
      api_gateway: [
        {
          ...base.api_gateway[0],
          id: 'gw_failed_1',
          status: 'FAILED',
          http_status_code: 503,
        },
        {
          ...base.api_gateway[0],
          id: 'gw_ok_2',
          status: 'SUCCESS',
          http_status_code: 200,
        },
      ],
    };

    expect(getDetailOverallStatus(detail)).toBe('DELIVERED');
    expect(getDetailFailureInfo(detail)).toBeNull();
  });

  it('recommends TRANSFORM replay for outbound transformation failures', () => {
    const detail: TransactionDetailResponse = {
      trading_partner_id: 'tp_2',
      trading_partner_name: 'Beta Corp',
      edi_message: null,
      edi_json: [
        {
          id: 'json_out_1',
          trace_id: 'trc_out_1',
          direction: 'OUTBOUND',
          status: 'FAILED',
          error_code: 'ENVELOPE_MISSING',
          status_message: 'No active EDI envelope configured for partner.',
          transaction_type: '850',
          business_metadata: { po_number: 'PO-999' },
          payload: { BEG: { BEG03: 'PO-999' } },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_out_1',
        },
      ],
      business_json: [],
      api_gateway: [],
      trace_events: [],
      overall_status: 'FAILED',
      ingest_status: 'COMPLETED',
      transform_status: 'FAILED',
      delivery_status: 'SKIPPED',
      failed_stage: 'TRANSFORM',
      error_code: 'ENVELOPE_MISSING',
      status_message: 'No active EDI envelope configured for partner.',
    };

    const stages = deriveDetailPipelineStages(detail);
    expect(stages.map((s) => s.state)).toEqual(['COMPLETED', 'FAILED', 'SKIPPED', 'SKIPPED']);
    expect(getDetailOverallStatus(detail)).toBe('FAILED');
    expect(getDetailFailureInfo(detail)).toEqual({
      stageLabel: 'Transformed',
      errorCode: 'ENVELOPE_MISSING',
      message: 'No active EDI envelope configured for partner.',
      recommendedCheckpoint: 'TRANSFORM',
    });
    expect(getEditableArtifact(detail)?.language).toBe('json');
  });

  it('recommends DELIVERY replay for inbound webhook failures', () => {
    const base = makeInboundDeliveredDetail();
    const detail: TransactionDetailResponse = {
      ...base,
      overall_status: 'FAILED',
      ingest_status: 'COMPLETED',
      transform_status: 'COMPLETED',
      delivery_status: 'FAILED',
      failed_stage: 'DELIVERY',
      error_code: 'WEBHOOK_502',
      status_message: 'Webhook delivery failed with HTTP 502.',
      edi_json: [{ ...base.edi_json[0], status: 'FAILED', error_code: 'WEBHOOK_502' }],
      api_gateway: [
        {
          ...base.api_gateway[0],
          status: 'FAILED',
          http_status_code: 502,
          error_code: 'WEBHOOK_502',
        },
      ],
    };

    expect(getDetailOverallStatus(detail)).toBe('FAILED');
    expect(getDetailFailureInfo(detail)?.recommendedCheckpoint).toBe('DELIVERY');
    expect(getEditableArtifact(detail)?.language).toBe('edi');
  });

  it('derives OUTBOUND direction when only business_json is present', () => {
    const base = makeInboundDeliveredDetail();
    const detail: TransactionDetailResponse = {
      ...base,
      edi_message: null,
      edi_json: [],
      business_json: [
        {
          id: 'bjson_out_1',
          trace_id: 'trc_b_1',
          direction: 'OUTBOUND',
          doc_index: 0,
          document_type: 'motor_carrier_load_tender',
          schema_version: '1.0',
          status: 'PENDING',
          transaction_type: '204',
          standard: 'X12',
          account_id: 'gamma-main',
          account_name: 'Gamma Main',
          business_metadata: { shipment_id: 'SHIP-77' },
          payload: { standard: 'x12', transaction_type: '204', shipment_id: 'SHIP-77' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_b_1',
        },
      ],
      api_gateway: [],
      overall_status: 'IN_PROGRESS',
      ingest_status: 'COMPLETED',
      transform_status: 'PENDING',
      delivery_status: 'PENDING',
    };

    expect(getDetailDirection(detail)).toBe('OUTBOUND');
  });

  it('derives header title, ingest subtitle, and editable artifact from business_json when edi_json is empty', () => {
    const detail: TransactionDetailResponse = {
      trading_partner_id: 'tp_3',
      trading_partner_name: 'Gamma Freight',
      edi_message: null,
      edi_json: [],
      business_json: [
        {
          id: 'bjson_out_1',
          trace_id: 'trc_b_1',
          direction: 'OUTBOUND',
          doc_index: 0,
          document_type: 'motor_carrier_load_tender',
          schema_version: '1.0',
          status: 'PENDING',
          transaction_type: '204',
          standard: 'X12',
          account_id: 'gamma-main',
          account_name: 'Gamma Main',
          business_metadata: { shipment_id: 'SHIP-77' },
          payload: { standard: 'x12', transaction_type: '204', shipment_id: 'SHIP-77' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_b_1',
        },
      ],
      api_gateway: [],
      trace_events: [],
      overall_status: 'IN_PROGRESS',
      ingest_status: 'COMPLETED',
      transform_status: 'PENDING',
      delivery_status: 'PENDING',
      failed_stage: null,
      error_code: null,
      status_message: null,
      processing_time_ms: null,
      stage_timings: null,
    };

    expect(getDetailHeaderTitle(detail, 'trc_b_1')).toBe('204 · Load Tender · SHIP-77');
    expect(deriveDetailPipelineStages(detail)[0]?.subtitle).toBe('Outbound Business JSON');
    expect(getEditableArtifact(detail)).toEqual({
      language: 'json',
      label: 'Business JSON Payload',
      initialContent: JSON.stringify(detail.business_json[0]?.payload, null, 2),
    });
  });

  it('routes ingest pipeline stage to business_json when only business_json exists', () => {
    const base = makeInboundDeliveredDetail();
    const outboundBizOnly: TransactionDetailResponse = {
      ...base,
      edi_message: null,
      edi_json: [],
      business_json: [
        {
          id: 'bjson_out_stage',
          trace_id: 'trc_b_stage',
          direction: 'OUTBOUND',
          doc_index: 0,
          document_type: 'load_tender',
          schema_version: '1.0',
          status: 'PENDING',
          transaction_type: '204',
          standard: 'x12',
          business_metadata: null,
          payload: { shipment_id: 'SHIP-88' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_b_stage',
        },
      ],
    };

    const stages = deriveDetailPipelineStages(outboundBizOnly);
    expect(stages[0]?.targetTab).toBe('business_json');
    expect(resolveSlotEditTargetTab(outboundBizOnly, 0, 'edi_json')).toBe('business_json');
    expect(resolveSlotEditTargetTab(outboundBizOnly, 0, 'document')).toBe('business_json');
  });
});

describe('time formatting helpers', () => {
  it('computes expected ISO cutoff timestamps for range presets', () => {
    const now = new Date('2026-11-30T12:00:00.000Z');
    expect(computeTimeRangeAfter('24h', now)).toBe('2026-11-29T12:00:00.000Z');
    expect(computeTimeRangeAfter('7d', now)).toBe('2026-11-23T12:00:00.000Z');
    expect(computeTimeRangeAfter('all', now)).toBeUndefined();
  });

  it('formats relative timestamps from an anchor clock', () => {
    const nowMs = Date.parse('2026-11-30T12:05:00.000Z');
    expect(formatRelativeTime('2026-11-30T12:04:40.000Z', nowMs)).toBe('just now');
    expect(formatRelativeTime('2026-11-30T12:00:00.000Z', nowMs)).toBe('5m ago');
  });

  it('formats byte sizes into human-readable units', () => {
    expect(formatByteSize(512)).toBe('512 B');
    expect(formatByteSize(2048)).toBe('2.0 KB');
  });
});

function makeLineageAttempt(overrides: Partial<TraceLineageItem> = {}): TraceLineageItem {
  return {
    trace_id: 'trc_1',
    correlation_id: null,
    status: 'DELIVERED',
    primary_layer: 'EDI_MESSAGE',
    created_at: BASE_TS,
    updated_at: BASE_TS,
    replay_count: 0,
    parent_trace_id: null,
    original_trace_id: 'trc_1',
    failed_stage: null,
    error_code: null,
    status_message: null,
    http_status_code: null,
    mdn_id: null,
    mdn_mode: null,
    replay_trigger: 'ORIGINAL',
    events: [],
    ...overrides,
  };
}

describe('lineage normalization and summary helpers', () => {
  it('normalizes legacy attempt status strings when overall_status is omitted', () => {
    expect(getLineageAttemptOverallStatus(makeLineageAttempt({ status: 'DELIVERY_FAILED' }))).toBe(
      'FAILED',
    );
    expect(getLineageAttemptOverallStatus(makeLineageAttempt({ status: 'PROCESSED' }))).toBe(
      'DELIVERED',
    );
    expect(getLineageAttemptOverallStatus(makeLineageAttempt({ status: 'SUCCESS' }))).toBe(
      'DELIVERED',
    );
    expect(
      getLineageAttemptOverallStatus(
        makeLineageAttempt({
          status: 'SUCCESS',
          events: [
            {
              id: 'ev_ack',
              trace_id: 'trc_1',
              event_type: 'ACK_RECONCILED',
              actor: 'edi-worker',
              created_at: '2026-04-08T10:00:05Z',
              metadata: {},
            },
          ],
        }),
      ),
    ).toBe('COMPLETED');
    expect(getLineageAttemptOverallStatus(makeLineageAttempt({ status: 'PENDING_DELIVERY' }))).toBe(
      'IN_PROGRESS',
    );
  });

  it('summarizes recovered lineage where initial attempt failed and replay succeeded', () => {
    const summary = summarizeLineageAttempts([
      makeLineageAttempt({
        trace_id: 'trc_1',
        status: 'FAILED',
        overall_status: 'FAILED',
        failed_stage: 'DELIVERY',
        error_code: 'AS2_KEY_ERROR',
        status_message: 'Missing key',
        replay_count: 0,
        replay_trigger: 'ORIGINAL',
      }),
      makeLineageAttempt({
        trace_id: 'trc_2',
        status: 'DELIVERED',
        overall_status: 'DELIVERED',
        parent_trace_id: 'trc_1',
        replay_count: 1,
        replay_trigger: 'DELIVERY',
        mdn_id: '<mdn-ok>',
        mdn_mode: 'SYNC',
      }),
    ]);

    expect(summary.totalCount).toBe(2);
    expect(summary.failedCount).toBe(1);
    expect(summary.succeededCount).toBe(1);
    expect(summary.isRecovered).toBe(true);
    expect(summary.isUnresolvedFailure).toBe(false);
    expect(summary.latestFailedAttempt?.attemptNumber).toBe(1);
    expect(summary.latestSucceededAttempt?.attemptNumber).toBe(2);
    expect(summary.latestSucceededAttempt?.triggerLabel).toBe('Replay · Delivery');
  });

  it('prioritizes MODIFIED trigger label and filters failure events only for DELIVERED status', () => {
    expect(formatReplayTriggerLabel('MODIFIED', 0)).toBe('Edit & Replay');
    expect(formatReplayTriggerLabel('MODIFIED', 1)).toBe('Edit & Replay');
    expect(formatTraceEventLabel('ACK_RECONCILED')).toBe('Functional ACK Reconciled');
    expect(formatTraceEventLabel('ACK_STORED_UNMATCHED')).toBe('Functional ACK Stored (Unmatched)');
    expect(formatTraceEventLabel('DELIVERY_SUCCESSFUL')).toBe('Delivery Succeeded');
    expect(formatTraceEventLabel('REPLAY_REQUESTED')).toBe('Replay Requested');
    expect(formatTraceEventLabel('CUSTOM_AUDIT_STEP')).toBe('Custom Audit Step');
    expect(filterVisibleTimelineEvents([], 'COMPLETED')).toEqual([]);

    const mixedEvents = [
      {
        id: '1',
        trace_id: 'trc_2',
        event_type: 'DELIVERY_ATTEMPT_FAILED',
        actor: 'DELIVERY_WORKER',
        metadata: {},
        created_at: BASE_TS,
      },
      {
        id: '2',
        trace_id: 'trc_2',
        event_type: 'DELIVERY_FAILURE_RETRY',
        actor: 'DELIVERY_WORKER',
        metadata: {},
        created_at: BASE_TS,
      },
      {
        id: '3',
        trace_id: 'trc_2',
        event_type: 'DELIVERY_SUCCESSFUL',
        actor: 'DELIVERY_WORKER',
        metadata: {},
        created_at: BASE_TS,
      },
    ];
    expect(filterVisibleTimelineEvents(mixedEvents, 'DELIVERED').map((e) => e.event_type)).toEqual([
      'DELIVERY_SUCCESSFUL',
    ]);
    expect(filterVisibleTimelineEvents(mixedEvents, 'FAILED')).toHaveLength(3);
  });

  it('formats processing durations across ms, seconds, minutes, and in-progress states', () => {
    expect(formatDurationMs(342)).toBe('342 ms');
    expect(formatDurationMs(1974)).toBe('1.97 s');
    expect(formatDurationMs(65_000)).toBe('1m 5s');
    expect(formatDurationMs(null, { isInProgress: true })).toBe('In progress');
    expect(formatDurationMs(null)).toBeNull();
  });

  it('disallows JSON edit-and-replay fallback for INBOUND traces missing raw EDI', () => {
    const base = makeInboundDeliveredDetail();
    const inboundWithoutRawEdi: TransactionDetailResponse = {
      ...base,
      edi_message: null,
      business_json: [
        {
          id: 'biz_in_1',
          trace_id: 'trc_in_no_edi',
          direction: 'INBOUND',
          doc_index: 0,
          document_type: 'load_tender',
          schema_version: '1.0',
          status: 'PARSED',
          transaction_type: '204',
          standard: 'x12',
          payload: { shipment_id: 'SHIP-INBOUND' },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_in_no_edi',
        },
      ],
    };

    expect(getEditableArtifact(inboundWithoutRawEdi)).toBeNull();
  });
});
