import type { App } from '@/domains/apps/api/queries';
import type { Role } from '@/domains/roles/api/queries';
import type { Tenant } from '@/domains/tenants/api/queries';

export const PLATFORM_TENANT_ID = 'ten_000000000000000000000000';
export const PLATFORM_REALM_NAME = 'soopa-platform';
export const PLATFORM_ADMIN_CAPABILITY = 'platform:admin';
export const USERS_WRITE_CAPABILITY = 'users:write';

export const TENANT_STATUS = {
  ACTIVE: 'active',
  INACTIVE: 'inactive',
} as const;

export type TenantStatus = (typeof TENANT_STATUS)[keyof typeof TENANT_STATUS];

export const ISOLATION_MODE = {
  POOLED_REALM: 'POOLED_REALM',
  DEDICATED_IDP_ORG: 'DEDICATED_IDP_ORG',
} as const;

export const USER_STATE = {
  ACTIVE: 'USER_STATE_ACTIVE',
  INACTIVE: 'USER_STATE_INACTIVE',
} as const;

export interface PlatformSummaryMetrics {
  readonly totalTenants: number;
  readonly activeTenants: number;
  readonly inactiveTenants: number;
  readonly totalSubscriptions: number;
  readonly registeredApps: number;
  readonly syncedRealmsCount: number;
  readonly pooledRealms: number;
  readonly dedicatedRealms: number;
  readonly pendingSyncTenants: readonly Tenant[];
  readonly subscriptionsByAppSlug: ReadonlyMap<string, number>;
}

const DATE_FORMATTER = new Intl.DateTimeFormat(undefined, {
  year: 'numeric',
  month: 'short',
  day: 'numeric',
});

const DATE_TIME_FORMATTER = new Intl.DateTimeFormat(undefined, {
  year: 'numeric',
  month: 'short',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
});

const LATIN_TRANSLITERATION_MAP: Readonly<Record<string, string>> = {
  à: 'a',
  á: 'a',
  â: 'a',
  ã: 'a',
  ä: 'a',
  å: 'a',
  æ: 'ae',
  ç: 'c',
  è: 'e',
  é: 'e',
  ê: 'e',
  ë: 'e',
  ì: 'i',
  í: 'i',
  î: 'i',
  ï: 'i',
  ð: 'd',
  ñ: 'n',
  ò: 'o',
  ó: 'o',
  ô: 'o',
  õ: 'o',
  ö: 'o',
  ù: 'u',
  ú: 'u',
  û: 'u',
  ü: 'u',
  ý: 'y',
  þ: 'th',
  ÿ: 'y',
};

export function isPlatformSentinelTenant(tenant: Pick<Tenant, 'id'>): boolean {
  return tenant.id === PLATFORM_TENANT_ID;
}

export function filterCustomerTenants(tenants: readonly Tenant[]): Tenant[] {
  return tenants.filter((tenant) => !isPlatformSentinelTenant(tenant));
}

export function filterRolesForTenantScope(roles: readonly Role[], tenantId: string): Role[] {
  const isPlatformScope = tenantId === PLATFORM_TENANT_ID;
  return roles.filter((role) => {
    const isPlatformRole = role.capabilities.some(
      (cap) => cap === '*' || cap.startsWith('platform:'),
    );
    return isPlatformScope ? isPlatformRole : !isPlatformRole;
  });
}

export function resolveRoleId(rawRole: string | undefined, roles: readonly Role[]): string {
  if (!rawRole || rawRole === 'Unknown') return '';
  const matched = roles.find((role) => role.id === rawRole || role.name === rawRole);
  return matched?.id ?? '';
}

export function formatPlatformDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '—';
  return DATE_FORMATTER.format(parsed);
}

export function formatPlatformDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '—';
  return DATE_TIME_FORMATTER.format(parsed);
}

