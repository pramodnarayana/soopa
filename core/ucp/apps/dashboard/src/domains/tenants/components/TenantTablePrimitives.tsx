import { Badge } from '@soopa/ui/components/ui/badge';
import { CopyableCodeCell } from '@soopa/ui/components/ui/copyable-code-cell';
import { StatusSwitchCell } from '@soopa/ui/components/ui/status-switch-cell';
import { useIsMutating } from '@tanstack/react-query';
import { Clock } from 'lucide-react';
import { toast } from 'sonner';
import {
  formatIsolationMode,
  isPlatformSentinelTenant,
  PLATFORM_ADMIN_CAPABILITY,
  TENANT_STATUS,
} from '@/domains/platform/utils/platformFormatters';
import { TENANT_STATUS_MUTATION_KEY, useUpdateTenantStatus } from '@/domains/tenants/api/mutations';
import type { Tenant } from '@/domains/tenants/api/queries';
import { useCapabilities } from '@/hooks/useCapabilities';

export function TenantStatusDot({ status }: { readonly status: Tenant['status'] }) {
  const isActive = status === TENANT_STATUS.ACTIVE;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs">
      <span
        aria-hidden="true"
        className={`h-2 w-2 rounded-full ${
          isActive ? 'bg-[var(--status-healthy-fg)]' : 'bg-muted-foreground/50'
        }`}
      />
      <span className={isActive ? 'text-foreground' : 'text-muted-foreground'}>
        {isActive ? 'Active' : 'Inactive'}
      </span>
    </span>
  );
}

export function TenantRealmCell({
  tenant,
  showIsolationSubtitle = false,
}: {
  readonly tenant: Tenant;
  readonly showIsolationSubtitle?: boolean;
}) {
  return (
    <div className="min-w-0 space-y-1">
      {tenant.idpRealmName ? (
        <CopyableCodeCell value={tenant.idpRealmName} label="Identity realm" />
      ) : (
        <Badge
          variant="outline"
          className="gap-1 border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[11px] font-medium text-[var(--status-warning-fg)]"
        >
          <Clock aria-hidden="true" className="h-3 w-3" />
          Pending Sync
        </Badge>
      )}
      {showIsolationSubtitle ? (
        <p className="text-[11px] text-muted-foreground">
          {formatIsolationMode(tenant.isolationMode)}
        </p>
      ) : null}
    </div>
  );
}

export function TenantSubscriptionsCell({
  subscriptions,
  emptyLabel = 'None',
}: {
  readonly subscriptions: readonly string[] | undefined;
  readonly emptyLabel?: string;
}) {
  const subs = subscriptions ?? [];
  if (subs.length === 0) {
    return <span className="text-xs text-muted-foreground">{emptyLabel}</span>;
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {subs.map((slug) => (
        <Badge
          key={slug}
          variant="outline"
          className="border-border bg-background font-mono text-[11px] font-normal uppercase text-foreground"
        >
          {slug}
        </Badge>
      ))}
    </div>
  );
}

export function TenantStatusSwitch({
  tenant,
  disabled = false,
}: {
  readonly tenant: Tenant;
  readonly disabled?: boolean;
}) {
  const { hasCapability } = useCapabilities();
  const statusMutation = useUpdateTenantStatus();
  const isMutatingThisTenant =
    useIsMutating({
      mutationKey: TENANT_STATUS_MUTATION_KEY,
      predicate: (mutation) => {
        const vars = mutation.state.variables as { id?: string } | undefined;
        return vars?.id === tenant.id;
      },
    }) > 0;

  const canManage = hasCapability(PLATFORM_ADMIN_CAPABILITY);
  const isProtected = isPlatformSentinelTenant(tenant);
  const isActive = tenant.status === TENANT_STATUS.ACTIVE;

  if (!canManage || isProtected) {
    return <TenantStatusDot status={tenant.status} />;
  }

  return (
    <StatusSwitchCell
      checked={isActive}
      disabled={disabled || statusMutation.isPending || isMutatingThisTenant}
      label={`${isActive ? 'Deactivate' : 'Activate'} ${tenant.name}`}
      onToggle={(nextActive) => {
        statusMutation.mutate(
          {
            id: tenant.id,
            status: nextActive ? TENANT_STATUS.ACTIVE : TENANT_STATUS.INACTIVE,
          },
          {
            onSuccess: () => {
              toast.success(`Tenant "${tenant.name}" ${nextActive ? 'activated' : 'deactivated'}`);
            },
            onError: (err: Error) => {
              toast.error(err.message || `Failed to update status for "${tenant.name}"`);
            },
          },
        );
      }}
    />
  );
}
