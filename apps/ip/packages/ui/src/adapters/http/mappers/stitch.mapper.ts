import type {
  HandlerSpecSummary,
  RegisterStitchInput,
  Stitch,
  StitchDefinition,
  StitchRun,
  TriggerStitchEventInput,
  TriggerStitchEventResult,
  UpdateStitchInput,
} from '../../../domain/stitch';
import type {
  HandlerWire,
  StitchDefinitionWire,
  StitchRunWire,
  StitchWire,
  TriggerStitchEventWire,
} from '../schemas/stitch.schema';

export function mapHandlerFromWire(wire: HandlerWire): HandlerSpecSummary {
  return {
    id: wire.id,
    name: wire.name,
    description: wire.description,
    priority: wire.priority,
    timeoutSeconds: wire.timeout_seconds,
    tags: wire.tags,
  };
}

export function mapStitchDefinitionFromWire(wire: StitchDefinitionWire): StitchDefinition {
  return {
    workflowId: wire.workflow_id,
    version: wire.version,
    defaultPriority: wire.default_priority,
    description: wire.description,
    nodes: wire.nodes.map((node) => ({
      nodeKey: node.node_key,
      kind: node.kind,
      stepType: node.step_type,
      parents: node.parents,
      edgeCondition: node.edge_condition,
      effectPolicy: node.effect_policy,
      waitEventKey: node.wait_event_key,
      queueName: node.queue_name,
      boundary: node.boundary,
      track: node.track,
    })),
  };
}

export function mapStitchFromWire(wire: StitchWire): Stitch {
  return {
    id: wire.id,
    name: wire.name ?? '',
    description: wire.description ?? '',
    targetConnectionId: wire.target_connection_id ?? null,
    mappingSpecId: wire.mapping_spec_id,
    condition: wire.condition ?? null,
    tenantId: wire.tenant_id,
    workflowId: wire.target_workflow_id,
    canonicalEventType: wire.canonical_event_type,
    idempotencyKeyField: wire.idempotency_key_field ?? '',
    concurrencyKeyField: wire.concurrency_key_field || null,
    isActive: wire.is_active,
    linkedStitchId: wire.linked_stitch_id,
  };
}

export function mapTriggerStitchEventFromWire(
  wire: TriggerStitchEventWire,
): TriggerStitchEventResult {
  return {
    startedRunIds: wire.started_run_ids,
    deduplicatedRunIds: wire.deduplicated_run_ids,
    signalledStepIds: wire.signalled_step_ids,
  };
}

export function mapStitchRunFromWire(wire: StitchRunWire): StitchRun {
  return {
    runId: wire.run_id,
    tenantId: wire.tenant_id,
    workflowId: wire.workflow_id,
    workflowVersion: wire.workflow_version,
    status: wire.status,
    priority: wire.priority,
    concurrencyKey: wire.concurrency_key,
    idempotencyKey: wire.idempotency_key,
    traceId: wire.trace_id,
    correlationId: wire.correlation_id,
    failureCode: wire.failure_code,
    failureDetail: wire.failure_detail,
    createdAt: wire.created_at,
    startedAt: wire.started_at,
    finishedAt: wire.finished_at,
    steps: wire.steps.map((step) => ({
      stepRunId: step.step_run_id,
      nodeKey: step.node_key,
      status: step.status,
      retryCount: step.retry_count,
      appRetryCount: step.app_retry_count,
      internalRetryCount: step.internal_retry_count,
      iterationCount: step.iteration_count,
      failureCode: step.failure_code,
      failureDetail: step.failure_detail,
      createdAt: step.created_at,
      finishedAt: step.finished_at,
    })),
  };
}

export function mapRegisterStitchToWire(input: RegisterStitchInput): Record<string, unknown> {
  return {
    stitch_id: input.stitchId ?? null,
    name: input.name ?? '',
    description: input.description ?? '',
    target_connection_id: input.targetConnectionId ?? null,
    mapping_spec_id: input.mappingSpecId ?? null,
    canonical_event_type: input.canonicalEventType,
    target_workflow_id: input.workflowId,
    idempotency_key_field: input.idempotencyKeyField,
    concurrency_key_field: input.concurrencyKeyField?.trim() ?? '',
    condition: input.condition ?? null,
    is_active: input.isActive,
    linked_stitch_id: input.linkedStitchId ?? null,
  };
}

export function mapTriggerStitchEventToWire(
  input: TriggerStitchEventInput,
): Record<string, unknown> {
  return {
    canonical_event_type: input.canonicalEventType,
    payload: input.payload,
    event_id: input.eventId ?? null,
    trace_id: input.traceId ?? null,
    correlation_id: input.correlationId ?? null,
  };
}

export function mapUpdateStitchToWire(input: UpdateStitchInput): Record<string, unknown> {
  const wire: Record<string, unknown> = {};
  if (input.name !== undefined) wire.name = input.name;
  if (input.description !== undefined) wire.description = input.description;
  if (input.targetConnectionId !== undefined) wire.target_connection_id = input.targetConnectionId;
  if (input.mappingSpecId !== undefined) wire.mapping_spec_id = input.mappingSpecId;
  if (input.condition !== undefined) wire.condition = input.condition;
  if (input.isActive !== undefined) wire.is_active = input.isActive;
  return wire;
}
