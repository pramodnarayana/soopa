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
import { AlertTriangle, ArrowDownLeft, Edit3, MoreHorizontal, Plus, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import { usePartnerAccountsQuery } from '../../partner_accounts/api/partnerAccountsApi';
import type { PartnerAccountItem } from '../../partner_accounts/types';
import {
  useDeleteInboundRouteMutation,
  useInboundRoutesQuery,
  useUpdateInboundRouteMutation,
} from '../../routes/api/inboundRouteHooks';
import {
  describeContentMatchRule,
  formatFunctionalAckShortLabel,
  type InboundRouteItem,
  ProcessingMode,
} from '../../routes/types';
import {
  classifyInboundRouteScope,
  findConflictingInboundRouteIds,
  normalizeTxType,
} from '../../routes/utils/routeRules';
import { useTradingPartnersQuery } from '../api/tradingPartnerHooks';

const SHARED_ACCOUNT_KEY = '__SHARED__';

export interface InboundPanelProps {
  readonly partnerId: string;
  readonly onAddInboundRoute?: () => void;
  readonly onEditInboundRoute?: (routeId: string) => void;
}

function InboundRouteStatusSwitch({ route }: { readonly route: InboundRouteItem }) {
  const { toast } = useToast();
  const updateInbound = useUpdateInboundRouteMutation();

  return (
    <StatusSwitchCell
      checked={route.active}
      disabled={updateInbound.isPending}
      label={`Toggle status for ${route.name}`}
      onToggle={(nextActive) => {
        updateInbound.mutate(
          { routeId: route.route_id, payload: { active: nextActive } },
          {
            onSuccess: () => {
              toast({
                title: nextActive ? `${route.name} activated` : `${route.name} deactivated`,
                variant: 'success',
              });
            },
            onError: (err) => {
              toast({
                title: 'Update failed',
                description: err instanceof Error ? err.message : String(err),
                variant: 'destructive',
              });
            },
          },
        );
      }}
    />
  );
}

export function InboundPanel({
  partnerId,
  onAddInboundRoute,
  onEditInboundRoute,
}: InboundPanelProps) {
  const { toast } = useToast();
  const routesQuery = useInboundRoutesQuery();
  const accountsQuery = usePartnerAccountsQuery(partnerId);
  const partnersQuery = useTradingPartnersQuery();
  const deleteInbound = useDeleteInboundRouteMutation();

  const [searchQuery, setSearchQuery] = useState('');
  const [accountFilter, setAccountFilter] = useState<Set<string>>(() => new Set());
  const [docTypeFilter, setDocTypeFilter] = useState<Set<string>>(() => new Set());
  const [statusFilter, setStatusFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<InboundRouteItem | null>(null);

  const partnerAccounts = useMemo(() => accountsQuery.data ?? [], [accountsQuery.data]);
  const partnerAckMode = useMemo(
    () => partnersQuery.data?.find((p) => p.id === partnerId)?.functional_ack_mode ?? 'NONE',
    [partnersQuery.data, partnerId],
  );
  const accountById = useMemo(() => {
    const map = new Map<string, PartnerAccountItem>();
    for (const acct of partnerAccounts) {
      map.set(acct.id, acct);
    }
    return map;
  }, [partnerAccounts]);

  const partnerRoutes = useMemo(
    () => (routesQuery.data ?? []).filter((r) => r.trading_partner_id === partnerId),
    [routesQuery.data, partnerId],
  );

  const accountOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    const counts = new Map<string, number>();
    let sharedCount = 0;
    for (const r of partnerRoutes) {
      if (r.partner_account_id) {
        counts.set(r.partner_account_id, (counts.get(r.partner_account_id) ?? 0) + 1);
      } else {
        sharedCount += 1;
      }
    }
    const opts: FacetedFilterOption[] = [];
    if (sharedCount > 0) {
      opts.push({
        value: SHARED_ACCOUNT_KEY,
        label: 'Unassigned / Partner-level',
        count: sharedCount,
      });
    }
    for (const acct of partnerAccounts) {
      opts.push({
        value: acct.id,
        label: acct.name,
        sublabel: acct.account_id,
        count: counts.get(acct.id) ?? 0,
      });
    }
    return opts;
  }, [partnerAccounts, partnerRoutes]);

  const docTypeOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    const counts = new Map<string, number>();
    for (const r of partnerRoutes) {
      const code = normalizeTxType(r.transaction_type);
      counts.set(code, (counts.get(code) ?? 0) + 1);
    }
    return [...counts.entries()]
      .sort(([a], [b]) => (a === '*' ? 1 : b === '*' ? -1 : a.localeCompare(b)))
      .map(([code, count]) => ({
        value: code,
        label: code === '*' ? 'All Documents (*)' : code,
        count,
      }));
  }, [partnerRoutes]);

  const statusOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let activeCount = 0;
    let inactiveCount = 0;
    for (const r of partnerRoutes) {
      if (r.active) activeCount += 1;
      else inactiveCount += 1;
    }
    return [
      { value: 'ACTIVE', label: 'Active', count: activeCount },
      { value: 'INACTIVE', label: 'Inactive', count: inactiveCount },
    ];
  }, [partnerRoutes]);

  const visibleRoutes = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return partnerRoutes.filter((r) => {
      const acctKey = r.partner_account_id ?? SHARED_ACCOUNT_KEY;
      if (!matchesFacet(accountFilter, acctKey)) return false;
      if (!matchesFacet(docTypeFilter, normalizeTxType(r.transaction_type))) return false;
      if (!matchesFacet(statusFilter, r.active ? 'ACTIVE' : 'INACTIVE')) return false;
      if (!q) return true;
      const acct = r.partner_account_id ? accountById.get(r.partner_account_id) : null;
      const ruleText = r.content_match_rule ? describeContentMatchRule(r.content_match_rule) : '';
      return (
        r.name.toLowerCase().includes(q) ||
        (r.transaction_type ?? '*').toLowerCase().includes(q) ||
        (r.isa_sender_id ?? '').toLowerCase().includes(q) ||
        (r.isa_receiver_id ?? '').toLowerCase().includes(q) ||
        (r.gs_sender_id ?? '').toLowerCase().includes(q) ||
        (r.gs_receiver_id ?? '').toLowerCase().includes(q) ||
        r.destination_name.toLowerCase().includes(q) ||
        (acct?.name.toLowerCase().includes(q) ?? false) ||
        (acct?.account_id.toLowerCase().includes(q) ?? false) ||
        ruleText.toLowerCase().includes(q)
      );
    });
  }, [accountById, accountFilter, docTypeFilter, partnerRoutes, searchQuery, statusFilter]);

  const hasActiveFilters =
    accountFilter.size > 0 ||
    docTypeFilter.size > 0 ||
    statusFilter.size > 0 ||
    searchQuery.trim().length > 0;

  const conflictingIds = useMemo(
    () => findConflictingInboundRouteIds(routesQuery.data ?? []),
    [routesQuery.data],
  );

  const columns = useMemo<readonly ColumnDef<InboundRouteItem, unknown>[]>(
    () => [
      {
        id: 'priority',
        accessorFn: (r) => classifyInboundRouteScope(r).tier,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Priority" />,
        meta: { headerClassName: 'w-24' },
        cell: ({ row }) => {
          const scope = classifyInboundRouteScope(row.original);
          const isFallback = scope.tier >= 7;
          return (
            <Badge
              variant="outline"
              title={scope.description}
              className={`font-mono text-[11px] font-normal tabular-nums ${
                isFallback
                  ? 'border-border/70 text-muted-foreground'
                  : 'border-border bg-muted/40 text-foreground'
              }`}
            >
              T{scope.tier}
            </Badge>
          );
        },
      },
      {
        id: 'name',
        accessorFn: (r) => r.name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Route" />,
        cell: ({ row }) => {
          const route = row.original;
          const hasConflict = conflictingIds.has(route.route_id);
          return (
            <div className="flex items-center gap-2">
              <span className="font-medium text-foreground">{route.name}</span>
              {hasConflict ? (
                <Badge
                  variant="outline"
                  title="Another active route shares identical matching criteria and will trigger AMBIGUOUS routing"
                  className="gap-1 border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] text-[10px] font-medium text-[var(--status-warning-fg)]"
                >
                  <AlertTriangle aria-hidden="true" className="h-3 w-3" />
                  Conflict
                </Badge>
              ) : null}
            </div>
          );
        },
      },
      {
        id: 'account',
        accessorFn: (r) =>
          (r.partner_account_id
            ? accountById.get(r.partner_account_id)?.name
            : r.processing_mode === ProcessingMode.PASSTHROUGH
              ? 'Partner-level'
              : 'Unassigned') ?? '',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Account" />,
        cell: ({ row }) => {
          const linkedAccount = row.original.partner_account_id
            ? accountById.get(row.original.partner_account_id)
            : null;
          if (!linkedAccount) {
            return (
              <span className="text-xs text-muted-foreground">
                {row.original.processing_mode === ProcessingMode.PASSTHROUGH
                  ? 'Partner-level'
                  : 'Unassigned'}
              </span>
            );
          }
          return (
            <div className="space-y-0.5">
              <div className="text-xs font-medium text-foreground">{linkedAccount.name}</div>
              <div className="font-mono text-[11px] text-muted-foreground">
                {linkedAccount.account_id}
              </div>
            </div>
          );
        },
      },
      {
        id: 'doc',
        accessorFn: (r) => normalizeTxType(r.transaction_type),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Doc" />,
        meta: { headerClassName: 'w-20' },
        cell: ({ row }) => (
          <Badge variant="outline" className="font-mono text-[11px] font-normal">
            {row.original.transaction_type || '*'}
          </Badge>
        ),
      },
      {
        id: 'match_rule',
        enableSorting: false,
        header: 'Match Rule',
        meta: { cellClassName: 'max-w-sm' },
        cell: ({ row }) => {
          const route = row.original;
          const hasIsa = Boolean(route.isa_sender_id && route.isa_receiver_id);
          const hasGs = Boolean(route.gs_sender_id || route.gs_receiver_id);
          const contentSummary = route.content_match_rule
            ? describeContentMatchRule(route.content_match_rule)
            : null;
          const isaText = hasIsa ? `ISA ${route.isa_sender_id} → ${route.isa_receiver_id}` : null;
          const gsText = hasGs
            ? `GS ${route.gs_sender_id || '*'} → ${route.gs_receiver_id || '*'}`
            : null;

          return (
            <div className="space-y-1 font-mono text-xs">
              {isaText || gsText ? (
                <div
                  className="truncate text-foreground"
                  title={[isaText, gsText].filter(Boolean).join(' · ')}
                >
                  {isaText}
                  {isaText && gsText ? <span className="text-muted-foreground"> · </span> : null}
                  {gsText ? <span className="text-muted-foreground">{gsText}</span> : null}
                </div>
              ) : (
                <div className="text-muted-foreground">Any headers</div>
              )}
              {contentSummary ? (
                <div title={contentSummary} className="truncate text-[11px] text-muted-foreground">
                  {contentSummary}
                </div>
              ) : null}
            </div>
          );
        },
      },
      {
        id: 'destination',
        accessorFn: (r) => r.destination_name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Destination" />,
        cell: ({ row }) => {
          const route = row.original;
          return (
            <div className="space-y-0.5">
              <div className="text-xs font-medium text-foreground">{route.destination_name}</div>
              <div className="text-[11px] text-muted-foreground">
                {route.processing_mode === ProcessingMode.PASSTHROUGH
                  ? `Passthrough · ${route.destination_type}`
                  : 'Transform · JSON'}
              </div>
            </div>
          );
        },
      },
      {
        id: 'functional_ack',
        accessorFn: (r) => r.functional_ack_mode ?? `INHERIT:${partnerAckMode}`,
        header: ({ column }) => <DataTableColumnHeader column={column} label="997 ACK" />,
        meta: { headerClassName: 'w-40' },
        cell: ({ row }) => {
          const override = row.original.functional_ack_mode;
          if (override != null) {
            const label = formatFunctionalAckShortLabel(override);
            return (
              <Badge
                variant="outline"
                title={`Route override: ${label} (overrides partner default)`}
                className="text-[11px] font-normal"
              >
                Override · {label}
              </Badge>
            );
          }
          const inheritedLabel = formatFunctionalAckShortLabel(partnerAckMode);
          return (
            <Badge
              variant="outline"
              title={`Inherits Trading Partner default: ${inheritedLabel}`}
              className="border-border/70 text-[11px] font-normal text-muted-foreground"
            >
              Inherit · {inheritedLabel}
            </Badge>
          );
        },
      },
      {
        id: 'status',
        accessorFn: (r) => (r.active ? 0 : 1),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        meta: { headerClassName: 'w-36', stopRowClick: true },
        cell: ({ row }) => <InboundRouteStatusSwitch route={row.original} />,
      },
      {
        id: 'actions',
        enableSorting: false,
        header: () => <span className="sr-only">Actions</span>,
        meta: {
          headerClassName: 'w-12 text-right',
          cellClassName: 'text-right',
          stopRowClick: true,
        },
        cell: ({ row }) => {
          const route = row.original;
          return (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Actions for ${route.name}`}
                  className="h-7 w-7 text-muted-foreground hover:text-foreground"
                >
                  <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-36">
                {onEditInboundRoute ? (
                  <DropdownMenuItem onSelect={() => onEditInboundRoute(route.route_id)}>
                    <Edit3 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Edit
                  </DropdownMenuItem>
                ) : null}
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  className="text-destructive focus:text-destructive"
                  onSelect={() => setDeleteTarget(route)}
                >
                  <Trash2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                  Delete
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          );
        },
      },
    ],
    [accountById, conflictingIds, onEditInboundRoute, partnerAckMode],
  );

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-foreground">
          Inbound Routes
          <span className="ml-2 font-mono text-xs tabular-nums text-muted-foreground">
            {partnerRoutes.length}
          </span>
        </h2>

        {onAddInboundRoute ? (
          <Button type="button" size="sm" onClick={onAddInboundRoute}>
            <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Add Inbound Route
          </Button>
        ) : null}
      </div>

      <DataTable
        data={visibleRoutes}
        columns={columns}
        getRowId={(r) => r.route_id}
        ariaLabel="Inbound routes"
        filterResetKey={`${searchQuery}|${[...accountFilter].sort().join(',')}|${[...docTypeFilter].sort().join(',')}|${[...statusFilter].sort().join(',')}`}
        initialSorting={[{ id: 'priority', desc: false }]}
        isLoading={routesQuery.isLoading}
        errorMessage={
          routesQuery.isError
            ? routesQuery.error instanceof Error
              ? routesQuery.error.message
              : 'Failed to load inbound routes'
            : null
        }
        onRetry={() => void routesQuery.refetch()}
        totalUnfilteredCount={partnerRoutes.length}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search route, ISA, rule, destination…"
        searchAriaLabel="Search inbound routes"
        filterSlot={
          partnerRoutes.length > 0 ? (
            <>
              {accountOptions.length > 0 ? (
                <DataTableFacetedFilter
                  title="Account"
                  options={accountOptions}
                  selectedValues={accountFilter}
                  onChange={setAccountFilter}
                />
              ) : null}
              {docTypeOptions.length > 1 ? (
                <DataTableFacetedFilter
                  title="Doc Type"
                  options={docTypeOptions}
                  selectedValues={docTypeFilter}
                  onChange={setDocTypeFilter}
                />
              ) : null}
              <DataTableFacetedFilter
                title="Status"
                options={statusOptions}
                selectedValues={statusFilter}
                onChange={setStatusFilter}
              />
            </>
          ) : null
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={() => {
          setSearchQuery('');
          setAccountFilter(new Set());
          setDocTypeFilter(new Set());
          setStatusFilter(new Set());
        }}
        emptyIcon={<ArrowDownLeft aria-hidden="true" className="h-5 w-5" />}
        emptyTitle="No inbound routes"
        emptyAction={
          onAddInboundRoute ? (
            <Button type="button" size="sm" onClick={onAddInboundRoute}>
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Add Inbound Route
            </Button>
          ) : null
        }
        noMatchesTitle="No matching inbound routes"
        onRowClick={onEditInboundRoute ? (r) => onEditInboundRoute(r.route_id) : undefined}
        getRowClassName={(r) => (!r.active ? 'opacity-75' : undefined)}
      />

      <ConfirmActionDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title={`Delete "${deleteTarget?.name ?? ''}"?`}
        description="Matching inbound documents will stop routing."
        confirmLabel="Delete"
        isPending={deleteInbound.isPending}
        onConfirm={() => {
          if (!deleteTarget) return;
          const target = deleteTarget;
          deleteInbound.mutate(target.route_id, {
            onSuccess: () => {
              toast({ title: `Deleted "${target.name}"`, variant: 'success' });
              setDeleteTarget(null);
            },
            onError: (err) => {
              toast({
                title: 'Delete failed',
                description: err instanceof Error ? err.message : String(err),
                variant: 'destructive',
              });
            },
          });
        }}
      />
    </div>
  );
}
