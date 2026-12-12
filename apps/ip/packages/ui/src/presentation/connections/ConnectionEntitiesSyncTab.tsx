import {
  type ApiProblem,
  Button,
  formatRelativeTime,
  Input,
  StatusBadge,
  StatusTone,
} from '@soopa/ui';
import { Compass, Play, RefreshCw, Search, ShieldAlert } from 'lucide-react';
import React, { useCallback, useMemo, useState } from 'react';
import type { Connection } from '../../domain/connection';
import { EntitySyncSchedule, SyncRunStatus } from '../../domain/enums';
import { useOptionalIpWorkspace } from '../../provider/IpRepositoriesContext';
import { ConnectionEntitiesTable } from './ConnectionEntitiesTable';
import type { PendingEntityAction } from './connection-entities-columns';
import { isEntityRunActive } from './connection-entities-types';
import { DiscoverEntitiesDialog } from './DiscoverEntitiesDialog';
import {
  reconcileSelectedStreamNames,
  useConnectionEntitiesSyncController,
} from './useConnectionEntitiesSyncController';

export { reconcileSelectedStreamNames };

export interface ConnectionEntitiesSyncTabProps {
  readonly connectionId: string;
  readonly connection?: Connection;
  readonly onProblem: (problem: ApiProblem | null) => void;
}

