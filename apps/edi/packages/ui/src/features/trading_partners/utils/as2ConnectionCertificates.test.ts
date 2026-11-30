import { describe, expect, it } from 'vitest';
import type { As2Connection } from '../types';
import { buildPartnerConnectionCertificateRows } from './as2ConnectionCertificates';

function makeConnection(overrides: Partial<As2Connection> = {}): As2Connection {
  return {
    id: 'conn_1',
    tenant_id: 'ten_1',
    trading_partner_id: 'tp_1',
    local_profile_id: 'prof_1',
    name: 'Walmart PROD AS2',
    environment: 'PROD',
    remote_as2_id: 'WALMART_AS2',
    remote_url: 'https://as2.walmart.example/receive',
    has_remote_signing_cert: true,
    has_prev_remote_signing_cert: false,
    signing_cert_fingerprint_sha256: 'AA:BB:CC',
    signing_cert_not_after: '2027-06-01T00:00:00Z',
    has_remote_encryption_cert: false,
    has_prev_remote_encryption_cert: false,
    encryption_cert_fingerprint_sha256: null,
    encryption_cert_not_after: null,
    signing_certificate: {
      pem: '-----BEGIN CERTIFICATE-----\nSIGN\n-----END CERTIFICATE-----',
      sha256_fingerprint: 'AA:BB:CC',
      serial_number: '1001',
      subject_cn: 'as2.walmart.example',
      not_before: '2026-01-01T00:00:00Z',
      not_after: '2027-06-01T00:00:00Z',
    },
    prev_signing_certificate: null,
    encryption_certificate: null,
    prev_encryption_certificate: null,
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

describe('buildPartnerConnectionCertificateRows', () => {
  it('returns empty array when no partner certificates are uploaded', () => {
    const rows = buildPartnerConnectionCertificateRows(
      makeConnection({
        has_remote_signing_cert: false,
        signing_certificate: null,
        signing_cert_fingerprint_sha256: null,
      }),
    );
    expect(rows).toEqual([]);
  });

  it('merges shared signing certificate into Signing & Encryption usage row', () => {
    const rows = buildPartnerConnectionCertificateRows(makeConnection());
    expect(rows).toHaveLength(1);
    expect(rows[0].role).toBe('Active');
    expect(rows[0].usage).toBe('Signing & Encryption');
    expect(rows[0].subjectCn).toBe('as2.walmart.example');
    expect(rows[0].serialNumber).toBe('1001');
  });

  it('splits distinct signing and encryption certificates into separate rows', () => {
    const rows = buildPartnerConnectionCertificateRows(
      makeConnection({
        has_remote_encryption_cert: true,
        encryption_cert_fingerprint_sha256: 'DD:EE:FF',
        encryption_cert_not_after: '2028-01-01T00:00:00Z',
        encryption_certificate: {
          pem: '-----BEGIN CERTIFICATE-----\nENC\n-----END CERTIFICATE-----',
          sha256_fingerprint: 'DD:EE:FF',
          serial_number: '2002',
          subject_cn: 'enc.walmart.example',
          not_before: '2026-02-01T00:00:00Z',
          not_after: '2028-01-01T00:00:00Z',
        },
      }),
    );
    expect(rows).toHaveLength(2);
    expect(rows[0].usage).toBe('Signing');
    expect(rows[1].usage).toBe('Encryption');
    expect(rows[1].subjectCn).toBe('enc.walmart.example');
  });

  it('includes rollover certificate row when previous signing certificate is present', () => {
    const rows = buildPartnerConnectionCertificateRows(
      makeConnection({
        has_prev_remote_signing_cert: true,
        prev_signing_certificate: {
          pem: '-----BEGIN CERTIFICATE-----\nPREV\n-----END CERTIFICATE-----',
          sha256_fingerprint: '99:88:77',
          serial_number: '0999',
          subject_cn: 'old.walmart.example',
          not_before: '2025-01-01T00:00:00Z',
          not_after: '2026-12-15T00:00:00Z',
        },
      }),
    );
    expect(rows).toHaveLength(2);
    expect(rows[1].role).toBe('Rollover');
    expect(rows[1].usage).toBe('Signing & Encryption');
    expect(rows[1].subjectCn).toBe('old.walmart.example');
  });

  it('labels signing rollover as Signing when partner uses a separate encryption certificate', () => {
    const rows = buildPartnerConnectionCertificateRows(
      makeConnection({
        has_remote_encryption_cert: true,
        encryption_cert_fingerprint_sha256: 'DD:EE:FF',
        encryption_certificate: {
          pem: '-----BEGIN CERTIFICATE-----\nENC\n-----END CERTIFICATE-----',
          sha256_fingerprint: 'DD:EE:FF',
          subject_cn: 'enc.walmart.example',
        },
        has_prev_remote_signing_cert: true,
        prev_signing_certificate: {
          pem: '-----BEGIN CERTIFICATE-----\nPREV_SIGN\n-----END CERTIFICATE-----',
          sha256_fingerprint: '99:88:77',
          subject_cn: 'old-sign.walmart.example',
        },
      }),
    );
    expect(rows).toHaveLength(3);
    expect(rows[2].role).toBe('Rollover');
    expect(rows[2].usage).toBe('Signing');
  });
});
