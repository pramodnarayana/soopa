import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { DeliveryReceiptsArtifactTab } from '../features/transactions/components/TransactionDetailArtifacts';
import type { TransactionDetailResponse } from '../features/transactions/types';
import { deriveDetailPipelineStages } from '../features/transactions/utils/transactionFormatters';

const BASE_TS = '2026-12-01T05:00:00.000Z';

function makeDetail(overrides: Partial<TransactionDetailResponse> = {}): TransactionDetailResponse {
  return {
    edi_message: {
      id: 'msg_1',
      trace_id: 'trc_1',
      direction: 'INBOUND',
      connection_type: 'AS2',
      sender_id: 'SENDER',
      receiver_id: 'RECEIVER',
      gs_sender_id: null,
      gs_receiver_id: null,
      status: 'SUCCESS',
      edi_data: null,
      transaction_type: '997',
      format_standard: 'X12',
      created_at: BASE_TS,
      updated_at: BASE_TS,
      replay_count: 0,
      parent_trace_id: null,
      original_trace_id: 'trc_1',
    },
    edi_json: [],
    api_gateway: [],
    trace_events: [],
    ack_receipts: [],
    overall_status: 'DELIVERED',
    ingest_status: 'COMPLETED',
    transform_status: 'COMPLETED',
    delivery_status: 'COMPLETED',
    failed_stage: null,
    error_code: null,
    status_message: null,
    ...overrides,
  };
}

describe('DeliveryReceiptsArtifactTab', () => {
  it('renders pending webhook empty state for inbound 850 even when outbound 997 receipt exists', () => {
    const base = makeDetail();
    const detail = makeDetail({
      edi_message: {
        ...base.edi_message!,
        transaction_type: '850',
        status: 'TRANSFORMED',
      },
      delivery_status: 'PENDING',
      overall_status: 'IN_PROGRESS',
      ack_receipts: [
        {
          id: 'ack_out_1',
          trace_id: 'trc_1',
          ack_trace_id: 'trc_997_out',
          type: '997',
          direction: 'OUTBOUND',
          control_number: '101',
          status: 'SENT',
          raw_content: null,
          received_at: BASE_TS,
          updated_at: BASE_TS,
        },
      ],
    });

    const html = renderToStaticMarkup(<DeliveryReceiptsArtifactTab detail={detail} />);
    expect(html).toContain('No webhook deliveries recorded yet');
    expect(html).not.toContain('Functional acknowledgment stored and reconciled');
  });

  it('renders reconciled state and View Outbound Trace CTA for inbound 997 without route', () => {
    const detail = makeDetail({
      overall_status: 'COMPLETED',
      ack_receipts: [
        {
          id: 'ack_in_1',
          trace_id: 'trc_out_204',
          ack_trace_id: 'trc_1',
          type: '997',
          direction: 'INBOUND',
          control_number: '81065060',
          status: 'RECEIVED',
          raw_content: null,
          received_at: BASE_TS,
          updated_at: BASE_TS,
        },
      ],
    });

    const html = renderToStaticMarkup(
      <DeliveryReceiptsArtifactTab detail={detail} onTraceClick={() => undefined} />,
    );
    expect(html).toContain('Functional acknowledgment stored and reconciled');
    expect(html).toContain('View Outbound Trace');

    const stages = deriveDetailPipelineStages(detail);
    const finalStage = stages.find((s) => s.id === 'deliver');
    expect(finalStage?.label).toBe('Completed');
    expect(finalStage?.subtitle).toBe('ACK Reconciled');
  });
});
