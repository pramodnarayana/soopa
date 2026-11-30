import { z } from 'zod';

export interface ExtractedCertificateMaterial {
  readonly publicCert: string;
  readonly privateKey: string;
  readonly hasPublicCert: boolean;
  readonly hasPrivateKey: boolean;
}

const PUBLIC_CERT_PATTERN = /-----BEGIN CERTIFICATE-----[\s\S]*?-----END CERTIFICATE-----/g;
const PRIVATE_KEY_PATTERN =
  /-----BEGIN (?:(?:RSA|EC|ENCRYPTED) )?PRIVATE KEY-----[\s\S]*?-----END (?:(?:RSA|EC|ENCRYPTED) )?PRIVATE KEY-----/g;
const SSH_PRIVATE_KEY_PATTERN =
  /-----BEGIN (?:(?:OPENSSH|RSA|EC|DSA|ENCRYPTED) )?PRIVATE KEY-----[\s\S]*?-----END (?:(?:OPENSSH|RSA|EC|DSA|ENCRYPTED) )?PRIVATE KEY-----/;

export const X509CertificateDetailSchema = z.object({
  pem: z.string(),
  sha256_fingerprint: z.string().nullable().optional(),
  serial_number: z.string().nullable().optional(),
  subject_cn: z.string().nullable().optional(),
  not_before: z.string().nullable().optional(),
  not_after: z.string().nullable().optional(),
});

export type X509CertificateDetail = z.infer<typeof X509CertificateDetailSchema>;

export type CertHealthSeverity = 'healthy' | 'warning' | 'critical' | 'unknown';

export interface CertExpiryInfo {
  readonly severity: CertHealthSeverity;
  readonly label: string;
  readonly daysRemaining: number | null;
}

/**
 * Extracts public X.509 certificate(s) and private key PEM block(s) from raw or combined PEM text.
 */
export function extractCertificateMaterial(pemText: string): ExtractedCertificateMaterial {
  if (!pemText) {
    return {
      publicCert: '',
      privateKey: '',
      hasPublicCert: false,
      hasPrivateKey: false,
    };
  }

  const certMatches = pemText.match(PUBLIC_CERT_PATTERN);
  const keyMatches = pemText.match(PRIVATE_KEY_PATTERN);

  const publicCert = certMatches ? certMatches.join('\n').trim() : '';
  const privateKey = keyMatches ? keyMatches.join('\n').trim() : '';

  return {
    publicCert,
    privateKey,
    hasPublicCert: publicCert.length > 0,
    hasPrivateKey: privateKey.length > 0,
  };
}

/**
 * Returns true when text contains an OpenSSH or PEM private key block.
 */
export function hasSshPrivateKey(pemText: string): boolean {
  if (!pemText) return false;
  return SSH_PRIVATE_KEY_PATTERN.test(pemText);
}

export function evaluateCertificateExpiry(
  notAfterIso: string | null | undefined,
  now: Date = new Date(),
): CertExpiryInfo {
  if (!notAfterIso) {
    return { severity: 'unknown', label: 'No expiry metadata', daysRemaining: null };
  }
  const expiry = new Date(notAfterIso);
  if (Number.isNaN(expiry.getTime())) {
    return { severity: 'unknown', label: 'Invalid expiry date', daysRemaining: null };
  }
  const diffMs = expiry.getTime() - now.getTime();
  const daysRemaining = Math.floor(diffMs / (1000 * 60 * 60 * 24));
  if (daysRemaining < 0) {
    return {
      severity: 'critical',
      label: `Expired ${Math.abs(daysRemaining)}d ago`,
      daysRemaining,
    };
  }
  if (daysRemaining <= 14) {
    return { severity: 'critical', label: `Expires in ${daysRemaining}d`, daysRemaining };
  }
  if (daysRemaining <= 60) {
    return { severity: 'warning', label: `Expires in ${daysRemaining}d`, daysRemaining };
  }
  return { severity: 'healthy', label: `Valid (${daysRemaining}d left)`, daysRemaining };
}

export function formatCertificateDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '—';
  return parsed.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  });
}

export function downloadPemCertificate(pem: string, filename: string): void {
  const blob = new Blob([pem], { type: 'application/x-x509-ca-cert' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download =
    filename.endsWith('.cer') || filename.endsWith('.pem') ? filename : `${filename}.cer`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}
