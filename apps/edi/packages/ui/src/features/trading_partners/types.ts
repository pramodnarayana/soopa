import { z } from 'zod';
import { X509CertificateDetailSchema } from '../../utils/certificate';
import { LocalAs2ProfileSchema, PartnerEnvironmentSchema } from '../local_as2_profiles/types';

export const TradingPartnerStatusSchema = z.enum(['ACTIVE', 'INACTIVE']);
export type TradingPartnerStatus = z.infer<typeof TradingPartnerStatusSchema>;

export const TradingPartnerAckModeSchema = z.enum(['NONE', 'ON_ACCEPT', 'ALWAYS']);
export type TradingPartnerAckMode = z.infer<typeof TradingPartnerAckModeSchema>;

export const MdnModeSchema = z.enum(['SYNC', 'ASYNC', 'NONE']);
export type MdnMode = z.infer<typeof MdnModeSchema>;

export const ENCRYPTION_ALGORITHMS = [
  { value: 'AES256', label: 'AES-256-CBC (Recommended)' },
  { value: 'AES128', label: 'AES-128-CBC' },
  { value: '3DES', label: '3DES (Legacy)' },
] as const;

export const SIGNATURE_ALGORITHMS = [
  { value: 'SHA256', label: 'SHA-256 (Recommended)' },
  { value: 'SHA384', label: 'SHA-384' },
  { value: 'SHA512', label: 'SHA-512' },
  { value: 'SHA1', label: 'SHA-1 (Legacy)' },
] as const;

export const MDN_MODES = [
  { value: 'SYNC', label: 'Synchronous MDN (Recommended)' },
  { value: 'ASYNC', label: 'Asynchronous MDN' },
  { value: 'NONE', label: 'No MDN' },
] as const;

export const As2ConnectionSchema = z.object({
  id: z.string(),
  tenant_id: z.string(),
  trading_partner_id: z.string(),
  local_profile_id: z.string(),
  name: z.string(),
  environment: PartnerEnvironmentSchema,
  remote_as2_id: z.string(),
  remote_url: z.string(),
  has_remote_signing_cert: z.boolean(),
  has_prev_remote_signing_cert: z.boolean(),
  signing_cert_fingerprint_sha256: z.string().nullable().optional(),
  signing_cert_not_after: z.string().nullable().optional(),
  has_remote_encryption_cert: z.boolean(),
  has_prev_remote_encryption_cert: z.boolean(),
  encryption_cert_fingerprint_sha256: z.string().nullable().optional(),
  encryption_cert_not_after: z.string().nullable().optional(),
  signing_certificate: X509CertificateDetailSchema.nullable().optional(),
  prev_signing_certificate: X509CertificateDetailSchema.nullable().optional(),
  encryption_certificate: X509CertificateDetailSchema.nullable().optional(),
  prev_encryption_certificate: X509CertificateDetailSchema.nullable().optional(),
  encryption_algorithm: z.string(),
  signature_algorithm: z.string(),
  mdn_mode: MdnModeSchema,
  mdn_signing_algorithm: z.string(),
  async_mdn_url: z.string().nullable().optional(),
  compression_enabled: z.boolean(),
  require_signed_inbound: z.boolean(),
  require_encrypted_inbound: z.boolean(),
  active: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
});

export type As2Connection = z.infer<typeof As2ConnectionSchema>;
export const As2ConnectionsArraySchema = z.array(As2ConnectionSchema);

export const SftpConnectionSchema = z.object({
  id: z.string(),
  tenant_id: z.string(),
  trading_partner_id: z.string(),
  name: z.string(),
  environment: PartnerEnvironmentSchema,
  host: z.string(),
  port: z.number(),
  username: z.string(),
  host_key: z.string().nullable().optional(),
  inbound_remote_path: z.string().nullable().optional(),
  outbound_remote_path: z.string().nullable().optional(),
  has_password: z.boolean(),
  has_private_key: z.boolean(),
  active: z.boolean(),
  created_at: z.string(),
  updated_at: z.string(),
});

export type SftpConnection = z.infer<typeof SftpConnectionSchema>;
export const SftpConnectionsArraySchema = z.array(SftpConnectionSchema);

export const TradingPartnerSchema = z.object({
  id: z.string(),
  tenant_id: z.string(),
  name: z.string(),
  status: TradingPartnerStatusSchema,
  contact_name: z.string().nullable().optional(),
  contact_email: z.string().nullable().optional(),
  functional_ack_mode: TradingPartnerAckModeSchema.optional().default('NONE'),
  as2_connections: z.array(As2ConnectionSchema).default([]),
  sftp_connections: z.array(SftpConnectionSchema).default([]),
  created_at: z.string(),
  updated_at: z.string(),
});

export type TradingPartner = z.infer<typeof TradingPartnerSchema>;
export const TradingPartnersArraySchema = z.array(TradingPartnerSchema);

export const OnboardAs2TradingPartnerResponseSchema = z.object({
  trading_partner: TradingPartnerSchema,
  local_as2_profile: LocalAs2ProfileSchema,
  as2_connection: As2ConnectionSchema,
  inbound_route_id: z.string().nullable().optional(),
  outbound_route_id: z.string().nullable().optional(),
});

export type OnboardAs2TradingPartnerResponse = z.infer<
  typeof OnboardAs2TradingPartnerResponseSchema
>;

