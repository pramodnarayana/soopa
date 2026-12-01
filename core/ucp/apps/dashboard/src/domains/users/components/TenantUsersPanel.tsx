import { Badge } from '@soopa/ui/components/ui/badge';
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
import { StatusSwitchCell } from '@soopa/ui/components/ui/status-switch-cell';
import type { ColumnDef } from '@tanstack/react-table';
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Eye,
  MoreHorizontal,
  Pencil,
  Trash2,
  UserPlus,
  Users,
} from 'lucide-react';
import { useCallback, useId, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { HasCapability } from '@/components/auth/HasCapability';
import {
  filterRolesForTenantScope,
  formatPlatformDate,
  formatUserState,
  getUserInitials,
  USER_STATE,
  USERS_WRITE_CAPABILITY,
} from '@/domains/platform/utils/platformFormatters';
import { useGetRoles } from '@/domains/roles/api/queries';
import { useDeleteTenantUser, useToggleTenantUserStatus } from '@/domains/users/api/mutations';
import { type TenantUser, useGetTenantUsers } from '@/domains/users/api/queries';
import { useAuthUser } from '@/hooks/useAuthUser';
import { useCapabilities } from '@/hooks/useCapabilities';
import { CreateUserDialog } from './CreateUserDialog';
import { UserDetailPanel } from './user-detail-panel';

function UserStatusSwitch({
  tenantId,
  user,
  canWrite,
  isSelf,
}: {
  readonly tenantId: string;
  readonly user: TenantUser;
  readonly canWrite: boolean;
  readonly isSelf: boolean;
}) {
  const toggleStatusMutation = useToggleTenantUserStatus();
  const state = formatUserState(user.state);

  if (!canWrite || !state.isKnown || isSelf) {
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
        <span
          aria-hidden="true"
          className={`h-2 w-2 rounded-full ${
            state.isActive
              ? 'bg-[var(--status-healthy-fg)]'
              : state.isKnown
                ? 'bg-muted-foreground/50'
                : 'bg-[var(--status-warning-fg)]'
          }`}
        />
        <span className={state.isActive ? 'text-foreground' : undefined}>{state.label}</span>
      </span>
    );
  }

  return (
    <StatusSwitchCell
      checked={state.isActive}
      disabled={toggleStatusMutation.isPending}
      label={`${state.isActive ? 'Deactivate' : 'Activate'} ${user.email}`}
      onToggle={(nextActive) => {
        toggleStatusMutation.mutate(
          {
            tenantId,
            userId: user.id,
            action: nextActive ? 'activate' : 'deactivate',
          },
          {
            onSuccess: () => {
              toast.success(`${user.email} ${nextActive ? 'activated' : 'deactivated'}`);
            },
            onError: (err: Error) => {
              toast.error(err.message || `Failed to update status for ${user.email}`);
            },
          },
        );
      }}
    />
  );
}

export interface TenantUsersPanelProps {
  readonly tenantId: string;
  readonly realmName?: string | null;
  readonly subjectLabel?: string;
  readonly showSectionHeader?: boolean;
  readonly createDialogOpen?: boolean;
  readonly onCreateDialogOpenChange?: (open: boolean) => void;
}

