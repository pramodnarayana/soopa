import {
  type ApiProblem,
  Button,
  Input,
  SearchableSelect,
  type SearchableSelectOption,
} from '@soopa/ui';
import { Play, Search, ShieldAlert } from 'lucide-react';
import React, { useMemo } from 'react';
import type { Connection } from '../../domain/connection';
import { ConnectionEntitiesTable } from './ConnectionEntitiesTable';
import { ConnectionSyncRunsSection } from './ConnectionSyncRunsSection';
import {
  reconcileSelectedStreamNames,
  useConnectionEntitiesSyncController,
} from './useConnectionEntitiesSyncController';

export { reconcileSelectedStreamNames };

export interface ConnectionEntitiesSyncTabProps {
  readonly connectionId: string;
  readonly connection?: Connection;
  readonly onInspectEntity?: (entityName: string) => void;
  readonly onOpenTrace: (traceId: string) => void;
  readonly onProblem: (problem: ApiProblem | null) => void;
  readonly initialExpandedEntity?: string | null;
}

export function ConnectionEntitiesSyncTab({
  connectionId,
  connection,
  onInspectEntity,
  onOpenTrace,
  onProblem,
  initialExpandedEntity,
}: ConnectionEntitiesSyncTabProps): React.JSX.Element {
  const ctrl = useConnectionEntitiesSyncController({
    connectionId,
    connection,
    onProblem,
    initialExpandedEntity,
  });

  const availableDiscoveredOptions = useMemo<readonly SearchableSelectOption[]>(() => {
    const discoveredStreams = ctrl.discoveredView.data?.streams ?? [];
    return discoveredStreams
      .filter((st) => !ctrl.activeStreamNames.has(st.name))
      .map((st) => ({
        value: st.name,
        label: (
          <div className="flex items-center justify-between w-full">
            <span className="font-mono text-xs font-semibold">{st.name}</span>
            <span className="text-[10px] text-muted-foreground uppercase ml-2">
              {st.supportedSyncModes[0] ?? 'SYNC'}
            </span>
          </div>
        ),
        searchString: st.name,
      }));
  }, [ctrl.discoveredView.data?.streams, ctrl.activeStreamNames]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-foreground">Entities</h2>
        {ctrl.canTriggerSync ? (
          <div className="flex flex-wrap items-center gap-2">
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
          </div>
        ) : null}
      </div>

      {ctrl.isAuthPending ? (
        <div className="flex items-center gap-2 rounded-lg border border-[var(--status-warning-border)] bg-[var(--status-warning-bg)] px-3 py-2 text-xs text-[var(--status-warning-fg)]">
          <ShieldAlert aria-hidden="true" className="h-4 w-4 shrink-0" />
          <span>Authentication Pending</span>
        </div>
      ) : null}

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex flex-wrap items-center gap-3">
          {ctrl.canWriteFlows ? (
            <div className="w-72">
              <SearchableSelect
                value=""
                onChange={(streamName) => void ctrl.handleSelectDiscoveredEntity(streamName)}
                onOpenChange={ctrl.handleDiscoverDropdownOpenChange}
                options={availableDiscoveredOptions}
                portaled={true}
                placeholder="Discover Entities..."
                searchPlaceholder="Search entities..."
                loading={
                  ctrl.discoverMutation.isPending ||
                  ctrl.addEntityMutation.isPending ||
                  ctrl.bindStreamTransformationMutation.isPending
                }
                loadingText="Discovering entities..."
                disabled={ctrl.isAuthPending}
                emptyText={
                  (ctrl.discoveredView.data?.streams.length ?? 0) > 0
                    ? 'All discovered entities added'
                    : 'No entities found'
                }
              />
            </div>
          ) : null}

          <div className="relative w-64">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              aria-label="Search subscribed entities"
              value={ctrl.search}
              onChange={(e) => ctrl.setSearch(e.target.value)}
              placeholder="Search Entities"
              className="h-10 pl-8 text-xs font-mono rounded-xl"
            />
          </div>
        </div>

        <span className="text-xs text-muted-foreground tabular-nums">
          {ctrl.selectedStreams.size} of {ctrl.entityRows.length} selected
        </span>
      </div>

      <ConnectionEntitiesTable
        connectionId={connectionId}
        rows={ctrl.filteredEntityRows}
        transformations={ctrl.transformationsView.data ?? []}
        isLoading={ctrl.entitiesView.isLoading}
        isAuthPending={ctrl.isAuthPending}
        canWriteFlows={ctrl.canWriteFlows}
        canTriggerSync={ctrl.canTriggerSync}
        isSyncingAll={ctrl.isSyncingAll}
        isTriggerPending={ctrl.triggerMutation.isPending}
        resetPendingStream={
          ctrl.resetCheckpointMutation.isPending
            ? (ctrl.resetCheckpointMutation.variables ?? null)
            : null
        }
        removePendingStream={
          ctrl.removeEntityMutation.isPending ? (ctrl.removeEntityMutation.variables ?? null) : null
        }
        selectedStreams={ctrl.selectedStreams}
        expandedStreams={ctrl.expandedStreams}
        allVisibleSelected={ctrl.allVisibleSelected}
        onToggleSelectAll={ctrl.toggleSelectAll}
        onToggleStream={ctrl.toggleStream}
        onToggleExpanded={ctrl.toggleRowExpanded}
        onSyncFromChange={ctrl.handleSyncFromChange}
        onCustomDateChange={ctrl.handleCustomDateChange}
        onScheduleChange={ctrl.handleScheduleChange}
        onTrigger={ctrl.handleTrigger}
        onResetCheckpoint={ctrl.handleResetCheckpoint}
        onRemoveEntity={ctrl.handleRemoveEntity}
        onInspectEntity={onInspectEntity}
        onOpenTrace={onOpenTrace}
        onOpenMapper={ctrl.handleOpenMapper}
      />

      <ConnectionSyncRunsSection
        runs={ctrl.runsView.data ?? []}
        isLoading={ctrl.runsView.isLoading}
        onOpenTrace={onOpenTrace}
      />
    </div>
  );
}
