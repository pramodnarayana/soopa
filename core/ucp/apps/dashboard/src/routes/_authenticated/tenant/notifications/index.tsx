import {
  Alert,
  AlertDescription,
  AlertTitle,
  Button,
  NotificationsPage,
  Skeleton,
} from '@soopa/ui';
import { createFileRoute } from '@tanstack/react-router';
import { AlertCircle } from 'lucide-react';
import { useTenantContext } from '../../../../contexts/TenantContext';
import { useAuthUser } from '../../../../hooks/useAuthUser';
import { getApiUrl } from '../../../../lib/config';

export const Route = createFileRoute('/_authenticated/tenant/notifications/')({
  component: NotificationsRoute,
});

function NotificationsRoute() {
  const { tenantId, token } = useTenantContext();
  // Use canonical platform user ID (usr_...) from /auth/me, NOT the raw OIDC sub.
  // This enforces the architectural rule: all internal operations use platform-canonical IDs.
  const { data: authUser, isLoading, isError, refetch } = useAuthUser();

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-64 w-full rounded-lg" />
      </div>
    );
  }

  if (isError) {
    return (
      <Alert variant="destructive">
        <AlertCircle aria-hidden="true" className="h-4 w-4" />
        <AlertTitle>Failed to load user profile</AlertTitle>
        <AlertDescription className="mt-1 flex items-center justify-between gap-3">
          <span>Unable to resolve your notification inbox identity.</span>
          <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
            Retry
          </Button>
        </AlertDescription>
      </Alert>
    );
  }

  const canonicalUserId = authUser?.subject ?? '';

  if (!token || !tenantId || !canonicalUserId) {
    return null;
  }

  return (
    <NotificationsPage
      tenantId={tenantId}
      userId={canonicalUserId}
      accessToken={token}
      apiUrl={getApiUrl('/api/v1/notifications')}
    />
  );
}
