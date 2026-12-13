export const Direction = {
  INBOUND: 'INBOUND',
  OUTBOUND: 'OUTBOUND',
} as const;

export type Direction = (typeof Direction)[keyof typeof Direction];

export const ProcessingMode = {
  TRANSFORM: 'TRANSFORM',
  PASSTHROUGH: 'PASSTHROUGH',
} as const;

export type ProcessingMode = (typeof ProcessingMode)[keyof typeof ProcessingMode];

export const WebhookPayloadFormat = {
  EDI_JSON: 'EDI_JSON',
  BUSINESS_JSON: 'BUSINESS_JSON',
} as const;

export type WebhookPayloadFormat = (typeof WebhookPayloadFormat)[keyof typeof WebhookPayloadFormat];

export const WEBHOOK_PAYLOAD_FORMAT_OPTIONS: readonly {
  readonly value: WebhookPayloadFormat;
  readonly shortLabel: string;
  readonly label: string;
}[] = [
  {
    value: WebhookPayloadFormat.EDI_JSON,
    shortLabel: 'EDI JSON',
    label: 'EDI JSON — Standard segment-level Bots JSON',
  },
  {
    value: WebhookPayloadFormat.BUSINESS_JSON,
    shortLabel: 'Business JSON',
    label: 'Business JSON — Canonical normalized domain payload',
  },
];

export const DestinationType = {
  WEBHOOK: 'WEBHOOK',
  AS2: 'AS2',
  SFTP: 'SFTP',
} as const;

export type DestinationType = (typeof DestinationType)[keyof typeof DestinationType];

export const FunctionalAckMode = {
  NONE: 'NONE',
  ON_ACCEPT: 'ON_ACCEPT',
  ALWAYS: 'ALWAYS',
} as const;

export type FunctionalAckMode = (typeof FunctionalAckMode)[keyof typeof FunctionalAckMode];

export const FUNCTIONAL_ACK_MODE_OPTIONS: readonly {
  readonly value: FunctionalAckMode;
  readonly shortLabel: string;
  readonly label: string;
}[] = [
  {
    value: FunctionalAckMode.NONE,
    shortLabel: 'None',
    label: 'None — Do not send 997 automatically',
  },
  {
    value: FunctionalAckMode.ON_ACCEPT,
    shortLabel: 'On Accept',
    label: 'On Accept — Send 997 (AK9=A) when transform succeeds',
  },
  {
    value: FunctionalAckMode.ALWAYS,
    shortLabel: 'Always',
    label: 'Always — Send 997 on accept (AK9=A) or failure (AK9=R)',
  },
];

export function formatFunctionalAckShortLabel(mode: FunctionalAckMode | null | undefined): string {
  const resolved = mode ?? FunctionalAckMode.NONE;
  return FUNCTIONAL_ACK_MODE_OPTIONS.find((opt) => opt.value === resolved)?.shortLabel ?? 'None';
}

export type ContentMatchRuleType = 'SEGMENT_QUALIFIER' | 'JSONPATH';

export interface SegmentQualifierRulePayload {
  readonly rule_type: 'SEGMENT_QUALIFIER';
  readonly transaction_type?: string | null;
  readonly segment: string;
  readonly qualifier_element?: string | null;
  readonly qualifier_value?: string | null;
  readonly value_element: string;
  readonly equals: string;
}

export interface JsonPathRulePayload {
  readonly rule_type: 'JSONPATH';
  readonly transaction_type?: string | null;
  readonly path: string;
  readonly equals: string;
}

export type ContentMatchRulePayload = SegmentQualifierRulePayload | JsonPathRulePayload;

export interface SegmentRulePreset {
  readonly id: string;
  readonly label: string;
  readonly description: string;
  readonly segment: string;
  readonly qualifierElement: string;
  readonly defaultQualifierValue: string;
  readonly valueElement: string;
  readonly placeholderValue: string;
}

