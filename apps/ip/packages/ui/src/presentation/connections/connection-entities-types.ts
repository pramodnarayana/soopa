import { useEffect, useState } from 'react';
import type { ConnectionEntityField } from '../../domain/connection-entity';
import {
  EntitySyncFrom,
  type EntitySyncFromValue,
  EntitySyncMode,
  type EntitySyncModeValue,
  EntitySyncSchedule,
  type EntitySyncScheduleValue,
  SyncRunStatus,
} from '../../domain/enums';

export const EntityRowLocalStatus = {
  UNSYNCED: 'UNSYNCED',
} as const;

export const EntityInspectorTab = {
  DATA: 'data',
  SCHEMA: 'schema',
  RUNS: 'runs',
  SETTINGS: 'settings',
} as const;

export type EntityInspectorTabValue = (typeof EntityInspectorTab)[keyof typeof EntityInspectorTab];

export function isEntitySyncScheduleValue(value: string): value is EntitySyncScheduleValue {
  return Object.values(EntitySyncSchedule).some((item) => item === value);
}

export function isEntitySyncFromValue(value: string): value is EntitySyncFromValue {
  return Object.values(EntitySyncFrom).some((item) => item === value);
}

export function isSyncModeValue(value: string): value is EntitySyncModeValue {
  return value === EntitySyncMode.INCREMENTAL || value === EntitySyncMode.FULL_REFRESH;
}

export const SYNC_MODE_OPTIONS: readonly {
  readonly value: EntitySyncModeValue;
  readonly label: string;
}[] = [
  { value: EntitySyncMode.INCREMENTAL, label: 'Incremental' },
  { value: EntitySyncMode.FULL_REFRESH, label: 'Full Refresh' },
];

export const SCHEDULE_OPTIONS: readonly {
  readonly value: EntitySyncScheduleValue;
  readonly label: string;
}[] = [
  { value: EntitySyncSchedule.MANUAL, label: 'Manual' },
  { value: EntitySyncSchedule.EVERY_30S, label: 'Every 30 seconds' },
  { value: EntitySyncSchedule.EVERY_1M, label: 'Every 1 minute' },
  { value: EntitySyncSchedule.EVERY_5M, label: 'Every 5 minutes' },
  { value: EntitySyncSchedule.EVERY_15M, label: 'Every 15 minutes' },
  { value: EntitySyncSchedule.HOURLY, label: 'Hourly' },
  { value: EntitySyncSchedule.EVERY_6H, label: 'Every 6 hours' },
  { value: EntitySyncSchedule.DAILY, label: 'Daily' },
];

export const SYNC_FROM_OPTIONS: readonly {
  readonly value: EntitySyncFromValue;
  readonly label: string;
}[] = [
  { value: EntitySyncFrom.ALL, label: 'All' },
  { value: EntitySyncFrom.LAST_90D, label: 'Last 90 Days' },
  { value: EntitySyncFrom.LAST_30D, label: 'Last 30 Days' },
  { value: EntitySyncFrom.LAST_7D, label: 'Last 7 Days' },
  { value: EntitySyncFrom.LAST_24H, label: 'Last 24 Hours' },
  { value: EntitySyncFrom.CUSTOM, label: 'Specific Date' },
];

const SCHEDULE_INTERVAL_SECONDS: Readonly<Record<string, number>> = {
  [EntitySyncSchedule.EVERY_30S]: 30,
  [EntitySyncSchedule.EVERY_1M]: 60,
  [EntitySyncSchedule.EVERY_5M]: 300,
  [EntitySyncSchedule.EVERY_15M]: 900,
  [EntitySyncSchedule.HOURLY]: 3600,
  [EntitySyncSchedule.EVERY_6H]: 21600,
  [EntitySyncSchedule.DAILY]: 86400,
};

export function isEntityRunActive(status: string): boolean {
  return status === SyncRunStatus.PENDING || status === SyncRunStatus.RUNNING;
}

export function useLiveClockMs(intervalMs: number | null): number {
  const [nowMs, setNowMs] = useState<number>(() => Date.now());
  useEffect(() => {
    if (intervalMs === null || intervalMs <= 0) return;
    const handle = setInterval(() => {
      setNowMs(Date.now());
    }, intervalMs);
    return () => clearInterval(handle);
  }, [intervalMs]);
  return nowMs;
}

export function formatNextSyncLabel(
  row: Pick<EntityRow, 'isEnabled' | 'schedule' | 'lastSyncedAt' | 'status'>,
  nowMs: number = Date.now(),
): string {
  if (!row.isEnabled) return 'Paused';
  if (isEntityRunActive(row.status)) return 'Running now';
  if (row.schedule === EntitySyncSchedule.MANUAL) return 'On demand';
  const intervalSec = SCHEDULE_INTERVAL_SECONDS[row.schedule];
  if (!intervalSec) return 'Scheduled';
  if (!row.lastSyncedAt) return 'Due on next poll';
  const lastMs = Date.parse(row.lastSyncedAt);
  if (Number.isNaN(lastMs)) return 'Scheduled';
  const remainingSec = Math.ceil((lastMs + intervalSec * 1000 - nowMs) / 1000);
  if (remainingSec <= 0) return 'Due now';
  if (remainingSec < 60) return `Next in ~${remainingSec}s`;
  const remainingMin = Math.ceil(remainingSec / 60);
  if (remainingMin < 60) return `Next in ~${remainingMin}m`;
  const remainingHr = Math.ceil(remainingMin / 60);
  return `Next in ~${remainingHr}h`;
}

export function formatRunDuration(
  startedAt: string | null,
  finishedAt: string | null,
  nowMs: number = Date.now(),
): string {
  if (!startedAt) return '—';
  const startMs = Date.parse(startedAt);
  if (Number.isNaN(startMs)) return '—';
  const endMs = finishedAt ? Date.parse(finishedAt) : nowMs;
  if (Number.isNaN(endMs)) return '—';
  const elapsedMs = Math.max(0, endMs - startMs);
  if (elapsedMs < 1000) return `${elapsedMs}ms`;
  if (elapsedMs < 60000) return `${(elapsedMs / 1000).toFixed(1)}s`;
  const mins = Math.floor(elapsedMs / 60000);
  const secs = Math.floor((elapsedMs % 60000) / 1000);
  return `${mins}m ${secs}s`;
}

export interface EntityRow {
  readonly entityId: string;
  readonly streamName: string;
  readonly canonicalEntityType: string | null;
  readonly syncMode: EntitySyncModeValue | (string & {});
  readonly schedule: EntitySyncScheduleValue | (string & {});
  readonly syncFrom: EntitySyncFromValue | (string & {});
  readonly syncFromAt: string | null;
  readonly isEnabled: boolean;
  readonly primaryKey: readonly string[];
  readonly fields: readonly ConnectionEntityField[];
  readonly status: string;
  readonly activeRunId: string | null;
  readonly latestErrorMessage: string | null;
  readonly latestTraceId: string | null;
  readonly cursorField: string | null;
  readonly cursorValue: string | null;
  readonly recordsSyncedCount: number;
  readonly lastSyncedAt: string | null;
}
