import type { CatalogAppSummary } from './catalog';
import type { Connection } from './connection';
import {
  type BlueprintTriggerModeValue,
  type BlueprintVisibilityValue,
  type ConfigFieldTypeValue,
  ConnectorRole,
  FilterOperator,
  type FilterOperatorValue,
  type JsonRecord,
  type JsonValue,
  ProcessingLane,
  type ProcessingLaneValue,
  type SlotCardinalityValue,
  SlotRole,
  type SlotRoleValue,
  StitchNodeKind,
  type StitchNodeKindValue,
  type StitchRunStatusValue,
  type StitchStatusValue,
} from './enums';

export interface FilterPredicate {
  readonly field: string;
  readonly op: FilterOperatorValue;
  readonly value?: unknown;
}

export interface ConditionGroup {
  readonly all?: readonly StitchCondition[];
  readonly any?: readonly StitchCondition[];
  readonly not?: StitchCondition;
}

export type StitchCondition = FilterPredicate | ConditionGroup;

export function isFilterPredicate(node: unknown): node is FilterPredicate {
  return (
    typeof node === 'object' &&
    node !== null &&
    'field' in node &&
    'op' in node &&
    typeof (node as Record<string, unknown>).field === 'string' &&
    typeof (node as Record<string, unknown>).op === 'string'
  );
}

export function isConditionGroup(node: unknown): node is ConditionGroup {
  if (typeof node !== 'object' || node === null) return false;
  const rec = node as Record<string, unknown>;
  return 'all' in rec || 'any' in rec || 'not' in rec;
}

export function formatStitchConditionSummary(
  condition: StitchCondition | null | undefined,
): string {
  if (!condition) {
    return 'All events';
  }
  if (isFilterPredicate(condition)) {
    if (condition.op === FilterOperator.EXISTS) {
      return `${condition.field} exists`;
    }
    if (condition.op === FilterOperator.IS_NON_EMPTY) {
      return `${condition.field} is non-empty`;
    }
    const valStr = Array.isArray(condition.value)
      ? `[${condition.value.map((v) => String(v)).join(', ')}]`
      : String(condition.value ?? '');
    return `${condition.field} ${condition.op} ${valStr}`;
  }
  if (isConditionGroup(condition)) {
    if (Array.isArray(condition.all) && condition.all.length > 0) {
      return condition.all.map((c) => formatStitchConditionSummary(c)).join(' AND ');
    }
    if (Array.isArray(condition.any) && condition.any.length > 0) {
      return `(${condition.any.map((c) => formatStitchConditionSummary(c)).join(' OR ')})`;
    }
    if (condition.not) {
      return `NOT (${formatStitchConditionSummary(condition.not)})`;
    }
  }
  return 'Custom rule';
}

export interface BlueprintEventRoute {
  readonly canonicalEventType: string;
  readonly targetHandlerId: string;
  readonly idempotencyKeyField: string;
  readonly concurrencyKeyField: string;
}

export interface ConnectionSlotSpec {
  readonly key: string;
  readonly label: string;
  readonly description: string;
  readonly role: SlotRoleValue;
  readonly cardinality: SlotCardinalityValue;
  readonly required: boolean;
  readonly allowedAppIds: readonly string[];
  readonly allowedCategories: readonly string[];
}

export interface BlueprintConfigFieldSpec {
  readonly key: string;
  readonly label: string;
  readonly fieldType: ConfigFieldTypeValue;
  readonly description: string;
  readonly required: boolean;
  readonly defaultValue: JsonValue | undefined;
  readonly enumValues: readonly string[];
  readonly minValue: number | null;
  readonly maxValue: number | null;
}

export interface BlueprintStepSpec {
  readonly stepId: string;
  readonly label: string;
  readonly handlerId: string;
  readonly description: string;
}

export interface BlueprintSummary {
  readonly id: string;
  readonly name: string;
  readonly description: string;
  readonly category: string;
  readonly visibility: BlueprintVisibilityValue;
  readonly processingLane: ProcessingLaneValue;
  readonly triggerMode: BlueprintTriggerModeValue;
  readonly eventRoutes: readonly BlueprintEventRoute[];
  readonly connectionSlots: readonly ConnectionSlotSpec[];
  readonly supportsMappingSpec: boolean;
  readonly mappingTargetSlotKey: string | null;
  readonly supportsFilterCondition: boolean;
  readonly configFields: readonly BlueprintConfigFieldSpec[];
  readonly steps: readonly BlueprintStepSpec[];
  readonly tags: readonly string[];
  readonly version: number;
}