export function TenantUsersPanel({
  tenantId,
  realmName,
  subjectLabel = 'user',
  showSectionHeader = true,
  createDialogOpen,
  onCreateDialogOpenChange,
}: TenantUsersPanelProps) {
  const sectionHeadingId = useId();
  const { hasCapability } = useCapabilities();
  const { data: authUser } = useAuthUser();
  const canWriteUsers = hasCapability(USERS_WRITE_CAPABILITY);
  const isRealmReady = Boolean(realmName);

  const { data: users = [], isLoading, error, refetch } = useGetTenantUsers(tenantId);
  const {
    data: allRoles = [],
    isLoading: rolesLoading,
    error: rolesError,
    refetch: refetchRoles,
  } = useGetRoles();

  const scopedRoles = useMemo(
    () => filterRolesForTenantScope(allRoles, tenantId),
    [allRoles, tenantId],
  );

  const deleteMutation = useDeleteTenantUser();

  const [internalCreateOpen, setInternalCreateOpen] = useState(false);
  const isCreateOpen = createDialogOpen ?? internalCreateOpen;
  const setCreateOpen = onCreateDialogOpenChange ?? setInternalCreateOpen;

  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<Set<string>>(() => new Set());
  const [roleFilter, setRoleFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<TenantUser | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const currentSubject = authUser?.subject;
  const currentEmail = authUser?.email?.toLowerCase();

  const isCurrentUser = useCallback(
    (user: TenantUser) =>
      Boolean(
        (currentSubject && user.id === currentSubject) ||
          (currentEmail && user.email.toLowerCase() === currentEmail),
      ),
    [currentSubject, currentEmail],
  );

  const roleNameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const role of allRoles) {
      map.set(role.id, role.name);
    }
    return map;
  }, [allRoles]);

  const resolveRoleLabel = useCallback(
    (roleIdOrName: string | undefined) => {
      if (!roleIdOrName || roleIdOrName === 'Unknown') return null;
      return roleNameById.get(roleIdOrName) ?? roleIdOrName;
    },
    [roleNameById],
  );

  const statusOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let activeCount = 0;
    let inactiveCount = 0;
    for (const user of users) {
      if (user.state === USER_STATE.ACTIVE) activeCount += 1;
      else inactiveCount += 1;
    }
    return [
      { value: USER_STATE.ACTIVE, label: 'Active', count: activeCount },
      { value: USER_STATE.INACTIVE, label: 'Inactive', count: inactiveCount },
    ];
  }, [users]);

  const roleOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    const counts = new Map<string, number>();
    for (const user of users) {
      const label = resolveRoleLabel(user.role) ?? 'Missing Role';
      counts.set(label, (counts.get(label) ?? 0) + 1);
    }
    return [...counts.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([label, count]) => ({ value: label, label, count }));
  }, [users, resolveRoleLabel]);

  const filteredUsers = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return users.filter((user) => {
      if (!matchesFacet(statusFilter, user.state)) return false;
      const roleLabel = resolveRoleLabel(user.role) ?? 'Missing Role';
      if (!matchesFacet(roleFilter, roleLabel)) return false;
      if (!query) return true;
      return (
        user.email.toLowerCase().includes(query) ||
        (user.displayName ?? '').toLowerCase().includes(query) ||
        (user.firstName ?? '').toLowerCase().includes(query) ||
        (user.lastName ?? '').toLowerCase().includes(query) ||
        user.id.toLowerCase().includes(query) ||
        roleLabel.toLowerCase().includes(query)
      );
    });
  }, [users, statusFilter, roleFilter, searchQuery, resolveRoleLabel]);

  const hasActiveFilters =
    statusFilter.size > 0 || roleFilter.size > 0 || searchQuery.trim().length > 0;

  const clearFilters = () => {
    setStatusFilter(new Set());
    setRoleFilter(new Set());
    setSearchQuery('');
  };

  const titleSubject = subjectLabel.charAt(0).toUpperCase() + subjectLabel.slice(1);
  const pluralSubject = `${subjectLabel}s`;

  const columns = useMemo<readonly ColumnDef<TenantUser, unknown>[]>(
    () => [
      {
        id: 'expand',
        enableSorting: false,
        header: () => <span className="sr-only">Expand</span>,
        meta: { headerClassName: 'w-9', cellClassName: 'w-9' },
        cell: ({ row }) => {
          const isExpanded = row.getIsExpanded();
          return (
            <div className="flex items-center justify-center text-muted-foreground">
              {isExpanded ? (
                <ChevronDown aria-hidden="true" className="h-4 w-4 text-foreground" />
              ) : (
                <ChevronRight
                  aria-hidden="true"
                  className="h-4 w-4 transition-transform group-hover:text-foreground"
                />
              )}
            </div>
          );
        },
      },
      {
        id: 'user',
        accessorFn: (user) => (user.displayName || user.email).toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label={titleSubject} />,
        cell: ({ row }) => {
          const user = row.original;
          const state = formatUserState(user.state);
          const initials = getUserInitials(user.displayName, user.email);
          const isSelf = isCurrentUser(user);
          return (
            <div className="flex min-w-0 items-center gap-3">
              <div
                aria-hidden="true"
                className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full border text-xs font-semibold ${
                  state.isActive
                    ? 'border-primary/20 bg-primary/10 text-primary'
                    : 'border-border bg-muted text-muted-foreground'
                }`}
              >
                {initials}
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <p
                    className="truncate text-sm font-medium text-foreground"
                    title={user.displayName || user.email}
                  >
                    {user.displayName || user.email}
                  </p>
                  {isSelf ? (
                    <Badge
                      variant="outline"
                      className="shrink-0 px-1.5 py-0 text-[10px] font-medium text-muted-foreground"
                    >
                      You
                    </Badge>
                  ) : null}
                </div>
                {user.displayName ? (
                  <p className="truncate text-xs text-muted-foreground" title={user.email}>
                    {user.email}
                  </p>
                ) : null}
              </div>
            </div>
          );
        },
      },
      {
        id: 'role',
        accessorFn: (user) => resolveRoleLabel(user.role) ?? 'Missing Role',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Role" />,
        cell: ({ row }) => {
          const label = resolveRoleLabel(row.original.role);
          if (!label) {
            return (
              <Badge
                variant="outline"
                className="gap-1 border-destructive/30 bg-destructive/10 text-[11px] font-medium text-destructive"
              >
                <AlertCircle aria-hidden="true" className="h-3 w-3" />
                Missing Role
              </Badge>
            );
          }
          return (
            <Badge
              variant="outline"
              className="border-border bg-background text-xs font-normal text-foreground"
            >
              {label}
            </Badge>
          );
        },
      },
      {
        id: 'status',
        accessorFn: (user) => (user.state === USER_STATE.ACTIVE ? 0 : 1),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        meta: { headerClassName: 'w-36', stopRowClick: true },
        cell: ({ row }) => (
          <UserStatusSwitch
            tenantId={tenantId}
            user={row.original}
            canWrite={canWriteUsers}
            isSelf={isCurrentUser(row.original)}
          />
        ),
      },
      {
        id: 'createdAt',
        accessorFn: (user) => (user.createdAt ? new Date(user.createdAt).getTime() || 0 : 0),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Added" />,
        meta: { headerClassName: 'w-32' },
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
          headerClassName: 'w-14 text-right',
          cellClassName: 'text-right',
          stopRowClick: true,
        },
        cell: ({ row }) => {
          const user = row.original;
          const isSelf = isCurrentUser(user);
          return (
            <div className="flex items-center justify-end">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`Actions for ${user.email}`}
                    className="h-7 w-7 text-muted-foreground hover:text-foreground"
                  >
                    <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-44">
                  <DropdownMenuItem onSelect={() => row.toggleExpanded()}>
                    {canWriteUsers ? (
                      <Pencil aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    ) : (
                      <Eye aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    )}
                    {row.getIsExpanded()
                      ? 'Close Details'
                      : canWriteUsers
                        ? 'Edit Details'
                        : 'View Details'}
                  </DropdownMenuItem>
                  {canWriteUsers && !isSelf ? (
                    <>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem
                        className="text-destructive focus:text-destructive"
                        disabled={deleteMutation.isPending}
                        onSelect={() => {
                          setDeleteError(null);
                          setDeleteTarget(user);
                        }}
                      >
                        <Trash2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                        Delete {titleSubject}
                      </DropdownMenuItem>
                    </>
                  ) : null}
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          );
        },
      },
    ],
    [
      tenantId,
      titleSubject,
      resolveRoleLabel,
      canWriteUsers,
      isCurrentUser,
      deleteMutation.isPending,
    ],
  );

  const controlsDisabled = isLoading || Boolean(error);

  return (
    <section
      aria-labelledby={showSectionHeader ? sectionHeadingId : undefined}
      className="space-y-4"
    >
      {showSectionHeader ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2
              id={sectionHeadingId}
              className="text-sm font-semibold tracking-tight text-foreground"
            >
              Directory ({users.length})
            </h2>
            <p className="mt-0.5 text-xs text-muted-foreground">
              Click any row to inspect user metadata or update profile and role assignments.
            </p>
          </div>
          <HasCapability capability={USERS_WRITE_CAPABILITY}>
            <Button
              type="button"
              size="sm"
              className="h-8 gap-1.5 text-xs"
              disabled={controlsDisabled || !isRealmReady}
              title={
                !isRealmReady ? 'Wait for identity realm sync before creating users' : undefined
              }
              onClick={() => setCreateOpen(true)}
            >
              <UserPlus aria-hidden="true" className="h-3.5 w-3.5" />
              Create {titleSubject}
            </Button>
          </HasCapability>
        </div>
      ) : null}

      <DataTable
        data={filteredUsers}
        columns={columns}
        getRowId={(user) => user.id}
        ariaLabel={`${titleSubject} directory`}
        filterResetKey={`${searchQuery}|${[...statusFilter].sort().join(',')}|${[...roleFilter].sort().join(',')}`}
        isLoading={isLoading}
        errorMessage={
          error
            ? `Failed to load ${pluralSubject}: ${error instanceof Error ? error.message : 'Unexpected error'}`
            : null
        }
        onRetry={() => void refetch()}
        totalUnfilteredCount={users.length}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder={`Search ${pluralSubject} by name, email, role…`}
        searchAriaLabel={`Search ${pluralSubject}`}
        filterSlot={
          <>
            <DataTableFacetedFilter
              title="Status"
              options={statusOptions}
              selectedValues={statusFilter}
              onChange={setStatusFilter}
              disabled={controlsDisabled}
            />
            {roleOptions.length > 0 ? (
              <DataTableFacetedFilter
                title="Role"
                options={roleOptions}
                selectedValues={roleFilter}
                onChange={setRoleFilter}
                disabled={controlsDisabled}
              />
            ) : null}
          </>
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={clearFilters}
        emptyIcon={<Users aria-hidden="true" className="h-6 w-6" />}
        emptyTitle={`No ${pluralSubject} yet`}
        emptyDescription={
          isRealmReady
            ? `Create the first ${subjectLabel} account to grant workspace access.`
            : 'Identity realm synchronization is in progress. Once synced, you can create accounts here.'
        }
        emptyAction={
          <HasCapability capability={USERS_WRITE_CAPABILITY}>
            <Button
              type="button"
              size="sm"
              disabled={!isRealmReady}
              onClick={() => setCreateOpen(true)}
            >
              <UserPlus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Create {titleSubject}
            </Button>
          </HasCapability>
        }
        noMatchesTitle={`No matching ${pluralSubject}`}
        getRowClassName={(user) => (user.state !== USER_STATE.ACTIVE ? 'opacity-75' : undefined)}
        renderExpandedRow={(row) => (
          <UserDetailPanel
            user={row.original}
            tenantId={tenantId}
            roles={scopedRoles}
            allRoles={allRoles}
            readOnly={!canWriteUsers}
          />
        )}
      />

      <CreateUserDialog
        open={isCreateOpen}
        onOpenChange={setCreateOpen}
        tenantId={tenantId}
        roles={scopedRoles}
        rolesLoading={rolesLoading}
        rolesError={rolesError instanceof Error ? rolesError : null}
        onRetryRoles={() => void refetchRoles()}
        realmName={realmName}
        subjectLabel={subjectLabel}
      />

      <ConfirmActionDialog
        open={deleteTarget !== null}
        onOpenChange={(isOpen) => {
          if (!isOpen) {
            setDeleteTarget(null);
            setDeleteError(null);
          }
        }}
        title={`Delete ${deleteTarget?.email ?? subjectLabel}?`}
        description="This permanently removes the user account and revokes all active sessions and role assignments. This action cannot be undone."
        confirmLabel={`Delete ${titleSubject}`}
        pendingLabel="Deleting..."
        isPending={deleteMutation.isPending}
        errorMessage={deleteError}
        onConfirm={() => {
          if (!deleteTarget) return;
          const target = deleteTarget;
          setDeleteError(null);
          deleteMutation.mutate(
            { tenantId, userId: target.id },
            {
              onSuccess: () => {
                toast.success(`${titleSubject} "${target.email}" deleted`);
                setDeleteTarget(null);
              },
              onError: (err: Error) => {
                const message = err.message || `Failed to delete ${subjectLabel}.`;
                setDeleteError(message);
                toast.error(message);
              },
            },
          );
        }}
      />
    </section>
  );
}
