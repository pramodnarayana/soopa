import { describe, expect, it } from 'vitest';
import {
  buildStationCertificateRows,
  buildStationSummaryDescription,
  formatCertificateDate,
} from '../localAs2ProfileHelpers';
import type { LocalAs2Profile } from '../types';

function makeProfile(overrides: Partial<LocalAs2Profile> = {}): LocalAs2Profile {
  return {
    id: 'prof_1',
    tenant_id: 'ten_1',
    name: 'Primary Production',
    as2_id: 'ACME_PROD_AS2',
    environment: 'PROD',
    is_default: true,
    as2_url: 'https://as2.soopa.dev/receive',
    as2_http_url: 'http://as2.soopa.dev/receive',
    public_cert_pem: '-----BEGIN CERTIFICATE-----\nPRIMARY\n-----END CERTIFICATE-----',
    cert_fingerprint_sha256: 'AA:BB:CC',
    cert_serial_number: '1001',
    cert_subject_cn: 'as2.acme.com',
    cert_not_before: '2026-01-01T00:00:00Z',
    cert_not_after: '2027-06-01T00:00:00Z',
    has_rollover_cert: false,
    prev_cert_not_after: null,
    rollover_certificate: null,
    capabilities: {
      protocol_version: 'AS2 1.1',
      message_format: 'S/MIME',
      compression: 'ZLIB',
      transport_protocols: ['HTTPS', 'HTTP'],
      encryption_algorithms: [],
      signature_algorithms: [],
      mdn_modes: [],
      mdn_signing_algorithms: [],
      mic_algorithms: ['sha256'],
    },
    active: true,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  };
}

describe('localAs2ProfileHelpers', () => {
  it('builds single active certificate row when no rollover cert exists', () => {
    const rows = buildStationCertificateRows(makeProfile());
    expect(rows).toHaveLength(1);
    expect(rows[0].role).toBe('Active');
    expect(rows[0].subjectCn).toBe('as2.acme.com');
    expect(rows[0].downloadFilename).toBe('ACME_PROD_AS2.cer');
  });

  it('appends rollover certificate row when rollover cert is active', () => {
    const rows = buildStationCertificateRows(
      makeProfile({
        has_rollover_cert: true,
        rollover_certificate: {
          pem: '-----BEGIN CERTIFICATE-----\nPREV\n-----END CERTIFICATE-----',
          subject_cn: 'prev.as2.acme.com',
          serial_number: '0999',
          sha256_fingerprint: 'DD:EE:FF',
          not_before: '2025-01-01T00:00:00Z',
          not_after: '2026-12-15T00:00:00Z',
        },
      }),
    );
    expect(rows).toHaveLength(2);
    expect(rows[1].role).toBe('Rollover');
    expect(rows[1].subjectCn).toBe('prev.as2.acme.com');
    expect(rows[1].downloadFilename).toBe('ACME_PROD_AS2-rollover.cer');
  });

  it('builds station summary with environment and certificate validity', () => {
    const now = new Date('2026-11-30T00:00:00Z');
    const summary = buildStationSummaryDescription(makeProfile(), now);
    expect(summary).toBe('ACME_PROD_AS2 · Production · Valid (183d left)');
  });

  it('appends rollover indicator to station summary when rollover is active', () => {
    const now = new Date('2026-11-30T00:00:00Z');
    const summary = buildStationSummaryDescription(
      makeProfile({ environment: 'TEST', has_rollover_cert: true }),
      now,
    );
    expect(summary).toContain('Test');
    expect(summary).toContain('Rollover active');
  });

  it('returns em dash for invalid certificate dates', () => {
    expect(formatCertificateDate(null)).toBe('—');
    expect(formatCertificateDate('not-a-date')).toBe('—');
  });
});
