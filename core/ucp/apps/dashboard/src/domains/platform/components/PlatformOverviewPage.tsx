import { Alert, AlertDescription, AlertTitle } from '@soopa/ui/components/ui/alert';
import { Badge } from '@soopa/ui/components/ui/badge';
import { Button } from '@soopa/ui/components/ui/button';
import { Card, CardContent } from '@soopa/ui/components/ui/card';
import { DataTable, DataTableColumnHeader } from '@soopa/ui/components/ui/data-table';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { StatCard } from '@soopa/ui/components/ui/stat-card';
import { useNavigate } from '@tanstack/react-router';
import type { ColumnDef } from '@tanstack/react-table';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  Box,
  Building2,
  ChevronRight,
  Layers,
  Plus,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import { useId, useMemo, useState } from 'react';
import { HasCapability } from '@/components/auth/HasCapability';
import { useGetApps } from '@/domains/apps/api/queries';
import {
  filterCustomerTenants,
  formatIsolationMode,
  formatPlatformDate,
  PLATFORM_ADMIN_CAPABILITY,
  summarizePlatformMetrics,
  TENANT_STATUS,
} from '@/domains/platform/utils/platformFormatters';
import { type Tenant, useGetTenants } from '@/domains/tenants/api/queries';
import { ProvisionTenantDialog } from '@/domains/tenants/components/ProvisionTenantDialog';
import {
  TenantRealmCell,
  TenantStatusDot,
  TenantSubscriptionsCell,
} from '@/domains/tenants/components/TenantTablePrimitives';

const RECENT_TENANTS_LIMIT = 5;

function OverviewLoadingSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading platform overview">
      <div className="space-y-3">
        <Skeleton className="h-5 w-24" />
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          {Array.from({ length: 3 }, (_, idx) => (
            <div key={idx} className="rounded-lg border border-border bg-card p-4">
              <div className="flex items-center gap-3">
                <Skeleton className="h-9 w-9 rounded-lg" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-3 w-24" />
                  <Skeleton className="h-7 w-16" />
                  <Skeleton className="h-3 w-32" />
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="space-y-3">
        <Skeleton className="h-5 w-36" />
        <div className="rounded-lg border border-border bg-card p-5">
          <Skeleton className="h-44 w-full" />
        </div>
      </div>

      <div className="space-y-3">
        <Skeleton className="h-5 w-44" />
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {Array.from({ length: 3 }, (_, idx) => (
            <div key={idx} className="rounded-lg border border-border bg-card p-4">
              <Skeleton className="h-16 w-full" />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function PlatformOverviewPage() {
  const navigate = useNavigate();
  const summaryHeadingId = useId();
  const recentTenantsHeadingId = useId();
  const appsHeadingId = useId();

  const [isProvisionOpen, setIsProvisionOpen] = useState(false);

  const {
    data: rawTenants = [],
    isLoading: tenantsLoading,
    isFetching: tenantsFetching,
    error: tenantsError,
    refetch: refetchTenants,
  } = useGetTenants();

  const {
    data: apps = [],
    isLoading: appsLoading,
    isFetching: appsFetching,
    error: appsError,
    refetch: refetchApps,
  } = useGetApps();

  const tenants = useMemo(() => filterCustomerTenants(rawTenants), [rawTenants]);
  const isLoading = tenantsLoading || appsLoading;
  const isFetching = tenantsFetching || appsFetching;
  const combinedError = tenantsError ?? appsError;

  const metrics = useMemo(() => summarizePlatformMetrics(tenants, apps), [tenants, apps]);

  const recentTenants = useMemo(
    () =>
      [...tenants]
        .sort(
          (a, b) => (new Date(b.createdAt).getTime() || 0) - (new Date(a.createdAt).getTime() || 0),
        )
        .slice(0, RECENT_TENANTS_LIMIT),
    [tenants],
  );

  const recentColumns = useMemo<readonly ColumnDef<Tenant, unknown>[]>(
    () => [
      {
        id: 'name',
        accessorFn: (tenant) => tenant.name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Tenant" />,
        cell: ({ row }) => {
          const tenant = row.original;
          return (
            <div className="min-w-0">
              <p className="truncate font-medium text-foreground" title={tenant.name}>
                {tenant.name}
              </p>
              <p className="truncate font-mono text-xs text-muted-foreground" title={tenant.slug}>
                {tenant.slug}
              </p>
            </div>
          );
        },
      },
      {
        id: 'realm',
        accessorFn: (tenant) => tenant.idpRealmName ?? '',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Identity Realm" />,
        meta: { stopRowClick: true },
        cell: ({ row }) => <TenantRealmCell tenant={row.original} />,
      },
      {
        id: 'isolation',
        accessorFn: (tenant) => tenant.isolationMode,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Isolation" />,
        cell: ({ row }) => (
          <span className="text-xs text-muted-foreground">
            {formatIsolationMode(row.original.isolationMode)}
          </span>
        ),
      },
      {
        id: 'subscriptions',
        accessorFn: (tenant) => (tenant.subscriptions ?? []).length,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Applications" />,
        cell: ({ row }) => <TenantSubscriptionsCell subscriptions={row.original.subscriptions} />,
      },
      {
        id: 'status',
        accessorFn: (tenant) => (tenant.status === TENANT_STATUS.ACTIVE ? 0 : 1),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        meta: { headerClassName: 'w-28' },
        cell: ({ row }) => <TenantStatusDot status={row.original.status} />,
      },
      {
        id: 'createdAt',
        accessorFn: (tenant) => new Date(tenant.createdAt).getTime() || 0,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Provisioned" />,
        meta: { headerClassName: 'w-32 text-right', cellClassName: 'text-right' },
        cell: ({ row }) => (
          <div className="flex items-center justify-end gap-2">
            <span className="text-xs text-muted-foreground tabular-nums">
              {formatPlatformDate(row.original.createdAt)}
            </span>
            <ChevronRight
              aria-hidden="true"
              className="h-4 w-4 text-muted-foreground/40 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-foreground"
            />
          </div>
        ),
      },
    ],
    [],
  );

  const handleRefresh = () => {
    void refetchTenants();
    void refetchApps();
  };

  const hasInitialErrorOnly = Boolean(combinedError) && tenants.length === 0 && apps.length === 0;

  return (
    <div className="flex flex-col gap-6 pb-10">
      <PageHeader
        title="Platform Overview"
        description="Global control plane telemetry across customer tenants, identity realms, and subscribed applications."
        actions={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={handleRefresh}
              disabled={isFetching}
              aria-label="Refresh platform overview"
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${isFetching ? 'animate-spin' : ''}`}
              />
              Refresh
            </Button>
            <HasCapability capability={PLATFORM_ADMIN_CAPABILITY}>
              <Button
                type="button"
                size="sm"
                className="h-8 gap-1.5 text-xs"
                onClick={() => setIsProvisionOpen(true)}
              >
                <Plus aria-hidden="true" className="h-3.5 w-3.5" />
                Provision Tenant
              </Button>
            </HasCapability>
          </>
        }
      />

      {combinedError ? (
        <Alert variant="destructive">
          <AlertCircle aria-hidden="true" className="h-4 w-4" />
          <AlertTitle>Unable to load platform overview</AlertTitle>
          <AlertDescription className="mt-1 flex flex-wrap items-center justify-between gap-3">
            <span>
              {combinedError instanceof Error
                ? combinedError.message
                : 'An unexpected error occurred while fetching control plane state.'}
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 text-xs"
              onClick={handleRefresh}
            >
              Try Again
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}

      {isLoading ? (
        <OverviewLoadingSkeleton />
      ) : hasInitialErrorOnly ? null : (
        <>
          {metrics.pendingSyncTenants.length > 0 ? (
            <Alert className="border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[var(--status-warning-fg)] [&>svg]:text-[var(--status-warning-fg)]">
              <AlertTriangle aria-hidden="true" className="h-4 w-4" />
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <AlertTitle className="text-sm font-semibold">
                    {metrics.pendingSyncTenants.length} active{' '}
                    {metrics.pendingSyncTenants.length === 1 ? 'tenant' : 'tenants'} awaiting
                    identity realm sync
                  </AlertTitle>
                  <AlertDescription className="mt-0.5 text-xs">
                    Pending:{' '}
                    {metrics.pendingSyncTenants
                      .slice(0, 3)
                      .map((tenant) => tenant.name)
                      .join(', ')}
                    {metrics.pendingSyncTenants.length > 3
                      ? ` +${metrics.pendingSyncTenants.length - 3} more`
                      : ''}
                    . Verify Casdoor provisioning and outbox worker health if this persists.
                  </AlertDescription>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-8 shrink-0 gap-1.5 border-[var(--status-warning-border)] bg-background/80 text-xs text-foreground hover:bg-background"
                  onClick={() => void navigate({ to: '/platform/tenants' })}
                >
                  Inspect Tenants
                  <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                </Button>
              </div>
            </Alert>
          ) : null}

          <section aria-labelledby={summaryHeadingId} className="space-y-3">
            <h2
              id={summaryHeadingId}
              className="text-base font-semibold tracking-tight text-foreground"
            >
              Summary
            </h2>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <StatCard
                title="Tenants"
                value={metrics.totalTenants}
                subtitle={`${metrics.activeTenants} active · ${metrics.inactiveTenants} inactive`}
                icon={<Building2 aria-hidden="true" />}
                onClick={() => void navigate({ to: '/platform/tenants' })}
              />
              <StatCard
                title="App Subscriptions"
                value={metrics.totalSubscriptions}
                subtitle={`Across ${metrics.registeredApps} registered ${metrics.registeredApps === 1 ? 'application' : 'applications'}`}
                icon={<Layers aria-hidden="true" />}
                onClick={() => void navigate({ to: '/platform/tenants' })}
              />
              <StatCard
                title="Synced Identity Realms"
                value={metrics.syncedRealmsCount}
                subtitle={`${metrics.pooledRealms} pooled · ${metrics.dedicatedRealms} dedicated tenants`}
                icon={<ShieldCheck aria-hidden="true" />}
                onClick={() => void navigate({ to: '/platform/tenants' })}
              />
            </div>
          </section>

          <section aria-labelledby={recentTenantsHeadingId} className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2
                id={recentTenantsHeadingId}
                className="text-base font-semibold tracking-tight text-foreground"
              >
                Recent Tenants
              </h2>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-7 gap-1 text-xs text-muted-foreground hover:text-foreground"
                onClick={() => void navigate({ to: '/platform/tenants' })}
              >
                View all tenants
                <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
              </Button>
            </div>

            <DataTable
              data={recentTenants}
              columns={recentColumns}
              getRowId={(tenant) => tenant.id}
              ariaLabel="Recent tenants"
              maxHeight="none"
              isLoading={tenantsLoading}
              emptyIcon={<Building2 aria-hidden="true" className="h-6 w-6" />}
              emptyTitle="No tenants provisioned"
              emptyDescription="Provision your first organization to get started."
              emptyAction={
                <HasCapability capability={PLATFORM_ADMIN_CAPABILITY}>
                  <Button type="button" size="sm" onClick={() => setIsProvisionOpen(true)}>
                    <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
                    Provision Tenant
                  </Button>
                </HasCapability>
              }
              getRowHref={(tenant) => `/platform/tenants/${tenant.slug}`}
              onRowClick={(tenant) =>
                void navigate({
                  to: '/platform/tenants/$tenantSlug',
                  params: { tenantSlug: tenant.slug },
                })
              }
              getRowClassName={(tenant) =>
                tenant.status !== TENANT_STATUS.ACTIVE ? 'opacity-75' : undefined
              }
            />
          </section>

          <section aria-labelledby={appsHeadingId} className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2
                id={appsHeadingId}
                className="text-base font-semibold tracking-tight text-foreground"
              >
                Registered Applications
              </h2>
              <span className="text-xs text-muted-foreground tabular-nums">
                {apps.length} {apps.length === 1 ? 'module' : 'modules'} available
              </span>
            </div>

            {apps.length === 0 ? (
              <div className="rounded-lg border border-border bg-card p-6 text-center text-xs text-muted-foreground">
                No applications registered in the control plane catalog.
              </div>
            ) : (
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {apps.map((app) => {
                  const subscriberCount =
                    metrics.subscriptionsByAppSlug.get(app.slug.toLowerCase()) ?? 0;
                  return (
                    <Card key={app.id} className="transition-colors hover:border-foreground/20">
                      <CardContent className="flex items-start gap-3 p-4">
                        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-muted text-muted-foreground">
                          <Box aria-hidden="true" className="h-4 w-4" />
                        </div>
                        <div className="min-w-0 flex-1 space-y-1">
                          <div className="flex items-center justify-between gap-2">
                            <p className="truncate text-sm font-semibold text-foreground">
                              {app.name}
                            </p>
                            <Badge
                              variant="outline"
                              className="shrink-0 font-mono text-[11px] font-normal tabular-nums"
                            >
                              {subscriberCount} {subscriberCount === 1 ? 'tenant' : 'tenants'}
                            </Badge>
                          </div>
                          <p className="line-clamp-2 text-xs text-muted-foreground">
                            {app.description || 'Enterprise platform application module.'}
                          </p>
                          <p className="font-mono text-[11px] uppercase text-muted-foreground/80">
                            {app.slug}
                          </p>
                        </div>
                      </CardContent>
                    </Card>
                  );
                })}
              </div>
            )}
          </section>
        </>
      )}

      <ProvisionTenantDialog
        open={isProvisionOpen}
        onOpenChange={setIsProvisionOpen}
        onProvisioned={(createdTenant) =>
          void navigate({
            to: '/platform/tenants/$tenantSlug',
            params: { tenantSlug: createdTenant.slug },
          })
        }
      />
    </div>
  );
}
