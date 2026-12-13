import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { loadStandardDictionary } from '../features/edi_document/useStandardDictionary';
import {
  DeliveryReceiptsArtifactTab,
  DocumentArtifactTab,
  JsonArtifactTab,
} from '../features/transactions/components/TransactionDetailArtifacts';
import type { TransactionDetailResponse } from '../features/transactions/types';
import { assembleTransactionEnvelopeAst } from '../features/transactions/utils/transactionEnvelopeAst';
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
    business_json: [],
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

describe('DocumentArtifactTab', () => {
  it('renders single-ST document with Interchange and Group breadcrumb and zero View Raw JSON clutter', async () => {
    await loadStandardDictionary('X12');
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        transaction_type: '204',
        envelope_version: '004010',
        interchange_control_no: '12949',
        edi_data:
          'ISA*00*          *00*          *02*PARTNER        *ZZ*SOOPAEDI       *261023*1518*U*00401*000012949*0*P*:~GS*SM*PARTNER*SOOPAEDI*20261023*1518*12949*X*004010~ST*204*0001~B2**TOHL**30773883**PP~B2A*00*LT~SE*3*0001~GE*1*12949~IEA*1*000012949~',
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: 'acc_1',
          account_name: 'LogiFlow',
          payload: {
            B2: { B202: 'TOHL', B204: '30773883' },
            B2A: { B2A01: '00' },
          },
          business_metadata: { shipment_id: '30773883' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const html = renderToStaticMarkup(
      <DocumentArtifactTab detail={detail} onSwitchTab={() => undefined} />,
    );

    expect(html).toContain('Interchange Information');
    expect(html).toContain('Groups');
    expect(html).toContain('Inspect functional group 1');
    expect(html).not.toContain('General Information');
    expect(html).not.toContain('30773883');
    expect(html).not.toContain('View Raw JSON');
    expect(html).not.toContain('Extracted Business Identifiers');
    expect(html).not.toContain('Human-Readable Document Breakdown');
  });

  it('assembles multi-ST wire envelopes so DocumentArtifactTab shows Interchange and Groups without dumping transactions', async () => {
    await loadStandardDictionary('X12');
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        transaction_type: '204',
        envelope_version: '004010',
        interchange_control_no: '12949',
        edi_data:
          'ISA*00*          *00*          *02*PARTNER        *ZZ*SOOPAEDI       *261023*1518*U*00401*000012949*0*P*:~GS*SM*PARTNER*SOOPAEDI*20261023*1518*12949*X*004010~ST*204*0001~B2**TOHL**LOAD-1**PP~SE*2*0001~ST*204*0002~B2**TOHL**LOAD-2**PP~SE*2*0002~GE*2*12949~IEA*1*000012949~',
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: 'acc_1',
          account_name: 'LogiFlow',
          payload: { B2: { B202: 'TOHL', B204: 'LOAD-1' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
        {
          id: 'json_2',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: 'acc_1',
          account_name: 'LogiFlow',
          payload: { B2: { B202: 'TOHL', B204: 'LOAD-2' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const html = renderToStaticMarkup(
      <DocumentArtifactTab detail={detail} onSwitchTab={() => undefined} />,
    );

    expect(html).toContain('Interchange Information');
    expect(html).toContain('Groups');
    expect(html).toContain('12949');
    expect(html).not.toContain('LOAD-1');
    expect(html).not.toContain('LOAD-2');
    expect(html).not.toContain('Inspecting document 1 of 2');
  });

  it('assembles 2-level EDIFACT UNB and UNH envelopes when raw edi_data is present', () => {
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        format_standard: 'EDIFACT',
        transaction_type: 'ORDERS',
        edi_data:
          "UNA:+.? 'UNB+UNOC:3+SENDER:14+RECV:14+261023:1518+777'UNH+M1+ORDERS:D:96A:UN'BGM+220+PO-1'UNT+3+M1'UNZ+1+777'",
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'EDIFACT',
          status: 'SUCCESS',
          transaction_type: 'ORDERS',
          account_id: null,
          account_name: null,
          payload: { BGM: { 'C106.1004': 'PO-1' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const ast = assembleTransactionEnvelopeAst(detail);
    expect(ast).toMatchObject({
      interchange_UNB: [
        {
          UNB: { 'S002.0004': 'SENDER', 'S003.0010': 'RECV', '0020': '777' },
          transaction_UNH: [
            {
              UNH: { '0062': 'M1', 'S009.0065': 'ORDERS' },
              BGM: { 'C106.1004': 'PO-1' },
            },
          ],
        },
      ],
    });
  });

  it('unwraps array-shaped outbound API edi_json payloads so transaction details render inside ST', async () => {
    await loadStandardDictionary('X12');
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        direction: 'OUTBOUND',
        transaction_type: '204',
        envelope_version: '004010',
        interchange_control_no: '12949',
        edi_data:
          'ISA*00*          *00*          *02*PARTNER        *ZZ*SOOPAEDI       *261023*1518*U*00401*000012949*0*P*:~GS*SM*PARTNER*SOOPAEDI*20261023*1518*12949*X*004010~ST*204*0001~B2**TOHL**30773883**PP~SE*2*0001~GE*1*12949~IEA*1*000012949~',
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'OUTBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: 'acc_1',
          account_name: 'LogiFlow',
          payload: [
            {
              B2: { B202: 'TOHL', B204: '30773883' },
              B2A: { B2A01: '00' },
            },
          ],
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const ast = assembleTransactionEnvelopeAst(detail);
    expect(ast).toMatchObject({
      interchange_ISA: [
        {
          ISA: { ISA13: '000012949' },
          group_GS: [
            {
              GS: { GS01: 'SM', GS06: '12949' },
              transaction_ST: [
                {
                  ST: { ST01: '204', ST02: '0001' },
                  B2: { B202: 'TOHL', B204: '30773883' },
                  B2A: { B2A01: '00' },
                },
              ],
            },
          ],
        },
      ],
    });

    const html = renderToStaticMarkup(
      <DocumentArtifactTab detail={detail} onSwitchTab={() => undefined} />,
    );

    expect(html).toContain('Interchange Information');
    expect(html).toContain('Groups');
    expect(html).toContain('12949');
    expect(html).not.toContain('30773883');
  });

  it('assembles multi-ISA X12 wire envelopes without bleeding groups across interchanges', () => {
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        format_standard: 'X12',
        edi_data:
          'ISA*00*          *00*          *02*PARTNER_A      *ZZ*SOOPAEDI       *261023*1518*U*00401*000000101*0*P*:~GS*SM*PARTNER_A*SOOPAEDI*20261023*1518*101*X*004010~ST*204*0001~B2**TOHL**LOAD-A**PP~SE*2*0001~GE*1*101~IEA*1*000000101~ISA*00*          *00*          *02*PARTNER_B      *ZZ*SOOPAEDI       *261023*1520*U*00401*000000102*0*P*:~GS*SM*PARTNER_B*SOOPAEDI*20261023*1520*102*X*004010~ST*204*0002~B2**TOHL**LOAD-B**PP~SE*2*0002~GE*1*102~IEA*1*000000102~',
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: 'acc_1',
          account_name: 'LogiFlow',
          payload: { B2: { B204: 'LOAD-A' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
        {
          id: 'json_2',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: 'acc_1',
          account_name: 'LogiFlow',
          payload: { B2: { B204: 'LOAD-B' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const ast = assembleTransactionEnvelopeAst(detail);
    expect(ast).toMatchObject({
      interchange_ISA: [
        {
          ISA: { ISA06: 'PARTNER_A', ISA13: '000000101' },
          group_GS: [{ GS: { GS06: '101' }, transaction_ST: [{ B2: { B204: 'LOAD-A' } }] }],
        },
        {
          ISA: { ISA06: 'PARTNER_B', ISA13: '000000102' },
          group_GS: [{ GS: { GS06: '102' }, transaction_ST: [{ B2: { B204: 'LOAD-B' } }] }],
        },
      ],
    });
  });

  it('assembles 3-level multi-UNB EDIFACT with UNA custom delimiters and preserves escaped characters', () => {
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        format_standard: 'EDIFACT',
        edi_data:
          "UNA^+.? 'UNB+UNOC^3+ACME?+CO^14+RECV^14+261023^1518+100'UNG+ORDERS+ACME?+CO^14+RECV^14+261023^1518+50+UN+D^96A'UNH+M1+ORDERS^D^96A'BGM+220+PO-1'UNT+3+M1'UNE+1+50'UNZ+1+100'UNB+UNOC^3+BETA??INC^14+RECV^14+261023^1522+200'UNH+M2+ORDERS^D^96A'BGM+220+PO-2'UNT+3+M2'UNZ+1+200'",
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'EDIFACT',
          status: 'SUCCESS',
          transaction_type: 'ORDERS',
          account_id: null,
          account_name: null,
          payload: { BGM: { 'C106.1004': 'PO-1' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
        {
          id: 'json_2',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'EDIFACT',
          status: 'SUCCESS',
          transaction_type: 'ORDERS',
          account_id: null,
          account_name: null,
          payload: { BGM: { 'C106.1004': 'PO-2' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const ast = assembleTransactionEnvelopeAst(detail);
    expect(ast).toMatchObject({
      interchange_UNB: [
        {
          UNB: { 'S002.0004': 'ACME+CO', '0020': '100' },
          group_UNG: [
            {
              UNG: { '0038': 'ORDERS', '0048': '50' },
              transaction_UNH: [{ UNH: { '0062': 'M1' }, BGM: { 'C106.1004': 'PO-1' } }],
            },
          ],
        },
        {
          UNB: { 'S002.0004': 'BETA?INC', '0020': '200' },
          transaction_UNH: [{ UNH: { '0062': 'M2' }, BGM: { 'C106.1004': 'PO-2' } }],
        },
      ],
    });
  });

  it('returns unwrapped JSON when edi_message is null and omits GS01 for unmapped fallback types', () => {
    const noMsgDetail = makeDetail({
      edi_message: null,
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'OUTBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '820',
          account_id: null,
          account_name: null,
          payload: { BPR: { BPR02: '100.00' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });
    expect(assembleTransactionEnvelopeAst(noMsgDetail)).toEqual({ BPR: { BPR02: '100.00' } });

    const unmappedFallback = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        edi_data: null,
        interchange_control_no: '9001',
        transaction_type: '820',
      },
      edi_json: noMsgDetail.edi_json,
    });
    const fallbackAst = assembleTransactionEnvelopeAst(unmappedFallback) as {
      interchange_ISA: Array<{ group_GS: Array<{ GS: Record<string, string> }> }>;
    };
    expect(fallbackAst.interchange_ISA[0]?.group_GS[0]?.GS.GS01).toBeUndefined();
  });

  it('falls back instead of dropping trailing edi_json rows when wire ST count is smaller', () => {
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        interchange_control_no: '7777',
        transaction_type: '204',
        edi_data:
          'ISA*00*          *00*          *02*PARTNER        *ZZ*SOOPAEDI       *261023*1518*U*00401*000007777*0*P*:~GS*SM*PARTNER*SOOPAEDI*20261023*1518*7777*X*004010~ST*204*0001~B2**TOHL**DOC-1**PP~SE*2*0001~GE*1*7777~IEA*1*000007777~',
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: null,
          account_name: null,
          payload: { B2: { B204: 'DOC-1' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
        {
          id: 'json_2',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: null,
          account_name: null,
          payload: { B2: { B204: 'DOC-2' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const ast = assembleTransactionEnvelopeAst(detail) as {
      interchange_ISA: Array<{
        group_GS: Array<{ transaction_ST: Array<{ B2: { B204: string } }> }>;
      }>;
    };
    const txs = ast.interchange_ISA[0]?.group_GS[0]?.transaction_ST ?? [];
    expect(txs).toHaveLength(2);
    expect(txs[1]?.B2.B204).toBe('DOC-2');
  });

  it('merges already-enveloped payloads across edi_json entries even when first payload is null', () => {
    const detail = makeDetail({
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: null,
          account_name: null,
          payload: null,
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
        {
          id: 'json_2',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: null,
          account_name: null,
          payload: { interchange_ISA: [{ ISA: { ISA13: '900' }, group_GS: [] }] },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    expect(assembleTransactionEnvelopeAst(detail)).toEqual({
      interchange_ISA: [{ ISA: { ISA13: '900' }, group_GS: [] }],
    });
  });

  it('merges mixed enveloped and unwrapped edi_json rows without dropping unwrapped records', () => {
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        interchange_control_no: '9002',
        transaction_type: '204',
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: null,
          account_name: null,
          payload: { interchange_ISA: [{ ISA: { ISA13: '9001' }, group_GS: [] }] },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
        {
          id: 'json_2',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '850',
          account_id: null,
          account_name: null,
          payload: { BEG: { BEG03: 'PO-EXTRA' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const ast = assembleTransactionEnvelopeAst(detail) as {
      interchange_ISA: Array<{ ISA: { ISA13: string } }>;
    };
    expect(ast.interchange_ISA).toHaveLength(2);
    expect(ast.interchange_ISA[0]?.ISA.ISA13).toBe('9001');
    expect(ast.interchange_ISA[1]?.ISA.ISA13).toBe('9002');
  });

  it('preserves both interchange_ISA and interchange_UNB when merging heterogeneous envelopes', () => {
    const detail = makeDetail({
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: null,
          account_name: null,
          payload: { interchange_ISA: [{ ISA: { ISA13: '101' }, group_GS: [] }] },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
        {
          id: 'json_2',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'EDIFACT',
          status: 'SUCCESS',
          transaction_type: 'ORDERS',
          account_id: null,
          account_name: null,
          payload: { interchange_UNB: [{ UNB: { '0020': '202' }, transaction_UNH: [] }] },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    expect(assembleTransactionEnvelopeAst(detail)).toEqual({
      interchange_ISA: [{ ISA: { ISA13: '101' }, group_GS: [] }],
      interchange_UNB: [{ UNB: { '0020': '202' }, transaction_UNH: [] }],
    });
  });

  it('preserves per-document transaction_type for heterogeneous unwrapped edi_json docs', () => {
    const detail = makeDetail({
      edi_message: null,
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'OUTBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '850',
          account_id: null,
          account_name: null,
          payload: { BEG: { BEG03: 'PO-1' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
        {
          id: 'json_2',
          trace_id: 'trc_1',
          direction: 'OUTBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '810',
          account_id: null,
          account_name: null,
          payload: { BIG: { BIG02: 'INV-1' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    expect(assembleTransactionEnvelopeAst(detail)).toEqual({
      transaction_ST: [
        { ST: { ST01: '850', ST02: '0001' }, BEG: { BEG03: 'PO-1' } },
        { ST: { ST01: '810', ST02: '0002' }, BIG: { BIG02: 'INV-1' } },
      ],
    });
  });

  it('scans interleaved UNA delimiter changes across multiple UNB interchanges', () => {
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        format_standard: 'EDIFACT',
        edi_data:
          "UNA^+.? 'UNB+UNOC^3+ALPHA+RECV+261023^1518+100'UNH+M1+ORDERS^D^96A'BGM+220+PO-1'UNT+3+M1'UNZ+1+100'UNA:*.? !UNB*UNOC:3*BETA?+X*RECV*261023:1520*200!UNH*M2*ORDERS:D:96A!BGM*220*PO-2!UNT*3*M2!UNZ*1*200!",
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'EDIFACT',
          status: 'SUCCESS',
          transaction_type: 'ORDERS',
          account_id: null,
          account_name: null,
          payload: { BGM: { 'C106.1004': 'PO-1' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
        {
          id: 'json_2',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'EDIFACT',
          status: 'SUCCESS',
          transaction_type: 'ORDERS',
          account_id: null,
          account_name: null,
          payload: { BGM: { 'C106.1004': 'PO-2' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    expect(assembleTransactionEnvelopeAst(detail)).toMatchObject({
      interchange_UNB: [
        {
          UNB: { 'S002.0004': 'ALPHA', '0020': '100' },
          transaction_UNH: [{ UNH: { '0062': 'M1' }, BGM: { 'C106.1004': 'PO-1' } }],
        },
        {
          UNB: { 'S002.0004': 'BETA+X', '0020': '200' },
          transaction_UNH: [{ UNH: { '0062': 'M2' }, BGM: { 'C106.1004': 'PO-2' } }],
        },
      ],
    });
  });

  it('omits phantom GS groups when X12 wire envelope contains ST without GS', () => {
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        format_standard: 'X12',
        edi_data:
          'ISA*00*          *00*          *02*PARTNER        *ZZ*SOOPAEDI       *261023*1518*U*00401*000000301*0*P*:~ST*204*0001~B2**TOHL**NO-GS-1**PP~SE*2*0001~IEA*1*000000301~',
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'SUCCESS',
          transaction_type: '204',
          account_id: null,
          account_name: null,
          payload: { B2: { B204: 'NO-GS-1' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const ast = assembleTransactionEnvelopeAst(detail) as {
      interchange_ISA: Array<Record<string, unknown>>;
    };
    expect(ast.interchange_ISA[0]?.group_GS).toBeUndefined();
    expect(ast.interchange_ISA[0]?.transaction_ST).toMatchObject([
      { ST: { ST01: '204', ST02: '0001' }, B2: { B204: 'NO-GS-1' } },
    ]);
  });

  it('offers Inspect Raw EDI button when JSON payloads are empty but raw edi_data exists', () => {
    const detail = makeDetail({
      edi_message: {
        ...makeDetail().edi_message!,
        edi_data: 'ISA*00*...',
      },
      edi_json: [
        {
          id: 'json_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          standard: 'X12',
          status: 'FAILED',
          transaction_type: '204',
          account_id: null,
          account_name: null,
          payload: null,
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const html = renderToStaticMarkup(
      <DocumentArtifactTab detail={detail} onSwitchTab={() => undefined} />,
    );
    expect(html).toContain('No parsed JSON payload available for this document.');
    expect(html).toContain('Inspect Raw EDI');
  });

  it('displays Business JSON fallback identifiers and failure copy when EDI transformation failed', () => {
    const failedBizDetail = makeDetail({
      edi_message: null,
      edi_json: [],
      overall_status: 'FAILED',
      transform_status: 'FAILED',
      failed_stage: 'TRANSFORM',
      business_json: [
        {
          id: 'bj_failed',
          trace_id: 'trc_1',
          direction: 'OUTBOUND',
          doc_index: 0,
          document_type: 'load_tender',
          schema_version: '1.0',
          status: 'FAILED',
          error_code: 'CANONICAL_SCHEMA_INVALID',
          status_message: "Missing required field 'shipment_id'.",
          error_details: { field_path: 'shipment_id' },
          transaction_type: '204',
          standard: 'x12',
          payload: { document_type: 'load_tender' },
          business_metadata: { load_number: 'LD-404' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const docHtml = renderToStaticMarkup(
      <DocumentArtifactTab detail={failedBizDetail} onSwitchTab={() => undefined} />,
    );
    expect(docHtml).toContain('LD-404');
    expect(docHtml).toContain('Structured EDI unavailable — transformation failed');
    expect(docHtml).toContain('Inspect Business JSON');
  });

  it('renders Business JSON Document view with failure banner when EDI transformation failed on full canonical payload', () => {
    const failedFullBizDetail = makeDetail({
      edi_message: null,
      edi_json: [],
      overall_status: 'FAILED',
      transform_status: 'FAILED',
      failed_stage: 'TRANSFORM',
      business_json: [
        {
          id: 'bj_failed_full',
          trace_id: 'trc_1',
          direction: 'OUTBOUND',
          doc_index: 0,
          document_type: 'load_tender',
          schema_version: '1.0',
          status: 'FAILED',
          error_code: 'CANONICAL_SCHEMA_INVALID',
          status_message: 'Mapping error.',
          error_details: null,
          transaction_type: '204',
          standard: 'x12',
          payload: {
            schema_version: '1.0',
            document_type: 'load_tender',
            transaction_type: '204',
            standard: 'x12',
            shipment_id: 'SHIP-FULL-404',
            carrier_scac: 'TOHL',
            stops: [
              {
                sequence: 1,
                stop_type: 'Load',
                appointments: [{ event: 'Scheduled Pick-Up Date', date: '2026-03-01' }],
                location: { role: 'Ship From', name: 'Memphis Warehouse' },
              },
            ],
          },
          business_metadata: { load_number: 'SHIP-FULL-404' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const docHtml = renderToStaticMarkup(
      <DocumentArtifactTab detail={failedFullBizDetail} onSwitchTab={() => undefined} />,
    );
    expect(docHtml).toContain('Structured EDI unavailable — transformation failed');
    expect(docHtml).toContain('SHIP-FULL-404');
    expect(docHtml).toContain('Stop #1 — Load');
    expect(docHtml).toContain('Memphis Warehouse');
    expect(docHtml).not.toContain('Show EDI Codes');
  });
});

describe('JsonArtifactTab', () => {
  const defaultProps = {
    traceId: 'trc_1',
    selectedDocIndex: 0,
    onSelectDocIndex: () => undefined,
    isEditing: false,
    onStartEdit: () => undefined,
    onCancelEdit: () => undefined,
    onSubmitModified: () => undefined,
    isSubmitting: false,
  };

  const makeInboundBothDetail = () =>
    makeDetail({
      business_json: [
        {
          id: 'bj_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          doc_index: 0,
          document_type: 'motor_carrier_load_tender',
          schema_version: '1.0',
          status: 'DELIVERED',
          transaction_type: '204',
          standard: 'X12',
          payload: { shipment_id: 'BIZ-204-IN' },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
      edi_json: [
        {
          id: 'ej_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          doc_index: 0,
          status: 'DELIVERED',
          transaction_type: '204',
          standard: 'X12',
          payload: { B2: { B204: 'RAW-204' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
      api_gateway: [
        {
          id: 'gw_1',
          trace_id: 'trc_1',
          status: 'DELIVERED',
          webhook_url: 'https://erp.example.com/edi',
          http_status_code: 200,
          payload: { metadata: { payload_format: 'EDI_JSON' } },
          response: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

  it('renders Business JSON Payload without nested format toggle or Business Metadata card', () => {
    const inboundWithMeta = makeInboundBothDetail();
    inboundWithMeta.business_json[0]!.business_metadata = {
      load_number: 'LD-100',
      _routing: { trading_partner_id: 'tp_secret' },
    };

    const bizHtml = renderToStaticMarkup(
      <JsonArtifactTab detail={inboundWithMeta} {...defaultProps} format="BUSINESS_JSON" />,
    );
    expect(bizHtml).toContain('Business JSON Payload');
    expect(bizHtml).toContain('Webhook delivery format: EDI JSON');
    expect(bizHtml).not.toContain('aria-label="JSON payload representation"');
    expect(bizHtml).not.toContain('Business Metadata');
    expect(bizHtml).not.toContain('_routing');
    expect(bizHtml).not.toContain('Edit &amp; Replay');
  });

  it('enables Edit & Replay button on OUTBOUND traces', () => {
    const baseMsg = makeDetail().edi_message!;
    const outboundDetail = makeDetail({
      edi_message: { ...baseMsg, direction: 'OUTBOUND', edi_data: 'ISA*...' },
      business_json: [
        {
          id: 'bj_out_1',
          trace_id: 'trc_1',
          direction: 'OUTBOUND',
          doc_index: 0,
          document_type: 'motor_carrier_load_tender',
          schema_version: '1.0',
          status: 'TRANSFORMED',
          transaction_type: '204',
          standard: 'X12',
          payload: { shipment_id: 'BIZ-204-OUT' },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const outboundHtml = renderToStaticMarkup(
      <JsonArtifactTab detail={outboundDetail} {...defaultProps} format="BUSINESS_JSON" />,
    );
    expect(outboundHtml).toContain('Edit &amp; Replay');
    expect(outboundHtml).not.toContain('Webhook delivery format: EDI JSON');
  });

  it('renders EDI JSON Payload independently without EDI JSON delivery note when webhook uses BUSINESS_JSON', () => {
    const inboundDetail = makeDetail({
      edi_json: [
        {
          id: 'ej_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          doc_index: 0,
          status: 'DELIVERED',
          transaction_type: '204',
          standard: 'X12',
          payload: { B2: { B204: 'EDI-ONLY-204' } },
          business_metadata: { shipment_id: 'EDI-ONLY-204' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
      api_gateway: [
        {
          id: 'gw_1',
          trace_id: 'trc_1',
          status: 'DELIVERED',
          webhook_url: 'https://erp.example.com/edi',
          http_status_code: 200,
          payload: { metadata: { payload_format: 'BUSINESS_JSON' } },
          response: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const html = renderToStaticMarkup(
      <JsonArtifactTab detail={inboundDetail} {...defaultProps} format="EDI_JSON" />,
    );
    expect(html).toContain('EDI JSON Payload');
    expect(html).not.toContain('Webhook delivery format: EDI JSON');
    expect(html).not.toContain('Business Metadata');
  });

  it('renders Canonical Business JSON unavailable when BUSINESS_JSON tab is opened on an EDI-only trace', () => {
    const ediOnlyDetail = makeDetail({
      edi_json: [
        {
          id: 'ej_only',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          doc_index: 0,
          status: 'DELIVERED',
          transaction_type: '850',
          standard: 'X12',
          payload: { BEG: { BEG03: 'PO-ONLY' } },
          business_metadata: null,
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const html = renderToStaticMarkup(
      <JsonArtifactTab detail={ediOnlyDetail} {...defaultProps} format="BUSINESS_JSON" />,
    );
    expect(html).toContain('Canonical Business JSON unavailable');
  });

  it('renders Editing creates a new outbound replay trace banner while editing', () => {
    const outboundHtml = renderToStaticMarkup(
      <JsonArtifactTab
        detail={makeInboundBothDetail()}
        {...defaultProps}
        format="BUSINESS_JSON"
        isEditing
      />,
    );
    expect(outboundHtml).toContain('Submit &amp; Replay');
    expect(outboundHtml).toContain('Submitting creates a new outbound replay trace');
  });

  it('does not fall back to doc #0 Business JSON when selecting sparse doc #1 without canonical projection', () => {
    const sparseMultiDocDetail = makeDetail({
      edi_json: [
        {
          id: 'ej_0',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          doc_index: 0,
          status: 'DELIVERED',
          transaction_type: '204',
          standard: 'X12',
          payload: { B2: { B204: 'SHIP-0' } },
          business_metadata: { shipment_id: 'SHIP-0' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
        {
          id: 'ej_1',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          doc_index: 1,
          status: 'DELIVERED',
          transaction_type: '204',
          standard: 'X12',
          payload: { B2: { B204: 'SHIP-1' } },
          business_metadata: { shipment_id: 'SHIP-1' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
      business_json: [
        {
          id: 'bj_0',
          trace_id: 'trc_1',
          direction: 'INBOUND',
          doc_index: 0,
          document_type: 'load_tender',
          schema_version: '1.0',
          status: 'PARSED',
          transaction_type: '204',
          standard: 'x12',
          payload: { shipment_id: 'SHIP-0' },
          business_metadata: { shipment_id: 'SHIP-0' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const html = renderToStaticMarkup(
      <JsonArtifactTab
        detail={sparseMultiDocDetail}
        {...defaultProps}
        format="BUSINESS_JSON"
        selectedDocIndex={1}
      />,
    );
    expect(html).toContain('Inspecting document 2 of 2');
    expect(html).toContain('Canonical Business JSON unavailable');
  });

  it('renders diagnostic alert banner when selected Business JSON document failed transformation', () => {
    const failedBizDetail = makeDetail({
      edi_message: null,
      edi_json: [],
      business_json: [
        {
          id: 'bj_failed',
          trace_id: 'trc_1',
          direction: 'OUTBOUND',
          doc_index: 0,
          document_type: 'load_tender',
          schema_version: '1.0',
          status: 'FAILED',
          error_code: 'CANONICAL_SCHEMA_INVALID',
          status_message: "Missing required field 'shipment_id'.",
          error_details: { field_path: 'shipment_id' },
          transaction_type: '204',
          standard: 'x12',
          payload: { document_type: 'load_tender' },
          business_metadata: { load_number: 'LD-404' },
          created_at: BASE_TS,
          updated_at: BASE_TS,
          replay_count: 0,
          parent_trace_id: null,
          original_trace_id: 'trc_1',
        },
      ],
    });

    const jsonHtml = renderToStaticMarkup(
      <JsonArtifactTab detail={failedBizDetail} {...defaultProps} format="BUSINESS_JSON" />,
    );
    expect(jsonHtml).toContain('role="alert"');
    expect(jsonHtml).toContain('Document transformation failed');
    expect(jsonHtml).toContain('CANONICAL_SCHEMA_INVALID');
    expect(jsonHtml).toContain('Missing required field');
    expect(jsonHtml).not.toContain('Business Metadata');
  });
});
