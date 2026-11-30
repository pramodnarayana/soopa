import { describe, expect, it } from 'vitest';
import { OnboardAs2FormSchema, TradingPartnerSchema } from './types';

describe('OnboardAs2FormSchema', () => {
  it('accepts HTTPS partner URL with minimal 4 fields', () => {
    const res = OnboardAs2FormSchema.safeParse({
      partner_name: 'Walmart US',
      remote_as2_id: 'WALMART_AS2',
      remote_url: 'https://as2.walmart.example.com/inbox',
      remote_signing_cert_pem: '-----BEGIN CERTIFICATE-----\nCERT\n-----END CERTIFICATE-----',
    });
    expect(res.success).toBe(true);
    if (res.success) {
      expect(res.data.encryption_algorithm).toBe('AES256');
      expect(res.data.signature_algorithm).toBe('SHA256');
      expect(res.data.mdn_mode).toBe('SYNC');
      expect(res.data.create_outbound_route).toBe(true);
    }
  });

  it('accepts plain HTTP partner URL for legacy AS2 endpoints', () => {
    const res = OnboardAs2FormSchema.safeParse({
      partner_name: 'Legacy Freight',
      remote_as2_id: 'LEGACY_AS2',
      remote_url: 'http://as2.legacy.example.com:8080/HttpReceiver',
    });
    expect(res.success).toBe(true);
  });

  it('rejects non-HTTP schemes like ftp://', () => {
    const res = OnboardAs2FormSchema.safeParse({
      partner_name: 'Bad URL Partner',
      remote_as2_id: 'BAD_AS2',
      remote_url: 'ftp://files.partner.example.com',
    });
    expect(res.success).toBe(false);
  });

  it('rejects whitespace inside remote_as2_id', () => {
    const res = OnboardAs2FormSchema.safeParse({
      partner_name: 'Spaces Partner',
      remote_as2_id: 'BAD AS2 ID',
      remote_url: 'https://as2.partner.example.com/inbox',
    });
    expect(res.success).toBe(false);
  });
});

describe('TradingPartnerSchema', () => {
  it('parses a partner with nested AS2 and SFTP connections', () => {
    const parsed = TradingPartnerSchema.parse({
      id: 'tp_123',
      tenant_id: 'ten_1',
      name: 'Acme Logistics',
      status: 'ACTIVE',
      as2_connections: [
        {
          id: 'as2c_1',
          tenant_id: 'ten_1',
          trading_partner_id: 'tp_123',
          local_profile_id: 'lap_1',
          name: 'Acme AS2 Prod',
          environment: 'PROD',
          remote_as2_id: 'ACME_AS2',
          remote_url: 'https://as2.acme.example.com/inbox',
          has_remote_signing_cert: true,
          has_prev_remote_signing_cert: false,
          has_remote_encryption_cert: false,
          has_prev_remote_encryption_cert: false,
          encryption_algorithm: 'AES256',
          signature_algorithm: 'SHA256',
          mdn_mode: 'SYNC',
          mdn_signing_algorithm: 'SHA256',
          compression_enabled: false,
          require_signed_inbound: true,
          require_encrypted_inbound: true,
          active: true,
          created_at: '2026-01-01T00:00:00Z',
          updated_at: '2026-01-01T00:00:00Z',
        },
      ],
      sftp_connections: [],
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    });
    expect(parsed.as2_connections).toHaveLength(1);
    expect(parsed.sftp_connections).toHaveLength(0);
  });
});
