import { type ApiProblem, Button, ConfirmActionDialog, DataTable } from '@soopa/ui';
import { getCoreRowModel, useReactTable } from '@tanstack/react-table';
import { Compass, Layers, Play, Search } from 'lucide-react';
import React, { useMemo } from 'react';
import type { SyncRunKindValue } from '../../domain/enums';
import {
  buildConnectionEntitiesColumns,
  type PendingEntityAction,
} from './connection-entities-columns';
import {
  EntityInspectorTab,
  type EntityInspectorTabValue,
  type EntityRow,
} from './connection-entities-types';

export interface ConnectionEntitiesTableProps {
  readonly rows: readonly EntityRow[];
  readonly totalSubscribedCount: number;
  readonly isLoading: boolean;
  readonly problem?: ApiProblem | null;
  readonly onRetryLoad?: () => void;
  readonly isAuthPending: boolean;
  readonly canWriteFlows?: boolean;
  readonly canTriggerSync?: boolean;
  readonly isSyncingAll: boolean;
  readonly isTriggerPending: boolean;
  readonly stoppingStreamName: string | null;
  readonly resetPendingStream: string | null;
  readonly removePendingStream: string | null;
  readonly selectedStreams: ReadonlySet<string>;
  readonly allVisibleSelected: boolean;
  readonly someVisibleSelected: boolean;
  readonly pendingAction: PendingEntityAction | null;
  readonly actionError: string | null;
  readonly onPendingActionChange: (action: PendingEntityAction | null) => void;
  readonly onConfirmPendingAction: () => Promise<void>;
  readonly onToggleSelectAll: () => void;
  readonly onToggleStream: (streamName: string) => void;
  readonly onToggleEnabled: (streamName: string, nextEnabled: boolean) => Promise<void>;
  readonly onSyncModeChange: (streamName: string, rawSyncMode: string) => Promise<void>;
  readonly onSyncFromChange: (row: EntityRow, rawSyncFrom: string) => Promise<void>;
  readonly onCustomDateChange: (streamName: string, nextDate: string) => Promise<void>;
  readonly onScheduleChange: (streamName: string, rawSchedule: string) => Promise<void>;
  readonly onTrigger: (streamName: string, forcedKind: SyncRunKindValue) => Promise<void>;
  readonly onStopEntity: (row: EntityRow) => Promise<void>;
  readonly onInspectRow: (streamName: string, tab: EntityInspectorTabValue) => void;
  readonly getRowHref?: (row: EntityRow) => string | undefined;
  readonly onOpenDiscover: () => void;
}

