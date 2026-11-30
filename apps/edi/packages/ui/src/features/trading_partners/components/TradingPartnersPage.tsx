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
import { PageHeader } from '@soopa/ui/components/ui/page-header';
import type { ColumnDef } from '@tanstack/react-table';
import { ChevronRight, MoreHorizontal, Plus, Settings2, Trash2, Users } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import { useEdiEnvelopesQuery } from '../../edi_envelopes/api/ediEnvelopesApi';
import { evaluateCertificateExpiry } from '../../local_as2_profiles/types';
import { useInboundRoutesQuery } from '../../routes/api/inboundRouteHooks';
import { useOutboundRoutesQuery } from '../../routes/api/outboundRouteHooks';
import {
  useDeleteTradingPartnerMutation,
  useTradingPartnersQuery,
} from '../api/tradingPartnerHooks';
import type { TradingPartner } from '../types';
import { PartnerActiveSwitch } from './PartnerTablePrimitives';

function getPartnerCertAttention(partner: TradingPartner): 'critical' | 'warning' | null {
  let highest: 'critical' | 'warning' | null = null;
  for (const conn of partner.as2_connections) {
    if (!conn.active) continue;
    if (!conn.has_remote_signing_cert) {
      highest = highest ?? 'warning';
      continue;
    }
    const expiry = evaluateCertificateExpiry(conn.signing_cert_not_after);
    if (expiry.severity === 'critical') return 'critical';
    if (expiry.severity === 'warning' || conn.has_prev_remote_signing_cert) {
      highest = 'warning';
    }
  }
  return highest;
}

export interface TradingPartnersPageProps {
  readonly onAddPartner?: () => void;
  readonly onSelectPartner?: (partnerId: string) => void;
  readonly onAddConnection?: (partnerId: string, protocol: 'AS2' | 'SFTP') => void;
}

