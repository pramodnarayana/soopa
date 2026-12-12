import { type JsonValue, StitchStatus } from '../../../domain/enums';
import type {
  BlueprintSummary,
  RegisterStitchInput,
  Stitch,
  StitchRun,
  TenantHubEntity,
  TriggerStitchEventInput,
  TriggerStitchEventResult,
  UpdateStitchInput,
} from '../../../domain/stitch';
import type {
  BlueprintWire,
  StitchRunWire,
  StitchWire,
  TenantHubEntityWire,
  TriggerStitchEventWire,
} from '../schemas/stitch.schema';

export function mapBlueprintFromWire(wire: BlueprintWire): BlueprintSummary {
  return {
    id: wire.id,
    name: wire.name,
    description: wire.description,
    category: wire.category,
    visibility: wire.visibility,
    processingLane: wire.processing_lane,
    triggerMode: wire.trigger_mode,
    eventRoutes: wire.event_routes.map((route) => ({
      canonicalEventType: route.canonical_event_type,
      targetHandlerId: route.target_handler_id,
      idempotencyKeyField: route.idempotency_key_field,
      concurrencyKeyField: route.concurrency_key_field,
    })),
    connectionSlots: wire.connection_slots.map((slot) => ({
      key: slot.key,
      label: slot.label,
      description: slot.description,
      role: slot.role,
      cardinality: slot.cardinality,
      required: slot.required,
      allowedAppIds: slot.allowed_app_ids,
      allowedCategories: slot.allowed_categories,
    })),
    supportsMappingSpec: wire.supports_mapping_spec,
    mappingTargetSlotKey: wire.mapping_target_slot_key,
    supportsFilterCondition: wire.supports_filter_condition,
    configFields: wire.config_fields.map((field) => ({
      key: field.key,
      label: field.label,
      fieldType: field.field_type,
      description: field.description,
      required: field.required,
      defaultValue: field.default as JsonValue | undefined,
      enumValues: field.enum_values,
      minValue: field.min_value,
      maxValue: field.max_value,
    })),
    steps: wire.steps.map((step) => ({
      stepId: step.step_id,
      label: step.label,
      handlerId: step.handler_id,
      description: step.description,
    })),
    tags: wire.tags,
    version: wire.version,
  };
}

export function mapTenantHubEntityFromWire(wire: TenantHubEntityWire): TenantHubEntity {
  return {
    entityId: wire.entity_id,
    connectionId: wire.connection_id,
    connectionName: wire.connection_name,
    appId: wire.app_id,
    streamName: wire.stream_name,
    canonicalEntityType: wire.canonical_entity_type,
    isCanonical: wire.is_canonical,
    eventType: wire.event_type,
    isEnabled: wire.is_enabled,
    fields: wire.fields.map((field) => ({
      name: field.name,
      dataType: field.data_type,
      nullable: field.nullable,
      description: field.description,
    })),
  };
}

export function mapStitchFromWire(wire: StitchWire): Stitch {
  return {
    id: wire.id,
    tenantId: wire.tenant_id,
    blueprintId: wire.blueprint_id,
    blueprintVersion: wire.blueprint_version,
    canonicalEventType: wire.canonical_event_type,
    status: wire.status,
    isActive: wire.is_active,
    name: wire.name ?? '',
    description: wire.description ?? '',
    bindings: wire.bindings,
    sourceConnectionEntityId: wire.source_connection_entity_id,
    sourceCanonicalType: wire.source_canonical_type,
    mappingSpecId: wire.mapping_spec_id,
    condition: wire.condition ?? null,
    config: wire.config,
    idempotencyKeyField: wire.idempotency_key_field ?? '',
    concurrencyKeyField: wire.concurrency_key_field || null,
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
    stitchId: wire.stitch_id,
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
  const bindings: Record<string, string[]> = {};
  for (const [slotKey, ids] of Object.entries(input.bindings)) {
    bindings[slotKey] = [...ids];
  }
  return {
    blueprint_id: input.blueprintId,
    name: input.name ?? '',
    description: input.description ?? '',
    bindings,
    source_connection_entity_id: input.sourceConnectionEntityId ?? null,
    mapping_spec_id: input.mappingSpecId ?? null,
    condition: input.condition ?? null,
    config: input.config ?? {},
    status: input.status ?? StitchStatus.ACTIVE,
  };
}

export function mapTriggerStitchEventToWire(
  input: TriggerStitchEventInput,
): Record<string, unknown> {
  return {
    stitch_id: input.stitchId ?? null,
    canonical_event_type: input.canonicalEventType ?? null,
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
  if (input.bindings !== undefined) {
    const bindings: Record<string, string[]> = {};
    for (const [slotKey, ids] of Object.entries(input.bindings)) {
      bindings[slotKey] = [...ids];
    }
    wire.bindings = bindings;
  }
  if (input.sourceConnectionEntityId !== undefined) {
    wire.source_connection_entity_id = input.sourceConnectionEntityId;
  }
  if (input.mappingSpecId !== undefined) wire.mapping_spec_id = input.mappingSpecId;
  if (input.condition !== undefined) wire.condition = input.condition;
  if (input.config !== undefined) wire.config = input.config;
  if (input.status !== undefined) wire.status = input.status;
  return wire;
}
