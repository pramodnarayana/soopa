import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import {
  AuthorizationContext,
  type AuthorizationContextValue,
} from '@/contexts/AuthorizationContext';
import { UcpApiClientProvider } from '@/contexts/UcpApiClientContext';
import {
  type App,
  type Subscription,
  tenantSubscriptionsQueryKey,
} from '@/domains/apps/api/queries';
import { PlatformSchedulerPage } from '@/domains/platform/components/PlatformSchedulerPage';
import {
  ISOLATION_MODE,
  PLATFORM_ADMIN_CAPABILITY,
  PLATFORM_TENANT_ID,
  TENANT_STATUS,
  USER_STATE,
  USERS_WRITE_CAPABILITY,
} from '@/domains/platform/utils/platformFormatters';
import type { Role } from '@/domains/roles/api/queries';
import type { Tenant } from '@/domains/tenants/api/queries';
import { TenantAppsPanel } from '@/domains/tenants/components/TenantAppsPanel';
import { TenantOverviewPanel } from '@/domains/tenants/components/TenantOverviewPanel';
import type { TenantUser } from '@/domains/users/api/queries';
import { UserDetailPanel } from '@/domains/users/components/user-detail-panel';
import type { UcpApiClientPort } from '@/lib/api-client';

const NOOP_API_CLIENT: UcpApiClientPort = {
  request: async <T,>() => ({}) as T,
  get: async <T,>() => [] as unknown as T,
  post: async <T,>() => ({}) as T,
  patch: async <T,>() => ({}) as T,
  put: async <T,>() => ({}) as T,
  delete: async <T,>() => ({}) as T,
};

function renderWithProviders(
  element: React.ReactElement,
  options: {
    readonly capabilities?: string[];
    readonly isPlatformAdmin?: boolean;
    readonly queryClient?: QueryClient;
  } = {},
): string {
  const queryClient =
    options.queryClient ??
    new QueryClient({
      defaultOptions: {
        queries: { retry: false, staleTime: Number.POSITIVE_INFINITY },
      },
    });
  const authz: AuthorizationContextValue = {
    capabilities: options.capabilities ?? [PLATFORM_ADMIN_CAPABILITY, USERS_WRITE_CAPABILITY],
    isPlatformAdmin: options.isPlatformAdmin ?? true,
    subscribedApps: [],
    mfaVerified: true,
  };

  return renderToStaticMarkup(
    <QueryClientProvider client={queryClient}>
      <UcpApiClientProvider token="test-token" clientOverride={NOOP_API_CLIENT}>
        <AuthorizationContext.Provider value={authz}>{element}</AuthorizationContext.Provider>
      </UcpApiClientProvider>
    </QueryClientProvider>,
  );
}

const SAMPLE_ROLES: readonly Role[] = [
  {
    id: 'rol_tenant_admin',
    name: 'TenantAdmin',
    description: 'Tenant administrator',
    capabilities: [USERS_WRITE_CAPABILITY],
  },
  {
    id: 'rol_viewer',
    name: 'Viewer',
    description: 'Read-only viewer',
    capabilities: [],
  },
];

const SAMPLE_TENANT: Tenant = {
  id: 'ten_acme',
  name: 'Acme Logistics',
  slug: 'acme-logistics',
  status: TENANT_STATUS.ACTIVE,
  createdAt: '2026-01-15T10:30:00Z',
  updatedAt: '2026-01-16T10:30:00Z',
  idpRealmName: 'soopa-global',
  isolationMode: ISOLATION_MODE.POOLED_REALM,
  subscriptions: ['edi'],
};

describe('UserDetailPanel', () => {
  const user: TenantUser = {
    id: 'iam_usr_123',
    firstName: 'Alex',
    lastName: 'Rivera',
    displayName: 'Alex Rivera',
    email: 'alex@acme.io',
    role: 'TenantAdmin',
    state: USER_STATE.ACTIVE,
    createdAt: '2026-01-15T10:30:00Z',
  };

  it('renders user metadata and edit controls for writable callers', () => {
    const html = renderWithProviders(
      <UserDetailPanel user={user} tenantId="ten_acme" roles={SAMPLE_ROLES} />,
    );

    expect(html).toContain('iam_usr_123');
    expect(html).toContain('alex@acme.io');
    expect(html).toContain('Alex');
    expect(html).toContain('Rivera');
    expect(html).toContain('>Save</button>');
  });

  it('hides save and cancel controls when readOnly is true', () => {
    const html = renderWithProviders(
      <UserDetailPanel user={user} tenantId="ten_acme" roles={SAMPLE_ROLES} readOnly />,
    );

    expect(html).toContain('iam_usr_123');
    expect(html).not.toContain('>Save</button>');
    expect(html).not.toContain('>Cancel</button>');
  });
});

