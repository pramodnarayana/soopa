import { describe, expect, it } from 'vitest';
import type { App } from '@/domains/apps/api/queries';
import type { Role } from '@/domains/roles/api/queries';
import type { Tenant } from '@/domains/tenants/api/queries';
import {
  deriveTenantSlugPreview,
  filterCustomerTenants,
  filterRolesForTenantScope,
  formatIsolationMode,
  formatPlatformDate,
  formatPlatformDateTime,
  formatUserState,
  getUserInitials,
  ISOLATION_MODE,
  isPlatformSentinelTenant,
  isValidEmail,
  PLATFORM_TENANT_ID,
  resolveRoleId,
  summarizePlatformMetrics,
  TENANT_STATUS,
  USER_STATE,
  validateTenantName,
} from '../utils/platformFormatters';

const makeTenant = (overrides: Partial<Tenant> = {}): Tenant => ({
  id: 'ten_1',
  name: 'Acme Logistics',
  slug: 'acme-logistics',
  status: TENANT_STATUS.ACTIVE,
  createdAt: '2026-01-15T10:30:00Z',
  updatedAt: '2026-01-16T10:30:00Z',
  idpRealmName: 'soopa-global',
  isolationMode: ISOLATION_MODE.POOLED_REALM,
  subscriptions: ['edi'],
  ...overrides,
});

const SAMPLE_ROLES: readonly Role[] = [
  {
    id: 'rol_platform_admin',
    name: 'PlatformAdmin',
    description: 'Global platform administrator',
    capabilities: ['platform:admin', 'users:write'],
  },
  {
    id: 'rol_tenant_admin',
    name: 'TenantAdmin',
    description: 'Tenant administrator',
    capabilities: ['users:write', 'edi:manage'],
  },
  {
    id: 'rol_viewer',
    name: 'Viewer',
    description: 'Read-only viewer',
    capabilities: ['edi:read'],
  },
];

