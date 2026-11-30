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
import type { ColumnDef } from '@tanstack/react-table';
import { Edit3, FileCode2, MoreHorizontal, Plus, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useToast } from '../../../hooks/use-toast';
import { useOutboundRoutesQuery } from '../../routes/api/outboundRouteHooks';
import { useDeleteEdiEnvelopeMutation, useEdiEnvelopesQuery } from '../api/ediEnvelopesApi';
import type { EdiEnvelopeItem } from '../types';

export interface EnvelopesPanelProps {
  readonly partnerId: string;
  readonly onAddEnvelope?: () => void;
  readonly onEditEnvelope?: (envelopeId: string) => void;
}

export function EnvelopesPanel({ partnerId, onAddEnvelope, onEditEnvelope }: EnvelopesPanelProps) {
  const { toast } = useToast();
  const {
    data: envelopes = [],
    isLoading,
    isError,
    error,
    refetch,
  } = useEdiEnvelopesQuery(partnerId);
  const { data: allOutbound = [] } = useOutboundRoutesQuery();
  const deleteEnvelope = useDeleteEdiEnvelopeMutation();

  const [searchQuery, setSearchQuery] = useState('');
  const [standardFilter, setStandardFilter] = useState<Set<string>>(() => new Set());
  const [usageFilter, setUsageFilter] = useState<Set<string>>(() => new Set());
  const [deleteTarget, setDeleteTarget] = useState<EdiEnvelopeItem | null>(null);

  const routeCountByEnvelope = useMemo(() => {
    const counts = new Map<string, number>();
    for (const r of allOutbound) {
      if (r.trading_partner_id === partnerId && r.edi_envelope_id) {
        counts.set(r.edi_envelope_id, (counts.get(r.edi_envelope_id) ?? 0) + 1);
      }
    }
    return counts;
  }, [allOutbound, partnerId]);

  const standardOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let x12Count = 0;
    let edifactCount = 0;
    for (const env of envelopes) {
      if (env.standard === 'X12') x12Count += 1;
      else edifactCount += 1;
    }
    return [
      { value: 'X12', label: 'X12', count: x12Count },
      { value: 'EDIFACT', label: 'EDIFACT', count: edifactCount },
    ];
  }, [envelopes]);

  const usageOptions = useMemo<readonly FacetedFilterOption[]>(() => {
    let prodCount = 0;
    let testCount = 0;
    for (const env of envelopes) {
      if (env.usage_indicator === 'T') testCount += 1;
      else prodCount += 1;
    }
    return [
      { value: 'P', label: 'Prod (P)', count: prodCount },
      { value: 'T', label: 'Test (T)', count: testCount },
    ];
  }, [envelopes]);

  const filteredEnvelopes = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return envelopes.filter((env) => {
      if (!matchesFacet(standardFilter, env.standard)) return false;
      if (!matchesFacet(usageFilter, env.usage_indicator === 'T' ? 'T' : 'P')) return false;
      if (!q) return true;
      return (
        env.name.toLowerCase().includes(q) ||
        env.standard.toLowerCase().includes(q) ||
        env.version.toLowerCase().includes(q) ||
        env.interchange_sender_id.toLowerCase().includes(q) ||
        env.interchange_receiver_id.toLowerCase().includes(q) ||
        (env.gs_sender_id ?? '').toLowerCase().includes(q) ||
        (env.gs_receiver_id ?? '').toLowerCase().includes(q) ||
        (env.syntax_identifier ?? '').toLowerCase().includes(q)
      );
    });
  }, [envelopes, searchQuery, standardFilter, usageFilter]);

  const hasActiveFilters =
    standardFilter.size > 0 || usageFilter.size > 0 || searchQuery.trim().length > 0;

  const columns = useMemo<readonly ColumnDef<EdiEnvelopeItem, unknown>[]>(
    () => [
      {
        id: 'name',
        accessorFn: (env) => env.name.toLowerCase(),
        header: ({ column }) => <DataTableColumnHeader column={column} label="Name" />,
        cell: ({ row }) => <span className="font-medium text-foreground">{row.original.name}</span>,
      },
      {
        id: 'standard',
        accessorFn: (env) => `${env.standard}:${env.version}`,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Standard" />,
        cell: ({ row }) => (
          <Badge variant="outline" className="font-mono text-[11px] font-normal">
            {row.original.standard} · {row.original.version}
          </Badge>
        ),
      },
      {
        id: 'interchange',
        enableSorting: false,
        header: 'Interchange',
        cell: ({ row }) => {
          const env = row.original;
          return (
            <span className="font-mono text-xs text-foreground">
              {env.interchange_sender_qualifier}:{env.interchange_sender_id}
              <span className="mx-1.5 text-muted-foreground">→</span>
              {env.interchange_receiver_qualifier}:{env.interchange_receiver_id}
            </span>
          );
        },
      },
      {
        id: 'gs_syntax',
        enableSorting: false,
        header: 'GS / Syntax',
        cell: ({ row }) => {
          const env = row.original;
          return (
            <span className="font-mono text-xs text-muted-foreground">
              {env.standard === 'X12'
                ? `${env.gs_sender_id} → ${env.gs_receiver_id}`
                : (env.syntax_identifier ?? '—')}
            </span>
          );
        },
      },
      {
        id: 'usage',
        accessorFn: (env) => env.usage_indicator,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Usage" />,
        cell: ({ row }) => (
          <span className="font-mono text-xs text-muted-foreground">
            {row.original.usage_indicator === 'T' ? 'Test (T)' : 'Prod (P)'}
          </span>
        ),
      },
      {
        id: 'routes',
        accessorFn: (env) => routeCountByEnvelope.get(env.id) ?? 0,
        header: ({ column }) => <DataTableColumnHeader column={column} label="Routes" />,
        meta: { headerClassName: 'w-24' },
        cell: ({ row }) => (
          <span className="font-mono text-xs tabular-nums text-muted-foreground">
            {routeCountByEnvelope.get(row.original.id) ?? 0}
          </span>
        ),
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
          const env = row.original;
          return (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Actions for ${env.name}`}
                  className="h-7 w-7 text-muted-foreground hover:text-foreground"
                >
                  <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-36">
                {onEditEnvelope ? (
                  <DropdownMenuItem onSelect={() => onEditEnvelope(env.id)}>
                    <Edit3 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    Edit
                  </DropdownMenuItem>
                ) : null}
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  className="text-destructive focus:text-destructive"
                  disabled={deleteEnvelope.isPending}
                  onSelect={() => setDeleteTarget(env)}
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
    [deleteEnvelope.isPending, onEditEnvelope, routeCountByEnvelope],
  );

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-medium text-foreground">
          Outbound Envelopes
          <span className="ml-2 font-mono text-xs tabular-nums text-muted-foreground">
            {envelopes.length}
          </span>
        </h2>
        {onAddEnvelope ? (
          <Button type="button" size="sm" onClick={onAddEnvelope}>
            <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            Add Envelope
          </Button>
        ) : null}
      </div>

      <DataTable
        data={filteredEnvelopes}
        columns={columns}
        getRowId={(env) => env.id}
        ariaLabel="Outbound EDI envelopes"
        filterResetKey={`${searchQuery}|${[...standardFilter].sort().join(',')}|${[...usageFilter].sort().join(',')}`}
        isLoading={isLoading}
        errorMessage={
          isError ? (error instanceof Error ? error.message : 'Failed to load envelopes') : null
        }
        onRetry={() => void refetch()}
        totalUnfilteredCount={envelopes.length}
        searchValue={searchQuery}
        onSearchChange={setSearchQuery}
        searchPlaceholder="Search envelope, ISA, GS, syntax…"
        searchAriaLabel="Search outbound envelopes"
        filterSlot={
          envelopes.length > 0 ? (
            <>
              <DataTableFacetedFilter
                title="Standard"
                options={standardOptions}
                selectedValues={standardFilter}
                onChange={setStandardFilter}
              />
              <DataTableFacetedFilter
                title="Usage"
                options={usageOptions}
                selectedValues={usageFilter}
                onChange={setUsageFilter}
              />
            </>
          ) : null
        }
        hasActiveFilters={hasActiveFilters}
        onClearFilters={() => {
          setSearchQuery('');
          setStandardFilter(new Set());
          setUsageFilter(new Set());
        }}
        emptyIcon={<FileCode2 aria-hidden="true" className="h-5 w-5" />}
        emptyTitle="No outbound envelopes"
        emptyAction={
          onAddEnvelope ? (
            <Button type="button" size="sm" onClick={onAddEnvelope}>
              <Plus aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
              Add Envelope
            </Button>
          ) : null
        }
        noMatchesTitle="No matching envelopes"
        onRowClick={onEditEnvelope ? (env) => onEditEnvelope(env.id) : undefined}
      />

      <ConfirmActionDialog
        open={deleteTarget !== null}
        onOpenChange={(open) => {
          if (!open) setDeleteTarget(null);
        }}
        title={`Delete "${deleteTarget?.name ?? ''}"?`}
        description="Unlink from outbound routes before deleting."
        confirmLabel="Delete"
        isPending={deleteEnvelope.isPending}
        onConfirm={() => {
          if (!deleteTarget) return;
          const target = deleteTarget;
          deleteEnvelope.mutate(target.id, {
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
