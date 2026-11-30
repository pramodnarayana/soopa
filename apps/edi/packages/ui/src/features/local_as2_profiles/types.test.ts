import { describe, expect, it } from 'vitest';
import { extractCertificateMaterial } from '../../utils/certificate';
import {
  evaluateCertificateExpiry,
  formatAs2ExchangeSheet,
  LocalAs2ProfileExportSchema,
  LocalAs2ProfileSchema,
} from './types';

describe('evaluateCertificateExpiry', () => {
  const fixedNow = new Date('2026-06-01T00:00:00Z');

  it('returns healthy when expiry is more than 60 days away', () => {
    const info = evaluateCertificateExpiry('2027-06-01T00:00:00Z', fixedNow);
    expect(info.severity).toBe('healthy');
    expect(info.daysRemaining).toBe(365);
  });

  it('returns warning when expiry is within 60 days', () => {
    const info = evaluateCertificateExpiry('2026-07-10T00:00:00Z', fixedNow);
    expect(info.severity).toBe('warning');
    expect(info.daysRemaining).toBe(39);
  });

  it('returns critical when expiry is within 14 days', () => {
    const info = evaluateCertificateExpiry('2026-06-10T00:00:00Z', fixedNow);
    expect(info.severity).toBe('critical');
    expect(info.daysRemaining).toBe(9);
  });

  it('returns critical when certificate is already expired', () => {
    const info = evaluateCertificateExpiry('2026-05-20T00:00:00Z', fixedNow);
    expect(info.severity).toBe('critical');
    expect(info.label).toContain('Expired');
  });

  it('returns unknown when expiry is missing', () => {
    const info = evaluateCertificateExpiry(null, fixedNow);
    expect(info.severity).toBe('unknown');
    expect(info.daysRemaining).toBeNull();
  });
});

const SAMPLE_CAPABILITIES = {
  protocol_version: 'AS2 1.2 (RFC 4130)',
  message_format: 'S/MIME v3.2 (PKCS#7 / CMS)',
  compression: 'ZLIB (RFC 5402)',
  transport_protocols: ['HTTPS (TLS 1.2 / 1.3)', 'HTTP'],
  encryption_algorithms: [
    { code: 'AES256', label: 'AES-256-CBC', recommended: true, legacy: false },
    { code: 'AES128', label: 'AES-128-CBC', recommended: false, legacy: false },
    { code: '3DES', label: '3DES-EDE-CBC', recommended: false, legacy: true },
  ],
  signature_algorithms: [
    { code: 'SHA256', label: 'SHA-256', recommended: true, legacy: false },
    { code: 'SHA384', label: 'SHA-384', recommended: false, legacy: false },
    { code: 'SHA512', label: 'SHA-512', recommended: false, legacy: false },
    { code: 'SHA1', label: 'SHA-1', recommended: false, legacy: true },
  ],
  mdn_modes: [
    { code: 'SYNC', label: 'Synchronous MDN', recommended: true, legacy: false },
    { code: 'ASYNC', label: 'Asynchronous MDN', recommended: false, legacy: false },
    { code: 'NONE', label: 'No MDN', recommended: false, legacy: false },
  ],
  mdn_signing_algorithms: [
    { code: 'SHA256', label: 'Signed (SHA-256)', recommended: true, legacy: false },
    { code: 'SHA1', label: 'Signed (SHA-1)', recommended: false, legacy: true },
    { code: 'NONE', label: 'Unsigned', recommended: false, legacy: false },
  ],
  mic_algorithms: ['sha256', 'sha1', 'md5'],
};

describe('LocalAs2Profile schema', () => {
  it('parses environment-scoped HTTPS/HTTP endpoints on LocalAs2Profile', () => {
    const parsed = LocalAs2ProfileSchema.parse({
      id: 'lap_abc123',
      tenant_id: 'ten_1',
      name: 'Production AS2',
      as2_id: 'ACME_AS2',
      environment: 'PROD',
      is_default: true,
      as2_url: 'https://acme.as2.soopa.dev/inbox',
      as2_http_url: 'http://acme.as2.soopa.dev/inbox',
      public_cert_pem: '-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----',
      has_rollover_cert: false,
      rollover_certificate: null,
      capabilities: SAMPLE_CAPABILITIES,
      active: true,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    });
    expect(parsed.as2_url).toBe('https://acme.as2.soopa.dev/inbox');
    expect(parsed.as2_http_url).toBe('http://acme.as2.soopa.dev/inbox');
    expect(parsed.capabilities.encryption_algorithms[0]?.code).toBe('AES256');
  });

  it('parses rollover certificate metadata on LocalAs2Profile', () => {
    const parsed = LocalAs2ProfileSchema.parse({
      id: 'lap_abc123',
      tenant_id: 'ten_1',
      name: 'Production AS2',
      as2_id: 'ACME_AS2',
      environment: 'PROD',
      is_default: true,
      as2_url: 'https://acme.as2.soopa.dev/inbox',
      as2_http_url: 'http://acme.as2.soopa.dev/inbox',
      public_cert_pem: '-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----',
      has_rollover_cert: true,
      rollover_certificate: {
        pem: '-----BEGIN CERTIFICATE-----\nPREV\n-----END CERTIFICATE-----',
        sha256_fingerprint: '11:22:33',
        serial_number: '9988',
        subject_cn: 'ACME_AS2_PREV',
        not_before: '2024-01-01T00:00:00Z',
        not_after: '2026-12-31T00:00:00Z',
      },
      capabilities: SAMPLE_CAPABILITIES,
      active: true,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    });
    expect(parsed.has_rollover_cert).toBe(true);
    expect(parsed.rollover_certificate?.subject_cn).toBe('ACME_AS2_PREV');
  });
});

