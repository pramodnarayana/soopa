import { describe, expect, it } from 'vitest';
import type { As2Connection, SftpConnection } from '../types';
import { buildUnifiedConnectionRows, getAs2SecuritySortRank } from './tableHelpers';

function makeAs2(overrides: Partial<As2Connection> = {}): As2Connection {
  return {
    id: 'as2_1',
    tenant_id: 'ten_1',
    trading_partner_id: 'tp_1',
    local_profile_id: 'lap_1',
    name: 'Walmart AS2',
    environment: 'PROD',
    remote_as2_id: 'WALMART_AS2',
    remote_url: 'https://as2.walmart.com/inbox',
    has_remote_signing_cert: true,
    has_prev_remote_signing_cert: false,
    signing_cert_fingerprint_sha256: 'abc',
    signing_cert_not_after: new Date(Date.now() + 200 * 86_400_000).toISOString(),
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

function makeSftp(overrides: Partial<SftpConnection> = {}): SftpConnection {
  return {
    id: 'sftp_1',
    tenant_id: 'ten_1',
    trading_partner_id: 'tp_1',
    name: 'Walmart SFTP',
    environment: 'TEST',
    host: 'sftp.walmart.com',
    port: 22,
    username: 'edi_user',
    host_key: null,
    inbound_remote_path: '/in',
    outbound_remote_path: '/out',
    has_password: false,
    has_private_key: true,
    active: true,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    ...overrides,
  };
}

describe('getAs2SecuritySortRank', () => {
  it('ranks critical expiring certificates ahead of missing, warning, and healthy', () => {
    const expired = makeAs2({
      signing_cert_not_after: new Date(Date.now() - 2 * 86_400_000).toISOString(),
    });
    const missing = makeAs2({ has_remote_signing_cert: false, signing_cert_not_after: null });
    const warning = makeAs2({
      signing_cert_not_after: new Date(Date.now() + 30 * 86_400_000).toISOString(),
    });
    const healthy = makeAs2({
      signing_cert_not_after: new Date(Date.now() + 180 * 86_400_000).toISOString(),
    });

    expect(getAs2SecuritySortRank(expired)).toBe(0);
    expect(getAs2SecuritySortRank(missing)).toBe(1);
    expect(getAs2SecuritySortRank(warning)).toBe(2);
    expect(getAs2SecuritySortRank(healthy)).toBe(3);
  });
});

describe('buildUnifiedConnectionRows', () => {
  it('normalizes AS2 and SFTP connections with searchable text and sort metadata', () => {
    const rows = buildUnifiedConnectionRows([makeAs2()], [makeSftp()]);
    expect(rows).toHaveLength(2);
    expect(rows[0]?.kind).toBe('AS2');
    expect(rows[0]?.searchText).toContain('walmart_as2');
    expect(rows[1]?.kind).toBe('SFTP');
    expect(rows[1]?.searchText).toContain('sftp.walmart.com');
  });
});