export function ConnectionEntitiesSyncTab({
  connectionId,
  connection,
  onProblem,
}: ConnectionEntitiesSyncTabProps): React.JSX.Element {
  const workspace = useOptionalIpWorkspace();
  const ctrl = useConnectionEntitiesSyncController({
    connectionId,
    connection,
    onProblem,
  });

  const [pendingAction, setPendingAction] = useState<PendingEntityAction | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const handlePendingActionChange = useCallback((next: PendingEntityAction | null) => {
    setActionError(null);
    setPendingAction(next);
  }, []);

  const handleConfirmPendingAction = useCallback(async (): Promise<void> => {
    if (!pendingAction) return;
    setActionError(null);
    const errorMessage =
      pendingAction.kind === 'reset'
        ? await ctrl.handleResetCheckpoint(pendingAction.streamName)
        : await ctrl.handleRemoveEntity(pendingAction.streamName);
    if (errorMessage) {
      setActionError(errorMessage);
      return;
    }
    setPendingAction(null);
  }, [ctrl, pendingAction]);

  const summary = useMemo(() => {
    const total = ctrl.entityRows.length;
    let enabledCount = 0;
    let scheduledCount = 0;
    let totalRecords = 0;
    let activeSyncCount = 0;
    let failedCount = 0;
    let latestSyncedIso: string | null = null;
    let latestSyncedMs = 0;

    for (const row of ctrl.entityRows) {
      if (row.isEnabled) enabledCount += 1;
      if (row.isEnabled && row.schedule !== EntitySyncSchedule.MANUAL) {
        scheduledCount += 1;
      }
      totalRecords += row.recordsSyncedCount;
      if (isEntityRunActive(row.status)) activeSyncCount += 1;
      if (row.status === SyncRunStatus.FAILED) failedCount += 1;
      if (row.lastSyncedAt) {
        const ms = Date.parse(row.lastSyncedAt);
        if (!Number.isNaN(ms) && ms > latestSyncedMs) {
          latestSyncedMs = ms;
          latestSyncedIso = row.lastSyncedAt;
        }
      }
    }

    return {
      total,
      enabledCount,
      scheduledCount,
      totalRecords,
      activeSyncCount,
      failedCount,
      latestSyncedIso,
    };
  }, [ctrl.entityRows]);

  const isRefreshingStatus = ctrl.entitiesView.isFetching || ctrl.runsView.isFetching;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <h2 className="text-base font-semibold text-foreground">Entities</h2>
          {summary.activeSyncCount > 0 ? (
            <StatusBadge tone={StatusTone.REPLAY} label={`${summary.activeSyncCount} Syncing`} />
          ) : summary.failedCount > 0 ? (
            <StatusBadge tone={StatusTone.CRITICAL} label={`${summary.failedCount} Failed`} />
          ) : null}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={isRefreshingStatus}
            onClick={ctrl.handleRefreshStatus}
            className="h-8 gap-1.5 text-xs"
          >
            <RefreshCw
              aria-hidden="true"
              className={`h-3.5 w-3.5 ${isRefreshingStatus ? 'animate-spin' : ''}`}
            />
            <span>Refresh</span>
          </Button>

          {ctrl.canWriteFlows ? (
            <>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={ctrl.isAuthPending || ctrl.discoverMutation.isPending}
                onClick={() => void ctrl.handleRefreshSchema()}
                className="h-8 gap-1.5 text-xs"
              >
                <RefreshCw
                  aria-hidden="true"
                  className={`h-3.5 w-3.5 ${ctrl.discoverMutation.isPending ? 'animate-spin' : ''}`}
                />
                <span>Refresh Schema</span>
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={ctrl.isAuthPending}
                onClick={ctrl.handleOpenDiscover}
                className="h-8 gap-1.5 text-xs"
              >
                <Compass aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Discover Entities</span>
              </Button>
            </>
          ) : null}

          {ctrl.canTriggerSync ? (
            <Button
              type="button"
              size="sm"
              disabled={ctrl.isAuthPending || ctrl.selectedStreams.size === 0 || ctrl.isSyncingAll}
              onClick={() => void ctrl.handleSyncAllSelected()}
              className="h-8 gap-1.5 bg-primary text-primary-foreground hover:bg-primary/90 text-xs shadow-xs"
            >
              <Play aria-hidden="true" className="h-3.5 w-3.5 fill-current" />
              <span>Sync Selected ({ctrl.selectedStreams.size})</span>
            </Button>
          ) : null}
        </div>
      </div>

      {ctrl.isAuthPending ? (
        <div className="flex items-center gap-2 rounded-lg border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3 py-2 text-xs text-[var(--status-warning-fg)]">
          <ShieldAlert aria-hidden="true" className="h-4 w-4 shrink-0" />
          <span>Authentication Pending</span>
        </div>
      ) : null}

      {summary.total > 0 ? (
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <div className="rounded-xl border border-border bg-card px-3.5 py-2.5">
            <span className="block text-[11px] text-muted-foreground">Subscribed Entities</span>
            <div className="mt-0.5 flex items-baseline gap-1.5">
              <span className="text-base font-semibold tabular-nums text-foreground">
                {summary.total}
              </span>
              <span className="text-[11px] text-muted-foreground">
                ({summary.enabledCount} active)
              </span>
            </div>
          </div>
          <div className="rounded-xl border border-border bg-card px-3.5 py-2.5">
            <span className="block text-[11px] text-muted-foreground">Active Schedules</span>
            <div className="mt-0.5 flex items-baseline gap-1.5">
              <span className="text-base font-semibold tabular-nums text-foreground">
                {summary.scheduledCount}
              </span>
              <span className="text-[11px] text-muted-foreground">auto-polling</span>
            </div>
          </div>
          <div className="rounded-xl border border-border bg-card px-3.5 py-2.5">
            <span className="block text-[11px] text-muted-foreground">Records Synced</span>
            <span className="mt-0.5 block text-base font-semibold tabular-nums text-foreground">
              {summary.totalRecords.toLocaleString()}
            </span>
          </div>
          <div className="rounded-xl border border-border bg-card px-3.5 py-2.5">
            <span className="block text-[11px] text-muted-foreground">Last Sync</span>
            <span className="mt-0.5 block text-base font-semibold text-foreground">
              {summary.latestSyncedIso ? formatRelativeTime(summary.latestSyncedIso) : 'Never'}
            </span>
          </div>
        </div>
      ) : null}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="relative w-full sm:w-72">
          <Search
            aria-hidden="true"
            className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground"
          />
          <Input
            aria-label="Search subscribed entities"
            value={ctrl.search}
            onChange={(e) => ctrl.setSearch(e.target.value)}
            placeholder="Search entities or canonical type..."
            className="h-9 pl-8 text-xs font-mono rounded-lg"
          />
        </div>

        <span className="text-xs text-muted-foreground tabular-nums">
          {ctrl.canTriggerSync
            ? `${ctrl.selectedStreams.size} of ${ctrl.entityRows.length} selected`
            : `${ctrl.entityRows.length} subscribed ${ctrl.entityRows.length === 1 ? 'entity' : 'entities'}`}
        </span>
      </div>

      <ConnectionEntitiesTable
        rows={ctrl.filteredEntityRows}
        totalSubscribedCount={ctrl.entityRows.length}
        isLoading={ctrl.entitiesView.isLoading}
        problem={ctrl.entitiesView.problem}
        onRetryLoad={() => void ctrl.entitiesView.refetch()}
        isAuthPending={ctrl.isAuthPending}
        canWriteFlows={ctrl.canWriteFlows}
        canTriggerSync={ctrl.canTriggerSync}
        isSyncingAll={ctrl.isSyncingAll}
        isTriggerPending={ctrl.triggerMutation.isPending}
        stoppingStreamName={ctrl.stoppingStreamName}
        resetPendingStream={
          ctrl.resetCheckpointMutation.isPending
            ? (ctrl.resetCheckpointMutation.variables ?? null)
            : null
        }
        removePendingStream={
          ctrl.removeEntityMutation.isPending ? (ctrl.removeEntityMutation.variables ?? null) : null
        }
        selectedStreams={ctrl.selectedStreams}
        allVisibleSelected={ctrl.allVisibleSelected}
        someVisibleSelected={ctrl.someVisibleSelected}
        pendingAction={pendingAction}
        actionError={actionError}
        onPendingActionChange={handlePendingActionChange}
        onConfirmPendingAction={handleConfirmPendingAction}
        onToggleSelectAll={ctrl.toggleSelectAll}
        onToggleStream={ctrl.toggleStream}
        onToggleEnabled={ctrl.handleToggleEnabled}
        onSyncModeChange={ctrl.handleSyncModeChange}
        onSyncFromChange={ctrl.handleSyncFromChange}
        onCustomDateChange={ctrl.handleCustomDateChange}
        onScheduleChange={ctrl.handleScheduleChange}
        onTrigger={ctrl.handleTrigger}
        onStopEntity={ctrl.handleStopEntity}
        onInspectRow={(streamName, tab) => {
          ctrl.handleOpenInspector(streamName, tab);
        }}
        getRowHref={
          workspace?.navigation.getConnectionEntityHref
            ? (row) => workspace.navigation.getConnectionEntityHref?.(connectionId, row.streamName)
            : undefined
        }
        onOpenDiscover={ctrl.handleOpenDiscover}
      />

      <DiscoverEntitiesDialog
        open={ctrl.isDiscoverOpen}
        onOpenChange={ctrl.setIsDiscoverOpen}
        streams={ctrl.discoveredView.data?.streams ?? []}
        subscribedStreamNames={ctrl.activeStreamNames}
        isDiscovering={ctrl.discoverMutation.isPending || ctrl.discoveredView.isLoading}
        isAdding={ctrl.isAddingBatch}
        discoveryProblem={ctrl.discoveryProblem}
        onRefreshDiscovery={ctrl.handleRefreshSchema}
        onAddStreams={ctrl.handleAddDiscoveredEntities}
      />
    </div>
  );
}
