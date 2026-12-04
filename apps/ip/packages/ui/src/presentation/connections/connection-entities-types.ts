import type { ConnectionEntityField } from '../../domain/connection-entity';
import {
  EntitySyncFrom,
  type EntitySyncFromValue,
  EntitySyncSchedule,
  type EntitySyncScheduleValue,
  type SyncRunKindValue,
} from '../../domain/enums';

export const EntityRowLocalStatus = {
  UNSYNCED: 'UNSYNCED',
} as const;

export function isEntitySyncScheduleValue(value: string): value is EntitySyncScheduleValue {
  return Object.values(EntitySyncSchedule).some((item) => item === value);
}

export function isEntitySyncFromValue(value: string): value is EntitySyncFromValue {
  return Object.values(EntitySyncFrom).some((item) => item === value);
}

export const SCHEDULE_OPTIONS: readonly {
  readonly value: EntitySyncScheduleValue;
  readonly label: string;
}[] = [
  { value: EntitySyncSchedule.MANUAL, label: 'Manual' },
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

export interface EntityRow {
  readonly entityId: string;
  readonly streamName: string;
  readonly syncMode: SyncRunKindValue | (string & {});
  readonly schedule: EntitySyncScheduleValue | (string & {});
  readonly syncFrom: EntitySyncFromValue | (string & {});
  readonly syncFromAt: string | null;
  readonly isEnabled: boolean;
  readonly primaryKey: readonly string[];
  readonly fields: readonly ConnectionEntityField[];
  readonly status: string;
  readonly cursorField: string | null;
  readonly cursorValue: string | null;
  readonly recordsSyncedCount: number;
  readonly lastSyncedAt: string | null;
}
