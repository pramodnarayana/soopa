import { useClipboardCopy } from '@soopa/ui';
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
import { Building2, Check, Copy, Edit3, MoreHorizontal, Plus, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import { useEdiEnvelopesQuery } from '../../edi_envelopes/api/ediEnvelopesApi';
import type { EdiEnvelopeItem } from '../../edi_envelopes/types';
import {
  useDeletePartnerAccountMutation,
  usePartnerAccountsQuery,
  useUpdatePartnerAccountMutation,
} from '../../partner_accounts/api/partnerAccountsApi';
import type { PartnerAccountItem, PartnerAccountStatus } from '../../partner_accounts/types';
import { useInboundRoutesQuery } from '../../routes/api/inboundRouteHooks';
import { useOutboundRoutesQuery } from '../../routes/api/outboundRouteHooks';
import {
  describeContentMatchRule,
  type InboundRouteItem,
  type OutboundRouteItem,
} from '../../routes/types';
import { useTradingPartnersQuery } from '../api/tradingPartnerHooks';

export interface PartnerAccountsPanelProps {
  readonly partnerId: string;
  readonly onAddAccount?: () => void;
  readonly onEditAccount?: (accountId: string) => void;
  readonly onAddInboundRoute?: () => void;
  readonly onEditInboundRoute?: (routeId: string) => void;
  readonly onAddOutboundRoute?: () => void;
  readonly onEditOutboundRoute?: (routeId: string) => void;
}

function summarizeInbound(route: InboundRouteItem): string {
  const doc = route.transaction_type || '*';
  if (route.content_match_rule) {
    return `${doc} · ${describeContentMatchRule(route.content_match_rule)}`;
  }
  if (route.isa_sender_id && route.isa_receiver_id) {
    return `${doc} · ${route.isa_sender_id} → ${route.isa_receiver_id}`;
  }
  return `${doc} → ${route.destination_name}`;
}

function summarizeOutbound(
  route: OutboundRouteItem,
  envelopes: Map<string, EdiEnvelopeItem>,
  shared: boolean,
): string {
  const doc = route.transaction_type || '*';
  const env = route.edi_envelope_id ? envelopes.get(route.edi_envelope_id) : null;
  const prefix = shared ? `Shared (${doc})` : doc;
  return env ? `${prefix} · ${env.name}` : `${prefix} · ${route.destination_name}`;
}

function CopyAccountIdButton({ value }: { readonly value: string }) {
  const { toast } = useToast();
  const { copied, copyText } = useClipboardCopy(1_500);

  const handleCopy = async () => {
    const ok = await copyText(value);
    toast(
      ok
        ? { title: 'Copied', variant: 'success' }
        : { title: 'Copy failed', variant: 'destructive' },
    );
  };

  return (
    <button
      type="button"
      aria-label={`Copy ${value}`}
      onClick={() => void handleCopy()}
      className="text-muted-foreground hover:text-foreground"
    >
      {copied ? (
        <Check aria-hidden="true" className="h-3 w-3 text-[var(--status-healthy-fg)]" />
      ) : (
        <Copy aria-hidden="true" className="h-3 w-3" />
      )}
    </button>
  );
}

function PartnerAccountStatusSwitch({ account }: { readonly account: PartnerAccountItem }) {
  const { toast } = useToast();
  const updateAccount = useUpdatePartnerAccountMutation();

  return (
    <StatusSwitchCell
      checked={account.status === 'ACTIVE'}
      disabled={updateAccount.isPending}
      label={`Toggle status for ${account.name}`}
      onToggle={(nextActive) => {
        const nextStatus: PartnerAccountStatus = nextActive ? 'ACTIVE' : 'INACTIVE';
        updateAccount.mutate(
          { partnerAccountId: account.id, payload: { status: nextStatus } },
          {
            onSuccess: () => {
              toast({
                title: nextActive ? `${account.name} activated` : `${account.name} deactivated`,
                variant: 'success',
              });
            },
            onError: (err) => {
              toast({
                title: 'Status update failed',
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

export function PartnerAccountsPanel({
  partnerId,
  onAddAccount,
  onEditAccount,
  onAddInboundRoute,
  onEditInboundRoute,
  onAddOutboundRoute,
  onEditOutboundRoute,
}: PartnerAccountsPanelProps) {
  const { toast } = useToast();
  const partnersQuery = useTradingPartnersQuery();
  const accountsQuery = usePartnerAccountsQuery(partnerId);
  const inboundQuery = useInboundRoutesQuery();
  const outboundQuery = useOutboundRoutesQuery();
  const envelopesQuery = useEdiEnvelopesQuery(partnerId);

  const deleteAccount = useDeletePartnerAccountMutation();

  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<PartnerAccountItem | null>(null);

  const partner = useMemo(
    () => (partnersQuery.data ?? []).find((p) => p.id === partnerId) ?? null,
    [partnersQuery.data, partnerId],
  );
  const accounts = useMemo(() => accountsQuery.data ?? [], [accountsQuery.data]);

  const partnerInbound = useMemo(
    () => (inboundQuery.data ?? []).filter((r) => r.trading_partner_id === partnerId),
    [inboundQuery.data, partnerId],
  );
  const partnerOutbound = useMemo(
    () => (outboundQuery.data ?? []).filter((r) => r.trading_partner_id === partnerId),
    [outboundQuery.data, partnerId],
  );
  const envelopeById = useMemo(() => {
    const map = new Map<string, EdiEnvelopeItem>();
    for (const env of envelopesQuery.data ?? []) {
      map.set(env.id, env);
    }
    return map;
  }, [envelopesQuery.data]);

  const { inboundByAccountId, sharedInbound } = useMemo(() => {
    const byAcct = new Map<string, InboundRouteItem[]>();
    const shared: InboundRouteItem[] = [];
    for (const r of partnerInbound) {
      if (r.partner_account_id) {
        const list = byAcct.get(r.partner_account_id) ?? [];
        list.push(r);
        byAcct.set(r.partner_account_id, list);
      } else {
        shared.push(r);
      }
    }
    return { inboundByAccountId: byAcct, sharedInbound: shared };
  }, [partnerInbound]);

  const { outboundByAccountId, sharedOutbound } = useMemo(() => {
    const byAcct = new Map<string, OutboundRouteItem[]>();
    const shared: OutboundRouteItem[] = [];
    for (const r of partnerOutbound) {
      if (r.partner_account_id) {
        const list = byAcct.get(r.partner_account_id) ?? [];
        list.push(r);
        byAcct.set(r.partner_account_id, list);
      } else {
        shared.push(r);
      }
    }
    return { outboundByAccountId: byAcct, sharedOutbound: shared };
  }, [partnerOutbound]);

  const totalConnections =
    (partner?.as2_connections.length ?? 0) + (partner?.sftp_connections.length ?? 0);

  const statusOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let activeCount = 0;
    let inactiveCount = 0;
    for (const acct of accounts) {
      if (acct.status === 'ACTIVE') activeCount += 1;
      else inactiveCount += 1;
    }
    return [
      { value: 'ACTIVE', label: 'Active', count: activeCount },
      { value: 'INACTIVE', label: 'Inactive', count: inactiveCount },
    ];
  }, [accounts]);

  const filteredAccounts = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return accounts.filter((acct) => {
      if (!matchesFacet(statusFilter, acct.status)) return false;
      if (!q) return true;
      return acct.name.toLowerCase().includes(q) || acct.account_id.toLowerCase().includes(q);
    });
  }, [accounts, searchQuery, statusFilter]);

  const hasActiveFilters = statusFilter.size > 0 || searchQuery.trim().length > 0;

  const columns = useMemo<readonly ColumnDef<PartnerAccountItem, unknown>[]>(
    () => [
      {
        id: 'name',
        accessorFn: (acct) => acct.name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Account" />,
        cell: ({ row }) => <span className="font-medium text-foreground">{row.original.name}</span>,
      },
      {
        id: 'account_id',
        accessorFn: (acct) => acct.account_id.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Account ID" />,
        meta: { stopRowClick: true },
        cell: ({ row }) => {
          const account = row.original;
          return (
            <div className="inline-flex items-center gap-1.5 font-mono text-xs text-foreground">
              <span>{account.account_id}</span>
              <CopyAccountIdButton value={account.account_id} />
            </div>
          );
        },
      },
      {
        id: 'inbound',
        enableSorting: false,
        header: 'Inbound',
        meta: { cellClassName: 'max-w-xs', stopRowClick: true },
        cell: ({ row }) => {
          const account = row.original;
          const acctInbound = inboundByAccountId.get(account.id) ?? [];
          const effectiveInbound = acctInbound.length > 0 ? acctInbound : sharedInbound;
          const primaryIn = effectiveInbound[0] ?? null;

          if (primaryIn) {
            const summary = summarizeInbound(primaryIn);
            return (
              <button
                type="button"
                title={summary}
                onClick={() => onEditInboundRoute?.(primaryIn.route_id)}
                className="flex max-w-full items-center gap-1.5 text-left font-mono text-xs text-foreground hover:underline"
              >
                <span className="truncate">{summary}</span>
                {effectiveInbound.length > 1 ? (
                  <span className="shrink-0 text-muted-foreground">
                    +{effectiveInbound.length - 1}
                  </span>
                ) : null}
              </button>
            );
          }
          if (onAddInboundRoute) {
            return (
              <button
                type="button"
                onClick={onAddInboundRoute}
                className="text-xs text-muted-foreground hover:text-foreground hover:underline"
              >
                + Add
              </button>
            );
          }
          return <span className="text-xs text-muted-foreground">—</span>;
        },
      },
      {
        id: 'outbound',
        enableSorting: false,
        header: 'Outbound',
        meta: { cellClassName: 'max-w-xs', stopRowClick: true },
        cell: ({ row }) => {
          const account = row.original;
          const acctOutbound = outboundByAccountId.get(account.id) ?? [];
          const effectiveOutbound = acctOutbound.length > 0 ? acctOutbound : sharedOutbound;
          const usingSharedOutbound = acctOutbound.length === 0 && sharedOutbound.length > 0;
          const primaryOut = effectiveOutbound[0] ?? null;

          if (primaryOut) {
            const summary = summarizeOutbound(primaryOut, envelopeById, usingSharedOutbound);
            return (
              <button
                type="button"
                title={summary}
                onClick={() => onEditOutboundRoute?.(primaryOut.route_id)}
                className="flex max-w-full items-center gap-1.5 text-left font-mono text-xs text-foreground hover:underline"
              >
                <span className="truncate">{summary}</span>
                {effectiveOutbound.length > 1 ? (
                  <span className="shrink-0 text-muted-foreground">
                    +{effectiveOutbound.length - 1}
                  </span>
                ) : null}
              </button>
            );
          }
          if (onAddOutboundRoute && totalConnections > 0) {
            return (
              <button
                type="button"
                onClick={onAddOutboundRoute}
                className="text-xs text-muted-foreground hover:text-foreground hover:underline"
              >
                + Add
              </button>
            );
          }
          return <span className="text-xs text-muted-foreground">—</span>;
        },
      },
      {
        id: 'status',
        accessorFn: (acct) => (acct.status === 'ACTIVE' ? 0 : 1),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        meta: { headerClassName: 'w-36', stopRowClick: true },
        cell: ({ row }) => <PartnerAccountStatusSwitch account={row.original} />,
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
          const account = row.original;
          return (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Actions for ${account.name}`}
                  className="h-7 w-7 text-muted-foreground hover:text-foreground"
                >
                  <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-36">
                {onEditAccount ? (
                  <DropdownMenuItem onSelect={() => onEditAccount(account.id)}>
                    <Edit3 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Edit
                  </DropdownMenuItem>
                ) : null}
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  className="text-destructive focus:text-destructive"
                  onSelect={() => setDeleteTarget(account)}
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
    [
      envelopeById,
      inboundByAccountId,
      onAddInboundRoute,
      onAddOutboundRoute,
      onEditAccount,
      onEditInboundRoute,
      onEditOutboundRoute,
      outboundByAccountId,
      sharedInbound,
      sharedOutbound,
      totalConnections,
    ],
  );

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-foreground">
          Accounts
          <span className="ml-2 font-mono text-xs tabular-nums text-muted-foreground">
            {accounts.length}
          </span>
        </h2>

        {onAddAccount ? (
          <Button type="button" size="sm" onClick={onAddAccount}>
            <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Add Account
          </Button>
        ) : null}
      </div>

      <DataTable
        data={filteredAccounts}
        columns={columns}
        getRowId={(acct) => acct.id}
        ariaLabel="Partner accounts"
        filterResetKey={`${searchQuery}|${[...statusFilter].sort().join(',')}`}
        isLoading={accountsQuery.isLoading}
        errorMessage={
          accountsQuery.isError
            ? accountsQuery.error instanceof Error
              ? accountsQuery.error.message
              : 'Failed to load accounts'
            : null
        }
        onRetry={() => void accountsQuery.refetch()}
        totalUnfilteredCount={accounts.length}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search account name or ID…"
        searchAriaLabel="Search partner accounts"
        filterSlot={
          accounts.length > 0 ? (
            <DataTableFacetedFilter
              title="Status"
              options={statusOptions}
              selectedValues={statusFilter}
              onChange={setStatusFilter}
            />
          ) : null
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={() => {
          setSearchQuery('');
          setStatusFilter(new Set());
        }}
        emptyIcon={<Building2 aria-hidden="true" className="h-5 w-5" />}
        emptyTitle="No accounts"
        emptyAction={
          onAddAccount ? (
            <Button type="button" size="sm" onClick={onAddAccount}>
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Add Account
            </Button>
          ) : null
        }
        noMatchesTitle="No matching accounts"
        onRowClick={onEditAccount ? (acct) => onEditAccount(acct.id) : undefined}
        getRowClassName={(acct) => (acct.status !== 'ACTIVE' ? 'opacity-75' : undefined)}
      />

      <ConfirmActionDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title={`Delete "${deleteTarget?.name ?? ''}"?`}
        description="Unlink from inbound and outbound routes before deleting."
        confirmLabel="Delete"
        isPending={deleteAccount.isPending}
        onConfirm={() => {
          if (!deleteTarget) return;
          const target = deleteTarget;
          deleteAccount.mutate(target.id, {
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