export const SEGMENT_RULE_PRESETS: readonly SegmentRulePreset[] = [
  {
    id: 'L11_REF',
    label: 'L11 Reference (e.g. 204/214/210 Shipper Ref)',
    description: 'Matches an L11 segment by qualifier (L1102) and reference value (L1101).',
    segment: 'L11',
    qualifierElement: 'L1102',
    defaultQualifierValue: 'CR',
    valueElement: 'L1101',
    placeholderValue: 'BLUEBUFFALO',
  },
  {
    id: 'N1_PARTY',
    label: 'N1 Party / Bill-To (N101 / N104)',
    description: 'Matches an N1 loop party by entity role (N101, e.g. BT/SH) and ID code (N104).',
    segment: 'N1',
    qualifierElement: 'N101',
    defaultQualifierValue: 'BT',
    valueElement: 'N104',
    placeholderValue: '001234567',
  },
  {
    id: 'REF_ID',
    label: 'REF Reference (REF01 / REF02)',
    description:
      'Matches a REF segment by qualifier (REF01, e.g. IA/DP) and reference value (REF02).',
    segment: 'REF',
    qualifierElement: 'REF01',
    defaultQualifierValue: 'IA',
    valueElement: 'REF02',
    placeholderValue: 'ACCT-1001',
  },
] as const;

export function describeContentMatchRule(rule: ContentMatchRulePayload | null | undefined): string {
  if (!rule) return '';
  const txPrefix =
    rule.transaction_type && rule.transaction_type !== '*' ? `${rule.transaction_type} · ` : '';

  if (rule.rule_type === 'SEGMENT_QUALIFIER') {
    const qualPart =
      rule.qualifier_element && rule.qualifier_value
        ? `${rule.qualifier_element}=${rule.qualifier_value} → `
        : '';
    return `${txPrefix}${rule.segment} (${qualPart}${rule.value_element}=${rule.equals})`;
  }
  return `${txPrefix}${rule.path} == ${rule.equals}`;
}

export interface BaseRouteItem {
  route_id: string;
  trading_partner_id: string;
  partner_account_id?: string | null;
  name: string;
  destination_type: string;
  destination_name: string;
  as2_connection_id?: string | null;
  sftp_connection_id?: string | null;
  status: string;
  active: boolean;
}

export interface InboundRouteItem extends BaseRouteItem {
  webhook_id?: string | null;
  isa_sender_id?: string | null;
  isa_receiver_id?: string | null;
  gs_sender_id?: string | null;
  gs_receiver_id?: string | null;
  transaction_type?: string | null;
  content_match_rule?: ContentMatchRulePayload | null;
  processing_mode: ProcessingMode;
  webhook_payload_format?: WebhookPayloadFormat;
  functional_ack_mode?: FunctionalAckMode | null;
}

export interface OutboundRouteItem extends BaseRouteItem {
  transaction_type: string;
  edi_envelope_id?: string | null;
}

export interface CreateInboundRoutePayload {
  name: string;
  trading_partner_id: string;
  partner_account_id?: string | null;
  isa_sender_id?: string;
  isa_receiver_id?: string;
  gs_sender_id?: string;
  gs_receiver_id?: string;
  transaction_type: string;
  content_match_rule?: ContentMatchRulePayload | null;
  processing_mode: ProcessingMode;
  webhook_payload_format?: WebhookPayloadFormat;
  webhook_id?: string;
  as2_connection_id?: string;
  sftp_connection_id?: string;
  functional_ack_mode?: FunctionalAckMode | null;
}

export interface CreateOutboundRoutePayload {
  trading_partner_id: string;
  partner_account_id?: string | null;
  name: string;
  transaction_type?: string;
  edi_envelope_id?: string | null;
  as2_connection_id?: string;
  sftp_connection_id?: string;
}

export interface UpdateInboundRoutePayload {
  name?: string;
  partner_account_id?: string | null;
  isa_sender_id?: string | null;
  isa_receiver_id?: string | null;
  gs_sender_id?: string | null;
  gs_receiver_id?: string | null;
  transaction_type?: string | null;
  content_match_rule?: ContentMatchRulePayload | null;
  processing_mode?: ProcessingMode;
  webhook_payload_format?: WebhookPayloadFormat;
  webhook_id?: string | null;
  as2_connection_id?: string | null;
  sftp_connection_id?: string | null;
  functional_ack_mode?: FunctionalAckMode | null;
  active?: boolean;
}

export interface UpdateOutboundRoutePayload {
  name?: string;
  partner_account_id?: string | null;
  transaction_type?: string | null;
  edi_envelope_id?: string | null;
  as2_connection_id?: string | null;
  sftp_connection_id?: string | null;
  active?: boolean;
}