export function ConnectionEntitiesTable({
  rows,
  totalSubscribedCount,
  isLoading,
  problem = null,
  onRetryLoad,
  isAuthPending,
  canWriteFlows = false,
  canTriggerSync = false,
  isSyncingAll,
  isTriggerPending,
  stoppingStreamName,
  resetPendingStream,
  removePendingStream,
  selectedStreams,
  allVisibleSelected,
  someVisibleSelected,
  pendingAction,
  actionError,
  onPendingActionChange,
  onConfirmPendingAction,
  onToggleSelectAll,
  onToggleStream,
  onToggleEnabled,
  onSyncModeChange,
  onSyncFromChange,
  onCustomDateChange,
  onScheduleChange,
  onTrigger,
  onStopEntity,
  onInspectRow,
  getRowHref,
  onOpenDiscover,
}: ConnectionEntitiesTableProps): React.JSX.Element {
  const tableData = useMemo(() => [...rows], [rows]);

  const entityColumns = useMemo(
    () =>
      buildConnectionEntitiesColumns({
        isAuthPending,
        canWriteFlows,
        canTriggerSync,
        isSyncingAll,
        isTriggerPending,
        stoppingStreamName,
        resetPendingStream,
        removePendingStream,
        selectedStreams,
        allVisibleSelected,
        someVisibleSelected,
        onToggleSelectAll,
        onToggleStream,
        onToggleEnabled,
        onSyncModeChange,
        onSyncFromChange,
        onCustomDateChange,
        onScheduleChange,
        onTrigger,
        onStopEntity,
        onInspectRow,
        onRequestPendingAction: onPendingActionChange,
      }),
    [
      allVisibleSelected,
      someVisibleSelected,
      selectedStreams,
      isAuthPending,
      canWriteFlows,
      canTriggerSync,
      isTriggerPending,
      stoppingStreamName,
      resetPendingStream,
      removePendingStream,
      isSyncingAll,
      onToggleSelectAll,
      onToggleStream,
      onToggleEnabled,
      onSyncModeChange,
      onSyncFromChange,
      onCustomDateChange,
      onScheduleChange,
      onTrigger,
      onStopEntity,
      onInspectRow,
      onPendingActionChange,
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

  const onboardingAction = !isAuthPending ? (
    <div className="mx-auto mt-3 flex max-w-lg flex-col items-center gap-4 text-center">
      <div className="grid w-full grid-cols-1 gap-2 text-left sm:grid-cols-3">
        <div className="rounded-lg border border-border/80 bg-muted/20 p-2.5">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold text-foreground">
            <Compass aria-hidden="true" className="h-3.5 w-3.5 text-primary" />
            <span>1. Discover</span>
          </div>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            Select one or more streams from the connector catalog.
          </p>
        </div>
        <div className="rounded-lg border border-border/80 bg-muted/20 p-2.5">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold text-foreground">
            <Play aria-hidden="true" className="h-3.5 w-3.5 text-primary" />
            <span>2. Schedule &amp; Sync</span>
          </div>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            Pick Incremental or Full Refresh and a cadence from 30s to Daily.
          </p>
        </div>
        <div className="rounded-lg border border-border/80 bg-muted/20 p-2.5">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold text-foreground">
            <Layers aria-hidden="true" className="h-3.5 w-3.5 text-primary" />
            <span>3. Normalize</span>
          </div>
          <p className="mt-0.5 text-[11px] text-muted-foreground">
            Data lands in typed L3 tables or L2 Replica in your Data Plane.
          </p>
        </div>
      </div>

      {canWriteFlows ? (
        <Button type="button" size="sm" onClick={onOpenDiscover} className="h-8 gap-1.5 text-xs">
          <Compass aria-hidden="true" className="h-3.5 w-3.5" />
          <span>Discover Entities</span>
        </Button>
      ) : null}
    </div>
  ) : undefined;

  return (
    <>
      <DataTable
        variant="grid"
        maxHeight="none"
        table={entityTable}
        columnsLength={entityColumns.length}
        dataLength={rows.length}
        totalUnfilteredCount={totalSubscribedCount}
        hasActiveFilters={totalSubscribedCount > 0 && rows.length === 0}
        ariaLabel="Subscribed entities table"
        isLoading={isLoading}
        errorMessage={
          problem && rows.length === 0 ? `Failed to load entities: ${problem.message}` : null
        }
        onRetry={onRetryLoad}
        getRowClassName={(row) => (row.isEnabled ? undefined : 'opacity-70')}
        onRowClick={(row) => onInspectRow(row.original.streamName, EntityInspectorTab.DATA)}
        getRowHref={getRowHref}
        noMatchesTitle="No matching entities"
        emptyIcon={
          totalSubscribedCount > 0 ? <Search aria-hidden="true" className="h-5 w-5" /> : undefined
        }
        emptyTitle={isAuthPending ? 'Authentication Pending' : 'No entities subscribed yet'}
        emptyDescription={
          isAuthPending
            ? 'Complete connection auth to discover entities.'
            : 'Discover upstream streams from this connection and configure sync cadence into your Tenant Data Plane.'
        }
        emptyAction={onboardingAction}
      />

      <ConfirmActionDialog
        open={Boolean(pendingAction)}
        onOpenChange={(next) => {
          if (!next) {
            onPendingActionChange(null);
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
        onConfirm={() => void onConfirmPendingAction()}
      />
    </>
  );
}
