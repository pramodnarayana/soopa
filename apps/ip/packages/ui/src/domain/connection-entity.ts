import type { EntitySyncFromValue, EntitySyncModeValue, EntitySyncScheduleValue } from './enums';

export interface ConnectionEntityField {
  readonly name: string;
  readonly dataType: string;
  readonly nullable: boolean;
  readonly description: string | null;
}

export interface ConnectionEntity {
  readonly entityId: string;
  readonly tenantId: string;
  readonly connectionId: string;
  readonly streamName: string;
  readonly syncMode: EntitySyncModeValue | (string & {});
  readonly schedule: EntitySyncScheduleValue | (string & {});
  readonly syncFrom: EntitySyncFromValue | (string & {});
  readonly syncFromAt: string | null;
  readonly isEnabled: boolean;
  readonly primaryKey: readonly string[];
  readonly fields: readonly ConnectionEntityField[];
  readonly cursorField: string | null;
  readonly cursorValue: string | null;
  readonly canonicalEntityType?: string | null;
  readonly recordsSyncedCount: number;
  readonly lastSyncedAt: string | null;
  readonly createdAt: string;
  readonly updatedAt: string;
}

export interface AddConnectionEntityInput {
  readonly streamName: string;
  readonly syncMode?: EntitySyncModeValue;
  readonly schedule?: EntitySyncScheduleValue;
  readonly syncFrom?: EntitySyncFromValue;
  readonly syncFromAt?: string | null;
  readonly isEnabled?: boolean;
  readonly primaryKey?: readonly string[];
  readonly fields?: readonly ConnectionEntityField[];
  readonly cursorField?: string | null;
  readonly canonicalEntityType?: string | null;
}

export interface UpdateConnectionEntityInput {
  readonly syncMode?: EntitySyncModeValue;
  readonly schedule?: EntitySyncScheduleValue;
  readonly syncFrom?: EntitySyncFromValue;
  readonly syncFromAt?: string | null;
  readonly isEnabled?: boolean;
  readonly canonicalEntityType?: string | null;
}