export interface TenantHubEntityField {
  readonly name: string;
  readonly dataType: string;
  readonly nullable: boolean;
  readonly description: string | null;
}

export interface TenantHubEntity {
  readonly entityId: string;
  readonly connectionId: string;
  readonly connectionName: string;
  readonly appId: string;
  readonly streamName: string;
  readonly canonicalEntityType: string | null;
  readonly isCanonical: boolean;
  readonly eventType: string;
  readonly isEnabled: boolean;
  readonly fields: readonly TenantHubEntityField[];
}

export interface StitchNode {
  readonly nodeKey: string;
  readonly label?: string;
  readonly description?: string;
  readonly kind: StitchNodeKindValue;
  readonly stepType: string;
  readonly parents: readonly string[];
  readonly edgeCondition: string;
  readonly effectPolicy: string;
  readonly waitEventKey: string | null;
  readonly queueName: string;
  readonly boundary?: string | null;
  readonly track?: number;
}

export interface Stitch {
  readonly id: string;
  readonly tenantId: string;
  readonly blueprintId: string;
  readonly blueprintVersion: number;
  readonly canonicalEventType: string;
  readonly status: StitchStatusValue;
  readonly isActive: boolean;
  readonly name: string;
  readonly description: string;
  readonly bindings: Readonly<Record<string, readonly string[]>>;
  readonly sourceConnectionEntityId: string | null;
  readonly sourceCanonicalType: string | null;
  readonly mappingSpecId: string | null;
  readonly condition: StitchCondition | null;
  readonly config: JsonRecord;
  readonly idempotencyKeyField: string;
  readonly concurrencyKeyField: string | null;
}

export interface StitchStepRun {
  readonly stepRunId: string;
  readonly nodeKey: string;
  readonly status: string;
  readonly retryCount: number;
  readonly appRetryCount: number;
  readonly internalRetryCount: number;
  readonly iterationCount: number;
  readonly failureCode: string | null;
  readonly failureDetail: string | null;
  readonly createdAt: string;
  readonly finishedAt: string | null;
}

export interface StitchRun {
  readonly runId: string;
  readonly tenantId: string;
  readonly workflowId: string;
  readonly workflowVersion: number;
  readonly stitchId: string | null;
  readonly status: StitchRunStatusValue;
  readonly priority: string;
  readonly concurrencyKey: string | null;
  readonly idempotencyKey: string;
  readonly traceId: string;
  readonly correlationId: string | null;
  readonly failureCode: string | null;
  readonly failureDetail: string | null;
  readonly createdAt: string;
  readonly startedAt: string | null;
  readonly finishedAt: string | null;
  readonly steps: readonly StitchStepRun[];
}

export interface TriggerStitchEventResult {
  readonly startedRunIds: readonly string[];
  readonly deduplicatedRunIds: readonly string[];
  readonly signalledStepIds: readonly string[];
}

export interface RegisterStitchInput {
  readonly blueprintId: string;
  readonly name?: string;
  readonly description?: string;
  readonly bindings: Readonly<Record<string, readonly string[]>>;
  readonly sourceConnectionEntityId?: string | null;
  readonly mappingSpecId?: string | null;
  readonly condition?: StitchCondition | null;
  readonly config?: JsonRecord;
  readonly status?: StitchStatusValue;
}

export interface UpdateStitchInput {
  readonly name?: string;
  readonly description?: string;
  readonly bindings?: Readonly<Record<string, readonly string[]>>;
  readonly sourceConnectionEntityId?: string | null;
  readonly mappingSpecId?: string | null;
  readonly condition?: StitchCondition | null;
  readonly config?: JsonRecord;
  readonly status?: StitchStatusValue;
}

export interface TriggerStitchEventInput {
  readonly stitchId?: string | null;
  readonly canonicalEventType?: string | null;
  readonly payload: JsonRecord;
  readonly eventId?: string | null;
  readonly traceId?: string | null;
  readonly correlationId?: string | null;
}

export interface ListBlueprintsFilter {
  readonly category?: string;
  readonly processingLane?: string;
  readonly search?: string;
}

export interface ListTenantHubEntitiesFilter {
  readonly connectionId?: string;
  readonly enabledOnly?: boolean;
}

export interface ListStitchesFilter {
  readonly connectionId?: string;
  readonly blueprintId?: string;
  readonly status?: StitchStatusValue;
}

export interface ListStitchRunsFilter {
  readonly workflowId?: string;
  readonly stitchId?: string;
  readonly status?: string;
  readonly traceId?: string;
  readonly limit?: number;
}

