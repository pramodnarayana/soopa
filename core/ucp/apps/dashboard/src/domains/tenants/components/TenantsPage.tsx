import { Button } from '@soopa/ui/components/ui/button';
import { ConfirmActionDialog } from '@soopa/ui/components/ui/confirm-action-dialog';
import { DataTable, DataTableColumnHeader } from '@soopa/ui/components/ui/data-table';
import {
  DataTableFacetedFilter,
  type FacetedFilterOption,
  matchesFacet,
} from '@soopa/ui/components/ui/data-table-faceted-filter';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@soopa/ui/components/ui/dropdown-menu';
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import { useNavigate } from '@tanstack/react-router';
import type { ColumnDef } from '@tanstack/react-table';
import {
  Box,
  Building2,
  ChevronRight,
  MoreHorizontal,
  Plus,
  RefreshCw,
  Settings2,
  Trash2,
  Users,
} from 'lucide-react';
import { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { HasCapability } from '@/components/auth/HasCapability';
import {
  filterCustomerTenants,
  formatPlatformDate,
  ISOLATION_MODE,
  PLATFORM_ADMIN_CAPABILITY,
  TENANT_STATUS,
} from '@/domains/platform/utils/platformFormatters';
import { useDeleteTenant } from '@/domains/tenants/api/mutations';
import { type Tenant, useGetTenants } from '@/domains/tenants/api/queries';
import { useCapabilities } from '@/hooks/useCapabilities';
import { ProvisionTenantDialog } from './ProvisionTenantDialog';
import {
  TenantRealmCell,
  TenantStatusSwitch,
  TenantSubscriptionsCell,
} from './TenantTablePrimitives';

export function TenantsPage() {
  const navigate = useNavigate();
  const { hasCapability } = useCapabilities();
  const canManageTenants = hasCapability(PLATFORM_ADMIN_CAPABILITY);

  const { data: rawTenants = [], isLoading, isFetching, error, refetch } = useGetTenants();
  const deleteMutation = useDeleteTenant();

  const tenants = useMemo(() => filterCustomerTenants(rawTenants), [rawTenants]);

  const [isProvisionOpen, setIsProvisionOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<Set<string>>(() => new Set());
  const [isolationFilter, setIsolationFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<Tenant | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const statusOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let activeCount = 0;
    let inactiveCount = 0;
    for (const tenant of tenants) {
      if (tenant.status === TENANT_STATUS.ACTIVE) activeCount += 1;
      else inactiveCount += 1;
    }
    return [
      { value: TENANT_STATUS.ACTIVE, label: 'Active', count: activeCount },
      { value: TENANT_STATUS.INACTIVE, label: 'Inactive', count: inactiveCount },
    ];
  }, [tenants]);

  const isolationOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let pooledCount = 0;
    let dedicatedCount = 0;
    for (const tenant of tenants) {
      if (tenant.isolationMode === ISOLATION_MODE.DEDICATED_IDP_ORG) {
        dedicatedCount += 1;
      } else {
        pooledCount += 1;
      }
    }
    return [
      { value: ISOLATION_MODE.POOLED_REALM, label: 'Standard (Pooled)', count: pooledCount },
      {
        value: ISOLATION_MODE.DEDICATED_IDP_ORG,
        label: 'Enterprise (Dedicated)',
        count: dedicatedCount,
      },
    ];
  }, [tenants]);

  const filteredTenants = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return tenants.filter((tenant) => {
      if (!matchesFacet(statusFilter, tenant.status)) return false;
      const normalizedIsolation =
        tenant.isolationMode === ISOLATION_MODE.DEDICATED_IDP_ORG
          ? ISOLATION_MODE.DEDICATED_IDP_ORG
          : ISOLATION_MODE.POOLED_REALM;
      if (!matchesFacet(isolationFilter, normalizedIsolation)) return false;
      if (!query) return true;
      return (
        tenant.name.toLowerCase().includes(query) ||
        tenant.slug.toLowerCase().includes(query) ||
        tenant.id.toLowerCase().includes(query) ||
        (tenant.idpRealmName ?? '').toLowerCase().includes(query) ||
        (tenant.subscriptions ?? []).some((sub) => sub.toLowerCase().includes(query))
      );
    });
  }, [tenants, statusFilter, isolationFilter, searchQuery]);

  const hasActiveFilters =
    statusFilter.size > 0 || isolationFilter.size > 0 || searchQuery.trim().length > 0;

  const clearFilters = () => {
    setStatusFilter(new Set());
    setIsolationFilter(new Set());
    setSearchQuery('');
  };

  const columns = useMemo<readonly ColumnDef<Tenant, unknown>[]>(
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
        cell: ({ row }) => <TenantRealmCell tenant={row.original} showIsolationSubtitle />,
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
        meta: { headerClassName: 'w-36', stopRowClick: true },
        cell: ({ row }) => <TenantStatusSwitch tenant={row.original} />,
      },
      {
        id: 'createdAt',
        accessorFn: (tenant) => new Date(tenant.createdAt).getTime() || 0,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Provisioned" />,
        meta: { headerClassName: 'w-36' },
        cell: ({ row }) => (
          <span className="text-xs text-muted-foreground tabular-nums">
            {formatPlatformDate(row.original.createdAt)}
          </span>
        ),
      },
      {
        id: 'actions',
        enableSorting: false,
        header: () => <span className="sr-only">Actions</span>,
        meta: {
          headerClassName: 'w-20 text-right',
          cellClassName: 'text-right',
          stopRowClick: true,
        },
        cell: ({ row }) => {
          const tenant = row.original;
          return (
            <div className="flex items-center justify-end gap-1">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`Actions for ${tenant.name}`}
                    className="h-7 w-7 text-muted-foreground hover:text-foreground"
                  >
                    <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-48">
                  <DropdownMenuItem
                    onSelect={() =>
                      void navigate({
                        to: '/platform/tenants/$tenantSlug',
                        params: { tenantSlug: tenant.slug },
                      })
                    }
                  >
                    <Settings2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Open Workspace
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onSelect={() =>
                      void navigate({
                        to: '/platform/tenants/$tenantSlug/users',
                        params: { tenantSlug: tenant.slug },
                      })
                    }
                  >
                    <Users aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Manage Users
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onSelect={() =>
                      void navigate({
                        to: '/platform/tenants/$tenantSlug/apps',
                        params: { tenantSlug: tenant.slug },
                      })
                    }
                  >
                    <Box aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Manage Applications
                  </DropdownMenuItem>
                  {canManageTenants ? (
                    <>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        className="text-destructive focus:text-destructive"
                        disabled={deleteMutation.isPending}
                        onSelect={() => {
                          setDeleteError(null);
                          setDeleteTarget(tenant);
                        }}
                      >
                        <Trash2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                        Delete Tenant
                      </DropdownMenuItem>
                    </>
                  ) : null}
                </DropdownMenuContent>
              </DropdownMenu>
              <ChevronRight
                aria-hidden="true"
                className="h-4 w-4 text-muted-foreground/40 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-foreground"
              />
            </div>
          );
        },
      },
    ],
    [canManageTenants, navigate, deleteMutation.isPending],
  );

  const controlsDisabled = isLoading || Boolean(error);

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="Tenants"
        description="Provision and manage customer organizations, identity realms, and application subscriptions."
        actions={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              onClick={() => void refetch()}
              disabled={isFetching}
              aria-label="Refresh tenants"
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
                disabled={controlsDisabled}
                onClick={() => setIsProvisionOpen(true)}
              >
                <Plus aria-hidden="true" className="h-3.5 w-3.5" />
                Provision Tenant
              </Button>
            </HasCapability>
          </>
        }
      />

      <DataTable
        data={filteredTenants}
        columns={columns}
        getRowId={(tenant) => tenant.id}
        ariaLabel="Tenants"
        initialSorting={[{ id: 'createdAt', desc: true }]}
        filterResetKey={`${searchQuery}|${[...statusFilter].sort().join(',')}|${[...isolationFilter].sort().join(',')}`}
        isLoading={isLoading}
        errorMessage={
          error
            ? `Failed to load tenants: ${error instanceof Error ? error.message : 'Unexpected error'}`
            : null
        }
        onRetry={() => void refetch()}
        totalUnfilteredCount={tenants.length}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search tenant, slug, realm, app…"
        searchAriaLabel="Search tenants"
        filterSlot={
          <>
            <DataTableFacetedFilter
              title="Status"
              options={statusOptions}
              selectedValues={statusFilter}
              onChange={setStatusFilter}
              disabled={controlsDisabled}
            />
            <DataTableFacetedFilter
              title="Isolation"
              options={isolationOptions}
              selectedValues={isolationFilter}
              onChange={setIsolationFilter}
              disabled={controlsDisabled}
            />
          </>
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={clearFilters}
        emptyIcon={<Building2 aria-hidden="true" className="h-6 w-6" />}
        emptyTitle="No tenants provisioned"
        emptyDescription="Provision your first organization to initialize its identity realm and subscriptions."
        emptyAction={
          <HasCapability capability={PLATFORM_ADMIN_CAPABILITY}>
            <Button type="button" size="sm" onClick={() => setIsProvisionOpen(true)}>
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Provision Tenant
            </Button>
          </HasCapability>
        }
        noMatchesTitle="No matching tenants"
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

      <ConfirmActionDialog
        open={deleteTarget !== null}
        onOpenChange={(isOpen) => {
          if (!isOpen) {
            setDeleteTarget(null);
            setDeleteError(null);
          }
        }}
        title={`Delete "${deleteTarget?.name ?? ''}"?`}
        description="This permanently removes the tenant record, its subscriptions, and its workspace configuration. This action cannot be undone."
        confirmLabel="Delete Tenant"
        pendingLabel="Deleting..."
        isPending={deleteMutation.isPending}
        errorMessage={deleteError}
        onConfirm={() => {
          if (!deleteTarget) return;
          const target = deleteTarget;
          setDeleteError(null);
          deleteMutation.mutate(target.id, {
            onSuccess: () => {
              toast.success(`Tenant "${target.name}" deleted`);
              setDeleteTarget(null);
            },
            onError: (err: Error) => {
              const message = err.message || 'Failed to delete tenant.';
              setDeleteError(message);
              toast.error(message);
            },
          });
        }}
      />
    </div>
  );
}