describe('formatAs2ExchangeSheet', () => {
  it('formats Production exchange sheet with Production URLs without private key material', () => {
    const sheet = LocalAs2ProfileExportSchema.parse({
      profile_id: 'lap_abc123',
      name: 'Production AS2',
      environment: 'PROD',
      as2_id: 'ACME_AS2',
      as2_url: 'https://acme.as2.soopa.dev/inbox',
      as2_http_url: 'http://acme.as2.soopa.dev/inbox',
      capabilities: SAMPLE_CAPABILITIES,
      certificate: {
        filename: 'ACME_AS2.cer',
        pem: '-----BEGIN CERTIFICATE-----\nPUBLICONLY\n-----END CERTIFICATE-----',
        sha256_fingerprint: 'AA:BB:CC',
        not_after: '2028-01-01T00:00:00Z',
      },
    });
    const text = formatAs2ExchangeSheet(sheet);
    expect(text).toContain('Production AS2 (Production)');
    expect(text).toContain('https://acme.as2.soopa.dev/inbox');
    expect(text).toContain('http://acme.as2.soopa.dev/inbox');
    expect(text).not.toContain('.test.as2.');
    expect(text).toContain('AES-256-CBC (Recommended)');
    expect(text).toContain('SHA-256 (Recommended)');
    expect(text).toContain('ACME_AS2');
    expect(text).toContain('PUBLICONLY');
    expect(text).not.toContain('PRIVATE KEY');
  });

  it('formats Test exchange sheet strictly with Test URLs only', () => {
    const sheet = LocalAs2ProfileExportSchema.parse({
      profile_id: 'lap_test123',
      name: 'Test AS2',
      environment: 'TEST',
      as2_id: 'ACME_AS2_TEST',
      as2_url: 'https://acme.test.as2.soopa.dev/inbox',
      as2_http_url: 'http://acme.test.as2.soopa.dev/inbox',
      capabilities: SAMPLE_CAPABILITIES,
      certificate: {
        filename: 'ACME_AS2_TEST.cer',
        pem: '-----BEGIN CERTIFICATE-----\nTESTPUBLIC\n-----END CERTIFICATE-----',
        sha256_fingerprint: 'DD:EE:FF',
        not_after: '2028-01-01T00:00:00Z',
      },
    });
    const text = formatAs2ExchangeSheet(sheet);
    expect(text).toContain('Test AS2 (Test)');
    expect(text).toContain('https://acme.test.as2.soopa.dev/inbox');
    expect(text).toContain('http://acme.test.as2.soopa.dev/inbox');
    expect(text).not.toContain('://acme.as2.');
  });
});

describe('extractCertificateMaterial', () => {
  it('extracts public certificate with private key from combined PEM text', () => {
    const combined = [
      '-----BEGIN CERTIFICATE-----',
      'MIIB...CERT',
      '-----END CERTIFICATE-----',
      '-----BEGIN RSA PRIVATE KEY-----',
      'MIIE...KEY',
      '-----END RSA PRIVATE KEY-----',
    ].join('\n');

    const extracted = extractCertificateMaterial(combined);
    expect(extracted.hasPublicCert).toBe(true);
    expect(extracted.hasPrivateKey).toBe(true);
    expect(extracted.publicCert).toContain('MIIB...CERT');
    expect(extracted.privateKey).toContain('MIIE...KEY');
  });

  it('detects missing private key when only a public certificate is provided', () => {
    const publicOnly = '-----BEGIN CERTIFICATE-----\nONLYCERT\n-----END CERTIFICATE-----';
    const extracted = extractCertificateMaterial(publicOnly);
    expect(extracted.hasPublicCert).toBe(true);
    expect(extracted.hasPrivateKey).toBe(false);
  });
});
