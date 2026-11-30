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
import { ArrowUpRight, Edit3, MoreHorizontal, Plus, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import { useEdiEnvelopesQuery } from '../../edi_envelopes/api/ediEnvelopesApi';
import type { EdiEnvelopeItem } from '../../edi_envelopes/types';
import { usePartnerAccountsQuery } from '../../partner_accounts/api/partnerAccountsApi';
import type { PartnerAccountItem } from '../../partner_accounts/types';
import {
  useDeleteOutboundRouteMutation,
  useOutboundRoutesQuery,
  useUpdateOutboundRouteMutation,
} from '../../routes/api/outboundRouteHooks';
import type { OutboundRouteItem } from '../../routes/types';
import { normalizeTxType } from '../../routes/utils/routeRules';
import { useTradingPartnersQuery } from '../api/tradingPartnerHooks';

const SHARED_ACCOUNT_KEY = '__SHARED__';

export interface OutboundPanelProps {
  readonly partnerId: string;
  readonly onAddConnection: (protocol: 'AS2' | 'SFTP') => void;
  readonly onAddOutboundRoute?: () => void;
  readonly onEditOutboundRoute?: (routeId: string) => void;
}

function OutboundRouteStatusSwitch({ route }: { readonly route: OutboundRouteItem }) {
  const { toast } = useToast();
  const updateOutbound = useUpdateOutboundRouteMutation();

  return (
    <StatusSwitchCell
      checked={route.active}
      disabled={updateOutbound.isPending}
      label={`Toggle status for ${route.name}`}
      onToggle={(nextActive) => {
        updateOutbound.mutate(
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

export function OutboundPanel({
  partnerId,
  onAddConnection,
  onAddOutboundRoute,
  onEditOutboundRoute,
}: OutboundPanelProps) {
  const { toast } = useToast();
  const partnersQuery = useTradingPartnersQuery();
  const routesQuery = useOutboundRoutesQuery();
  const envelopesQuery = useEdiEnvelopesQuery(partnerId);
  const accountsQuery = usePartnerAccountsQuery(partnerId);
  const deleteOutbound = useDeleteOutboundRouteMutation();

  const [searchQuery, setSearchQuery] = useState('');
  const [accountFilter, setAccountFilter] = useState<Set<string>>(() => new Set());
  const [docTypeFilter, setDocTypeFilter] = useState<Set<string>>(() => new Set());
  const [statusFilter, setStatusFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<OutboundRouteItem | null>(null);

  const partner = useMemo(
    () => (partnersQuery.data ?? []).find((p) => p.id === partnerId) ?? null,
    [partnersQuery.data, partnerId],
  );

  const partnerAccounts = useMemo(() => accountsQuery.data ?? [], [accountsQuery.data]);
  const accountById = useMemo(() => {
    const map = new Map<string, PartnerAccountItem>();
    for (const acct of partnerAccounts) {
      map.set(acct.id, acct);
    }
    return map;
  }, [partnerAccounts]);

  const envelopeById = useMemo(() => {
    const map = new Map<string, EdiEnvelopeItem>();
    for (const env of envelopesQuery.data ?? []) {
      map.set(env.id, env);
    }
    return map;
  }, [envelopesQuery.data]);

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
      opts.push({ value: SHARED_ACCOUNT_KEY, label: 'All accounts (Shared)', count: sharedCount });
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
      const env = r.edi_envelope_id ? envelopeById.get(r.edi_envelope_id) : null;
      return (
        r.name.toLowerCase().includes(q) ||
        (r.transaction_type ?? '*').toLowerCase().includes(q) ||
        r.destination_name.toLowerCase().includes(q) ||
        (acct?.name.toLowerCase().includes(q) ?? false) ||
        (acct?.account_id.toLowerCase().includes(q) ?? false) ||
        (env?.name.toLowerCase().includes(q) ?? false)
      );
    });
  }, [
    accountById,
    accountFilter,
    docTypeFilter,
    envelopeById,
    partnerRoutes,
    searchQuery,
    statusFilter,
  ]);

  const hasActiveFilters =
    accountFilter.size > 0 ||
    docTypeFilter.size > 0 ||
    statusFilter.size > 0 ||
    searchQuery.trim().length > 0;

  const hasConnections =
    (partner?.as2_connections.length ?? 0) + (partner?.sftp_connections.length ?? 0) > 0;

  const columns = useMemo<readonly ColumnDef<OutboundRouteItem, unknown>[]>(
    () => [
      {
        id: 'name',
        accessorFn: (r) => r.name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Route" />,
        cell: ({ row }) => <span className="font-medium text-foreground">{row.original.name}</span>,
      },
      {
        id: 'account',
        accessorFn: (r) =>
          (r.partner_account_id ? accountById.get(r.partner_account_id)?.name : 'All accounts') ??
          '',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Account" />,
        cell: ({ row }) => {
          const linkedAccount = row.original.partner_account_id
            ? accountById.get(row.original.partner_account_id)
            : null;
          if (!linkedAccount) {
            return <span className="text-xs text-muted-foreground">All accounts</span>;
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
        id: 'envelope',
        accessorFn: (r) =>
          (r.edi_envelope_id ? envelopeById.get(r.edi_envelope_id)?.name : '') ?? '',
        header: ({ column }) => <DataTableColumnHeader column={column} label="Envelope" />,
        cell: ({ row }) => {
          const linkedEnvelope = row.original.edi_envelope_id
            ? envelopeById.get(row.original.edi_envelope_id)
            : null;
          if (!linkedEnvelope) {
            return <span className="text-xs text-muted-foreground">—</span>;
          }
          return (
            <div className="space-y-0.5">
              <div className="text-xs font-medium text-foreground">{linkedEnvelope.name}</div>
              <div className="font-mono text-[11px] text-muted-foreground">
                {linkedEnvelope.interchange_sender_id} → {linkedEnvelope.interchange_receiver_id}
              </div>
            </div>
          );
        },
      },
      {
        id: 'connection',
        accessorFn: (r) => r.destination_name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Connection" />,
        cell: ({ row }) => {
          const route = row.original;
          return (
            <div className="space-y-0.5">
              <div className="text-xs font-medium text-foreground">{route.destination_name}</div>
              <div className="font-mono text-[11px] text-muted-foreground">
                {route.destination_type}
              </div>
            </div>
          );
        },
      },
      {
        id: 'status',
        accessorFn: (r) => (r.active ? 0 : 1),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        meta: { headerClassName: 'w-36', stopRowClick: true },
        cell: ({ row }) => <OutboundRouteStatusSwitch route={row.original} />,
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
                {onEditOutboundRoute ? (
                  <DropdownMenuItem onSelect={() => onEditOutboundRoute(route.route_id)}>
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
    [accountById, envelopeById, onEditOutboundRoute],
  );

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-foreground">
          Outbound Routes
          <span className="ml-2 font-mono text-xs tabular-nums text-muted-foreground">
            {partnerRoutes.length}
          </span>
        </h2>

        {hasConnections && onAddOutboundRoute ? (
          <Button type="button" size="sm" onClick={onAddOutboundRoute}>
            <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Add Outbound Route
          </Button>
        ) : null}
      </div>

      <DataTable
        data={visibleRoutes}
        columns={columns}
        getRowId={(r) => r.route_id}
        ariaLabel="Outbound routes"
        filterResetKey={`${searchQuery}|${[...accountFilter].sort().join(',')}|${[...docTypeFilter].sort().join(',')}|${[...statusFilter].sort().join(',')}`}
        isLoading={routesQuery.isLoading}
        errorMessage={
          routesQuery.isError
            ? routesQuery.error instanceof Error
              ? routesQuery.error.message
              : 'Failed to load outbound routes'
            : null
        }
        onRetry={() => void routesQuery.refetch()}
        totalUnfilteredCount={partnerRoutes.length}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search route, envelope, connection…"
        searchAriaLabel="Search outbound routes"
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
        emptyIcon={<ArrowUpRight aria-hidden="true" className="h-5 w-5" />}
        emptyTitle="No outbound routes"
        emptyAction={
          hasConnections ? (
            onAddOutboundRoute ? (
              <Button type="button" size="sm" onClick={onAddOutboundRoute}>
                <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
                Add Outbound Route
              </Button>
            ) : null
          ) : (
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => onAddConnection('AS2')}
              >
                <Plus aria-hidden="true" className="mr-1 h-3.5 w-3.5" />
                AS2 Connection
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => onAddConnection('SFTP')}
              >
                <Plus aria-hidden="true" className="mr-1 h-3.5 w-3.5" />
                SFTP Connection
              </Button>
            </div>
          )
        }
        noMatchesTitle="No matching outbound routes"
        onRowClick={onEditOutboundRoute ? (r) => onEditOutboundRoute(r.route_id) : undefined}
        getRowClassName={(r) => (!r.active ? 'opacity-75' : undefined)}
      />

      <ConfirmActionDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title={`Delete "${deleteTarget?.name ?? ''}"?`}
        description="Outbound documents matching this route will fail delivery."
        confirmLabel="Delete"
        isPending={deleteOutbound.isPending}
        onConfirm={() => {
          if (!deleteTarget) return;
          const target = deleteTarget;
          deleteOutbound.mutate(target.route_id, {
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
