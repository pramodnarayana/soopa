import { z } from 'zod';
import { FilterOperator, StitchStatus } from '../../../domain/enums';
import type { StitchCondition } from '../../../domain/stitch';

export const FilterOperatorWireSchema = z.enum([
  FilterOperator.EQ,
  FilterOperator.NEQ,
  FilterOperator.IN,
  FilterOperator.NOT_IN,
  FilterOperator.GT,
  FilterOperator.GTE,
  FilterOperator.LT,
  FilterOperator.LTE,
  FilterOperator.CONTAINS,
  FilterOperator.STARTS_WITH,
  FilterOperator.EXISTS,
  FilterOperator.IS_NON_EMPTY,
]);

export const FilterPredicateWireSchema = z.object({
  field: z.string(),
  op: FilterOperatorWireSchema,
  value: z.unknown().optional(),
});

export const StitchConditionWireSchema: z.ZodType<StitchCondition> = z.lazy(() =>
  z.union([
    FilterPredicateWireSchema,
    z.object({ all: z.array(StitchConditionWireSchema) }),
    z.object({ any: z.array(StitchConditionWireSchema) }),
    z.object({ not: StitchConditionWireSchema }),
  ]),
);

export const StitchStatusWireSchema = z.enum([
  StitchStatus.DRAFT,
  StitchStatus.ACTIVE,
  StitchStatus.PAUSED,
]);

export const BlueprintEventRouteWireSchema = z.object({
  canonical_event_type: z.string(),
  target_handler_id: z.string(),
  idempotency_key_field: z.string().optional().default(''),
  concurrency_key_field: z.string().optional().default(''),
});

export const ConnectionSlotWireSchema = z.object({
  key: z.string(),
  label: z.string(),
  description: z.string().optional().default(''),
  role: z.string(),
  cardinality: z.string(),
  required: z.boolean().default(true),
  allowed_app_ids: z.array(z.string()).default([]),
  allowed_categories: z.array(z.string()).default([]),
});

export const BlueprintConfigFieldWireSchema = z.object({
  key: z.string(),
  label: z.string(),
  field_type: z.string(),
  description: z.string().optional().default(''),
  required: z.boolean().default(false),
  default: z.unknown().optional(),
  enum_values: z.array(z.string()).default([]),
  min_value: z.number().nullable().optional().default(null),
  max_value: z.number().nullable().optional().default(null),
});

export const BlueprintStepWireSchema = z.object({
  step_id: z.string(),
  label: z.string(),
  handler_id: z.string(),
  description: z.string().optional().default(''),
});

export const BlueprintWireSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string().optional().default(''),
  category: z.string(),
  visibility: z.string(),
  processing_lane: z.string(),
  trigger_mode: z.string(),
  event_routes: z.array(BlueprintEventRouteWireSchema).default([]),
  connection_slots: z.array(ConnectionSlotWireSchema).default([]),
  supports_mapping_spec: z.boolean().default(false),
  mapping_target_slot_key: z.string().nullable().optional().default(null),
  supports_filter_condition: z.boolean().default(true),
  config_fields: z.array(BlueprintConfigFieldWireSchema).default([]),
  steps: z.array(BlueprintStepWireSchema).default([]),
  tags: z.array(z.string()).default([]),
  version: z.number().default(1),
});

export const BlueprintListWireSchema = z.array(BlueprintWireSchema);

export const TenantHubEntityFieldWireSchema = z.object({
  name: z.string(),
  data_type: z.string().optional().default('string'),
  nullable: z.boolean().optional().default(true),
  description: z.string().nullable().optional().default(null),
});

export const TenantHubEntityWireSchema = z.object({
  entity_id: z.string(),
  connection_id: z.string(),
  connection_name: z.string(),
  app_id: z.string(),
  stream_name: z.string(),
  canonical_entity_type: z.string().nullable().optional().default(null),
  is_canonical: z.boolean().default(false),
  event_type: z.string(),
  is_enabled: z.boolean().default(true),
  fields: z.array(TenantHubEntityFieldWireSchema).default([]),
});

export const TenantHubEntityListWireSchema = z.array(TenantHubEntityWireSchema);

export const StitchWireSchema = z.object({
  id: z.string(),
  tenant_id: z.string(),
  blueprint_id: z.string(),
  blueprint_version: z.number().optional().default(1),
  canonical_event_type: z.string().optional().default(''),
  status: StitchStatusWireSchema,
  is_active: z.boolean(),
  name: z.string().optional().default(''),
  description: z.string().optional().default(''),
  bindings: z.record(z.string(), z.array(z.string())).default({}),
  source_connection_entity_id: z.string().nullable().optional().default(null),
  source_canonical_type: z.string().nullable().optional().default(null),
  mapping_spec_id: z.string().nullable().optional().default(null),
  condition: StitchConditionWireSchema.nullable().optional().default(null),
  config: z.record(z.string(), z.unknown()).default({}),
  idempotency_key_field: z.string().optional().default(''),
  concurrency_key_field: z.string().nullable().optional().default(null),
});

export const StitchListWireSchema = z.array(StitchWireSchema);

export const TriggerStitchEventWireSchema = z.object({
  started_run_ids: z.array(z.string()).default([]),
  deduplicated_run_ids: z.array(z.string()).default([]),
  signalled_step_ids: z.array(z.string()).default([]),
});

export const StitchStepRunWireSchema = z.object({
  step_run_id: z.string(),
  node_key: z.string(),
  status: z.string(),
  retry_count: z.number(),
  app_retry_count: z.number(),
  internal_retry_count: z.number(),
  iteration_count: z.number(),
  failure_code: z.string().nullable().optional().default(null),
  failure_detail: z.string().nullable().optional().default(null),
  created_at: z.string(),
  finished_at: z.string().nullable().optional().default(null),
});

export const StitchRunWireSchema = z.object({
  run_id: z.string(),
  tenant_id: z.string(),
  workflow_id: z.string(),
  workflow_version: z.number(),
  stitch_id: z.string().nullable().optional().default(null),
  status: z.string(),
  priority: z.string(),
  concurrency_key: z.string().nullable().optional().default(null),
  idempotency_key: z.string(),
  trace_id: z.string(),
  correlation_id: z.string().nullable().optional().default(null),
  failure_code: z.string().nullable().optional().default(null),
  failure_detail: z.string().nullable().optional().default(null),
  created_at: z.string(),
  started_at: z.string().nullable().optional().default(null),
  finished_at: z.string().nullable().optional().default(null),
  steps: z.array(StitchStepRunWireSchema).default([]),
});

export const StitchRunListWireSchema = z.array(StitchRunWireSchema);

export type BlueprintWire = z.infer<typeof BlueprintWireSchema>;
export type TenantHubEntityWire = z.infer<typeof TenantHubEntityWireSchema>;
export type StitchWire = z.infer<typeof StitchWireSchema>;
export type TriggerStitchEventWire = z.infer<typeof TriggerStitchEventWireSchema>;
export type StitchRunWire = z.infer<typeof StitchRunWireSchema>;
