import {
  FilterOperator,
  type FilterOperatorValue,
  type JsonRecord,
  type StitchNodeKindValue,
  type StitchRunStatusValue,
} from './enums';

export interface HandlerSpecSummary {
  readonly id: string;
  readonly name: string;
  readonly description: string;
  readonly priority: string;
  readonly timeoutSeconds: number;
  readonly tags: readonly string[];
}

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

export interface StitchNode {
  readonly nodeKey: string;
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

export interface StitchDefinition {
  readonly workflowId: string;
  readonly version: number;
  readonly defaultPriority: string;
  readonly description: string;
  readonly nodes: readonly StitchNode[];
}

export interface Stitch {
  readonly id: string;
  readonly name?: string;
  readonly description?: string;
  readonly targetConnectionId?: string | null;
  readonly mappingSpecId?: string | null;
  readonly condition?: StitchCondition | null;
  readonly tenantId: string;
  readonly workflowId: string;
  readonly canonicalEventType: string;
  readonly idempotencyKeyField: string;
  readonly concurrencyKeyField: string | null;
  readonly isActive: boolean;
  readonly linkedStitchId?: string | null;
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
  readonly stitchId?: string | null;
  readonly name?: string;
  readonly description?: string;
  readonly targetConnectionId?: string | null;
  readonly mappingSpecId?: string | null;
  readonly condition?: StitchCondition | null;
  readonly workflowId: string;
  readonly canonicalEventType: string;
  readonly idempotencyKeyField: string;
  readonly concurrencyKeyField?: string | null;
  readonly isActive: boolean;
  readonly linkedStitchId?: string | null;
}

export interface UpdateStitchInput {
  readonly name?: string;
  readonly description?: string;
  readonly targetConnectionId?: string | null;
  readonly mappingSpecId?: string | null;
  readonly condition?: StitchCondition | null;
  readonly isActive?: boolean;
}

export interface TriggerStitchEventInput {
  readonly canonicalEventType: string;
  readonly payload: JsonRecord;
  readonly eventId?: string | null;
  readonly traceId?: string | null;
  readonly correlationId?: string | null;
}

export interface ListStitchRunsFilter {
  readonly workflowId?: string;
  readonly status?: string;
  readonly traceId?: string;
  readonly limit?: number;
}

/**
 * Deterministically detects whether a Stitch workflow is transactional
 * (requiring cross-system entity reconciliation via Global Entity Map)
 * or a pure time-series streaming pipeline (stream-through directly to Kafka).
 *
 * Invariant: GEM is displayed ONLY if the stitch is transactional,
 * to show which source record is mapped to which destination record.
 */
export function isTransactionalStitch(
  stitch?: Stitch | null,
  definition?: StitchDefinition | null,
): boolean {
  if (!stitch && !definition) {
    return false;
  }

  // 1. Explicit entity mapping specification attached (GEM crosswalk enabled)
  if (stitch?.mappingSpecId) {
    return true;
  }

  // 2. Contains any TRANSACTIONAL effect policy node (e.g. state mutation, ledger write)
  if (definition?.nodes.some((n) => n.effectPolicy === 'TRANSACTIONAL')) {
    return true;
  }

  return false;
}
