import {
  Button,
  CopyableIdPill,
  DataTable,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  StatusBadge,
  StatusTone,
} from '@soopa/ui';
import { type ColumnDef, getCoreRowModel, useReactTable } from '@tanstack/react-table';
import { MoreHorizontal, Pause, Pencil, Play, Send, Trash2, Workflow } from 'lucide-react';
import React, { useMemo } from 'react';
import type { CatalogAppSummary } from '../../domain/catalog';
import type { Connection } from '../../domain/connection';
import { formatStitchConditionSummary, type Stitch, type StitchRun } from '../../domain/stitch';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import { IpEmptyStateIllustration } from '../shared/IpEmptyStateIllustration';
import { formatRelativeTimestamp, mapStitchRunStatusTone } from '../shared/status-mapping';

export function ActiveStitchesTable({
  stitches,
  isLoading,
  canWriteFlows = false,
  togglingStitchId = null,
  connectionNameById,
  connectionsById,
  catalogAppsById,
  onOpenDefinition,
  onEditStitch,
  onDeleteStitch,
  onToggleState,
  onDispatchEvent,
}: {
  readonly stitches: readonly Stitch[];
  readonly isLoading: boolean;
  readonly canWriteFlows?: boolean;
  readonly togglingStitchId?: string | null;
  readonly connectionNameById?: ReadonlyMap<string, string>;
  readonly connectionsById?: ReadonlyMap<string, Connection>;
  readonly catalogAppsById?: ReadonlyMap<string, CatalogAppSummary>;
  readonly onOpenDefinition: (workflowId: string) => void;
  readonly onEditStitch: (stitch: Stitch) => void;
  readonly onDeleteStitch: (stitch: Stitch) => void;
  readonly onToggleState: (stitch: Stitch) => void;
  readonly onDispatchEvent: (stitch: Stitch) => void;
}): React.JSX.Element {
  const rows = useMemo(() => [...stitches], [stitches]);
  const columns = useMemo<ColumnDef<Stitch>[]>(() => {
    const baseColumns: ColumnDef<Stitch>[] = [
      {
        accessorKey: 'name',
        header: 'Stitch Pipeline',
        cell: ({ row }) => {
          const displayName = row.original.name?.trim() || row.original.workflowId;
          const canonicalType = row.original.canonicalEventType;
          const domain = canonicalType ? canonicalType.split('.')[0] : 'general';

          return (
            <div className="flex flex-col gap-1 py-0.5">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-xs text-foreground hover:text-brand-ink transition-colors">
                  {displayName}
                </span>
                <span className="inline-flex items-center gap-1 font-mono text-[10px] font-medium px-1.5 py-0.2 rounded border bg-primary/10 text-brand-ink border-primary/20">
                  <Workflow className="h-3 w-3" />
                  <span>{domain}</span>
                </span>
              </div>
              <span className="font-mono text-[11px] text-muted-foreground">
                {row.original.workflowId}
              </span>
            </div>
          );
        },
      },
      {
        accessorKey: 'canonicalEventType',
        header: 'Canonical Standard',
        cell: ({ row }) => (
          <div className="flex flex-col gap-0.5">
            <span className="font-mono text-xs font-medium text-foreground">
              {row.original.canonicalEventType}
            </span>
            <span className="font-mono text-[10px] text-muted-foreground">
              Key: {row.original.idempotencyKeyField}
            </span>
          </div>
        ),
      },
      {
        accessorKey: 'targetConnectionId',
        header: 'Target Connection',
        cell: ({ row }) => {
          const targetId = row.original.targetConnectionId;
          if (!targetId) {
            return <span className="text-muted-foreground text-xs">Dynamic</span>;
          }
          const targetConn = connectionsById?.get(targetId);
          const catalogApp = targetConn ? catalogAppsById?.get(targetConn.appId) : undefined;
          const displayName = targetConn?.name ?? connectionNameById?.get(targetId);
          return (
            <div className="flex items-center gap-2">
              {targetConn ? (
                <ConnectorIcon
                  appId={targetConn.appId}
                  displayName={targetConn.name}
                  iconUrl={catalogApp?.iconUrl}
                  category={catalogApp?.category}
                  runtimeArchitecture={catalogApp?.runtimeArchitecture}
                  size="xs"
                />
              ) : null}
              <div className="flex flex-col gap-0.5 min-w-0">
                {displayName ? (
                  <span className="truncate text-xs font-medium text-foreground">
                    {displayName}
                  </span>
                ) : null}
                <CopyableIdPill value={targetId} truncateLength={16} />
              </div>
            </div>
          );
        },
      },
      {
        accessorKey: 'condition',
        header: 'Routing Rule',
        cell: ({ row }) => {
          const hasCondition = Boolean(row.original.condition);
          return (
            <StatusBadge
              label={formatStitchConditionSummary(row.original.condition)}
              tone={hasCondition ? StatusTone.REPLAY : StatusTone.NEUTRAL}
            />
          );
        },
      },
      {
        accessorKey: 'isActive',
        header: 'Status',
        cell: ({ row }) => (
          <StatusBadge
            label={row.original.isActive ? 'ACTIVE' : 'PAUSED'}
            tone={row.original.isActive ? StatusTone.HEALTHY : StatusTone.NEUTRAL}
          />
        ),
      },
    ];

    if (!canWriteFlows) {
      return baseColumns;
    }

    return [
      ...baseColumns,
      {
        id: 'actions',
        header: 'Actions',
        cell: ({ row }) => {
          const stitch = row.original;
          const toggleLabel = stitch.isActive
            ? `Pause ${stitch.name || stitch.workflowId}`
            : `Activate ${stitch.name || stitch.workflowId}`;
          const isToggling = togglingStitchId === stitch.id;
          return (
            <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={isToggling}
                className="h-7 px-2 text-xs text-muted-foreground hover:text-foreground"
                aria-label={toggleLabel}
                title={stitch.isActive ? 'Pause pipeline' : 'Activate pipeline'}
                onClick={() => onToggleState(stitch)}
              >
                {stitch.isActive ? (
                  <Pause
                    aria-hidden="true"
                    className="h-3.5 w-3.5 text-[var(--status-warning-fg)]"
                  />
                ) : (
                  <Play
                    aria-hidden="true"
                    className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]"
                  />
                )}
              </Button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="h-7 w-7 p-0"
                    aria-label={`Stitch actions for ${stitch.name || stitch.workflowId}`}
                  >
                    <MoreHorizontal aria-hidden="true" className="h-3.5 w-3.5" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="text-xs">
                  <DropdownMenuItem
                    onClick={() => onEditStitch(stitch)}
                    className="gap-2 cursor-pointer"
                  >
                    <Pencil className="h-3.5 w-3.5 text-muted-foreground" />
                    <span>Edit Pipeline</span>
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    disabled={isToggling}
                    onClick={() => onToggleState(stitch)}
                    className="gap-2 cursor-pointer"
                  >
                    {stitch.isActive ? (
                      <>
                        <Pause className="h-3.5 w-3.5 text-[var(--status-warning-fg)]" />
                        <span>Pause Pipeline</span>
                      </>
                    ) : (
                      <>
                        <Play className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]" />
                        <span>Activate Pipeline</span>
                      </>
                    )}
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onClick={() => onDispatchEvent(stitch)}
                    className="gap-2 cursor-pointer"
                  >
                    <Send className="h-3.5 w-3.5 text-muted-foreground" />
                    <span>Dispatch Test Event</span>
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    onClick={() => onDeleteStitch(stitch)}
                    className="gap-2 text-destructive focus:text-destructive cursor-pointer"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>Delete Pipeline</span>
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          );
        },
      },
    ];
  }, [
    canWriteFlows,
    catalogAppsById,
    connectionNameById,
    connectionsById,
    togglingStitchId,
    onDeleteStitch,
    onDispatchEvent,
    onEditStitch,
    onToggleState,
  ]);

  const table = useReactTable({
    data: rows,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <DataTable
      table={table}
      columnsLength={columns.length}
      isLoading={isLoading}
      dataLength={rows.length}
      ariaLabel="Active Stitches"
      emptyIcon={<IpEmptyStateIllustration variant="stitches" />}
      emptyTitle="No Stitches Match Filter"
      emptyDescription="No stitches match the current filter selection."
      onRowClick={(row) => onOpenDefinition(row.original.workflowId)}
    />
  );
}

