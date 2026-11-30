import { z } from 'zod';
import {
  type CertExpiryInfo,
  type CertHealthSeverity,
  downloadPemCertificate,
  evaluateCertificateExpiry,
  type X509CertificateDetail,
  X509CertificateDetailSchema,
} from '../../utils/certificate';

export {
  type CertExpiryInfo,
  type CertHealthSeverity,
  downloadPemCertificate,
  evaluateCertificateExpiry,
};
export const LocalAs2CertificateDetailSchema = X509CertificateDetailSchema;
export type LocalAs2CertificateDetail = X509CertificateDetail;

export const PartnerEnvironmentSchema = z.enum(['PROD', 'TEST']);
export type PartnerEnvironment = z.infer<typeof PartnerEnvironmentSchema>;

export const As2AlgorithmCapabilitySchema = z.object({
  code: z.string(),
  label: z.string(),
  recommended: z.boolean().default(false),
  legacy: z.boolean().default(false),
});

export type As2AlgorithmCapability = z.infer<typeof As2AlgorithmCapabilitySchema>;

export const As2StationCapabilitiesSchema = z.object({
  protocol_version: z.string(),
  message_format: z.string(),
  compression: z.string(),
  transport_protocols: z.array(z.string()),
  encryption_algorithms: z.array(As2AlgorithmCapabilitySchema),
  signature_algorithms: z.array(As2AlgorithmCapabilitySchema),
  mdn_modes: z.array(As2AlgorithmCapabilitySchema),
  mdn_signing_algorithms: z.array(As2AlgorithmCapabilitySchema),
  mic_algorithms: z.array(z.string()),
});

export type As2StationCapabilities = z.infer<typeof As2StationCapabilitiesSchema>;

export const LocalAs2ProfileSchema = z.object({
  id: z.string(),
  tenant_id: z.string(),
  name: z.string(),
  as2_id: z.string(),
  environment: PartnerEnvironmentSchema,
  is_default: z.boolean(),
  as2_url: z.string(),
  as2_http_url: z.string(),
  public_cert_pem: z.string(),
  cert_fingerprint_sha256: z.string().nullable().optional(),
  cert_serial_number: z.string().nullable().optional(),
  cert_subject_cn: z.string().nullable().optional(),
  cert_not_before: z.string().nullable().optional(),
  cert_not_after: z.string().nullable().optional(),
  has_rollover_cert: z.boolean().default(false),
  prev_cert_not_after: z.string().nullable().optional(),
  rollover_certificate: LocalAs2CertificateDetailSchema.nullable().optional(),
  capabilities: As2StationCapabilitiesSchema,
  active: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
});

export type LocalAs2Profile = z.infer<typeof LocalAs2ProfileSchema>;

export const LocalAs2ProfilesArraySchema = z.array(LocalAs2ProfileSchema);

export const LocalAs2CertificateExportSchema = z.object({
  filename: z.string(),
  pem: z.string(),
  sha256_fingerprint: z.string().nullable().optional(),
  serial_number: z.string().nullable().optional(),
  subject_cn: z.string().nullable().optional(),
  not_before: z.string().nullable().optional(),
  not_after: z.string().nullable().optional(),
});

export const LocalAs2ProfileExportSchema = z.object({
  profile_id: z.string(),
  name: z.string(),
  environment: PartnerEnvironmentSchema,
  as2_id: z.string(),
  as2_url: z.string(),
  as2_http_url: z.string(),
  capabilities: As2StationCapabilitiesSchema,
  certificate: LocalAs2CertificateExportSchema,
});

export type LocalAs2ProfileExport = z.infer<typeof LocalAs2ProfileExportSchema>;

export interface CreateLocalAs2ProfilePayload {
  readonly name: string;
  readonly environment: PartnerEnvironment;
  readonly as2_id?: string;
  readonly is_default?: boolean;
  readonly public_cert_pem?: string;
  readonly private_key_pem?: string;
}

export interface UpdateLocalAs2ProfilePayload {
  readonly name?: string;
  readonly as2_id?: string;
  readonly is_default?: boolean;
  readonly active?: boolean;
}

export interface RotateLocalAs2ProfileCertPayload {
  readonly action: 'generate' | 'upload';
  readonly public_cert_pem?: string;
  readonly private_key_pem?: string;
}

export function formatAs2ExchangeSheet(sheet: LocalAs2ProfileExport): string {
  const { capabilities } = sheet;
  const envLabel = sheet.environment === 'TEST' ? 'Test' : 'Production';
  const lines = [
    `AS2 Connection Sheet — ${sheet.name} (${envLabel})`,
    `================================================================`,
    `AS2 Station ID:            ${sheet.as2_id}`,
    `AS2 URL (HTTPS):           ${sheet.as2_url}`,
    `AS2 URL (HTTP):            ${sheet.as2_http_url}`,
    `Protocol / Envelope:       ${capabilities.protocol_version} · ${capabilities.message_format}`,
    `Transport:                 ${capabilities.transport_protocols.join(', ')}`,
    `Compression:               ${capabilities.compression}`,
    `Encryption Algorithms:     ${capabilities.encryption_algorithms.map((a) => (a.recommended ? `${a.label} (Recommended)` : a.label)).join(', ')}`,
    `Signature Algorithms:      ${capabilities.signature_algorithms.map((a) => (a.recommended ? `${a.label} (Recommended)` : a.label)).join(', ')}`,
    `MDN Modes:                 ${capabilities.mdn_modes.map((m) => (m.recommended ? `${m.label} (Recommended)` : m.label)).join(', ')}`,
    `MDN Signing:               ${capabilities.mdn_signing_algorithms.map((m) => (m.recommended ? `${m.label} (Recommended)` : m.label)).join(', ')}`,
    `MIC Hash Algorithms:       ${capabilities.mic_algorithms.join(', ')}`,
    `Cert SHA-256 Fingerprint:  ${sheet.certificate.sha256_fingerprint ?? 'N/A'}`,
    `Cert Serial Number:        ${sheet.certificate.serial_number ?? 'N/A'}`,
    `Cert Expires (UTC):        ${sheet.certificate.not_after ?? 'N/A'}`,
    ``,
    `Public X.509 Certificate (${sheet.certificate.filename}):`,
    sheet.certificate.pem.trim(),
  ];
  return lines.join('\n');
}
