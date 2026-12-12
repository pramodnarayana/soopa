import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { As2Connection } from '../types';
import { TestAs2ConnectionSheet } from './TestAs2ConnectionSheet';

function makeConnection(overrides: Partial<As2Connection> = {}): As2Connection {
  return {
    id: 'as2_1',
    tenant_id: 'ten_1',
    trading_partner_id: 'tp_1',
    local_profile_id: 'lap_1',
    name: 'CHRobinson AS2',
    environment: 'PROD',
    remote_as2_id: 'CHROBINSON_AS2',
    remote_url: 'https://chrobinson.as2.localhost/inbox',
    has_remote_signing_cert: true,
    has_prev_remote_signing_cert: false,
    signing_cert_fingerprint_sha256: 'abc',
    signing_cert_not_after: null,
    has_remote_encryption_cert: false,
    has_prev_remote_encryption_cert: false,
    encryption_cert_fingerprint_sha256: null,
    encryption_cert_not_after: null,
    encryption_algorithm: 'AES256',
    signature_algorithm: 'SHA256',
    mdn_mode: 'SYNC',
    mdn_signing_algorithm: 'SHA256',
    async_mdn_url: null,
    compression_enabled: false,
    require_signed_inbound: true,
    require_encrypted_inbound: true,
    active: true,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  };
}

describe('TestAs2ConnectionSheet', () => {
  it('renders clean header, payload field, sample 204 action, and Send button without clutter', () => {
    const html = renderToStaticMarkup(
      <TestAs2ConnectionSheet
        connection={makeConnection()}
        localAs2Id="GREATLAKES_AS2"
        open
        isPending={false}
        onOpenChange={() => undefined}
        onSendTest={async () => ({ success: true })}
      />,
    );

    expect(html).toContain('Test AS2 Connection');
    expect(html).toContain('Payload');
    expect(html).toContain('Insert Sample 204');
    expect(html).toContain('>Send<');
    expect(html).not.toContain('SYNC MDN');
    expect(html).not.toContain('Remote AS2 ID:');
    expect(html).not.toContain('AS2 payload test probe');
  });

  it('disables sheet controls including top-right close button when transmission is pending', () => {
    const html = renderToStaticMarkup(
      <TestAs2ConnectionSheet
        connection={makeConnection()}
        open
        isPending
        onOpenChange={() => undefined}
        onSendTest={async () => ({ success: true })}
      />,
    );

    expect(html).toContain('Sending...');
    expect(html).toMatch(/disabled=""[^>]*><svg[^>]*lucide-x/);
    expect(html).toMatch(/<textarea[^>]*disabled=""/);
    expect(html).toMatch(/disabled=""[^>]*>.*Insert Sample 204/);
    expect(html).toMatch(/disabled=""[^>]*>Close<\/button>/);
  });

  it('renders failure reason instead of truncated mdn_disposition when both are present', () => {
    const html = renderToStaticMarkup(
      <TestAs2ConnectionSheet
        connection={makeConnection()}
        open
        isPending={false}
        initialResult={{
          success: false,
          mdn_disposition: 'failed/Failure: invalid signature',
          reason: 'MDN failed: failed/Failure: invalid signature (full reason)',
          sent_payload: 'ISA*00*...',
          raw_mdn: 'Disposition: automatic-action/MDN-sent-automatically; processed/error',
        }}
        onOpenChange={() => undefined}
        onSendTest={async () => ({ success: false })}
      />,
    );

    expect(html).toContain('Failed');
    expect(html).toContain('MDN failed: failed/Failure: invalid signature (full reason)');
    expect(html).toContain('Sent Payload');
    expect(html).toContain('Raw MDN');
  });
});
