import { type IpNavigationPort, type IpTracesSearchParams, IpUIProvider } from '@soopa/ip-ui';
import { AppNotSubscribed, Button } from '@soopa/ui';
import { createFileRoute, Outlet, useNavigate } from '@tanstack/react-router';
import { AlertCircle, Loader2, RefreshCw } from 'lucide-react';
import { useMemo } from 'react';
import { useTenantContext } from '../../../contexts/TenantContext';
import { useOnUnauthorized } from '../../../contexts/UcpApiClientContext';
import { useGetTenant } from '../../../domains/tenants/api/queries';
import { useCapabilities } from '../../../hooks/useCapabilities';
import { config } from '../../../lib/config';

export const Route = createFileRoute('/_authenticated/tenant/ip')({
  component: IpLayout,
});

function IpLayout() {
  const { tenantId, token } = useTenantContext();
  const onUnauthorized = useOnUnauthorized();
  const { capabilities, isPlatformAdmin } = useCapabilities();
  const navigate = useNavigate();
  const { data: tenant, isLoading, isError, error, refetch } = useGetTenant(tenantId);

  const navigation = useMemo<IpNavigationPort>(
    () => ({
      toOverview: () => {
        void navigate({ to: '/tenant/ip' });
      },
      toTraces: (queryOrParams?: string | IpTracesSearchParams) => {
        const search: IpTracesSearchParams =
          typeof queryOrParams === 'string'
            ? queryOrParams
              ? { q: queryOrParams }
              : {}
            : (queryOrParams ?? {});
        void navigate({
          to: '/tenant/ip/traces',
          search,
        });
      },
      toTraceDetail: (traceId: string) => {
        void navigate({
          to: '/tenant/ip/traces/$traceId',
          params: { traceId },
        });
      },
      toConnections: () => {
        void navigate({ to: '/tenant/ip/connections' });
      },
      toCreateConnection: (appId?: string) => {
        void navigate({
          to: '/tenant/ip/connections/new',
          search: appId ? { appId } : {},
        });
      },
      toConnectionDetail: (connectionId: string) => {
        void navigate({
          to: '/tenant/ip/connections/$connectionId',
          params: { connectionId },
        });
      },
      toTransformations: (connectionId?: string) => {
        if (connectionId) {
          void navigate({
            to: '/tenant/ip/connections/$connectionId',
            params: { connectionId },
            search: { tab: 'transformations' },
          });
          return;
        }
        void navigate({ to: '/tenant/ip/connections' });
      },
      toStitches: () => {
        void navigate({ to: '/tenant/ip/stitches' });
      },
      toCreateStitch: () => {
        void navigate({ to: '/tenant/ip/stitches/new' });
      },
      toEditStitch: (stitchId: string) => {
        void navigate({
          to: '/tenant/ip/stitches/$stitchId/edit',
          params: { stitchId },
        });
      },
      toStitchDefinition: (
        workflowId: string,
        search?: { traceId?: string; runId?: string; tab?: 'canvas' | 'executions' | 'data' },
      ) => {
        void navigate({
          to: '/tenant/ip/stitches/definitions/$workflowId',
          params: { workflowId },
          search: search ?? {},
        });
      },
      toStitchRun: (runId: string) => {
        void navigate({
          to: '/tenant/ip/stitches/runs/$runId',
          params: { runId },
        });
      },
      toTraceStitches: (traceId: string) => {
        void navigate({
          to: '/tenant/ip/traces/$traceId/stitches',
          params: { traceId },
        });
      },
      toDataExplorer: (connectionId?: string) => {
        void navigate({
          to: '/tenant/ip/data-explorer',
          search: connectionId ? { connectionId } : {},
        });
      },
      toIntervals: (connectionId?: string) => {
        void navigate({
          to: '/tenant/ip/data-explorer',
          search: {
            connectionId: connectionId || undefined,
            entity: 'Interval Readings',
          },
        });
      },
      toStitchMapper: (params) => {
        void navigate({
          to: '/tenant/ip/stitches/mapper',
          search: {
            sourceConnectionId: params?.sourceConnectionId,
            stream: params?.streamName,
            targetConnectionId: params?.targetConnectionId,
            targetTopic: params?.targetTopic,
          },
        });
      },
      getTraceHref: (traceId: string) => `/tenant/ip/traces/${encodeURIComponent(traceId)}`,
      getStitchRunHref: (runId: string) => `/tenant/ip/stitches/runs/${encodeURIComponent(runId)}`,
      getConnectionHref: (connectionId: string) =>
        `/tenant/ip/connections/${encodeURIComponent(connectionId)}`,
    }),
    [navigate],
  );

  if (isLoading) {
    return (
      <div className="flex min-h-full flex-1 items-center justify-center">
        <Loader2 className="h-8 w-8 animate-spin text-brand-ink" />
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
            {error instanceof Error
              ? error.message
              : 'Unable to verify Integration Platform subscription status.'}
          </p>
          <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
            <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Retry
          </Button>
        </div>
      </div>
    );
  }

  const isIpSubscribed = Boolean(tenant?.subscriptions?.includes('ip'));
  if (!isIpSubscribed) {
    return <AppNotSubscribed appName="Integration Platform" />;
  }

  return (
    <IpUIProvider
      baseUrl={config.apiOrigin}
      tenantId={tenantId}
      tenantSlug={tenant?.slug ?? ''}
      token={token}
      onUnauthorized={onUnauthorized}
      capabilities={capabilities}
      isPlatformAdmin={isPlatformAdmin}
      brandColor={config.ipBrandColor}
      navigation={navigation}
    >
      <Outlet />
    </IpUIProvider>
  );
}
