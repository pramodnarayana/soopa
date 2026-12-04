import {
  ConfirmActionDialog,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@soopa/ui';
import { flexRender, getCoreRowModel, useReactTable } from '@tanstack/react-table';
import React, { useCallback, useMemo, useState } from 'react';
import type { SyncRunKindValue } from '../../domain/enums';
import type { Transformation } from '../../domain/transformation';
import { NormalizedEntityDataTable } from '../records/NormalizedEntityDataTable';
import {
  buildConnectionEntitiesColumns,
  type PendingEntityAction,
} from './connection-entities-columns';
import type { EntityRow } from './connection-entities-types';

export interface ConnectionEntitiesTableProps {
  readonly connectionId: string;
  readonly rows: readonly EntityRow[];
  readonly transformations: readonly Transformation[];
  readonly isLoading: boolean;
  readonly isAuthPending: boolean;
  readonly canWriteFlows?: boolean;
  readonly canTriggerSync?: boolean;
  readonly isSyncingAll: boolean;
  readonly isTriggerPending: boolean;
  readonly resetPendingStream: string | null;
  readonly removePendingStream: string | null;
  readonly selectedStreams: ReadonlySet<string>;
  readonly expandedStreams: ReadonlySet<string>;
  readonly allVisibleSelected: boolean;
  readonly onToggleSelectAll: () => void;
  readonly onToggleStream: (streamName: string) => void;
  readonly onToggleExpanded: (streamName: string) => void;
  readonly onSyncFromChange: (row: EntityRow, rawSyncFrom: string) => Promise<void>;
  readonly onCustomDateChange: (streamName: string, nextDate: string) => Promise<void>;
  readonly onScheduleChange: (streamName: string, rawSchedule: string) => Promise<void>;
  readonly onTrigger: (streamName: string, forcedKind: SyncRunKindValue) => Promise<void>;
  readonly onResetCheckpoint: (streamName: string) => Promise<string | null>;
  readonly onRemoveEntity: (streamName: string) => Promise<string | null>;
  readonly onInspectEntity?: (entityName: string) => void;
  readonly onOpenTrace: (traceId: string) => void;
  readonly onOpenMapper?: (streamName: string) => void;
}

export function ConnectionEntitiesTable({
  connectionId,
  rows,
  transformations,
  isLoading,
  isAuthPending,
  canWriteFlows = false,
  canTriggerSync = false,
  isSyncingAll,
  isTriggerPending,
  resetPendingStream,
  removePendingStream,
  selectedStreams,
  expandedStreams,
  allVisibleSelected,
  onToggleSelectAll,
  onToggleStream,
  onToggleExpanded,
  onSyncFromChange,
  onCustomDateChange,
  onScheduleChange,
  onTrigger,
  onResetCheckpoint,
  onRemoveEntity,
  onInspectEntity,
  onOpenTrace,
  onOpenMapper,
}: ConnectionEntitiesTableProps): React.JSX.Element {
  const [pendingAction, setPendingAction] = useState<PendingEntityAction | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const tableData = useMemo(() => [...rows], [rows]);

  const handleRequestPendingAction = useCallback((action: PendingEntityAction) => {
    setActionError(null);
    setPendingAction(action);
  }, []);

  const entityColumns = useMemo(
    () =>
      buildConnectionEntitiesColumns({
        transformations,
        isAuthPending,
        canWriteFlows,
        canTriggerSync,
        isSyncingAll,
        isTriggerPending,
        resetPendingStream,
        removePendingStream,
        selectedStreams,
        expandedStreams,
        allVisibleSelected,
        onToggleSelectAll,
        onToggleStream,
        onToggleExpanded,
        onSyncFromChange,
        onCustomDateChange,
        onScheduleChange,
        onTrigger,
        onInspectEntity,
        onOpenMapper,
        onRequestPendingAction: handleRequestPendingAction,
      }),
    [
      allVisibleSelected,
      selectedStreams,
      expandedStreams,
      transformations,
      isAuthPending,
      canWriteFlows,
      canTriggerSync,
      isTriggerPending,
      resetPendingStream,
      removePendingStream,
      isSyncingAll,
      onInspectEntity,
      onOpenMapper,
      onToggleSelectAll,
      onToggleStream,
      onToggleExpanded,
      onSyncFromChange,
      onCustomDateChange,
      onScheduleChange,
      onTrigger,
      handleRequestPendingAction,
    ],
  );

  const entityTable = useReactTable({
    data: tableData,
    columns: entityColumns,
    getRowId: (row) => row.entityId || row.streamName,
    getCoreRowModel: getCoreRowModel(),
  });

  const isConfirmPending =
    pendingAction?.kind === 'reset'
      ? resetPendingStream === pendingAction.streamName
      : pendingAction?.kind === 'remove'
        ? removePendingStream === pendingAction.streamName
        : false;

  const handleConfirmPendingAction = async (): Promise<void> => {
    if (!pendingAction) return;
    setActionError(null);
    const errorMessage =
      pendingAction.kind === 'reset'
        ? await onResetCheckpoint(pendingAction.streamName)
        : await onRemoveEntity(pendingAction.streamName);
    if (errorMessage) {
      setActionError(errorMessage);
      return;
    }
    setPendingAction(null);
  };

  return (
    <>
      <div className="rounded-xl border border-border bg-card overflow-hidden">
        <Table>
          <TableHeader className="bg-muted/50 border-b border-border">
            {entityTable.getHeaderGroups().map((headerGroup) => (
              <TableRow key={headerGroup.id} className="hover:bg-transparent border-0">
                {headerGroup.headers.map((header) => (
                  <TableHead
                    key={header.id}
                    scope="col"
                    className="font-semibold text-foreground text-xs py-2.5 px-3"
                  >
                    {header.isPlaceholder
                      ? null
                      : flexRender(header.column.columnDef.header, header.getContext())}
                  </TableHead>
                ))}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {isLoading ? (
              <TableRow>
                <TableCell
                  colSpan={entityColumns.length}
                  className="h-32 text-center text-xs text-muted-foreground"
                >
                  Loading entity streams...
                </TableCell>
              </TableRow>
            ) : rows.length === 0 ? (
              <TableRow>
                <TableCell
                  colSpan={entityColumns.length}
                  className="h-32 text-center text-xs text-muted-foreground"
                >
                  {isAuthPending ? 'Authentication Pending' : 'No entities'}
                </TableCell>
              </TableRow>
            ) : (
              entityTable.getRowModel().rows.map((row) => (
                <React.Fragment key={row.id}>
                  <TableRow className="hover:bg-muted/40 transition-colors">
                    {row.getVisibleCells().map((cell) => (
                      <TableCell key={cell.id} className="py-2 px-3 align-middle">
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </TableCell>
                    ))}
                  </TableRow>
                  {expandedStreams.has(row.original.streamName) ? (
                    <TableRow className="bg-muted/15 border-b border-border hover:bg-muted/15">
                      <TableCell colSpan={entityColumns.length} className="py-3 px-6 text-xs">
                        <div className="rounded-xl border border-border/80 bg-background/95 p-4 shadow-xs">
                          <NormalizedEntityDataTable
                            connectionId={connectionId}
                            streamName={row.original.streamName}
                            fields={row.original.fields}
                            primaryKey={row.original.primaryKey}
                            onOpenTrace={onOpenTrace}
                          />
                        </div>
                      </TableCell>
                    </TableRow>
                  ) : null}
                </React.Fragment>
              ))
            )}
          </TableBody>
        </Table>
      </div>

      <ConfirmActionDialog
        open={Boolean(pendingAction)}
        onOpenChange={(next) => {
          if (!next) {
            setActionError(null);
            setPendingAction(null);
          }
        }}
        title={
          pendingAction?.kind === 'reset' ? 'Reset Sync Checkpoint' : 'Remove Subscribed Entity'
        }
        description={
          pendingAction?.kind === 'reset' ? (
            <>
              Reset the incremental cursor checkpoint for{' '}
              <span className="font-mono font-semibold text-foreground">
                {pendingAction.streamName}
              </span>
              ? The next sync will re-extract from the configured Sync From boundary.
            </>
          ) : (
            <>
              Unsubscribe from entity stream{' '}
              <span className="font-mono font-semibold text-foreground">
                {pendingAction?.streamName}
              </span>
              ? Historical synced records stay preserved in the Data Plane.
            </>
          )
        }
        confirmLabel={pendingAction?.kind === 'reset' ? 'Reset Checkpoint' : 'Remove Entity'}
        pendingLabel={pendingAction?.kind === 'reset' ? 'Resetting...' : 'Removing...'}
        isPending={isConfirmPending}
        errorMessage={actionError}
        onConfirm={() => void handleConfirmPendingAction()}
      />
    </>
  );
}
