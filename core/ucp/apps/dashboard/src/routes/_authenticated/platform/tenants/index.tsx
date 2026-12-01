import { createFileRoute } from '@tanstack/react-router';
import { TenantsPage } from '@/domains/tenants/components/TenantsPage';

export const Route = createFileRoute('/_authenticated/platform/tenants/')({
  component: TenantsPage,
});
