import type { As2CertificateTableRow } from '../../../components/ui/as2-certificates-table';
import type { As2Connection } from '../types';

function sameCertificate(
  aPem: string | null | undefined,
  aFingerprint: string | null | undefined,
  bPem: string | null | undefined,
  bFingerprint: string | null | undefined,
): boolean {
  if (aFingerprint && bFingerprint) {
    return aFingerprint === bFingerprint;
  }
  if (aPem && bPem) {
    return aPem.trim() === bPem.trim();
  }
  return false;
}

/**
 * Builds normalized X.509 certificate table rows for a remote partner AS2 connection.
 * Deduplicates shared signing/encryption certificates into a single "Signing & Encryption" row,
 * and surfaces distinct encryption certificates and rollover slots transparently.
 */
export function buildPartnerConnectionCertificateRows(
  connection: As2Connection,
): readonly As2CertificateTableRow[] {
  const rows: As2CertificateTableRow[] = [];

  const signingDetail = connection.signing_certificate;
  const encryptionDetail = connection.encryption_certificate;
  const prevSigningDetail = connection.prev_signing_certificate;
  const prevEncryptionDetail = connection.prev_encryption_certificate;

  const hasSeparateEncryption =
    connection.has_remote_encryption_cert &&
    (!connection.has_remote_signing_cert ||
      !sameCertificate(
        signingDetail?.pem,
        signingDetail?.sha256_fingerprint ?? connection.signing_cert_fingerprint_sha256,
        encryptionDetail?.pem,
        encryptionDetail?.sha256_fingerprint ?? connection.encryption_cert_fingerprint_sha256,
      ));

  if (connection.has_remote_signing_cert) {
    rows.push({
      id: `${connection.id}-signing-active`,
      role: 'Active',
      usage: hasSeparateEncryption ? 'Signing' : 'Signing & Encryption',
      subjectCn: signingDetail?.subject_cn ?? connection.remote_as2_id,
      notBefore: signingDetail?.not_before,
      notAfter: signingDetail?.not_after ?? connection.signing_cert_not_after,
      serialNumber: signingDetail?.serial_number,
      sha256Fingerprint:
        signingDetail?.sha256_fingerprint ?? connection.signing_cert_fingerprint_sha256,
      pem: signingDetail?.pem ?? null,
      downloadFilename: `${connection.remote_as2_id}.cer`,
    });
  }

  if (hasSeparateEncryption) {
    rows.push({
      id: `${connection.id}-encryption-active`,
      role: 'Active',
      usage: 'Encryption',
      subjectCn: encryptionDetail?.subject_cn ?? connection.remote_as2_id,
      notBefore: encryptionDetail?.not_before,
      notAfter: encryptionDetail?.not_after ?? connection.encryption_cert_not_after,
      serialNumber: encryptionDetail?.serial_number,
      sha256Fingerprint:
        encryptionDetail?.sha256_fingerprint ?? connection.encryption_cert_fingerprint_sha256,
      pem: encryptionDetail?.pem ?? null,
      downloadFilename: `${connection.remote_as2_id}-encryption.cer`,
    });
  }

  const hasSeparatePrevEncryption =
    connection.has_prev_remote_encryption_cert &&
    (!connection.has_prev_remote_signing_cert ||
      !sameCertificate(
        prevSigningDetail?.pem,
        prevSigningDetail?.sha256_fingerprint,
        prevEncryptionDetail?.pem,
        prevEncryptionDetail?.sha256_fingerprint,
      ));

  if (connection.has_prev_remote_signing_cert) {
    const signingOnlyRollover = hasSeparateEncryption || hasSeparatePrevEncryption;
    rows.push({
      id: `${connection.id}-signing-rollover`,
      role: 'Rollover',
      usage: signingOnlyRollover ? 'Signing' : 'Signing & Encryption',
      subjectCn: prevSigningDetail?.subject_cn ?? connection.remote_as2_id,
      notBefore: prevSigningDetail?.not_before,
      notAfter: prevSigningDetail?.not_after,
      serialNumber: prevSigningDetail?.serial_number,
      sha256Fingerprint: prevSigningDetail?.sha256_fingerprint,
      pem: prevSigningDetail?.pem ?? null,
      downloadFilename: `${connection.remote_as2_id}-rollover.cer`,
    });
  }

  if (hasSeparatePrevEncryption) {
    rows.push({
      id: `${connection.id}-encryption-rollover`,
      role: 'Rollover',
      usage: 'Encryption',
      subjectCn: prevEncryptionDetail?.subject_cn ?? connection.remote_as2_id,
      notBefore: prevEncryptionDetail?.not_before,
      notAfter: prevEncryptionDetail?.not_after,
      serialNumber: prevEncryptionDetail?.serial_number,
      sha256Fingerprint: prevEncryptionDetail?.sha256_fingerprint,
      pem: prevEncryptionDetail?.pem ?? null,
      downloadFilename: `${connection.remote_as2_id}-encryption-rollover.cer`,
    });
  }

  return rows;
}
