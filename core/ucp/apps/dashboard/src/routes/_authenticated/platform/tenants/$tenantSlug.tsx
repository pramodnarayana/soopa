import { createFileRoute, Outlet, useNavigate, useRouterState } from '@tanstack/react-router';
import {
  TenantWorkspaceShell,
  type TenantWorkspaceTab,
} from '@/domains/tenants/components/TenantWorkspaceShell';

export const Route = createFileRoute('/_authenticated/platform/tenants/$tenantSlug')({
  component: TenantWorkspaceRoute,
});

function resolveTenantTab(pathname: string, tenantSlug: string): TenantWorkspaceTab {
  const normalized = pathname.replace(/\/+$/, '');
  const basePath = `/platform/tenants/${encodeURIComponent(tenantSlug)}`;
  const suffix = normalized.startsWith(basePath) ? normalized.slice(basePath.length) : '';
  if (suffix === '/users' || suffix.startsWith('/users/')) return 'users';
  if (suffix === '/apps' || suffix.startsWith('/apps/')) return 'apps';
  return 'overview';
}

function TenantWorkspaceRoute() {
  const { tenantSlug } = Route.useParams();
  const navigate = useNavigate();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const activeTab = resolveTenantTab(pathname, tenantSlug);

  const handleSelectTab = (tab: TenantWorkspaceTab) => {
    if (tab === 'overview') {
      void navigate({ to: '/platform/tenants/$tenantSlug', params: { tenantSlug } });
    } else if (tab === 'users') {
      void navigate({ to: '/platform/tenants/$tenantSlug/users', params: { tenantSlug } });
    } else {
      void navigate({ to: '/platform/tenants/$tenantSlug/apps', params: { tenantSlug } });
    }
  };

  return (
    <TenantWorkspaceShell
      tenantSlug={tenantSlug}
      activeTab={activeTab}
      onBack={() => void navigate({ to: '/platform/tenants' })}
      onSelectTab={handleSelectTab}
    >
      <Outlet />
    </TenantWorkspaceShell>
  );
}
