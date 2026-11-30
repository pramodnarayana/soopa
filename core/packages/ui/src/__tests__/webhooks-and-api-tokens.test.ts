import { describe, expect, it, vi } from 'vitest';
import {
  HttpApiTokenRepository,
  updateApiTokenInCache,
} from '../features/developers/api/apiTokenHooks';
import {
  buildApiTokenStatusOptions,
  extractTokenSecretSegment,
  filterApiTokens,
  formatApiTokenSummary,
  formatRelativeUtc,
} from '../features/developers/apiTokenFilters';
import {
  areScopeListsEqual,
  buildAvailablePresets,
  groupGrantableScopes,
  normalizeScopeSelection,
  resolveDefaultScopesForCatalog,
} from '../features/developers/apiTokenScopes';
import type { ApiToken, ApiTokenScopeOption } from '../features/developers/types';
import { updateWebhookInCache } from '../features/webhooks/api/webhookHooks';
import type { Webhook } from '../features/webhooks/types';
import {
  buildWebhookStatusOptions,
  filterWebhooks,
  formatWebhookSummary,
  validateWebhookInput,
} from '../features/webhooks/webhookFilters';
import { ApiErrorCode, err, type HttpClientPort, ok } from '../network';

const SAMPLE_WEBHOOKS: readonly Webhook[] = [
  {
    id: 'wh_1',
    tenantId: 'ten_1',
    name: 'Production Orders',
    url: 'https://api.acme.com/webhooks/orders',
    active: true,
  },
  {
    id: 'wh_2',
    tenantId: 'ten_1',
    name: 'Staging Alerts',
    url: 'https://staging.acme.com/events',
    active: false,
  },
];

const SAMPLE_TOKENS: readonly ApiToken[] = [
  {
    id: 'tok_1',
    name: 'ERP Production Sync',
    client_id: 'cli_prod_01',
    scopes: ['edi:transactions:read', 'edi:transactions:write'],
    active: true,
    last_used_at: '2026-11-29T12:00:00Z',
    expires_at: null,
    created_at: '2026-10-01T10:00:00Z',
  },
  {
    id: 'tok_2',
    name: 'Legacy Warehouse Script',
    client_id: 'cli_legacy_99',
    scopes: ['ip:sync:trigger'],
    active: false,
    last_used_at: null,
    expires_at: null,
    created_at: '2026-09-01T10:00:00Z',
  },
];

describe('webhookFilters', () => {
  it('builds status facet options from webhook active flags', () => {
    expect(buildWebhookStatusOptions(SAMPLE_WEBHOOKS)).toEqual([
      { value: 'ACTIVE', label: 'Active', count: 1 },
      { value: 'INACTIVE', label: 'Inactive', count: 1 },
    ]);
  });

  it('filters webhooks by search query matching endpoint url', () => {
    const result = filterWebhooks(SAMPLE_WEBHOOKS, {
      searchQuery: 'staging.acme.com',
      statusFilter: new Set(),
    });
    expect(result.map((w) => w.id)).toEqual(['wh_2']);
  });

  it('filters webhooks by active status facet', () => {
    const result = filterWebhooks(SAMPLE_WEBHOOKS, {
      searchQuery: '',
      statusFilter: new Set(['ACTIVE']),
    });
    expect(result.map((w) => w.id)).toEqual(['wh_1']);
  });

  it('formats plural webhook summary with active count', () => {
    expect(formatWebhookSummary(SAMPLE_WEBHOOKS)).toBe('2 endpoints · 1 active');
  });

  it('returns undefined summary for empty webhook list', () => {
    expect(formatWebhookSummary([])).toBeUndefined();
  });

  it('rejects non-http webhook schemes', () => {
    const result = validateWebhookInput('Test Hook', 'ftp://files.acme.com/hook');
    expect(result.valid).toBe(false);
    expect(result.error).toContain('https://');
  });

  it('accepts trimmed https webhook input', () => {
    const result = validateWebhookInput('  Order Hook  ', '  https://api.acme.com/hook  ');
    expect(result).toEqual({
      valid: true,
      name: 'Order Hook',
      url: 'https://api.acme.com/hook',
      error: null,
    });
  });

  it('updates only targeted webhook fields in optimistic cache', () => {
    const updated = updateWebhookInCache(ok([...SAMPLE_WEBHOOKS]), 'wh_1', { active: false });
    expect(updated?.ok).toBe(true);
    if (updated?.ok) {
      expect(updated.value[0].active).toBe(false);
      expect(updated.value[0].name).toBe('Production Orders');
      expect(updated.value[1]).toEqual(SAMPLE_WEBHOOKS[1]);
    }
  });

  it('preserves failed Result cache entries unchanged on webhook update', () => {
    const failed = err({
      code: ApiErrorCode.NETWORK_FAILURE,
      status: 0,
      message: 'Offline',
    });
    expect(updateWebhookInCache(failed, 'wh_1', { active: false })).toBe(failed);
  });
});