describe('platformFormatters', () => {
  it('excludes the platform sentinel tenant from customer tenant lists', () => {
    const sentinel = makeTenant({ id: PLATFORM_TENANT_ID, slug: 'platform' });
    const customer = makeTenant({ id: 'ten_cust', slug: 'acme' });

    expect(isPlatformSentinelTenant(sentinel)).toBe(true);
    expect(isPlatformSentinelTenant(customer)).toBe(false);
    expect(filterCustomerTenants([sentinel, customer])).toEqual([customer]);
  });

  it('scopes roles strictly to platform vs customer tenant planes including wildcards', () => {
    const rolesWithWildcard: readonly Role[] = [
      ...SAMPLE_ROLES,
      {
        id: 'rol_super',
        name: 'SuperAdmin',
        description: 'Wildcard platform role',
        capabilities: ['*'],
      },
    ];
    const platformRoles = filterRolesForTenantScope(rolesWithWildcard, PLATFORM_TENANT_ID);
    const customerRoles = filterRolesForTenantScope(rolesWithWildcard, 'ten_customer_1');

    expect(platformRoles.map((r) => r.name)).toEqual(['PlatformAdmin', 'SuperAdmin']);
    expect(customerRoles.map((r) => r.name)).toEqual(['TenantAdmin', 'Viewer']);
  });

  it('resolves role IDs from either Role.id or Role.name', () => {
    expect(resolveRoleId('TenantAdmin', SAMPLE_ROLES)).toBe('rol_tenant_admin');
    expect(resolveRoleId('rol_viewer', SAMPLE_ROLES)).toBe('rol_viewer');
    expect(resolveRoleId('Unknown', SAMPLE_ROLES)).toBe('');
    expect(resolveRoleId(undefined, SAMPLE_ROLES)).toBe('');
    expect(resolveRoleId('NonExistent', SAMPLE_ROLES)).toBe('');
  });

  it('derives tenant slug previews matching backend slug_service semantics', () => {
    expect(deriveTenantSlugPreview('Acme Corp')).toBe('acme-corp');
    expect(deriveTenantSlugPreview('Café & Co.')).toBe('cafe-co');
    expect(deriveTenantSlugPreview("O'Reilly Logistics")).toBe('oreilly-logistics');
    expect(deriveTenantSlugPreview('   ')).toBe('');

    const longName = `${'a'.repeat(63)} extra words`;
    const preview = deriveTenantSlugPreview(longName);
    expect(preview.length).toBeLessThanOrEqual(64);
    expect(preview.endsWith('-')).toBe(false);
  });

  it('validates tenant names consistently', () => {
    expect(validateTenantName('')).toBe('Company name is required.');
    expect(validateTenantName('A')).toBe('Company name must be at least 2 characters.');
    expect(validateTenantName('!!!')).toBe(
      'Company name must include at least one letter or number.',
    );
    expect(validateTenantName('x'.repeat(101))).toBe(
      'Company name must be 100 characters or fewer.',
    );
    expect(validateTenantName('Great Lakes Freight')).toBeNull();
  });

  it('formats dates safely for valid, invalid, and missing values', () => {
    expect(formatPlatformDate(null)).toBe('—');
    expect(formatPlatformDate('not-a-date')).toBe('—');
    expect(formatPlatformDate('2026-01-15T10:30:00Z')).toMatch(/2026/);
    expect(formatPlatformDateTime(null)).toBe('—');
    expect(formatPlatformDateTime('2026-01-15T10:30:00Z')).toMatch(/2026/);
  });

  it('formats isolation modes including unknown fallback', () => {
    expect(formatIsolationMode(ISOLATION_MODE.POOLED_REALM)).toBe('Standard (Pooled)');
    expect(formatIsolationMode(ISOLATION_MODE.DEDICATED_IDP_ORG)).toBe('Enterprise (Dedicated)');
    expect(formatIsolationMode('CUSTOM_CELL_MODE')).toBe('Custom Cell Mode');
    expect(formatIsolationMode(null)).toBe('Standard (Pooled)');
  });

  it('validates email addresses strictly', () => {
    expect(isValidEmail('operator@soopa.io')).toBe(true);
    expect(isValidEmail('bad-email')).toBe(false);
    expect(isValidEmail('user@')).toBe(false);
    expect(isValidEmail('')).toBe(false);
  });

  it('computes user initials with safe fallbacks', () => {
    expect(getUserInitials('Jane Doe', 'jane@acme.com')).toBe('JD');
    expect(getUserInitials('Alice', 'alice@acme.com')).toBe('AL');
    expect(getUserInitials(undefined, 'ops@acme.com')).toBe('OP');
    expect(getUserInitials(undefined, '')).toBe('U');
  });

  it('maps user states accurately', () => {
    expect(formatUserState(USER_STATE.ACTIVE)).toEqual({
      label: 'Active',
      isActive: true,
      isKnown: true,
    });
    expect(formatUserState(USER_STATE.INACTIVE)).toEqual({
      label: 'Inactive',
      isActive: false,
      isKnown: true,
    });
    expect(formatUserState('OTHER')).toEqual({
      label: 'Unknown',
      isActive: false,
      isKnown: false,
    });
  });

  it('summarizes platform metrics excluding sentinel tenant and deduplicating realms', () => {
    const apps: App[] = [
      { id: 'app_1', name: 'EDI', slug: 'edi', description: 'EDI platform' },
      { id: 'app_2', name: 'IP', slug: 'ip', description: 'Integration platform' },
    ];
    const tenants: Tenant[] = [
      makeTenant({
        id: PLATFORM_TENANT_ID,
        slug: 'platform',
        idpRealmName: 'soopa-platform',
        isolationMode: ISOLATION_MODE.DEDICATED_IDP_ORG,
        subscriptions: ['edi'],
      }),
      makeTenant({ id: 'ten_1', idpRealmName: 'soopa-global', subscriptions: ['edi', 'ip'] }),
      makeTenant({ id: 'ten_2', idpRealmName: 'soopa-global', subscriptions: ['edi'] }),
      makeTenant({
        id: 'ten_3',
        status: TENANT_STATUS.ACTIVE,
        idpRealmName: null,
        isolationMode: ISOLATION_MODE.DEDICATED_IDP_ORG,
        subscriptions: [],
      }),
      makeTenant({
        id: 'ten_4',
        status: TENANT_STATUS.INACTIVE,
        idpRealmName: 'org-dedicated',
        isolationMode: ISOLATION_MODE.DEDICATED_IDP_ORG,
        subscriptions: [],
      }),
    ];

    const summary = summarizePlatformMetrics(tenants, apps);
    expect(summary.totalTenants).toBe(4);
    expect(summary.activeTenants).toBe(3);
    expect(summary.inactiveTenants).toBe(1);
    expect(summary.totalSubscriptions).toBe(3);
    expect(summary.registeredApps).toBe(2);
    expect(summary.syncedRealmsCount).toBe(2);
    expect(summary.pooledRealms).toBe(2);
    expect(summary.dedicatedRealms).toBe(2);
    expect(summary.pendingSyncTenants.map((t) => t.id)).toEqual(['ten_3']);
    expect(summary.subscriptionsByAppSlug.get('edi')).toBe(2);
    expect(summary.subscriptionsByAppSlug.get('ip')).toBe(1);
  });
});
