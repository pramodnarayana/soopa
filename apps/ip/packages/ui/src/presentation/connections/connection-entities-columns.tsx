import {
  Button,
  Checkbox,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  formatRelativeTime,
  formatUtcTimestamp,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  StatusBadge,
  StatusTone,
  Switch,
} from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import {
  Database,
  Eye,
  MoreHorizontal,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Square,
  Trash2,
} from 'lucide-react';
import React from 'react';
import {
  EntitySyncFrom,
  EntitySyncSchedule,
  SyncRunKind,
  type SyncRunKindValue,
  SyncRunStatus,
} from '../../domain/enums';
import {
  EntityInspectorTab,
  type EntityInspectorTabValue,
  type EntityRow,
  EntityRowLocalStatus,
  formatNextSyncLabel,
  isEntityRunActive,
  SCHEDULE_OPTIONS,
  SYNC_FROM_OPTIONS,
  SYNC_MODE_OPTIONS,
  useLiveClockMs,
} from './connection-entities-types';

function EntityNextSyncLabel({ row }: { readonly row: EntityRow }): React.JSX.Element {
  const isActive = isEntityRunActive(row.status);
  const isFastSchedule =
    row.isEnabled &&
    (row.schedule === EntitySyncSchedule.EVERY_30S || row.schedule === EntitySyncSchedule.EVERY_1M);
  const isScheduled = row.isEnabled && row.schedule !== EntitySyncSchedule.MANUAL;
  const nowMs = useLiveClockMs(isActive || isFastSchedule ? 1_000 : isScheduled ? 15_000 : null);
  return (
    <span className="block pl-0.5 text-[10px] text-muted-foreground">
      {formatNextSyncLabel(row, nowMs)}
    </span>
  );
}

export type PendingEntityAction =
  | { readonly kind: 'reset'; readonly streamName: string }
  | { readonly kind: 'remove'; readonly streamName: string };

export interface BuildConnectionEntitiesColumnsOptions {
  readonly isAuthPending: boolean;
  readonly canWriteFlows: boolean;
  readonly canTriggerSync: boolean;
  readonly isSyncingAll: boolean;
  readonly isTriggerPending: boolean;
  readonly stoppingStreamName: string | null;
  readonly resetPendingStream: string | null;
  readonly removePendingStream: string | null;
  readonly selectedStreams: ReadonlySet<string>;
  readonly allVisibleSelected: boolean;
  readonly someVisibleSelected: boolean;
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
  readonly onRequestPendingAction: (action: PendingEntityAction) => void;
}