describe('apiTokenFilters', () => {
  it('builds status facet options from token active flags', () => {
    expect(buildApiTokenStatusOptions(SAMPLE_TOKENS)).toEqual([
      { value: 'ACTIVE', label: 'Active', count: 1 },
      { value: 'INACTIVE', label: 'Inactive', count: 1 },
    ]);
  });

  it('filters api tokens by client id search query', () => {
    const result = filterApiTokens(SAMPLE_TOKENS, {
      searchQuery: 'cli_legacy',
      statusFilter: new Set(),
    });
    expect(result.map((t) => t.id)).toEqual(['tok_2']);
  });

  it('filters api tokens by inactive status facet', () => {
    const result = filterApiTokens(SAMPLE_TOKENS, {
      searchQuery: '',
      statusFilter: new Set(['INACTIVE']),
    });
    expect(result.map((t) => t.id)).toEqual(['tok_2']);
  });

  it('formats singular api token summary', () => {
    expect(formatApiTokenSummary([SAMPLE_TOKENS[0]])).toBe('1 token · 1 active');
  });

  it('extracts secret segment after first dot in combined token', () => {
    expect(extractTokenSecretSegment('cli_123.sec.with.dot')).toBe('sec.with.dot');
  });

  it('returns empty secret segment when combined token has no dot', () => {
    expect(extractTokenSecretSegment('malformed_token')).toBe('');
  });

  it('updates only targeted token fields in optimistic cache', () => {
    const updated = updateApiTokenInCache(ok([...SAMPLE_TOKENS]), 'tok_2', {
      name: 'Warehouse Sync',
      active: true,
      scopes: ['edi:transactions:write'],
    });
    expect(updated?.ok).toBe(true);
    if (updated?.ok) {
      expect(updated.value[0]).toEqual(SAMPLE_TOKENS[0]);
      expect(updated.value[1].name).toBe('Warehouse Sync');
      expect(updated.value[1].active).toBe(true);
      expect(updated.value[1].scopes).toEqual(['edi:transactions:write']);
    }
  });

  it('filters api tokens by granted scope code', () => {
    const result = filterApiTokens(SAMPLE_TOKENS, {
      searchQuery: 'ip:sync',
      statusFilter: new Set(),
    });
    expect(result.map((t) => t.id)).toEqual(['tok_2']);
  });

  it('normalizes api token scope lists by trimming deduplicating and sorting', () => {
    expect(
      normalizeScopeSelection([
        ' edi:transactions:write ',
        'edi:transactions:read',
        'edi:transactions:write',
        '   ',
      ]),
    ).toEqual(['edi:transactions:read', 'edi:transactions:write']);
  });

  it('compares api token scope lists order-insensitively', () => {
    expect(
      areScopeListsEqual(
        ['edi:transactions:write', 'edi:transactions:read'],
        ['edi:transactions:read', 'edi:transactions:write'],
      ),
    ).toBe(true);
    expect(areScopeListsEqual(['edi:transactions:read'], ['edi:transactions:write'])).toBe(false);
  });

  it('groups server grantable scopes by domain in deterministic display order', () => {
    const serverOptions: readonly ApiTokenScopeOption[] = [
      {
        code: 'webhooks:read',
        domain: 'integration',
        resource: 'webhooks',
        action: 'read',
        display_name: 'View Webhooks',
        description: 'View webhooks.',
        is_sensitive: false,
      },
      {
        code: 'edi:transactions:write',
        domain: 'edi',
        resource: 'transactions',
        action: 'write',
        display_name: 'EDI Transactions Write',
        description: 'Send outbound EDI JSON.',
        is_sensitive: true,
      },
      {
        code: 'edi:transactions:read',
        domain: 'edi',
        resource: 'transactions',
        action: 'read',
        display_name: 'EDI Transactions Read',
        description: 'Read EDI transactions.',
        is_sensitive: false,
      },
    ];

    const groups = groupGrantableScopes(serverOptions);
    expect(groups.map((g) => ({ id: g.id, label: g.label }))).toEqual([
      { id: 'edi', label: 'EDI' },
      { id: 'integration', label: 'Webhooks' },
    ]);
    expect(groups[0].scopes.map((s) => s.code)).toEqual([
      'edi:transactions:read',
      'edi:transactions:write',
    ]);
  });

  it('filters scope presets strictly to scopes present in server catalog', () => {
    const ediOnlyOptions: readonly ApiTokenScopeOption[] = [
      {
        code: 'edi:transactions:read',
        domain: 'edi',
        resource: 'transactions',
        action: 'read',
        display_name: 'Read',
        description: 'Read.',
        is_sensitive: false,
      },
      {
        code: 'edi:transactions:write',
        domain: 'edi',
        resource: 'transactions',
        action: 'write',
        display_name: 'Write',
        description: 'Write.',
        is_sensitive: true,
      },
    ];

    const presets = buildAvailablePresets(ediOnlyOptions);
    expect(presets.map((p) => p.id)).toEqual(['edi-outbound']);
    expect(resolveDefaultScopesForCatalog(ediOnlyOptions)).toEqual([
      'edi:transactions:read',
      'edi:transactions:write',
    ]);
  });

  it('fetches grantable scopes from the tenant tokens scopes endpoint', async () => {
    const get = vi.fn().mockResolvedValue(ok([]));
    const fakeClient: HttpClientPort = {
      request: vi.fn(),
      get,
      post: vi.fn(),
      put: vi.fn(),
      patch: vi.fn(),
      delete: vi.fn(),
    };
    const repo = new HttpApiTokenRepository(fakeClient, 'iam_ten_1');
    const result = await repo.getGrantableScopes();
    expect(result.ok).toBe(true);
    expect(get).toHaveBeenCalledWith('/tenants/iam_ten_1/tokens/scopes', { signal: undefined });
  });

  it('formats null timestamp as Never in formatRelativeUtc', () => {
    expect(formatRelativeUtc(null)).toEqual({ label: 'Never', exactUtc: undefined });
  });

  it('formats invalid timestamp as em dash in formatRelativeUtc', () => {
    expect(formatRelativeUtc('not-a-timestamp')).toEqual({ label: '—', exactUtc: undefined });
  });

  it('formats valid iso timestamp with exact utc string in formatRelativeUtc', () => {
    const formatted = formatRelativeUtc('2026-10-01T10:00:00Z');
    expect(formatted.exactUtc).toBe('Thu, 01 Oct 2026 10:00:00 GMT');
    expect(formatted.label.length).toBeGreaterThan(0);
  });
});
