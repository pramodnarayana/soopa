import { StitchStatus, type StitchStatusValue } from './enums';
import type { RegisterStitchInput, StitchCondition } from './stitch';

export interface BuildRegisterStitchParams {
  readonly blueprintId: string;
  readonly name?: string;
  readonly description?: string;
  readonly bindings: Readonly<Record<string, readonly string[]>>;
  readonly sourceConnectionEntityId?: string | null;
  readonly mappingSpecId?: string | null;
  readonly condition?: StitchCondition | null;
  readonly config?: Readonly<Record<string, unknown>>;
  readonly status?: StitchStatusValue;
}

export function buildRegisterStitchInput(
  params: BuildRegisterStitchParams,
): RegisterStitchInput | null {
  const blueprintId = params.blueprintId.trim();
  if (!blueprintId) {
    return null;
  }

  const normalizedBindings: Record<string, readonly string[]> = {};
  for (const [slotKey, connectionIds] of Object.entries(params.bindings)) {
    const cleaned = connectionIds.map((id) => id.trim()).filter((id) => id.length > 0);
    if (cleaned.length > 0) {
      normalizedBindings[slotKey] = cleaned;
    }
  }

  const trimmedSourceEntity = params.sourceConnectionEntityId?.trim() ?? '';
  const trimmedMappingSpec = params.mappingSpecId?.trim() ?? '';

  return {
    blueprintId,
    name: params.name?.trim() ?? '',
    description: params.description?.trim() ?? '',
    bindings: normalizedBindings,
    sourceConnectionEntityId: trimmedSourceEntity || null,
    mappingSpecId: trimmedMappingSpec || null,
    condition: params.condition ?? null,
    config: params.config ?? {},
    status: params.status ?? StitchStatus.ACTIVE,
  };
}