export function buildConnectionEntitiesColumns({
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
  onRequestPendingAction,
}: BuildConnectionEntitiesColumnsOptions): ColumnDef<EntityRow>[] {
  const columns: ColumnDef<EntityRow>[] = [];

  if (canTriggerSync) {
    columns.push({
      id: 'select',
      header: () => (
        <Checkbox
          checked={allVisibleSelected ? true : someVisibleSelected ? 'indeterminate' : false}
          onCheckedChange={onToggleSelectAll}
          aria-label="Select all entities"
        />
      ),
      cell: ({ row }) => (
        <Checkbox
          checked={row.original.isEnabled && selectedStreams.has(row.original.streamName)}
          disabled={!row.original.isEnabled}
          onCheckedChange={() => onToggleStream(row.original.streamName)}
          aria-label={`Select ${row.original.streamName}`}
        />
      ),
    });
  }

  columns.push(
    {
      id: 'enabled',
      header: 'Active',
      cell: ({ row }) => (
        <Switch
          checked={row.original.isEnabled}
          disabled={!canWriteFlows}
          aria-label={`Toggle sync for ${row.original.streamName}`}
          onCheckedChange={(checked) =>
            void onToggleEnabled(row.original.streamName, Boolean(checked))
          }
        />
      ),
    },
    {
      accessorKey: 'streamName',
      header: 'Entity',
      cell: ({ row }) => {
        const canonicalType = row.original.canonicalEntityType;
        return (
          <div className="flex flex-col items-start gap-0.5">
            <button
              type="button"
              onClick={() => onInspectRow(row.original.streamName, EntityInspectorTab.DATA)}
              aria-label={`Inspect ${row.original.streamName}`}
              className={`font-mono text-xs font-semibold text-left transition-colors hover:text-primary hover:underline ${
                row.original.isEnabled ? 'text-foreground' : 'text-muted-foreground'
              }`}
            >
              {row.original.streamName}
            </button>
            <span className="text-[10px] font-mono text-muted-foreground">
              {canonicalType ? `Canonical: ${canonicalType}` : 'Replica Only (1-to-1)'}
            </span>
          </div>
        );
      },
    },
    {
      id: 'syncConfig',
      header: 'Sync Mode & From',
      cell: ({ row }) => {
        const modeLabel =
          SYNC_MODE_OPTIONS.find((opt) => opt.value === row.original.syncMode)?.label ??
          row.original.syncMode;
        const fromValue = row.original.syncFrom;
        const fromLabel =
          SYNC_FROM_OPTIONS.find((opt) => opt.value === fromValue)?.label ?? fromValue;
        const isCustom = fromValue === EntitySyncFrom.CUSTOM;
        const customDateValue = row.original.syncFromAt ? row.original.syncFromAt.slice(0, 10) : '';

        return (
          <div className="flex flex-wrap items-center gap-1.5">
            <Select
              value={row.original.syncMode}
              disabled={!canWriteFlows}
              onValueChange={(val) => void onSyncModeChange(row.original.streamName, val)}
            >
              <SelectTrigger
                aria-label={`Sync mode for ${row.original.streamName}`}
                className="h-7 w-28 text-xs"
              >
                <SelectValue>{modeLabel}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                {SYNC_MODE_OPTIONS.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>

            <Select
              value={fromValue}
              disabled={!canWriteFlows}
              onValueChange={(val) => void onSyncFromChange(row.original, val)}
            >
              <SelectTrigger
                aria-label={`Sync from for ${row.original.streamName}`}
                className="h-7 w-28 text-xs"
              >
                <SelectValue>{fromLabel}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                {SYNC_FROM_OPTIONS.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>

            {isCustom ? (
              <Input
                type="date"
                disabled={!canWriteFlows}
                aria-label={`Custom sync start date for ${row.original.streamName}`}
                value={customDateValue}
                onChange={(e) => void onCustomDateChange(row.original.streamName, e.target.value)}
                className="h-7 w-32 text-xs px-2"
              />
            ) : null}
          </div>
        );
      },
    },
    {
      id: 'schedule',
      header: 'Schedule',
      cell: ({ row }) => {
        const selectedScheduleLabel =
          SCHEDULE_OPTIONS.find((opt) => opt.value === row.original.schedule)?.label ??
          row.original.schedule;
        return (
          <div className="space-y-0.5">
            <Select
              value={row.original.schedule}
              disabled={!canWriteFlows}
              onValueChange={(val) => void onScheduleChange(row.original.streamName, val)}
            >
              <SelectTrigger
                aria-label={`Sync schedule for ${row.original.streamName}`}
                className="h-7 w-36 text-xs"
              >
                <SelectValue>{selectedScheduleLabel}</SelectValue>
              </SelectTrigger>
              <SelectContent>
                {SCHEDULE_OPTIONS.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <EntityNextSyncLabel row={row.original} />
          </div>
        );
      },
    },
    {
      accessorKey: 'status',
      header: 'Status & Freshness',
      cell: ({ row }) => {
        const isPaused = !row.original.isEnabled;
        const status = row.original.status;
        let badge: React.JSX.Element;
        if (isPaused) {
          badge = <StatusBadge label="PAUSED" tone={StatusTone.NEUTRAL} />;
        } else if (
          status === EntityRowLocalStatus.UNSYNCED &&
          row.original.recordsSyncedCount === 0
        ) {
          badge = <StatusBadge label="READY" tone={StatusTone.NEUTRAL} />;
        } else if (status === SyncRunStatus.PENDING) {
          badge = <StatusBadge label="PENDING" tone={StatusTone.WARNING} />;
        } else if (status === SyncRunStatus.RUNNING) {
          badge = <StatusBadge label="SYNCING" tone={StatusTone.REPLAY} />;
        } else if (status === SyncRunStatus.SUCCEEDED) {
          badge = <StatusBadge label="SUCCEEDED" tone={StatusTone.HEALTHY} />;
        } else if (status === SyncRunStatus.FAILED) {
          badge = <StatusBadge label="FAILED" tone={StatusTone.CRITICAL} />;
        } else {
          badge = <StatusBadge label={status} tone={StatusTone.NEUTRAL} />;
        }

        return (
          <div className="space-y-0.5">
            {badge}
            <span
              title={formatUtcTimestamp(row.original.lastSyncedAt)}
              className="block text-[10px] text-muted-foreground"
            >
              {row.original.lastSyncedAt
                ? `Synced ${formatRelativeTime(row.original.lastSyncedAt)}`
                : 'Never synced'}
            </span>
            {row.original.latestErrorMessage ? (
              <p
                title={row.original.latestErrorMessage}
                className="max-w-[180px] truncate text-[10px] text-destructive"
              >
                {row.original.latestErrorMessage}
              </p>
            ) : null}
          </div>
        );
      },
    },
    {
      accessorKey: 'recordsSyncedCount',
      header: 'Records',
      cell: ({ row }) => (
        <button
          type="button"
          onClick={() => onInspectRow(row.original.streamName, EntityInspectorTab.DATA)}
          aria-label={`View ${row.original.recordsSyncedCount} synced records for ${row.original.streamName}`}
          className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 font-mono text-xs tabular-nums text-foreground transition-colors hover:bg-muted hover:text-primary"
        >
          <Database aria-hidden="true" className="h-3 w-3 text-muted-foreground" />
          <span>{row.original.recordsSyncedCount.toLocaleString()}</span>
        </button>
      ),
    },
    {
      id: 'actions',
      header: 'Actions',
      cell: ({ row }) => {
        const forcedKind =
          row.original.syncMode === SyncRunKind.FULL_REFRESH
            ? SyncRunKind.FULL_REFRESH
            : SyncRunKind.INCREMENTAL;
        const canResetCheckpoint =
          row.original.recordsSyncedCount > 0 || row.original.cursorValue !== null;
        const isRowActive = isEntityRunActive(row.original.status);
        const isDisabledSync =
          isAuthPending ||
          isTriggerPending ||
          isSyncingAll ||
          isRowActive ||
          !row.original.isEnabled;

        const isStoppingThisRow = stoppingStreamName === row.original.streamName;
        const canStopActiveRun = Boolean(canTriggerSync && isRowActive && row.original.activeRunId);
        const canStopSchedule = Boolean(
          canWriteFlows && row.original.schedule !== EntitySyncSchedule.MANUAL,
        );
        const canStopRow = canStopActiveRun || canStopSchedule;

        return (
          <div className="flex items-center gap-1.5">
            {canTriggerSync ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={isDisabledSync}
                onClick={() => void onTrigger(row.original.streamName, forcedKind)}
                className="h-7 gap-1 text-xs"
              >
                <Play aria-hidden="true" className="h-3 w-3" />
                <span>{isRowActive ? 'Syncing...' : 'Sync'}</span>
              </Button>
            ) : null}

            {canWriteFlows ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                aria-label={
                  row.original.isEnabled
                    ? `Pause ${row.original.streamName}`
                    : `Resume ${row.original.streamName}`
                }
                onClick={() =>
                  void onToggleEnabled(row.original.streamName, !row.original.isEnabled)
                }
                className="h-7 gap-1 text-xs"
              >
                {row.original.isEnabled ? (
                  <>
                    <Pause aria-hidden="true" className="h-3 w-3" />
                    <span>Pause</span>
                  </>
                ) : (
                  <>
                    <Play aria-hidden="true" className="h-3 w-3" />
                    <span>Resume</span>
                  </>
                )}
              </Button>
            ) : null}

            {canTriggerSync || canWriteFlows ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={!canStopRow || isStoppingThisRow}
                aria-label={`Stop sync for ${row.original.streamName}`}
                title={
                  canStopRow
                    ? 'Stop active sync run and clear automatic schedule'
                    : 'No active sync run or automatic schedule to stop'
                }
                onClick={() => void onStopEntity(row.original)}
                className="h-7 gap-1 border-destructive/40 text-xs text-destructive hover:bg-destructive/10 hover:text-destructive disabled:border-border disabled:text-muted-foreground"
              >
                <Square aria-hidden="true" className="h-2.5 w-2.5 fill-current" />
                <span>{isStoppingThisRow ? 'Stopping...' : 'Stop'}</span>
              </Button>
            ) : null}

            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  aria-label={`More actions for ${row.original.streamName}`}
                  className="h-7 w-7 p-0 text-foreground"
                >
                  <MoreHorizontal aria-hidden="true" className="h-4 w-4" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-48">
                <DropdownMenuItem
                  onSelect={() => onInspectRow(row.original.streamName, EntityInspectorTab.DATA)}
                >
                  <Eye aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                  <span>Inspect Entity</span>
                </DropdownMenuItem>
                {canTriggerSync ? (
                  <DropdownMenuItem
                    disabled={isDisabledSync}
                    onSelect={() =>
                      void onTrigger(row.original.streamName, SyncRunKind.FULL_REFRESH)
                    }
                  >
                    <RefreshCw aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    <span>Run Full Refresh</span>
                  </DropdownMenuItem>
                ) : null}
                {canWriteFlows && canResetCheckpoint ? (
                  <DropdownMenuItem
                    disabled={resetPendingStream === row.original.streamName}
                    onSelect={() =>
                      onRequestPendingAction({ kind: 'reset', streamName: row.original.streamName })
                    }
                  >
                    <RotateCcw aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                    <span>Reset Checkpoint</span>
                  </DropdownMenuItem>
                ) : null}
                {canWriteFlows ? (
                  <>
                    <DropdownMenuSeparator />
                    <DropdownMenuItem
                      disabled={removePendingStream === row.original.streamName}
                      onSelect={() =>
                        onRequestPendingAction({
                          kind: 'remove',
                          streamName: row.original.streamName,
                        })
                      }
                      className="text-destructive focus:text-destructive"
                    >
                      <Trash2 aria-hidden="true" className="mr-2 h-3.5 w-3.5" />
                      <span>Remove Entity</span>
                    </DropdownMenuItem>
                  </>
                ) : null}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        );
      },
    },
  );

  return columns;
}
