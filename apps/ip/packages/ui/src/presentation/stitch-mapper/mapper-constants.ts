import type { ConnectionEntityField } from '../../domain/connection-entity';
import {
  type CanonicalModelDef,
  type FieldMappingRule,
  MappingRuleType,
  type TargetSchemaField,
} from '../../domain/field-mapping';

export const CUSTOM_SCHEMA_SENTINEL = '__custom_schema__';
export const UNMAPPED_FIELD_SENTINEL = '__unmapped__';
export const BUILT_IN_MAPPED_DELIVERY_WORKFLOW_ID = 'ip.deliver_mapped_record';

export type SchemaPrimitiveType = 'string' | 'number' | 'boolean' | 'object' | 'array';

export function normalizeSchemaFieldType(rawType: string): SchemaPrimitiveType {
  const lower = rawType.toLowerCase();
  if (
    lower === 'string' ||
    lower === 'number' ||
    lower === 'boolean' ||
    lower === 'object' ||
    lower === 'array'
  ) {
    return lower;
  }
  return 'string';
}

export function isRuleEffectivelyMapped(rule: FieldMappingRule | undefined): boolean {
  if (!rule || rule.ruleType === MappingRuleType.IGNORE) {
    return false;
  }
  if (rule.ruleType === MappingRuleType.DIRECT) {
    return Boolean(rule.sourceField?.trim());
  }
  if (rule.ruleType === MappingRuleType.GEM_LOOKUP) {
    return Boolean(rule.sourceField?.trim() && rule.gemEntityDomain?.trim());
  }
  if (rule.ruleType === MappingRuleType.CONSTANT) {
    return (
      rule.constantValue !== undefined &&
      rule.constantValue !== null &&
      String(rule.constantValue).trim().length > 0
    );
  }
  return false;
}

export function buildTargetFieldsFromEntityFields(
  rawFields: readonly ConnectionEntityField[],
): readonly TargetSchemaField[] {
  return rawFields.map((f) => ({
    name: f.name,
    type: normalizeSchemaFieldType(f.dataType),
    required: !f.nullable,
    description: f.description ?? undefined,
  }));
}

export function buildCanonicalModelFromEntityFields(
  streamName: string,
  rawFields: readonly ConnectionEntityField[],
  canonicalEntityType?: string | null,
  primaryKey?: readonly string[] | null,
): CanonicalModelDef | null {
  if (!streamName || rawFields.length === 0) {
    return null;
  }
  const canonicalType = canonicalEntityType?.trim() || streamName.trim().toUpperCase();
  const idempotencyKeyField =
    primaryKey?.find((key) => key.trim().length > 0)?.trim() || 'source_id';

  const fields = rawFields.map((f) => {
    const type = normalizeSchemaFieldType(f.dataType);
    const sampleValue =
      type === 'number'
        ? 0
        : type === 'boolean'
          ? false
          : type === 'object'
            ? {}
            : type === 'array'
              ? []
              : `${f.name}_sample`;

    return {
      name: f.name,
      type,
      required: !f.nullable,
      description: f.description ?? f.name,
      sampleValue,
    };
  });

  return {
    canonicalType,
    displayName: `${streamName} Canonical Model`,
    canonicalEventType: canonicalType,
    standard: 'Hub Canonical Model',
    targetWorkflowId: BUILT_IN_MAPPED_DELIVERY_WORKFLOW_ID,
    idempotencyKeyField,
    fields,
    defaultSampleRecord: Object.fromEntries(fields.map((f) => [f.name, f.sampleValue])),
  };
}
