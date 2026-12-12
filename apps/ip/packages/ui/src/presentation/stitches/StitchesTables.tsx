import {
  Badge,
  Button,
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
import { ProcessingLane, StitchStatus } from '../../domain/enums';
import {
  type BlueprintSummary,
  collectBoundConnectionIds,
  formatProcessingLaneLabel,
  formatStitchConditionSummary,
  type Stitch,
  type StitchRun,
} from '../../domain/stitch';
import { ConnectorIcon } from '../shared/ConnectorIcon';
import { IpEmptyStateIllustration } from '../shared/IpEmptyStateIllustration';
import {
  formatRelativeTimestamp,
  mapStitchRunStatusTone,
  mapStitchStatusTone,
} from '../shared/status-mapping';

export function ActiveStitchesTable({
  stitches,
  isLoading,
  canWriteFlows = false,
  togglingStitchId = null,
  blueprintsById,
  connectionsById,
  catalogAppsById,
  onOpenStitch,
  onEditStitch,
  onDeleteStitch,
  onToggleState,
  onDispatchEvent,
}: {
  readonly stitches: readonly Stitch[];
  readonly isLoading: boolean;
  readonly canWriteFlows?: boolean;
  readonly togglingStitchId?: string | null;
  readonly blueprintsById?: ReadonlyMap<string, BlueprintSummary>;
  readonly connectionsById?: ReadonlyMap<string, Connection>;
  readonly catalogAppsById?: ReadonlyMap<string, CatalogAppSummary>;
  readonly onOpenStitch: (stitchId: string) => void;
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
        header: 'Stitch',
        cell: ({ row }) => {
          const stitch = row.original;
          const blueprint = blueprintsById?.get(stitch.blueprintId);
          const displayName = stitch.name.trim() || blueprint?.name || stitch.id;

          return (
            <div className="flex flex-col gap-0.5 py-0.5">
              <span className="text-xs font-semibold text-foreground transition-colors hover:text-brand-ink">
                {displayName}
              </span>
              {stitch.description ? (
                <span className="max-w-xs truncate text-[11px] text-muted-foreground">
                  {stitch.description}
                </span>
              ) : null}
            </div>
          );
        },
      },
      {
        accessorKey: 'blueprintId',
        header: 'Blueprint',
        cell: ({ row }) => {
          const stitch = row.original;
          const blueprint = blueprintsById?.get(stitch.blueprintId);
          const isBatchLane = blueprint?.processingLane === ProcessingLane.GEAR_2_BATCH_COLUMNAR;
          return (
            <div className="flex flex-col gap-1">
              <span className="text-xs font-medium text-foreground">
                {blueprint?.name ?? 'Workflow Blueprint'}
              </span>
              {blueprint ? (
                <div className="flex items-center gap-1.5">
                  <StatusBadge
                    label={formatProcessingLaneLabel(blueprint.processingLane)}
                    tone={isBatchLane ? StatusTone.REPLAY : StatusTone.HEALTHY}
                  />
                  <Badge variant="outline" className="text-[10px] font-normal">
                    {blueprint.category}
                  </Badge>
                </div>
              ) : null}
            </div>
          );
        },
      },
      {
        id: 'bindings',
        header: 'Bound Connections',
        cell: ({ row }) => {
          const boundIds = collectBoundConnectionIds(row.original);
          if (boundIds.length === 0) {
            return <span className="text-xs text-muted-foreground italic">Unbound</span>;
          }
          const visibleIds = boundIds.slice(0, 3);
          const overflowCount = boundIds.length - visibleIds.length;
          return (
            <div className="flex flex-wrap items-center gap-1.5">
              {visibleIds.map((connId) => {
                const conn = connectionsById?.get(connId);
                const app = conn ? catalogAppsById?.get(conn.appId) : undefined;
                return (
                  <span
                    key={connId}
                    className="inline-flex items-center gap-1.5 rounded-full border border-border bg-muted/40 px-2 py-0.5 text-[11px] text-foreground"
                  >
                    {conn ? (
                      <ConnectorIcon
                        appId={conn.appId}
                        displayName={conn.name}
                        iconUrl={app?.iconUrl}
                        category={app?.category}
                        runtimeArchitecture={app?.runtimeArchitecture}
                        size="xs"
                      />
                    ) : null}
                    <span className="max-w-[120px] truncate">{conn?.name ?? connId}</span>
                  </span>
                );
              })}
              {overflowCount > 0 ? (
                <Badge variant="secondary" className="text-[10px]">
                  +{overflowCount} more
                </Badge>
              ) : null}
            </div>
          );
        },
      },
      {
        accessorKey: 'condition',
        header: 'Filter Rule',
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
        accessorKey: 'status',
        header: 'Status',
        cell: ({ row }) => (
          <StatusBadge
            label={row.original.status}
            tone={mapStitchStatusTone(row.original.status)}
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
          const blueprintName = blueprintsById?.get(stitch.blueprintId)?.name;
          const labelName = stitch.name.trim() || blueprintName || stitch.id;
          const isActive = stitch.status === StitchStatus.ACTIVE;
          const toggleLabel = isActive ? `Pause ${labelName}` : `Activate ${labelName}`;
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
                title={isActive ? 'Pause Stitch' : 'Activate Stitch'}
                onClick={() => onToggleState(stitch)}
              >
                {isActive ? (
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
                    aria-label={`Stitch actions for ${labelName}`}
                  >
                    <MoreHorizontal aria-hidden="true" className="h-3.5 w-3.5" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="text-xs">
                  <DropdownMenuItem
                    onClick={() => onEditStitch(stitch)}
                    className="cursor-pointer gap-2"
                  >
                    <Pencil className="h-3.5 w-3.5 text-muted-foreground" />
                    <span>Edit Stitch</span>
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    disabled={isToggling}
                    onClick={() => onToggleState(stitch)}
                    className="cursor-pointer gap-2"
                  >
                    {isActive ? (
                      <>
                        <Pause className="h-3.5 w-3.5 text-[var(--status-warning-fg)]" />
                        <span>Pause Stitch</span>
                      </>
                    ) : (
                      <>
                        <Play className="h-3.5 w-3.5 text-[var(--status-healthy-fg)]" />
                        <span>Activate Stitch</span>
                      </>
                    )}
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onClick={() => onDispatchEvent(stitch)}
                    className="cursor-pointer gap-2"
                  >
                    <Send className="h-3.5 w-3.5 text-muted-foreground" />
                    <span>Test Dispatch</span>
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem
                    onClick={() => onDeleteStitch(stitch)}
                    className="cursor-pointer gap-2 text-destructive focus:text-destructive"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    <span>Delete Stitch</span>
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          );
        },
      },
    ];
  }, [
    blueprintsById,
    canWriteFlows,
    catalogAppsById,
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
      emptyTitle="No Stitches Found"
      emptyDescription="Create a Stitch from a Workflow Blueprint or adjust your filter selection."
      onRowClick={(row) => onOpenStitch(row.original.id)}
    />
  );
}

export function StitchRunsTable({
  runs,
  blueprintsById,
  isLoading,
  onOpenRun,
  getRunHref,
}: {
  readonly runs: readonly StitchRun[];
  readonly blueprintsById?: ReadonlyMap<string, BlueprintSummary>;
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
        header: 'Blueprint',
        cell: ({ row }) => {
          const blueprint = blueprintsById?.get(row.original.workflowId);
          return (
            <span className="text-xs font-medium text-foreground">
              {blueprint?.name ?? row.original.workflowId}
            </span>
          );
        },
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
    [blueprintsById],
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
