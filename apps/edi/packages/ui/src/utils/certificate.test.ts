import { describe, expect, it } from 'vitest';
import { extractCertificateMaterial, hasSshPrivateKey } from './certificate';

describe('certificate utils', () => {
  it('extracts public certificate and private key from a combined PEM bundle', () => {
    const bundle = [
      '-----BEGIN CERTIFICATE-----',
      'MIIBcertdata==',
      '-----END CERTIFICATE-----',
      '-----BEGIN PRIVATE KEY-----',
      'MIIBkeydata==',
      '-----END PRIVATE KEY-----',
    ].join('\n');

    const result = extractCertificateMaterial(bundle);
    expect(result.hasPublicCert).toBe(true);
    expect(result.hasPrivateKey).toBe(true);
    expect(result.publicCert).toContain('BEGIN CERTIFICATE');
    expect(result.privateKey).toContain('BEGIN PRIVATE KEY');
  });

  it('detects public-only certificate without private key', () => {
    const cert = '-----BEGIN CERTIFICATE-----\nMIIBcert==\n-----END CERTIFICATE-----';
    const result = extractCertificateMaterial(cert);
    expect(result.hasPublicCert).toBe(true);
    expect(result.hasPrivateKey).toBe(false);
  });

  it('detects OpenSSH private keys', () => {
    const key =
      '-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjE=\n-----END OPENSSH PRIVATE KEY-----';
    expect(hasSshPrivateKey(key)).toBe(true);
  });

  it('rejects plain text as an SSH private key', () => {
    expect(hasSshPrivateKey('not a key')).toBe(false);
  });
});