export function formatIsolationMode(mode: string | null | undefined): string {
  if (!mode) return 'Standard (Pooled)';
  if (mode === ISOLATION_MODE.DEDICATED_IDP_ORG) return 'Enterprise (Dedicated)';
  if (mode === ISOLATION_MODE.POOLED_REALM) return 'Standard (Pooled)';
  return mode
    .toLowerCase()
    .split('_')
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

export function deriveTenantSlugPreview(name: string): string {
  const lowered = name.trim().toLowerCase();
  let transliterated = '';
  for (const ch of lowered) {
    transliterated += LATIN_TRANSLITERATION_MAP[ch] ?? ch;
  }
  return transliterated
    .replace(/[^a-z0-9\s_-]/g, '')
    .replace(/[\s_]+/g, '-')
    .replace(/-+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 64)
    .replace(/-+$/g, '');
}

export function validateTenantName(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed) {
    return 'Company name is required.';
  }
  if (trimmed.length < 2) {
    return 'Company name must be at least 2 characters.';
  }
  if (trimmed.length > 100) {
    return 'Company name must be 100 characters or fewer.';
  }
  if (!deriveTenantSlugPreview(trimmed)) {
    return 'Company name must include at least one letter or number.';
  }
  return null;
}

export function isValidEmail(email: string): boolean {
  const trimmed = email.trim();
  if (!trimmed || trimmed.length > 254) return false;
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmed);
}

export function getUserInitials(displayName: string | undefined, email: string): string {
  const cleanName = (displayName ?? '').trim();
  if (cleanName) {
    const parts = cleanName.split(/\s+/).filter(Boolean);
    if (parts.length >= 2) {
      return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
    }
    return cleanName.slice(0, 2).toUpperCase();
  }
  return email.trim().slice(0, 2).toUpperCase() || 'U';
}

export function formatUserState(state: string | undefined): {
  readonly label: string;
  readonly isActive: boolean;
  readonly isKnown: boolean;
} {
  if (state === USER_STATE.ACTIVE) {
    return { label: 'Active', isActive: true, isKnown: true };
  }
  if (state === USER_STATE.INACTIVE) {
    return { label: 'Inactive', isActive: false, isKnown: true };
  }
  return { label: 'Unknown', isActive: false, isKnown: false };
}

export function summarizePlatformMetrics(
  tenants: readonly Tenant[],
  apps: readonly App[],
): PlatformSummaryMetrics {
  const customerTenants = filterCustomerTenants(tenants);
  let activeTenants = 0;
  let inactiveTenants = 0;
  let totalSubscriptions = 0;
  let pooledRealms = 0;
  let dedicatedRealms = 0;
  const syncedRealms = new Set<string>();
  const pendingSyncTenants: Tenant[] = [];
  const subscriptionsByAppSlug = new Map<string, number>();

  for (const app of apps) {
    subscriptionsByAppSlug.set(app.slug.toLowerCase(), 0);
  }

  for (const tenant of customerTenants) {
    if (tenant.idpRealmName) {
      syncedRealms.add(tenant.idpRealmName);
    }

    if (tenant.status === TENANT_STATUS.ACTIVE) {
      activeTenants += 1;
      if (!tenant.idpRealmName) {
        pendingSyncTenants.push(tenant);
      }
    } else {
      inactiveTenants += 1;
    }

    if (tenant.isolationMode === ISOLATION_MODE.DEDICATED_IDP_ORG) {
      dedicatedRealms += 1;
    } else {
      pooledRealms += 1;
    }

    const subs = tenant.subscriptions ?? [];
    totalSubscriptions += subs.length;
    for (const sub of subs) {
      const key = sub.toLowerCase();
      subscriptionsByAppSlug.set(key, (subscriptionsByAppSlug.get(key) ?? 0) + 1);
    }
  }

  return {
    totalTenants: customerTenants.length,
    activeTenants,
    inactiveTenants,
    totalSubscriptions,
    registeredApps: apps.length,
    syncedRealmsCount: syncedRealms.size,
    pooledRealms,
    dedicatedRealms,
    pendingSyncTenants,
    subscriptionsByAppSlug,
  };
}
