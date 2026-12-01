import { createFileRoute } from '@tanstack/react-router';
import { TENANT_STATUS } from '@/domains/platform/utils/platformFormatters';
import { useGetTenants } from '@/domains/tenants/api/queries';
import { TenantAppsPanel } from '@/domains/tenants/components/TenantAppsPanel';

export const Route = createFileRoute('/_authenticated/platform/tenants/$tenantSlug/apps')({
  component: TenantAppsRoute,
});

function TenantAppsRoute() {
  const { tenantSlug } = Route.useParams();
  const { data: tenants = [] } = useGetTenants();
  const tenant = tenants.find((item) => item.slug === tenantSlug);

  if (!tenant) return null;

  return (
    <TenantAppsPanel
      tenantId={tenant.id}
      tenantName={tenant.name}
      isTenantActive={tenant.status === TENANT_STATUS.ACTIVE}
    />
  );
}
