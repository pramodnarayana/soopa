import {
  Button,
  Checkbox,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  StatusBadge,
  StatusTone,
} from '@soopa/ui';
import type { ColumnDef } from '@tanstack/react-table';
import {
  ChevronDown,
  ChevronRight,
  Database,
  GitFork,
  Play,
  RotateCcw,
  Trash2,
} from 'lucide-react';
import React from 'react';
import {
  EntitySyncFrom,
  SyncRunKind,
  type SyncRunKindValue,
  SyncRunStatus,
} from '../../domain/enums';
import type { Transformation } from '../../domain/transformation';
import {
  type EntityRow,
  EntityRowLocalStatus,
  SCHEDULE_OPTIONS,
  SYNC_FROM_OPTIONS,
} from './connection-entities-types';

export type PendingEntityAction =
  | { readonly kind: 'reset'; readonly streamName: string }
  | { readonly kind: 'remove'; readonly streamName: string };

export interface BuildConnectionEntitiesColumnsOptions {
  readonly transformations: readonly Transformation[];
  readonly isAuthPending: boolean;
  readonly canWriteFlows: boolean;
  readonly canTriggerSync: boolean;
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
  readonly onInspectEntity?: (entityName: string) => void;
  readonly onOpenMapper?: (streamName: string) => void;
  readonly onRequestPendingAction: (action: PendingEntityAction) => void;
}

