import type { As2CertificateTableRow } from '../../components/ui/as2-certificates-table';
import { evaluateCertificateExpiry, formatCertificateDate } from '../../utils/certificate';
import type { LocalAs2Profile } from './types';

export { formatCertificateDate };

export function buildStationCertificateRows(
  profile: LocalAs2Profile,
): readonly As2CertificateTableRow[] {
  const items: As2CertificateTableRow[] = [
    {
      id: `${profile.id}-active`,
      role: 'Active',
      subjectCn: profile.cert_subject_cn ?? profile.as2_id,
      notBefore: profile.cert_not_before,
      notAfter: profile.cert_not_after,
      serialNumber: profile.cert_serial_number,
      sha256Fingerprint: profile.cert_fingerprint_sha256,
      pem: profile.public_cert_pem,
      downloadFilename: `${profile.as2_id}.cer`,
      canRetire: false,
    },
  ];

  if (profile.has_rollover_cert) {
    const rollover = profile.rollover_certificate;
    items.push({
      id: `${profile.id}-rollover`,
      role: 'Rollover',
      subjectCn: rollover?.subject_cn ?? profile.as2_id,
      notBefore: rollover?.not_before,
      notAfter: rollover?.not_after ?? profile.prev_cert_not_after,
      serialNumber: rollover?.serial_number,
      sha256Fingerprint: rollover?.sha256_fingerprint,
      pem: rollover?.pem ?? null,
      downloadFilename: `${profile.as2_id}-rollover.cer`,
      canRetire: true,
    });
  }

  return items;
}

export function buildStationSummaryDescription(
  profile: LocalAs2Profile | undefined,
  now: Date = new Date(),
): string | undefined {
  if (!profile) return undefined;
  const envLabel = profile.environment === 'TEST' ? 'Test' : 'Production';
  const expiry = evaluateCertificateExpiry(profile.cert_not_after, now);
  const parts = [profile.as2_id, envLabel, expiry.label];
  if (profile.has_rollover_cert) {
    parts.push('Rollover active');
  }
  return parts.join(' · ');
}
