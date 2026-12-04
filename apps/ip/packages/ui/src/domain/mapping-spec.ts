/**
 * Domain types for declarative Field Mapping Specs connecting canonical events to wire schemas.
 */

import { MappingRuleType, type MappingRuleTypeValue } from './field-mapping';

export const MappingSpecRuleType = MappingRuleType;
export type MappingSpecRuleTypeValue = MappingRuleTypeValue;

export interface MappingSpecRule {
  readonly targetField: string;
  readonly ruleType: MappingSpecRuleTypeValue;
  readonly sourceField?: string | null;
  readonly constantValue?: string | number | boolean | null;
  readonly gemEntityDomain?: string | null;
}

export interface MappingSpec {
  readonly id: string;
  readonly tenantId: string;
  readonly name: string;
  readonly description: string;
  readonly sourceType: string;
  readonly targetConnectionId: string;
  readonly targetEntityName: string;
  readonly rules: readonly MappingSpecRule[];
  readonly isActive: boolean;
}

export interface SaveMappingSpecInput {
  readonly mappingSpecId?: string | null;
  readonly name: string;
  readonly description?: string;
  readonly sourceType: string;
  readonly targetConnectionId: string;
  readonly targetEntityName: string;
  readonly rules: readonly MappingSpecRule[];
  readonly isActive?: boolean;
}

export interface ListMappingSpecsFilter {
  readonly sourceType?: string;
  readonly targetConnectionId?: string;
}

export interface PreviewMappingSpecInput {
  readonly rules: readonly MappingSpecRule[];
  readonly samplePayload: Record<string, unknown>;
  readonly gemSampleOverrides?: Readonly<Record<string, string>>;
  readonly sourceConnectionId?: string | null;
  readonly targetConnectionId?: string | null;
}

export interface UnresolvedGemField {
  readonly targetField: string;
  readonly entityDomain: string;
  readonly sourceValue: string;
}

export interface PreviewMappingSpecResult {
  readonly projectedPayload: Record<string, unknown>;
  readonly unresolvedGemFields: readonly UnresolvedGemField[];
}