export function buildConnectionEntitiesColumns({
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
  onRequestPendingAction,
}: BuildConnectionEntitiesColumnsOptions): ColumnDef<EntityRow>[] {
  const columns: ColumnDef<EntityRow>[] = [];

  if (canTriggerSync) {
    columns.push({
      id: 'select',
      header: () => (
        <Checkbox
          checked={allVisibleSelected ? true : selectedStreams.size > 0 ? 'indeterminate' : false}
          onCheckedChange={onToggleSelectAll}
          aria-label="Select all entities"
        />
      ),
      cell: ({ row }) => (
        <Checkbox
          checked={selectedStreams.has(row.original.streamName)}
          onCheckedChange={() => onToggleStream(row.original.streamName)}
          aria-label={`Select ${row.original.streamName}`}
        />
      ),
    });
  }

  columns.push(
    {
      accessorKey: 'streamName',
      header: 'Entity',
      cell: ({ row }) => {
        const isExpanded = expandedStreams.has(row.original.streamName);
        return (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            aria-expanded={isExpanded}
            aria-label={`${row.original.streamName} schema fields`}
            onClick={() => onToggleExpanded(row.original.streamName)}
            className="h-7 px-1.5 -ml-1.5 gap-1.5 font-mono font-semibold text-foreground hover:bg-muted/60"
          >
            {isExpanded ? (
              <ChevronDown
                aria-hidden="true"
                className="h-3.5 w-3.5 text-muted-foreground shrink-0"
              />
            ) : (
              <ChevronRight
                aria-hidden="true"
                className="h-3.5 w-3.5 text-muted-foreground shrink-0"
              />
            )}
            <span>{row.original.streamName}</span>
          </Button>
        );
      },
    },
    {
      id: 'syncFrom',
      header: 'Sync From',
      cell: ({ row }) => {
        const selectedValue = row.original.syncFrom;
        const selectedLabel =
          SYNC_FROM_OPTIONS.find((opt) => opt.value === selectedValue)?.label ?? selectedValue;
        const isCustom = selectedValue === EntitySyncFrom.CUSTOM;
        const customDateValue = row.original.syncFromAt ? row.original.syncFromAt.slice(0, 10) : '';
        return (
          <div className="flex items-center gap-2">
            <Select
              value={selectedValue}
              disabled={!canWriteFlows}
              onValueChange={(val) => void onSyncFromChange(row.original, val)}
            >
              <SelectTrigger
                aria-label={`Sync from for ${row.original.streamName}`}
                className="h-7 w-32 text-xs"
              >
                <SelectValue>{selectedLabel}</SelectValue>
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
                className="h-7 w-36 text-xs px-2"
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
        );
      },
    },
    {
      id: 'normalization',
      header: 'Normalization',
      cell: ({ row }) => {
        const binding = transformations.find((t) => t.stream === row.original.streamName);
        if (!binding) {
          return <span className="text-xs text-muted-foreground font-mono">—</span>;
        }
        return (
          <StatusBadge
            label={`${binding.transformationId} v${binding.transformationVersion}`}
            tone={StatusTone.HEALTHY}
          />
        );
      },
    },
    {
      accessorKey: 'status',
      header: 'Status',
      cell: ({ row }) => {
        if (
          row.original.status === EntityRowLocalStatus.UNSYNCED &&
          row.original.recordsSyncedCount === 0
        ) {
          return <span className="text-xs text-muted-foreground font-mono">—</span>;
        }
        if (row.original.status === SyncRunStatus.RUNNING) {
          return <StatusBadge label="SYNCING" tone={StatusTone.WARNING} />;
        }
        if (row.original.status === SyncRunStatus.SUCCEEDED) {
          return <StatusBadge label="SUCCEEDED" tone={StatusTone.HEALTHY} />;
        }
        if (row.original.status === SyncRunStatus.FAILED) {
          return <StatusBadge label="FAILED" tone={StatusTone.CRITICAL} />;
        }
        return <StatusBadge label={row.original.status} tone={StatusTone.NEUTRAL} />;
      },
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
        return (
          <div className="flex items-center gap-1.5">
            {canTriggerSync ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={isAuthPending || isTriggerPending || isSyncingAll}
                onClick={() => void onTrigger(row.original.streamName, forcedKind)}
                className="h-7 gap-1 text-xs"
              >
                <Play aria-hidden="true" className="h-3 w-3" />
                <span>Sync</span>
              </Button>
            ) : null}
            <Button
              type="button"
              variant={expandedStreams.has(row.original.streamName) ? 'secondary' : 'ghost'}
              size="sm"
              aria-expanded={expandedStreams.has(row.original.streamName)}
              aria-label={`Inspect data for ${row.original.streamName}`}
              onClick={() => {
                const willExpand = !expandedStreams.has(row.original.streamName);
                onToggleExpanded(row.original.streamName);
                if (willExpand && onInspectEntity) {
                  onInspectEntity(row.original.streamName);
                }
              }}
              className="h-7 gap-1 text-xs text-brand-ink font-medium"
            >
              <Database aria-hidden="true" className="h-3 w-3" />
              <span>Data</span>
            </Button>
            {onOpenMapper && canWriteFlows ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                aria-label={`Stitch and map fields for ${row.original.streamName}`}
                onClick={() => onOpenMapper(row.original.streamName)}
                className="h-7 gap-1 text-xs text-brand-ink font-medium"
              >
                <GitFork aria-hidden="true" className="h-3 w-3" />
                <span>Stitch</span>
              </Button>
            ) : null}
            {canWriteFlows && canResetCheckpoint ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={resetPendingStream === row.original.streamName}
                onClick={() =>
                  onRequestPendingAction({ kind: 'reset', streamName: row.original.streamName })
                }
                className="h-7 gap-1 text-xs text-muted-foreground hover:text-foreground"
              >
                <RotateCcw aria-hidden="true" className="h-3 w-3" />
                <span>Reset</span>
              </Button>
            ) : null}
            {canWriteFlows ? (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                aria-label={`Remove ${row.original.streamName}`}
                disabled={removePendingStream === row.original.streamName}
                onClick={() =>
                  onRequestPendingAction({ kind: 'remove', streamName: row.original.streamName })
                }
                className="h-7 px-2 text-xs text-destructive hover:text-destructive"
              >
                <Trash2 aria-hidden="true" className="h-3 w-3" />
              </Button>
            ) : null}
          </div>
        );
      },
    },
  );

  return columns;
}
