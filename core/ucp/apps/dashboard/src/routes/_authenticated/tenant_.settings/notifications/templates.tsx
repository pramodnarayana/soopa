import { NotificationTemplatesPage } from '@soopa/ui';
import { createFileRoute } from '@tanstack/react-router';
import { useTenantContext } from '../../../../contexts/TenantContext';
import { getApiUrl } from '../../../../lib/config';

export const Route = createFileRoute('/_authenticated/tenant_/settings/notifications/templates')({
  component: NotificationTemplatesRoute,
});

function NotificationTemplatesRoute() {
  const { tenantId, token } = useTenantContext();

  if (!tenantId || !token) {
    return null;
  }

  return (
    <NotificationTemplatesPage
      tenantId={tenantId}
      accessToken={token}
      apiUrl={getApiUrl('/api/v1/notifications')}
    />
  );
}