describe('TenantOverviewPanel', () => {
  it('renders infrastructure metadata and danger zone for a customer tenant', () => {
    const html = renderWithProviders(
      <TenantOverviewPanel tenant={SAMPLE_TENANT} onDeleted={() => undefined} />,
    );

    expect(html).toContain('Identity &amp; Infrastructure');
    expect(html).toContain('ten_acme');
    expect(html).toContain('acme-logistics');
    expect(html).toContain('soopa-global');
    expect(html).toContain('Danger Zone');
    expect(html).toContain('Delete Tenant');
  });

  it('renders Pending Sync badge when idpRealmName is null', () => {
    const pendingTenant: Tenant = { ...SAMPLE_TENANT, idpRealmName: null };
    const html = renderWithProviders(
      <TenantOverviewPanel tenant={pendingTenant} onDeleted={() => undefined} />,
    );

    expect(html).toContain('Pending Sync');
  });

  it('omits Danger Zone and disables edits for the protected platform sentinel tenant', () => {
    const sentinelTenant: Tenant = {
      ...SAMPLE_TENANT,
      id: PLATFORM_TENANT_ID,
      name: 'Platform Organization',
      slug: 'platform',
      idpRealmName: 'soopa-platform',
    };
    const html = renderWithProviders(
      <TenantOverviewPanel tenant={sentinelTenant} onDeleted={() => undefined} />,
    );

    expect(html).toContain(PLATFORM_TENANT_ID);
    expect(html).not.toContain('Danger Zone');
    expect(html).not.toContain('Save Changes');
  });
});

describe('TenantAppsPanel', () => {
  const apps: App[] = [
    { id: 'app_edi', name: 'EDI', slug: 'edi', description: 'AS2 & SFTP EDI exchange' },
    { id: 'app_ip', name: 'Integration Platform', slug: 'ip', description: 'Workflow stitches' },
  ];
  const subscriptions: Subscription[] = [
    { id: 'ten_acme_app_edi', appId: 'app_edi', tenantId: 'ten_acme', status: 'active' },
  ];

  function createSeededQueryClient(): QueryClient {
    const client = new QueryClient({
      defaultOptions: {
        queries: { retry: false, staleTime: Number.POSITIVE_INFINITY },
      },
    });
    client.setQueryData(['apps'], apps);
    client.setQueryData(tenantSubscriptionsQueryKey('ten_acme'), subscriptions);
    return client;
  }

  it('renders active and available application states accurately', () => {
    const html = renderWithProviders(
      <TenantAppsPanel tenantId="ten_acme" tenantName="Acme Logistics" isTenantActive />,
      { queryClient: createSeededQueryClient() },
    );

    expect(html).toContain('1 of 2 applications active for Acme Logistics.');
    expect(html).toContain('Active');
    expect(html).toContain('Available');
    expect(html).toContain('Unsubscribe');
    expect(html).toContain('Subscribe');
  });

  it('disables subscribing with an explanatory label when tenant is inactive', () => {
    const html = renderWithProviders(
      <TenantAppsPanel tenantId="ten_acme" tenantName="Acme Logistics" isTenantActive={false} />,
      { queryClient: createSeededQueryClient() },
    );

    expect(html).toContain('Tenant Inactive');
  });

  it('omits subscription mutation buttons when caller lacks platform:admin capability', () => {
    const html = renderWithProviders(
      <TenantAppsPanel tenantId="ten_acme" tenantName="Acme Logistics" isTenantActive />,
      { queryClient: createSeededQueryClient(), capabilities: [], isPlatformAdmin: false },
    );

    expect(html).not.toContain('>Subscribe</button>');
    expect(html).not.toContain('>Unsubscribe</button>');
  });

  it('omits subscription mutation buttons for the protected platform sentinel tenant', () => {
    const client = createSeededQueryClient();
    client.setQueryData(tenantSubscriptionsQueryKey(PLATFORM_TENANT_ID), []);
    const html = renderWithProviders(
      <TenantAppsPanel
        tenantId={PLATFORM_TENANT_ID}
        tenantName="Platform Organization"
        isTenantActive
      />,
      { queryClient: client },
    );

    expect(html).not.toContain('>Subscribe</button>');
    expect(html).not.toContain('>Unsubscribe</button>');
  });
});

describe('PlatformSchedulerPage', () => {
  it('renders the static reference worker topology including scheduler and identity workers', () => {
    const html = renderWithProviders(<PlatformSchedulerPage />);

    expect(html).toContain('Reference Worker Topology (Static)');
    expect(html).toContain('aria-label="Reference platform background workers"');
    expect(html).toContain('scheduler-worker');
    expect(html).toContain('identity-worker');
    expect(html).toContain('edi-config-sync-worker');
    expect(html).toContain('ip-orchestrator-worker');
  });
});
