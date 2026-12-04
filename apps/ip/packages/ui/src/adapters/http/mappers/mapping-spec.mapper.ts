import type {
  MappingSpec,
  MappingSpecRule,
  MappingSpecRuleTypeValue,
  PreviewMappingSpecInput,
  PreviewMappingSpecResult,
  SaveMappingSpecInput,
} from '../../../domain/mapping-spec';
import type {
  MappingRuleWire,
  MappingSpecWire,
  PreviewMappingSpecWire,
} from '../schemas/mapping-spec.schema';

function normalizeRuleType(ruleType: string): MappingSpecRuleTypeValue {
  const upper = ruleType.toUpperCase();
  if (upper === 'CONSTANT') return 'CONSTANT';
  if (upper === 'GEM_LOOKUP') return 'GEM_LOOKUP';
  if (upper === 'IGNORE') return 'IGNORE';
  return 'DIRECT';
}

export function mapMappingRuleFromWire(wire: MappingRuleWire): MappingSpecRule {
  return {
    targetField: wire.target_field,
    ruleType: normalizeRuleType(wire.rule_type),
    sourceField: wire.source_field,
    constantValue: wire.constant_value,
    gemEntityDomain: wire.gem_entity_domain,
  };
}

export function mapMappingSpecFromWire(wire: MappingSpecWire): MappingSpec {
  return {
    id: wire.id,
    tenantId: wire.tenant_id,
    name: wire.name,
    description: wire.description ?? '',
    sourceType: wire.source_type,
    targetConnectionId: wire.target_connection_id,
    targetEntityName: wire.target_entity_name,
    rules: wire.rules.map(mapMappingRuleFromWire),
    isActive: wire.is_active,
  };
}

function mapRuleToWire(r: MappingSpecRule): Record<string, unknown> {
  return {
    target_field: r.targetField,
    rule_type: r.ruleType,
    source_field: r.sourceField ?? null,
    constant_value: r.constantValue ?? null,
    gem_entity_domain: r.gemEntityDomain ?? null,
  };
}

export function mapSaveMappingSpecToWire(input: SaveMappingSpecInput): Record<string, unknown> {
  return {
    mapping_spec_id: input.mappingSpecId ?? null,
    name: input.name,
    description: input.description ?? '',
    source_type: input.sourceType,
    target_connection_id: input.targetConnectionId,
    target_entity_name: input.targetEntityName,
    rules: input.rules.map(mapRuleToWire),
    is_active: input.isActive ?? true,
  };
}

export function mapPreviewMappingSpecToWire(
  input: PreviewMappingSpecInput,
): Record<string, unknown> {
  return {
    rules: input.rules.map(mapRuleToWire),
    sample_payload: input.samplePayload,
    gem_sample_overrides: input.gemSampleOverrides ?? {},
    source_connection_id: input.sourceConnectionId ?? null,
    target_connection_id: input.targetConnectionId ?? null,
  };
}

export function mapPreviewMappingSpecFromWire(
  wire: PreviewMappingSpecWire,
): PreviewMappingSpecResult {
  return {
    projectedPayload: wire.projected_payload,
    unresolvedGemFields: wire.unresolved_gem_fields.map((item) => ({
      targetField: item.target_field,
      entityDomain: item.entity_domain,
      sourceValue: item.source_value,
    })),
  };
}
