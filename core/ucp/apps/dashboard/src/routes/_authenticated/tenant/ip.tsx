import {
  type IpConnectionEntityDetailTab,
  type IpDataExplorerSearchParams,
  type IpEntityRecordSearchParams,
  type IpNavigationPort,
  type IpTraceDetailSearchParams,
  type IpTracesSearchParams,
  IpUIProvider,
} from '@soopa/ip-ui';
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
      toTraceDetail: (traceId: string, params?: IpTraceDetailSearchParams) => {
        void navigate({
          to: '/tenant/ip/traces/$traceId',
          params: { traceId },
          search: {
            tab: params?.tab && params.tab !== 'records' ? params.tab : undefined,
            stage: params?.stage,
            from: params?.from,
            connectionId: params?.connectionId,
            stream: params?.stream,
          },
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
      toConnectionDetail: (connectionId: string, tab?: 'connection' | 'entities') => {
        void navigate({
          to: '/tenant/ip/connections/$connectionId',
          params: { connectionId },
          search: tab && tab !== 'connection' ? { tab } : {},
        });
      },
      toConnectionEntityDetail: (
        connectionId: string,
        streamName: string,
        tab?: IpConnectionEntityDetailTab,
      ) => {
        void navigate({
          to: '/tenant/ip/connections/$connectionId/entities/$streamName',
          params: { connectionId, streamName },
          search: tab && tab !== 'data' ? { tab } : {},
        });
      },
      getConnectionEntityHref: (
        connectionId: string,
        streamName: string,
        tab?: IpConnectionEntityDetailTab,
      ) => {
        const base = `/tenant/ip/connections/${encodeURIComponent(connectionId)}/entities/${encodeURIComponent(streamName)}`;
        return tab && tab !== 'data' ? `${base}?tab=${encodeURIComponent(tab)}` : base;
      },
      toRecordDetail: (recordId: string, params?: IpEntityRecordSearchParams) => {
        void navigate({
          to: '/tenant/ip/records/$recordId',
          params: { recordId },
          search: {
            tab: params?.tab && params.tab !== 'data' ? params.tab : undefined,
            stage: params?.stage,
            connectionId: params?.connectionId,
            stream: params?.stream,
            canonicalType: params?.canonicalType,
            traceId: params?.traceId,
            from: params?.from,
            entity: params?.entity,
            stitchId: params?.stitchId,
          },
        });
      },
      getRecordDetailHref: (recordId: string, params?: IpEntityRecordSearchParams) => {
        const query = new URLSearchParams();
        if (params?.tab && params.tab !== 'data') query.set('tab', params.tab);
        if (params?.stage) query.set('stage', params.stage);
        if (params?.connectionId) query.set('connectionId', params.connectionId);
        if (params?.stream) query.set('stream', params.stream);
        if (params?.canonicalType) query.set('canonicalType', params.canonicalType);
        if (params?.traceId) query.set('traceId', params.traceId);
        if (params?.from) query.set('from', params.from);
        if (params?.entity) query.set('entity', params.entity);
        if (params?.stitchId) query.set('stitchId', params.stitchId);
        const qs = query.toString();
        const base = `/tenant/ip/records/${encodeURIComponent(recordId)}`;
        return qs ? `${base}?${qs}` : base;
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
      toStitchDetail: (
        stitchId: string,
        search?: { traceId?: string; runId?: string; tab?: 'canvas' | 'executions' | 'data' },
      ) => {
        void navigate({
          to: '/tenant/ip/stitches/$stitchId',
          params: { stitchId },
          search: search ?? {},
        });
      },
      getStitchDetailHref: (
        stitchId: string,
        search?: { traceId?: string; runId?: string; tab?: 'canvas' | 'executions' | 'data' },
      ) => {
        const query = new URLSearchParams();
        if (search?.traceId) query.set('traceId', search.traceId);
        if (search?.runId) query.set('runId', search.runId);
        if (search?.tab && search.tab !== 'canvas') query.set('tab', search.tab);
        const qs = query.toString();
        const base = `/tenant/ip/stitches/${encodeURIComponent(stitchId)}`;
        return qs ? `${base}?${qs}` : base;
      },
      toStitchRun: (runId: string) => {
        void navigate({
          to: '/tenant/ip/stitches/runs/$runId',
          params: { runId },
        });
      },
      toDataExplorer: (connectionIdOrParams?: string | IpDataExplorerSearchParams) => {
        const search: IpDataExplorerSearchParams =
          typeof connectionIdOrParams === 'string'
            ? connectionIdOrParams
              ? { connectionId: connectionIdOrParams }
              : {}
            : (connectionIdOrParams ?? {});
        void navigate({
          to: '/tenant/ip/data-explorer',
          search,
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
      getTraceHref: (traceId: string, params?: IpTraceDetailSearchParams) => {
        const query = new URLSearchParams();
        if (params?.tab && params.tab !== 'records') query.set('tab', params.tab);
        if (params?.stage) query.set('stage', params.stage);
        if (params?.from) query.set('from', params.from);
        if (params?.connectionId) query.set('connectionId', params.connectionId);
        if (params?.stream) query.set('stream', params.stream);
        const qs = query.toString();
        const base = `/tenant/ip/traces/${encodeURIComponent(traceId)}`;
        return qs ? `${base}?${qs}` : base;
      },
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
      assetBaseUrl={import.meta.env.BASE_URL}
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
