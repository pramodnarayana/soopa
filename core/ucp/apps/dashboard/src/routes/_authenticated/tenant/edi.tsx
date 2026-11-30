import { EdiUIProvider } from '@soopa/edi-ui';
import { AppNotSubscribed, Button } from '@soopa/ui';
import { createFileRoute, Outlet } from '@tanstack/react-router';
import { AlertCircle, Loader2, RefreshCw } from 'lucide-react';
import { useTenantContext } from '../../../contexts/TenantContext';
import { useOnUnauthorized } from '../../../contexts/UcpApiClientContext';
import { useGetTenant } from '../../../domains/tenants/api/queries';
import { getApiUrl } from '../../../lib/config';

export const Route = createFileRoute('/_authenticated/tenant/edi')({
  component: EdiLayout,
});

function EdiLayout() {
  const { tenantId, token } = useTenantContext();
  const onUnauthorized = useOnUnauthorized();

  const { data: tenant, isLoading, isError, error, refetch } = useGetTenant(tenantId);

  if (isLoading) {
    return (
      <div className="flex flex-1 items-center justify-center min-h-full">
        <Loader2 className="w-8 h-8 text-primary animate-spin" />
      </div>
    );
  }

  if (isError) {
    return (
      <div className="flex flex-1 items-center justify-center p-6">
        <div
          role="alert"
          className="flex max-w-md flex-col items-center gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-6 text-center"
        >
          <AlertCircle aria-hidden="true" className="h-6 w-6 text-destructive" />
          <p className="text-sm font-medium text-foreground">Failed to load workspace details</p>
          <p className="text-xs text-muted-foreground">
            {error instanceof Error ? error.message : 'Unable to verify EDI subscription status.'}
          </p>
          <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
            <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Retry
          </Button>
        </div>
      </div>
    );
  }

  const isEdiSubscribed = !!tenant?.subscriptions?.includes('edi');

  if (!isEdiSubscribed) {
    return <AppNotSubscribed appName="EDI" />;
  }

  const baseUrl = getApiUrl(`/api/v1/tenants/${tenantId}/edi/`);
  const ucpBaseUrl = getApiUrl('/api/v1');

  return (
    <EdiUIProvider
      baseUrl={baseUrl}
      ucpBaseUrl={ucpBaseUrl}
      token={token}
      tenantId={tenantId}
      onUnauthorized={onUnauthorized}
    >
      <Outlet />
    </EdiUIProvider>
  );
}