export const TestAs2ConnectionResponseSchema = z.object({
  success: z.boolean(),
  mdn_disposition: z.string().nullable().optional(),
  reason: z.string().nullable().optional(),
  sent_payload: z.string().nullable().optional(),
  raw_mdn: z.string().nullable().optional(),
});

export type TestAs2ConnectionResponse = z.infer<typeof TestAs2ConnectionResponseSchema>;

export const TestSftpConnectionResponseSchema = z.object({
  success: z.boolean(),
  message: z.string().nullable().optional(),
  reason: z.string().nullable().optional(),
});

export type TestSftpConnectionResponse = z.infer<typeof TestSftpConnectionResponseSchema>;

export const OnboardAs2FormSchema = z.object({
  partner_name: z.string().trim().min(1, 'Partner name is required').max(255),
  remote_as2_id: z
    .string()
    .trim()
    .min(1, 'Remote AS2 ID is required')
    .max(128)
    .refine((v) => !/\s/.test(v), 'AS2 ID cannot contain spaces'),
  remote_url: z
    .string()
    .trim()
    .min(1, 'Remote AS2 URL is required')
    .refine(
      (v) => v.startsWith('https://') || v.startsWith('http://'),
      'URL must start with https:// or http://',
    ),
  remote_signing_cert_pem: z.string().optional(),
  contact_name: z.string().trim().max(255).optional(),
  contact_email: z.string().trim().max(255).optional(),
  functional_ack_mode: TradingPartnerAckModeSchema.optional().default('NONE'),
  connection_name: z.string().trim().max(255).optional(),
  local_profile_id: z.string().optional(),
  environment: PartnerEnvironmentSchema.default('PROD'),
  remote_encryption_cert_pem: z.string().optional(),
  encryption_algorithm: z.string().default('AES256'),
  signature_algorithm: z.string().default('SHA256'),
  mdn_mode: MdnModeSchema.default('SYNC'),
  mdn_signing_algorithm: z.string().default('SHA256'),
  async_mdn_url: z.string().optional(),
  compression_enabled: z.boolean().default(false),
  require_signed_inbound: z.boolean().default(true),
  require_encrypted_inbound: z.boolean().default(true),
  inbound_webhook_id: z.string().optional(),
  create_outbound_route: z.boolean().default(true),
});

export type OnboardAs2FormInput = z.input<typeof OnboardAs2FormSchema>;
export type OnboardAs2FormValues = z.infer<typeof OnboardAs2FormSchema>;

export interface CreateTradingPartnerPayload {
  readonly name: string;
  readonly contact_name?: string;
  readonly contact_email?: string;
  readonly status?: TradingPartnerStatus;
  readonly functional_ack_mode?: TradingPartnerAckMode;
}

export interface UpdateTradingPartnerPayload {
  readonly name?: string;
  readonly contact_name?: string | null;
  readonly contact_email?: string | null;
  readonly status?: TradingPartnerStatus;
  readonly functional_ack_mode?: TradingPartnerAckMode;
}

export interface CreateAs2ConnectionPayload {
  readonly trading_partner_id: string;
  readonly local_profile_id: string;
  readonly name: string;
  readonly environment: z.infer<typeof PartnerEnvironmentSchema>;
  readonly remote_as2_id: string;
  readonly remote_url: string;
  readonly remote_signing_cert_pem?: string;
  readonly remote_encryption_cert_pem?: string;
  readonly encryption_algorithm?: string;
  readonly signature_algorithm?: string;
  readonly mdn_mode?: MdnMode;
  readonly mdn_signing_algorithm?: string;
  readonly async_mdn_url?: string;
  readonly compression_enabled?: boolean;
  readonly require_signed_inbound?: boolean;
  readonly require_encrypted_inbound?: boolean;
  readonly active?: boolean;
}

export interface UpdateAs2ConnectionPayload {
  readonly name?: string;
  readonly local_profile_id?: string;
  readonly environment?: z.infer<typeof PartnerEnvironmentSchema>;
  readonly remote_as2_id?: string;
  readonly remote_url?: string;
  readonly encryption_algorithm?: string;
  readonly signature_algorithm?: string;
  readonly mdn_mode?: MdnMode;
  readonly mdn_signing_algorithm?: string;
  readonly async_mdn_url?: string;
  readonly compression_enabled?: boolean;
  readonly require_signed_inbound?: boolean;
  readonly require_encrypted_inbound?: boolean;
  readonly active?: boolean;
}

export interface RotateAs2ConnectionCertPayload {
  readonly cert_pem: string;
  readonly slot: 'SIGNING' | 'ENCRYPTION';
}

export interface CreateSftpConnectionPayload {
  readonly trading_partner_id: string;
  readonly name: string;
  readonly environment: z.infer<typeof PartnerEnvironmentSchema>;
  readonly host: string;
  readonly port: number;
  readonly username: string;
  readonly host_key?: string;
  readonly inbound_remote_path?: string;
  readonly outbound_remote_path?: string;
  readonly password?: string;
  readonly private_key_pem?: string;
  readonly active?: boolean;
}

export interface UpdateSftpConnectionPayload {
  readonly name?: string;
  readonly environment?: z.infer<typeof PartnerEnvironmentSchema>;
  readonly host?: string;
  readonly port?: number;
  readonly username?: string;
  readonly host_key?: string;
  readonly inbound_remote_path?: string;
  readonly outbound_remote_path?: string;
  readonly password?: string;
  readonly private_key_pem?: string;
  readonly active?: boolean;
}