/**
 * Converts Blueprint static steps into sequential DAG nodes for visual pipeline rendering.
 */
export function buildNodesFromBlueprint(blueprint: BlueprintSummary): readonly StitchNode[] {
  if (blueprint.steps.length === 0) {
    return [
      {
        nodeKey: blueprint.id,
        label: blueprint.name,
        description: blueprint.description,
        kind: StitchNodeKind.TASK,
        stepType: blueprint.name,
        parents: [],
        edgeCondition: 'ON_SUCCESS',
        effectPolicy:
          blueprint.processingLane === ProcessingLane.GEAR_1_TRANSACTIONAL
            ? 'TRANSACTIONAL'
            : 'PURE',
        waitEventKey: null,
        queueName:
          blueprint.processingLane === ProcessingLane.GEAR_2_BATCH_COLUMNAR
            ? 'batch-lane'
            : 'transactional-lane',
      },
    ];
  }

  return blueprint.steps.map((step, index) => ({
    nodeKey: step.stepId,
    label: step.label,
    description: step.description,
    kind: StitchNodeKind.TASK,
    stepType: step.label,
    parents: index > 0 ? [blueprint.steps[index - 1].stepId] : [],
    edgeCondition: 'ON_SUCCESS',
    effectPolicy:
      index === blueprint.steps.length - 1 &&
      blueprint.processingLane === ProcessingLane.GEAR_1_TRANSACTIONAL
        ? 'TRANSACTIONAL'
        : 'PURE',
    waitEventKey: null,
    queueName:
      blueprint.processingLane === ProcessingLane.GEAR_2_BATCH_COLUMNAR
        ? 'batch-lane'
        : 'transactional-lane',
  }));
}

/**
 * Returns deduplicated connection IDs referenced across all slots of a Stitch.
 */
export function collectBoundConnectionIds(stitch: Stitch): readonly string[] {
  const seen = new Set<string>();
  const ordered: string[] = [];
  for (const ids of Object.values(stitch.bindings)) {
    for (const id of ids) {
      if (id && !seen.has(id)) {
        seen.add(id);
        ordered.push(id);
      }
    }
  }
  return ordered;
}

/**
 * Evaluates whether a Connection satisfies a Blueprint ConnectionSlotSpec's constraints.
 */
export function isConnectionEligibleForSlot(
  connection: Connection,
  slot: ConnectionSlotSpec,
  catalogApp?: CatalogAppSummary,
): boolean {
  if (slot.allowedAppIds.length > 0 && !slot.allowedAppIds.includes(connection.appId)) {
    return false;
  }
  if (slot.allowedCategories.length > 0) {
    const appCategory = (catalogApp?.category ?? '').toUpperCase();
    const allowedUpper = slot.allowedCategories.map((c) => c.toUpperCase());
    if (!appCategory || !allowedUpper.includes(appCategory)) {
      return false;
    }
  }
  if (slot.role === SlotRole.DESTINATION) {
    const appRole = catalogApp?.role;
    if (appRole === ConnectorRole.INBOUND_INGRESS || appRole === ConnectorRole.INBOUND_GATEWAY) {
      return false;
    }
  }
  return true;
}

/**
 * Produces the default configuration map from a Blueprint's configFields metadata.
 */
export function resolveDefaultBlueprintConfig(
  blueprint: BlueprintSummary,
): Record<string, unknown> {
  const defaults: Record<string, unknown> = {};
  for (const field of blueprint.configFields) {
    if (field.defaultValue !== undefined && field.defaultValue !== null) {
      defaults[field.key] = field.defaultValue;
    }
  }
  return defaults;
}

/**
 * Formats a Blueprint's processing lane for human-readable UI badges.
 */
export function formatProcessingLaneLabel(lane: ProcessingLaneValue): string {
  if (lane === ProcessingLane.GEAR_2_BATCH_COLUMNAR) {
    return 'High-Volume Batch';
  }
  return 'Transactional';
}

/**
 * Deterministically detects whether a Stitch operates on the transactional lane
 * (requiring cross-system entity reconciliation via Global Entity Map).
 */
export function isTransactionalStitch(
  stitch?: Stitch | null,
  blueprint?: BlueprintSummary | null,
): boolean {
  if (stitch?.mappingSpecId) {
    return true;
  }
  if (blueprint?.processingLane === ProcessingLane.GEAR_1_TRANSACTIONAL) {
    return true;
  }
  return false;
}
