import { evaluateCertificateExpiry } from '../../local_as2_profiles/types';
import type { As2Connection, SftpConnection } from '../types';

export type UnifiedConnectionRow =
  | {
      readonly kind: 'AS2';
      readonly id: string;
      readonly name: string;
      readonly protocol: 'AS2';
      readonly environment: 'PROD' | 'TEST';
      readonly active: boolean;
      readonly certSortRank: number;
      readonly searchText: string;
      readonly connection: As2Connection;
    }
  | {
      readonly kind: 'SFTP';
      readonly id: string;
      readonly name: string;
      readonly protocol: 'SFTP';
      readonly environment: 'PROD' | 'TEST';
      readonly active: boolean;
      readonly certSortRank: number;
      readonly searchText: string;
      readonly connection: SftpConnection;
    };

/**
 * Computes a deterministic security health sort rank so sorting ascending surfaces
 * expired/expiring/missing AS2 certificates first.
 * 0 = critical (expired / <=7d), 1 = missing cert, 2 = warning (<=30d), 3 = healthy, 4 = SFTP/other.
 */
export function getAs2SecuritySortRank(conn: As2Connection): number {
  if (!conn.has_remote_signing_cert) return 1;
  const info = evaluateCertificateExpiry(conn.signing_cert_not_after);
  if (info.severity === 'critical') return 0;
  if (info.severity === 'warning') return 2;
  if (info.severity === 'healthy') return 3;
  return 4;
}

export function buildUnifiedConnectionRows(
  as2Connections: readonly As2Connection[],
  sftpConnections: readonly SftpConnection[],
): readonly UnifiedConnectionRow[] {
  const as2Rows: UnifiedConnectionRow[] = as2Connections.map((conn) => ({
    kind: 'AS2',
    id: conn.id,
    name: conn.name,
    protocol: 'AS2',
    environment: conn.environment,
    active: conn.active,
    certSortRank: getAs2SecuritySortRank(conn),
    searchText:
      `${conn.name} as2 ${conn.environment} ${conn.remote_as2_id} ${conn.remote_url}`.toLowerCase(),
    connection: conn,
  }));

  const sftpRows: UnifiedConnectionRow[] = sftpConnections.map((conn) => ({
    kind: 'SFTP',
    id: conn.id,
    name: conn.name,
    protocol: 'SFTP',
    environment: conn.environment,
    active: conn.active,
    certSortRank: 5,
    searchText: `${conn.name} sftp ${conn.environment} ${conn.host} ${conn.username}`.toLowerCase(),
    connection: conn,
  }));

  return [...as2Rows, ...sftpRows];
}
