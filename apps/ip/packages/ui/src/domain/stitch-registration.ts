import type { RegisterStitchInput, StitchCondition } from './stitch';

export interface BuildRegisterStitchParams {
  readonly workflowId: string;
  readonly canonicalEventType: string;
  readonly idempotencyField: string;
  readonly concurrencyField: string;
  readonly targetConnectionId?: string | null;
  readonly condition?: StitchCondition | null;
}

export function buildRegisterStitchInput(
  params: BuildRegisterStitchParams,
): RegisterStitchInput | null {
  const workflowId = params.workflowId.trim();
  const canonicalEventType = params.canonicalEventType.trim();
  const idempotencyKeyField = params.idempotencyField.trim();
  if (!workflowId || !canonicalEventType || !idempotencyKeyField) {
    return null;
  }

  const trimmedConcurrency = params.concurrencyField.trim();
  const trimmedTargetConn = params.targetConnectionId?.trim() ?? '';

  return {
    workflowId,
    canonicalEventType,
    targetConnectionId: trimmedTargetConn || null,
    condition: params.condition ?? null,
    idempotencyKeyField,
    concurrencyKeyField: trimmedConcurrency || null,
    isActive: true,
  };
}
