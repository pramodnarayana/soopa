import { createFileRoute } from '@tanstack/react-router';
import { useGetTenants } from '@/domains/tenants/api/queries';
import { TenantUsersPanel } from '@/domains/users/components/TenantUsersPanel';

export const Route = createFileRoute('/_authenticated/platform/tenants/$tenantSlug/users')({
  component: TenantUsersRoute,
});

function TenantUsersRoute() {
  const { tenantSlug } = Route.useParams();
  const { data: tenants = [] } = useGetTenants();
  const tenant = tenants.find((item) => item.slug === tenantSlug);

  if (!tenant) return null;

  return <TenantUsersPanel tenantId={tenant.id} realmName={tenant.idpRealmName} />;
}
