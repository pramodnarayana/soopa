import type { EdiEnvelopeStandard } from '../../edi_envelopes/types';
import type { ContentMatchRulePayload, InboundRouteItem, OutboundRouteItem } from '../types';

export interface EdiDocumentTypePreset {
  readonly code: string;
  readonly label: string;
  readonly standard: 'ALL' | EdiEnvelopeStandard;
}

export const EDI_DOCUMENT_TYPES: readonly EdiDocumentTypePreset[] = [
  { code: '*', label: 'All Documents (*)', standard: 'ALL' },
  { code: '850', label: '850 — Purchase Order', standard: 'X12' },
  { code: '855', label: '855 — Purchase Order Acknowledgment', standard: 'X12' },
  { code: '856', label: '856 — Advance Ship Notice (ASN)', standard: 'X12' },
  { code: '810', label: '810 — Invoice', standard: 'X12' },
  { code: '997', label: '997 — Functional Acknowledgment', standard: 'X12' },
  { code: '820', label: '820 — Payment Order / Remittance', standard: 'X12' },
  { code: '846', label: '846 — Inventory Inquiry / Advice', standard: 'X12' },
  { code: '204', label: '204 — Motor Carrier Load Tender', standard: 'X12' },
  { code: '990', label: '990 — Response to a Load Tender', standard: 'X12' },
  { code: '210', label: '210 — Motor Carrier Freight Invoice', standard: 'X12' },
  { code: '214', label: '214 — Transportation Shipment Status', standard: 'X12' },
  { code: '940', label: '940 — Warehouse Shipping Order', standard: 'X12' },
  { code: '945', label: '945 — Warehouse Shipping Advice', standard: 'X12' },
  { code: 'ORDERS', label: 'ORDERS — Purchase Order (EDIFACT)', standard: 'EDIFACT' },
  { code: 'ORDRSP', label: 'ORDRSP — Order Response (EDIFACT)', standard: 'EDIFACT' },
  { code: 'DESADV', label: 'DESADV — Despatch Advice (EDIFACT)', standard: 'EDIFACT' },
  { code: 'INVOIC', label: 'INVOIC — Invoice (EDIFACT)', standard: 'EDIFACT' },
] as const;

export interface InboundRouteScope {
  readonly tier: 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8;
  readonly label: string;
  readonly description: string;
}

export interface InboundRouteMatchFields {
  readonly trading_partner_id?: string | null;
  readonly partner_account_id?: string | null;
  readonly isa_sender_id?: string | null;
  readonly isa_receiver_id?: string | null;
  readonly gs_sender_id?: string | null;
  readonly gs_receiver_id?: string | null;
  readonly transaction_type?: string | null;
  readonly content_match_rule?: ContentMatchRulePayload | null;
}

function normalizeId(value: string | null | undefined): string {
  return (value ?? '').trim();
}

export function normalizeTxType(value: string | null | undefined): string {
  const trimmed = (value ?? '').trim();
  return trimmed === '' || trimmed === '*' ? '*' : trimmed.toUpperCase();
}

function normalizeRuleKey(rule: ContentMatchRulePayload | null | undefined): string {
  if (!rule) return '';
  if (rule.rule_type === 'SEGMENT_QUALIFIER') {
    return [
      'SEG',
      normalizeTxType(rule.transaction_type),
      rule.segment.trim().toUpperCase(),
      (rule.qualifier_element ?? '').trim().toUpperCase(),
      (rule.qualifier_value ?? '').trim().toUpperCase(),
      rule.value_element.trim().toUpperCase(),
      rule.equals.trim().toUpperCase(),
    ].join(':');
  }
  return [
    'JP',
    normalizeTxType(rule.transaction_type),
    rule.path.trim(),
    rule.equals.trim().toUpperCase(),
  ].join(':');
}

/**
 * Classifies a partner-scoped InboundRoute into the unified specificity hierarchy enforced by
 * `edi.domain.routing.inbound_resolution` (Tiers 1–8; lower tier = higher priority).
 */
