import { NotificationPreferencesPage } from '@soopa/ui';
import { createFileRoute } from '@tanstack/react-router';
import { useTenantContext } from '../../../../contexts/TenantContext';
import { getApiUrl } from '../../../../lib/config';

export const Route = createFileRoute('/_authenticated/tenant_/settings/notifications/preferences')({
  component: NotificationPreferencesRoute,
});

function NotificationPreferencesRoute() {
  const { tenantId, token } = useTenantContext();

  if (!tenantId || !token) {
    return null;
  }

  return (
    <NotificationPreferencesPage
      tenantId={tenantId}
      accessToken={token}
      apiUrl={getApiUrl('/api/v1/notifications')}
    />
  );
}
