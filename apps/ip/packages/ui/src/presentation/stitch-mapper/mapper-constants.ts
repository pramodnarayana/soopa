import type { ConnectionEntityField } from '../../domain/connection-entity';
import {
  type CanonicalModelDef,
  type FieldMappingRule,
  MappingRuleType,
  type TargetSchemaField,
} from '../../domain/field-mapping';
import type { Transformation } from '../../domain/transformation';

export const CUSTOM_SCHEMA_SENTINEL = '__custom_schema__';
export const UNMAPPED_FIELD_SENTINEL = '__unmapped__';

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
  if (rule.ruleType === MappingRuleType.FUNCTION) {
    return Boolean(rule.functionExpression?.trim());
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
  binding: Transformation | undefined,
): CanonicalModelDef | null {
  if (!streamName || rawFields.length === 0) {
    return null;
  }
  const transformationId = binding?.transformationId ?? streamName;
  const version = binding?.transformationVersion ?? 1;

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
    transformationId,
    version,
    displayName: `${streamName} Canonical Model`,
    canonicalEventType: `canonical.${streamName}`,
    standard: 'Canonical Normalization',
    targetWorkflowId: `stitch.${streamName}`,
    idempotencyKeyField: 'id',
    fields,
    defaultSampleRecord: Object.fromEntries(fields.map((f) => [f.name, f.sampleValue])),
  };
}