export function StitchRunsTable({
  runs,
  isLoading,
  onOpenRun,
  getRunHref,
}: {
  readonly runs: readonly StitchRun[];
  readonly isLoading: boolean;
  readonly onOpenRun: (runId: string) => void;
  readonly getRunHref?: (runId: string) => string;
}): React.JSX.Element {
  const rows = useMemo(() => [...runs], [runs]);

  const columns = useMemo<ColumnDef<StitchRun>[]>(
    () => [
      {
        accessorKey: 'runId',
        header: 'Run ID',
        cell: ({ row }) => <span className="font-mono text-xs">{row.original.runId}</span>,
      },
      {
        accessorKey: 'workflowId',
        header: 'Integration Handler',
        cell: ({ row }) => (
          <span className="font-mono text-xs text-foreground font-medium">
            {row.original.workflowId}
          </span>
        ),
      },
      {
        accessorKey: 'status',
        header: 'Run Status',
        cell: ({ row }) => {
          const tone = mapStitchRunStatusTone(row.original.status);
          return <StatusBadge label={row.original.status} tone={tone} />;
        },
      },
      {
        accessorKey: 'createdAt',
        header: 'Triggered',
        cell: ({ row }) => (
          <span className="font-mono text-xs text-muted-foreground">
            {formatRelativeTimestamp(row.original.createdAt)}
          </span>
        ),
      },
    ],
    [],
  );

  const table = useReactTable({
    data: rows,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });

  return (
    <DataTable
      table={table}
      columnsLength={columns.length}
      isLoading={isLoading}
      dataLength={rows.length}
      ariaLabel="Durable Stitch Runs"
      emptyIcon={<Workflow className="h-6 w-6" />}
      emptyTitle="No Stitch Runs Executed Yet"
      emptyDescription="No stitch runs executed yet."
      getRowHref={getRunHref ? (row) => getRunHref(row.runId) : undefined}
      onRowClick={(row) => onOpenRun(row.original.runId)}
    />
  );
}
