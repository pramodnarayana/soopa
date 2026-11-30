import type { ApiTokenScopeOption } from './types';

export interface ApiTokenScopeGroup {
  readonly id: string;
  readonly label: string;
  readonly scopes: readonly ApiTokenScopeOption[];
}

export interface ApiTokenScopePreset {
  readonly id: string;
  readonly label: string;
  readonly scopes: readonly string[];
}

const DOMAIN_DISPLAY_LABELS: Readonly<Record<string, string>> = {
  edi: 'EDI',
  ip: 'Integration Platform',
  integration: 'Webhooks',
  billing: 'Billing',
};

const DOMAIN_SORT_ORDER: Readonly<Record<string, number>> = {
  edi: 0,
  ip: 1,
  integration: 2,
  billing: 3,
};

const PREFERRED_DEFAULT_SCOPES: readonly string[] = [
  'edi:transactions:read',
  'edi:transactions:write',
];

const CANDIDATE_SCOPE_PRESETS: readonly ApiTokenScopePreset[] = [
  {
    id: 'edi-outbound',
    label: 'EDI Outbound & Status',
    scopes: ['edi:transactions:read', 'edi:transactions:write'],
  },
  {
    id: 'edi-readonly',
    label: 'EDI Read-Only',
    scopes: ['edi:transactions:read', 'edi:partners:read', 'edi:routes:read', 'edi:as2:read'],
  },
  {
    id: 'edi-full',
    label: 'EDI Full Access',
    scopes: [
      'edi:as2:read',
      'edi:as2:write',
      'edi:partners:read',
      'edi:partners:write',
      'edi:routes:read',
      'edi:routes:write',
      'edi:transactions:read',
      'edi:transactions:write',
    ],
  },
  {
    id: 'ip-runner',
    label: 'Integration Platform',
    scopes: [
      'ip:flows:execute',
      'ip:flows:read',
      'ip:records:canonical:read',
      'ip:sync:trigger',
      'ip:traces:read',
    ],
  },
];

function formatDomainLabel(domain: string): string {
  const normalized = domain.trim().toLowerCase();
  return (
    DOMAIN_DISPLAY_LABELS[normalized] ??
    (normalized.length > 0 ? normalized[0].toUpperCase() + normalized.slice(1) : 'General')
  );
}

/**
 * Groups server-returned grantable API token scopes by capability domain
 * in deterministic display order.
 */
export function groupGrantableScopes(
  options: readonly ApiTokenScopeOption[],
): readonly ApiTokenScopeGroup[] {
  const buckets = new Map<string, ApiTokenScopeOption[]>();
  for (const option of options) {
    const key = option.domain.trim().toLowerCase();
    const list = buckets.get(key);
    if (list) list.push(option);
    else buckets.set(key, [option]);
  }

  return Array.from(buckets.entries())
    .sort(([a], [b]) => {
      const rankA = DOMAIN_SORT_ORDER[a] ?? 99;
      const rankB = DOMAIN_SORT_ORDER[b] ?? 99;
      if (rankA !== rankB) return rankA - rankB;
      return a.localeCompare(b);
    })
    .map(([domain, scopes]) => ({
      id: domain,
      label: formatDomainLabel(domain),
      scopes: [...scopes].sort((x, y) => x.code.localeCompare(y.code)),
    }));
}

/**
 * Returns only scope presets whose required scopes are ALL present in the
 * server-returned grantable catalog for this tenant and caller.
 */
export function buildAvailablePresets(
  options: readonly ApiTokenScopeOption[],
): readonly ApiTokenScopePreset[] {
  const grantableCodes = new Set(options.map((opt) => opt.code));
  return CANDIDATE_SCOPE_PRESETS.filter((preset) =>
    preset.scopes.every((code) => grantableCodes.has(code)),
  );
}

/**
 * Selects least-privilege default scopes strictly from the server-returned grantable catalog.
 */
export function resolveDefaultScopesForCatalog(options: readonly ApiTokenScopeOption[]): string[] {
  const grantableCodes = new Set(options.map((opt) => opt.code));
  const preferred = PREFERRED_DEFAULT_SCOPES.filter((code) => grantableCodes.has(code));
  if (preferred.length > 0) {
    return normalizeScopeSelection(preferred);
  }
  const first = options[0];
  return first ? [first.code] : [];
}

export function normalizeScopeSelection(scopes: readonly string[]): string[] {
  return Array.from(new Set(scopes.map((s) => s.trim()).filter(Boolean))).sort();
}

export function areScopeListsEqual(a: readonly string[], b: readonly string[]): boolean {
  const normA = normalizeScopeSelection(a);
  const normB = normalizeScopeSelection(b);
  if (normA.length !== normB.length) return false;
  return normA.every((value, idx) => value === normB[idx]);
}
