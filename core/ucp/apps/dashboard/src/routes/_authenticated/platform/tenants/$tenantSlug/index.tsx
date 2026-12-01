import { createFileRoute, useNavigate } from '@tanstack/react-router';
import { useGetTenants } from '@/domains/tenants/api/queries';
import { TenantOverviewPanel } from '@/domains/tenants/components/TenantOverviewPanel';

export const Route = createFileRoute('/_authenticated/platform/tenants/$tenantSlug/')({
  component: TenantOverviewRoute,
});

function TenantOverviewRoute() {
  const { tenantSlug } = Route.useParams();
  const navigate = useNavigate();
  const { data: tenants = [] } = useGetTenants();
  const tenant = tenants.find((item) => item.slug === tenantSlug);

  if (!tenant) return null;

  return (
    <TenantOverviewPanel
      tenant={tenant}
      onDeleted={() => void navigate({ to: '/platform/tenants', replace: true })}
    />
  );
}
