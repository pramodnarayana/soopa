import { Button } from '@soopa/ui/components/ui/button';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import { Skeleton } from '@soopa/ui/components/ui/skeleton';
import { useIsMutating } from '@tanstack/react-query';
import { Box, Building2, Clock, PauseCircle, RefreshCw, Shield, Users } from 'lucide-react';
import type React from 'react';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { HasCapability } from '@/components/auth/HasCapability';
import { useGetTenantSubscriptions } from '@/domains/apps/api/queries';
import {
  formatIsolationMode,
  isPlatformSentinelTenant,
  PLATFORM_ADMIN_CAPABILITY,
  TENANT_STATUS,
} from '@/domains/platform/utils/platformFormatters';
import { TENANT_STATUS_MUTATION_KEY, useUpdateTenantStatus } from '@/domains/tenants/api/mutations';
import { type Tenant, useGetTenants } from '@/domains/tenants/api/queries';
import { useGetTenantUsers } from '@/domains/users/api/queries';
import { TenantStatusSwitch } from './TenantTablePrimitives';

export type TenantWorkspaceTab = 'overview' | 'users' | 'apps';

interface UnderlineIndicator {
  readonly left: number;
  readonly width: number;
  readonly ready: boolean;
}

export interface TenantWorkspaceShellProps {
  readonly tenantSlug: string;
  readonly activeTab: TenantWorkspaceTab;
  readonly onBack: () => void;
  readonly onSelectTab: (tab: TenantWorkspaceTab) => void;
  readonly children: React.ReactNode;
}

export function TenantWorkspaceShell({
  tenantSlug,
  activeTab,
  onBack,
  onSelectTab,
  children,
}: TenantWorkspaceShellProps) {
  const { data: tenants = [], isLoading, error, refetch } = useGetTenants();

  const tenant = useMemo(
    () => tenants.find((item) => item.slug === tenantSlug) ?? null,
    [tenants, tenantSlug],
  );

  if (isLoading) {
    return (
      <div className="flex flex-col gap-6 pb-12" aria-busy="true" aria-label="Loading tenant">
        <PageHeader title="Tenant" backButton={{ label: 'Back to Tenants', onClick: onBack }} />
        <div className="flex items-center gap-7 border-b border-border pb-3">
          <Skeleton className="h-5 w-20 rounded-sm" />
          <Skeleton className="h-5 w-20 rounded-sm" />
          <Skeleton className="h-5 w-24 rounded-sm" />
        </div>
        <Skeleton className="h-64 rounded-lg" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex flex-col gap-6 pb-12">
        <PageHeader title="Tenant" backButton={{ label: 'Back to Tenants', onClick: onBack }} />
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-destructive/30 bg-destructive/5 p-6 text-sm text-destructive"
        >
          <span>{error instanceof Error ? error.message : 'Failed to load tenant workspace.'}</span>
          <Button type="button" variant="outline" size="sm" onClick={() => void refetch()}>
            <RefreshCw aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Retry
          </Button>
        </div>
      </div>
    );
  }

  if (!tenant) {
    return (
      <div className="flex flex-col gap-6 pb-12">
        <PageHeader title="Tenant" backButton={{ label: 'Back to Tenants', onClick: onBack }} />
        <div className="space-y-3 rounded-lg border border-border bg-card p-8 text-center">
          <p className="text-sm font-medium text-foreground">Tenant not found</p>
          <p className="text-xs text-muted-foreground">
            No workspace matches slug <code className="font-mono">{tenantSlug}</code>.
          </p>
          <Button type="button" variant="outline" size="sm" onClick={onBack}>
            Back to Tenants
          </Button>
        </div>
      </div>
    );
  }

  return (
    <TenantWorkspaceShellInner
      tenant={tenant}
      activeTab={activeTab}
      onBack={onBack}
      onSelectTab={onSelectTab}
    >
      {children}
    </TenantWorkspaceShellInner>
  );
}