export function TradingPartnersPage({
  onAddPartner,
  onSelectPartner,
  onAddConnection,
}: TradingPartnersPageProps = {}) {
  const { toast } = useToast();
  const { data: partners = [], isLoading, error, refetch } = useTradingPartnersQuery();
  const { data: inboundRoutes = [] } = useInboundRoutesQuery();
  const { data: outboundRoutes = [] } = useOutboundRoutesQuery();
  const { data: ediEnvelopes = [] } = useEdiEnvelopesQuery();
  const deletePartner = useDeleteTradingPartnerMutation();

  const [searchQuery, setSearchQuery] = useState('');
  const [protocolFilter, setProtocolFilter] = useState<Set<string>>(() => new Set());
  const [statusFilter, setStatusFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<TradingPartner | null>(null);

  const routingSummaryByPartner = useMemo(() => {
    const inboundCounts = new Map<string, number>();
    for (const r of inboundRoutes) {
      if (r.trading_partner_id) {
        inboundCounts.set(r.trading_partner_id, (inboundCounts.get(r.trading_partner_id) ?? 0) + 1);
      }
    }
    const activeOutbound = new Set<string>();
    for (const r of outboundRoutes) {
      if (r.trading_partner_id && r.active) {
        activeOutbound.add(r.trading_partner_id);
      }
    }
    const headerSet = new Set<string>();
    for (const env of ediEnvelopes) {
      if (env.trading_partner_id) {
        headerSet.add(env.trading_partner_id);
      }
    }
    return { inboundCounts, activeOutbound, headerSet };
  }, [inboundRoutes, outboundRoutes, ediEnvelopes]);

  const protocolOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let as2Count = 0;
    let sftpCount = 0;
    for (const p of partners) {
      if (p.as2_connections.length > 0) as2Count += 1;
      if (p.sftp_connections.length > 0) sftpCount += 1;
    }
    return [
      { value: 'AS2', label: 'AS2', count: as2Count },
      { value: 'SFTP', label: 'SFTP', count: sftpCount },
    ];
  }, [partners]);

  const statusOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let activeCount = 0;
    let inactiveCount = 0;
    for (const p of partners) {
      if (p.status === 'ACTIVE') activeCount += 1;
      else inactiveCount += 1;
    }
    return [
      { value: 'ACTIVE', label: 'Active', count: activeCount },
      { value: 'INACTIVE', label: 'Inactive', count: inactiveCount },
    ];
  }, [partners]);

  const filteredPartners = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return partners.filter((p) => {
      if (protocolFilter.size > 0) {
        const hasAs2 = protocolFilter.has('AS2') && p.as2_connections.length > 0;
        const hasSftp = protocolFilter.has('SFTP') && p.sftp_connections.length > 0;
        if (!hasAs2 && !hasSftp) return false;
      }
      if (!matchesFacet(statusFilter, p.status)) return false;
      if (!q) return true;
      return (
        p.name.toLowerCase().includes(q) ||
        (p.contact_name ?? '').toLowerCase().includes(q) ||
        (p.contact_email ?? '').toLowerCase().includes(q) ||
        p.as2_connections.some((c) => c.remote_as2_id.toLowerCase().includes(q)) ||
        p.sftp_connections.some((c) => c.host.toLowerCase().includes(q))
      );
    });
  }, [partners, protocolFilter, statusFilter, searchQuery]);

  const hasActiveFilters =
    protocolFilter.size > 0 || statusFilter.size > 0 || searchQuery.trim().length > 0;

  const clearFilters = () => {
    setProtocolFilter(new Set());
    setStatusFilter(new Set());
    setSearchQuery('');
  };

  const columns = useMemo<readonly ColumnDef<TradingPartner, unknown>[]>(
    () => [
      {
        id: 'name',
        accessorFn: (p) => p.name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Trading Partner" />,
        cell: ({ row }) => {
          const partner = row.original;
          return (
            <div className="min-w-0">
              <p className="truncate font-medium text-foreground" title={partner.name}>
                {partner.name}
              </p>
              {partner.contact_email || partner.contact_name ? (
                <p
                  className="truncate text-xs text-muted-foreground"
                  title={partner.contact_email ?? partner.contact_name ?? undefined}
                >
                  {partner.contact_email ?? partner.contact_name}
                </p>
              ) : null}
            </div>
          );
        },
      },
      {
        id: 'connections',
        accessorFn: (p) => p.as2_connections.length + p.sftp_connections.length,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Connections" />,
        cell: ({ row }) => {
          const partner = row.original;
          const totalConns = partner.as2_connections.length + partner.sftp_connections.length;
          const certAttention = getPartnerCertAttention(partner);

          if (totalConns === 0) {
            if (!onAddConnection) {
              return <span className="text-xs text-muted-foreground">—</span>;
            }
            return (
              <div className="flex items-center gap-1.5">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-7 px-2.5 text-xs font-normal text-muted-foreground hover:text-foreground"
                  onClick={() => onAddConnection(partner.id, 'AS2')}
                >
                  <Plus aria-hidden="true" className="mr-1 h-3 w-3" />
                  AS2
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-7 px-2.5 text-xs font-normal text-muted-foreground hover:text-foreground"
                  onClick={() => onAddConnection(partner.id, 'SFTP')}
                >
                  <Plus aria-hidden="true" className="mr-1 h-3 w-3" />
                  SFTP
                </Button>
              </div>
            );
          }

          return (
            <div className="flex flex-wrap items-center gap-1.5">
              {partner.as2_connections.map((c) => (
                <Badge
                  key={c.id}
                  variant="outline"
                  className={`gap-1.5 font-mono text-[11px] font-normal ${
                    c.active
                      ? 'border-border bg-background text-foreground'
                      : 'border-border/60 text-muted-foreground'
                  }`}
                >
                  AS2 · {c.environment}
                </Badge>
              ))}
              {partner.sftp_connections.map((c) => (
                <Badge
                  key={c.id}
                  variant="outline"
                  className={`gap-1.5 font-mono text-[11px] font-normal ${
                    c.active
                      ? 'border-border bg-background text-foreground'
                      : 'border-border/60 text-muted-foreground'
                  }`}
                >
                  SFTP · {c.environment}
                </Badge>
              ))}
              {certAttention ? (
                <span
                  title={
                    certAttention === 'critical'
                      ? 'Partner certificate expired or expiring within 7 days'
                      : 'Partner certificate missing, expiring soon, or in rollover'
                  }
                  className={`inline-block h-2 w-2 rounded-full ${
                    certAttention === 'critical'
                      ? 'bg-[var(--status-critical-fg)]'
                      : 'bg-[var(--status-warning-fg)]'
                  }`}
                />
              ) : null}
            </div>
          );
        },
      },
      {
        id: 'routing',
        accessorFn: (p) => routingSummaryByPartner.inboundCounts.get(p.id) ?? 0,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Routing" />,
        cell: ({ row }) => {
          const partner = row.original;
          const inboundCount = routingSummaryByPartner.inboundCounts.get(partner.id) ?? 0;
          const hasOutboundRoute = routingSummaryByPartner.activeOutbound.has(partner.id);
          const hasEdiEnvelope = routingSummaryByPartner.headerSet.has(partner.id);

          if (inboundCount === 0 && !hasOutboundRoute && !hasEdiEnvelope) {
            return <span className="text-xs text-muted-foreground">Not configured</span>;
          }
          return (
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground tabular-nums">
              <span>{inboundCount} Inbound</span>
              <span aria-hidden="true" className="text-border">
                ·
              </span>
              <span className={hasOutboundRoute ? 'text-foreground' : undefined}>
                {hasOutboundRoute ? 'Outbound' : 'No outbound'}
              </span>
              {hasEdiEnvelope ? (
                <>
                  <span aria-hidden="true" className="text-border">
                    ·
                  </span>
                  <span className="text-foreground">Envelope</span>
                </>
              ) : null}
            </div>
          );
        },
      },
      {
        id: 'status',
        accessorFn: (p) => (p.status === 'ACTIVE' ? 0 : 1),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Status" />,
        meta: { headerClassName: 'w-36', stopRowClick: true },
        cell: ({ row }) => <PartnerActiveSwitch partner={row.original} />,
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
          const partner = row.original;
          return (
            <div className="flex items-center justify-end gap-1">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`Actions for ${partner.name}`}
                    className="h-7 w-7 text-muted-foreground hover:text-foreground"
                  >
                    <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="w-44">
                  {onSelectPartner ? (
                    <DropdownMenuItem onSelect={() => onSelectPartner(partner.id)}>
                      <Settings2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                      Open Workspace
                    </DropdownMenuItem>
                  ) : null}
                  {onAddConnection ? (
                    <>
                      <DropdownMenuItem onSelect={() => onAddConnection(partner.id, 'AS2')}>
                        <Plus aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                        Add AS2 Connection
                      </DropdownMenuItem>
                      <DropdownMenuItem onSelect={() => onAddConnection(partner.id, 'SFTP')}>
                        <Plus aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                        Add SFTP Connection
                      </DropdownMenuItem>
                    </>
                  ) : null}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    className="text-destructive focus:text-destructive"
                    disabled={deletePartner.isPending}
                    onSelect={() => setDeleteTarget(partner)}
                  >
                    <Trash2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Delete Partner
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              {onSelectPartner ? (
                <ChevronRight
                  aria-hidden="true"
                  className="h-4 w-4 text-muted-foreground/40 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-foreground"
                />
              ) : null}
            </div>
          );
        },
      },
    ],
    [routingSummaryByPartner, onAddConnection, onSelectPartner, deletePartner.isPending],
  );

  const controlsDisabled = isLoading || Boolean(error);

  return (
    <div className="flex flex-col gap-5 pb-10">
      <PageHeader
        title="Trading Partners"
        actions={
          onAddPartner ? (
            <Button type="button" size="sm" disabled={controlsDisabled} onClick={onAddPartner}>
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Add Trading Partner
            </Button>
          ) : null
        }
      />

      <DataTable
        data={filteredPartners}
        columns={columns}
        getRowId={(p) => p.id}
        ariaLabel="Trading partners"
        filterResetKey={`${searchQuery}|${[...protocolFilter].sort().join(',')}|${[...statusFilter].sort().join(',')}`}
        isLoading={isLoading}
        errorMessage={error ? `Failed to load trading partners: ${error.message}` : null}
        onRetry={() => void refetch()}
        totalUnfilteredCount={partners.length}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search partner, AS2 ID, host…"
        searchAriaLabel="Search trading partners"
        filterSlot={
          <>
            <DataTableFacetedFilter
              title="Protocol"
              options={protocolOptions}
              selectedValues={protocolFilter}
              onChange={setProtocolFilter}
              disabled={controlsDisabled}
            />
            <DataTableFacetedFilter
              title="Status"
              options={statusOptions}
              selectedValues={statusFilter}
              onChange={setStatusFilter}
              disabled={controlsDisabled}
            />
          </>
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={clearFilters}
        emptyIcon={<Users aria-hidden="true" className="h-6 w-6" />}
        emptyTitle="No trading partners"
        emptyAction={
          onAddPartner ? (
            <Button type="button" size="sm" onClick={onAddPartner}>
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Add Trading Partner
            </Button>
          ) : null
        }
        noMatchesTitle="No matching trading partners"
        onRowClick={onSelectPartner ? (partner) => onSelectPartner(partner.id) : undefined}
        getRowClassName={(partner) => (partner.status !== 'ACTIVE' ? 'opacity-75' : undefined)}
      />

      <ConfirmActionDialog
        open={deleteTarget !== null}
        onOpenChange={(isOpen) => {
          if (!isOpen) setDeleteTarget(null);
        }}
        title={`Delete "${deleteTarget?.name ?? ''}"?`}
        description="Remove connections, accounts, routes, and envelopes first."
        confirmLabel="Delete"
        isPending={deletePartner.isPending}
        onConfirm={() => {
          if (!deleteTarget) return;
          const target = deleteTarget;
          deletePartner.mutate(target.id, {
            onSuccess: () => {
              toast({ title: `Deleted "${target.name}"`, variant: 'success' });
              setDeleteTarget(null);
            },
            onError: (err) => {
              toast({
                title: 'Delete failed',
                description: err.message,
                variant: 'destructive',
              });
            },
          });
        }}
      />
    </div>
  );
}