export function classifyInboundRouteScope(route: InboundRouteMatchFields): InboundRouteScope {
  const hasIsa =
    normalizeId(route.isa_sender_id).length > 0 && normalizeId(route.isa_receiver_id).length > 0;
  const hasGs =
    normalizeId(route.gs_sender_id).length > 0 || normalizeId(route.gs_receiver_id).length > 0;
  const hasHeaders = hasIsa || hasGs;
  const isTxExact = normalizeTxType(route.transaction_type) !== '*';
  const hasRule = Boolean(route.content_match_rule);
  const headerTag = hasIsa && hasGs ? 'ISA+GS' : hasIsa ? 'ISA' : hasGs ? 'GS' : '';

  if (hasRule) {
    if (hasHeaders && isTxExact) {
      return {
        tier: 1,
        label: `Rule + ${headerTag} + Doc`,
        description: `Tier 1 · Content Rule + ${headerTag} Headers + Document Type`,
      };
    }
    if (hasHeaders) {
      return {
        tier: 2,
        label: `Rule + ${headerTag}`,
        description: `Tier 2 · Content Rule + ${headerTag} Headers (all documents)`,
      };
    }
    if (isTxExact) {
      return {
        tier: 3,
        label: 'Rule + Doc',
        description: 'Tier 3 · Content Rule + Document Type',
      };
    }
    return {
      tier: 4,
      label: 'Content Rule',
      description: 'Tier 4 · Content Rule (all documents)',
    };
  }

  if (hasHeaders && isTxExact) {
    return {
      tier: 5,
      label: `${headerTag} + Doc`,
      description: `Tier 5 · ${headerTag} Headers + Document Type`,
    };
  }
  if (hasHeaders) {
    return {
      tier: 6,
      label: `${headerTag} Headers`,
      description: `Tier 6 · ${headerTag} Headers (all documents)`,
    };
  }
  if (isTxExact) {
    return {
      tier: 7,
      label: 'Partner + Doc',
      description: 'Tier 7 · Partner + Document Type',
    };
  }
  return {
    tier: 8,
    label: 'Partner Catch-all',
    description: 'Tier 8 · Partner catch-all (all documents)',
  };
}

function buildCollisionKey(route: InboundRouteMatchFields): string {
  return [
    normalizeId(route.trading_partner_id),
    normalizeId(route.isa_sender_id).toUpperCase(),
    normalizeId(route.isa_receiver_id).toUpperCase(),
    normalizeId(route.gs_sender_id).toUpperCase(),
    normalizeId(route.gs_receiver_id).toUpperCase(),
    normalizeTxType(route.transaction_type),
    normalizeRuleKey(route.content_match_rule),
  ].join('|');
}

/**
 * Identifies active inbound routes that share identical matching criteria and would trigger
 * `AMBIGUOUS` runtime resolution failures.
 */
export function findConflictingInboundRouteIds(routes: readonly InboundRouteItem[]): Set<string> {
  const buckets = new Map<string, string[]>();
  for (const route of routes) {
    if (!route.active) continue;
    const key = buildCollisionKey(route);
    const list = buckets.get(key) ?? [];
    list.push(route.route_id);
    buckets.set(key, list);
  }

  const conflicts = new Set<string>();
  for (const ids of buckets.values()) {
    if (ids.length > 1) {
      for (const id of ids) {
        conflicts.add(id);
      }
    }
  }
  return conflicts;
}

/**
 * Returns existing active inbound routes that collide with a draft route being created or edited.
 */
export function findConflictsForDraft(
  existingRoutes: readonly InboundRouteItem[],
  draft: InboundRouteMatchFields,
  editingRouteId?: string,
): readonly InboundRouteItem[] {
  const draftKey = buildCollisionKey(draft);
  return existingRoutes.filter(
    (r) => r.active && r.route_id !== editingRouteId && buildCollisionKey(r) === draftKey,
  );
}

/**
 * Returns an existing active outbound route colliding on `(trading_partner_id, partner_account_id, transaction_type)`.
 */
export function findOutboundConflictForDraft(
  existingRoutes: readonly OutboundRouteItem[],
  partnerId: string,
  transactionType: string,
  editingRouteId?: string,
  partnerAccountId?: string | null,
): OutboundRouteItem | null {
  const normPartner = normalizeId(partnerId);
  if (!normPartner) return null;
  const normTx = normalizeTxType(transactionType);
  const normAccount = normalizeId(partnerAccountId);
  return (
    existingRoutes.find(
      (r) =>
        r.active &&
        r.route_id !== editingRouteId &&
        normalizeId(r.trading_partner_id) === normPartner &&
        normalizeId(r.partner_account_id) === normAccount &&
        normalizeTxType(r.transaction_type) === normTx,
    ) ?? null
  );
}