function TenantWorkspaceShellInner({
  tenant,
  activeTab,
  onBack,
  onSelectTab,
  children,
}: {
  readonly tenant: Tenant;
  readonly activeTab: TenantWorkspaceTab;
  readonly onBack: () => void;
  readonly onSelectTab: (tab: TenantWorkspaceTab) => void;
  readonly children: React.ReactNode;
}) {
  const statusMutation = useUpdateTenantStatus();
  const isStatusMutating =
    useIsMutating({
      mutationKey: TENANT_STATUS_MUTATION_KEY,
      predicate: (mutation) => {
        const vars = mutation.state.variables as { id?: string } | undefined;
        return vars?.id === tenant.id;
      },
    }) > 0;

  const { data: users = [] } = useGetTenantUsers(tenant.id);
  const { data: subscriptions = [] } = useGetTenantSubscriptions(tenant.id);

  const activeSubscriptionCount = useMemo(
    () => subscriptions.filter((sub) => sub.status === 'active').length,
    [subscriptions],
  );

  const tabListRef = useRef<HTMLDivElement | null>(null);
  const tabTriggerRefs = useRef<Record<TenantWorkspaceTab, HTMLButtonElement | null>>({
    overview: null,
    users: null,
    apps: null,
  });
  const [indicator, setIndicator] = useState<UnderlineIndicator>({
    left: 0,
    width: 0,
    ready: false,
  });

  const measureIndicator = useCallback(() => {
    const activeEl = tabTriggerRefs.current[activeTab];
    if (!activeEl) return;
    setIndicator({
      left: activeEl.offsetLeft,
      width: activeEl.offsetWidth,
      ready: true,
    });
  }, [activeTab]);

  useLayoutEffect(() => {
    measureIndicator();
  }, [measureIndicator, users.length, activeSubscriptionCount]);

  useEffect(() => {
    const listEl = tabListRef.current;
    if (!listEl || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => measureIndicator());
    observer.observe(listEl);
    return () => observer.disconnect();
  }, [measureIndicator]);

  const isActive = tenant.status === TENANT_STATUS.ACTIVE;
  const isSentinel = isPlatformSentinelTenant(tenant);

  const handleActivate = () => {
    statusMutation.mutate(
      { id: tenant.id, status: TENANT_STATUS.ACTIVE },
      {
        onSuccess: () => toast.success(`Tenant "${tenant.name}" activated`),
        onError: (err: Error) => toast.error(err.message || 'Failed to activate tenant'),
      },
    );
  };

  const summaryParts = [
    tenant.slug,
    tenant.idpRealmName ? `Realm · ${tenant.idpRealmName}` : 'Realm · Pending Sync',
    formatIsolationMode(tenant.isolationMode),
    `${users.length} ${users.length === 1 ? 'user' : 'users'}`,
    `${activeSubscriptionCount} ${activeSubscriptionCount === 1 ? 'app' : 'apps'}`,
  ];

  const tabs: readonly {
    readonly id: TenantWorkspaceTab;
    readonly label: string;
    readonly count?: number;
    readonly icon: React.ComponentType<{ className?: string; 'aria-hidden'?: boolean }>;
  }[] = [
    { id: 'overview', label: 'Overview', icon: Building2 },
    { id: 'users', label: 'Users', count: users.length, icon: Users },
    { id: 'apps', label: 'Applications', count: activeSubscriptionCount, icon: Box },
  ];

  return (
    <div className="flex flex-col gap-6 pb-12">
      <PageHeader
        title={tenant.name}
        description={summaryParts.join(' · ')}
        backButton={{ label: 'Back to Tenants', onClick: onBack }}
        actions={
          <div className="rounded-full border border-border bg-card px-3 py-1">
            <TenantStatusSwitch tenant={tenant} />
          </div>
        }
      />

      {isSentinel ? (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border border-border bg-muted/40 px-4 py-2.5 text-xs text-muted-foreground"
        >
          <Shield aria-hidden="true" className="h-4 w-4 shrink-0 text-foreground" />
          <span>
            <strong className="font-medium text-foreground">Protected platform sentinel:</strong>{' '}
            lifecycle changes (rename, deactivation, deletion) are disabled for the global control
            plane organization.
          </span>
        </div>
      ) : !isActive ? (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-4 py-2.5 text-xs text-[var(--status-warning-fg)]"
        >
          <div className="flex items-center gap-2">
            <PauseCircle aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span>
              <strong className="font-medium">Tenant inactive:</strong> user sign-in, new
              subscriptions, and runtime access are suspended until reactivated.
            </span>
          </div>
          <HasCapability capability={PLATFORM_ADMIN_CAPABILITY}>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={statusMutation.isPending || isStatusMutating}
              className="h-7 border-[var(--status-warning-border)] bg-background/80 px-2.5 text-xs text-foreground hover:bg-background"
              onClick={handleActivate}
            >
              Activate Tenant
            </Button>
          </HasCapability>
        </div>
      ) : !tenant.idpRealmName ? (
        <div
          role="status"
          className="flex items-center gap-2 rounded-lg border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-4 py-2.5 text-xs text-[var(--status-warning-fg)]"
        >
          <Clock aria-hidden="true" className="h-4 w-4 shrink-0" />
          <span>
            <strong className="font-medium">Identity realm synchronization in progress:</strong>{' '}
            Casdoor organization provisioning is completing asynchronously.
          </span>
        </div>
      ) : null}

      <nav
        ref={tabListRef}
        aria-label="Tenant sections"
        className="relative flex w-full items-center justify-start gap-7 overflow-x-auto border-b border-border"
      >
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const isTabActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              ref={(el) => {
                tabTriggerRefs.current[tab.id] = el;
              }}
              type="button"
              aria-current={isTabActive ? 'page' : undefined}
              onClick={() => onSelectTab(tab.id)}
              className={`relative flex shrink-0 items-center gap-2 px-0.5 pt-1 pb-3 text-sm font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring ${
                isTabActive ? 'text-foreground' : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              <Icon aria-hidden={true} className="h-4 w-4" />
              <span>{tab.label}</span>
              {tab.count !== undefined ? (
                <span className="font-mono text-[11px] tabular-nums text-muted-foreground">
                  {tab.count}
                </span>
              ) : null}
            </button>
          );
        })}

        <span
          aria-hidden="true"
          style={{
            transform: `translateX(${indicator.left}px)`,
            width: `${indicator.width}px`,
          }}
          className={`pointer-events-none absolute -bottom-px left-0 h-0.5 rounded-full bg-foreground transition-[transform,width] duration-200 ease-out motion-reduce:transition-none ${
            indicator.ready ? 'opacity-100' : 'opacity-0'
          }`}
        />
      </nav>

      <div>{children}</div>
    </div>
  );
}
