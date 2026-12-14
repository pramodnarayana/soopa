import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import {
  CopyTraceIdButton,
  TransactionDocumentCell,
  TransactionPartnerCell,
} from '../features/transactions/components/TransactionStatusPrimitives';
import type { TransactionSummary } from '../features/transactions/types';

function makeSummary(overrides: Partial<TransactionSummary> = {}): TransactionSummary {
  return {
    trace_id: 'sys_trac_01JXYZSECRETTRACE',
    direction: 'INBOUND',
    overall_status: 'DELIVERED',
    ingest_status: 'COMPLETED',
    transform_status: 'COMPLETED',
    delivery_status: 'COMPLETED',
    failed_stage: null,
    transaction_type: '204',
    format_standard: 'x12',
    document_count: 1,
    business_reference: '30773883',
    trading_partner_id: 'tp_1',
    trading_partner_name: 'Acme Logistics',
    partner_account_id: null,
    account_id: 'ACME-01',
    account_name: 'Acme US',
    connection_type: 'AS2',
    sender_id: null,
    receiver_id: null,
    interchange_control_no: '000000123',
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

describe('TransactionDocumentCell', () => {
  it('displays business reference and human document context without control numbers or trace IDs', () => {
    const html = renderToStaticMarkup(<TransactionDocumentCell tx={makeSummary()} />);

    expect(html).toContain('30773883');
    expect(html).toContain('Load Tender · X12');
    expect(html).toContain('border-indigo-500/25 bg-indigo-500/10');
    expect(html).not.toContain('#000000123');
    expect(html).not.toContain('sys_trac_01JXYZSECRETTRACE');
  });

  it('uses uploaded file_name before generic label when business_reference is missing', () => {
    const html = renderToStaticMarkup(
      <TransactionDocumentCell
        tx={makeSummary({
          business_reference: null,
          file_name: 'inbound_204_failure.edi',
        })}
      />,
    );

    expect(html).toContain('inbound_204_failure.edi');
    expect(html).toContain('Load Tender · X12');
    expect(html).not.toContain('sys_trac_');
  });

  it('falls back to human document label when business_reference and file_name are missing', () => {
    const html = renderToStaticMarkup(
      <TransactionDocumentCell
        tx={makeSummary({
          business_reference: null,
          file_name: null,
        })}
      />,
    );

    expect(html).toContain('Load Tender');
    expect(html).toContain('X12');
    expect(html).not.toContain('#000000123');
    expect(html).not.toContain('sys_trac_');
  });

  it('falls back to generic EDI Transmission label when metadata is absent', () => {
    const html = renderToStaticMarkup(
      <TransactionDocumentCell
        tx={makeSummary({
          transaction_type: null,
          format_standard: null,
          business_reference: null,
          interchange_control_no: null,
          file_name: null,
        })}
      />,
    );

    expect(html).toContain('EDI Transmission');
    expect(html).not.toContain('sys_trac_');
  });
});

describe('TransactionPartnerCell and CopyTraceIdButton', () => {
  it('renders account_name without appending redundant account_id slug', () => {
    const html = renderToStaticMarkup(<TransactionPartnerCell tx={makeSummary()} />);

    expect(html).toContain('Acme Logistics');
    expect(html).toContain('Acme US');
    expect(html).not.toContain('Acme US · ACME-01');
  });

  it('omits sender_id → receiver_id fallback when account and partner name are absent', () => {
    const html = renderToStaticMarkup(
      <TransactionPartnerCell
        tx={makeSummary({
          trading_partner_name: null,
          account_name: null,
          account_id: null,
          sender_id: 'ACMESND',
          receiver_id: 'SOOPARCV',
        })}
      />,
    );

    expect(html).toContain('Unassigned Partner');
    expect(html).not.toContain('ACMESND');
    expect(html).not.toContain('SOOPARCV');
  });

  it('renders CopyTraceIdButton with accessible copy label', () => {
    const html = renderToStaticMarkup(<CopyTraceIdButton traceId="sys_trac_01JXYZSECRETTRACE" />);

    expect(html).toContain('Copy trace ID sys_trac_01JXYZSECRETTRACE');
  });
});
