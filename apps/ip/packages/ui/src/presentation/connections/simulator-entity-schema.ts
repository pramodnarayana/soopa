import { z } from 'zod';
import type { JsonRecord } from '../../domain/enums';
import {
  PushCadenceMode,
  type PushCadenceModeValue,
  type SimulatorBlueprintJson,
  type SimulatorEntity,
} from '../../domain/simulator';

export interface ParsedSimulatorBlueprintSuccess {
  readonly ok: true;
  readonly formatted: string;
  readonly parsed: SimulatorBlueprintJson;
}

export interface ParsedSimulatorBlueprintFailure {
  readonly ok: false;
  readonly reason: string;
}

export type ParsedSimulatorBlueprintOutcome =
  | ParsedSimulatorBlueprintSuccess
  | ParsedSimulatorBlueprintFailure;

export const DEFAULT_SIMULATOR_SAMPLE_JSON = `{
  "order_id": "ORD-1001",
  "customer_email": "buyer@example.org",
  "total_amount": 249.50,
  "status": "CREATED",
  "updated_at": "2026-11-10T10:00:00Z"
}`;

function isJsonRecord(value: unknown): value is JsonRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isReadonlyUnknownArray(value: unknown): value is readonly unknown[] {
  return Array.isArray(value);
}

export function inferSimulatorEntityNameFromFilename(fileName: string): string {
  return fileName
    .replace(/\.schema\.json$/i, '')
    .replace(/\.json$/i, '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, '_')
    .replace(/^_+|_+$/g, '');
}

export function parseSimulatorBlueprint(
  rawText: string,
  fileName?: string,
): ParsedSimulatorBlueprintOutcome {
  let parsed: unknown;
  try {
    parsed = JSON.parse(rawText);
  } catch {
    return {
      ok: false,
      reason: fileName
        ? `File "${fileName}" is not valid JSON.`
        : 'Uploaded or pasted JSON is invalid. Please provide a valid JSON object or schema.',
    };
  }

  let normalizedBlueprint: SimulatorBlueprintJson;
  if (isReadonlyUnknownArray(parsed)) {
    normalizedBlueprint = parsed;
  } else if (isJsonRecord(parsed)) {
    normalizedBlueprint = parsed;
  } else {
    return {
      ok: false,
      reason: 'JSON blueprint must be a JSON object or array of sample objects.',
    };
  }

  return {
    ok: true,
    formatted: JSON.stringify(normalizedBlueprint, null, 2),
    parsed: normalizedBlueprint,
  };
}

export function findDuplicateSimulatorEntityError(
  existingEntities: readonly { readonly id: string; readonly entityName: string }[],
  candidateName: string,
  editingEntityId?: string,
): string | null {
  const cleanName = candidateName.trim();
  if (!cleanName) {
    return null;
  }
  const hasDuplicate = existingEntities.some(
    (existing) =>
      existing.id !== editingEntityId &&
      existing.entityName.toLowerCase() === cleanName.toLowerCase(),
  );
  if (!hasDuplicate) {
    return null;
  }
  return `An entity named "${cleanName}" already exists in this Simulator connection. Choose a unique entity name.`;
}

const PUSH_MODE_VALUES = [
  PushCadenceMode.MANUAL,
  PushCadenceMode.RANDOM_BURST,
  PushCadenceMode.CONSTANT_PACED,
  PushCadenceMode.POISSON_JITTER,
  PushCadenceMode.CRON_BATCH,
  PushCadenceMode.CHAOS_FAULT,
  PushCadenceMode.DIURNAL_WAVE,
  PushCadenceMode.THIN_PUSH,
] as const;

export const simulatorEntityFormSchema = z
  .object({
    entityName: z
      .string()
      .trim()
      .min(1, 'Please enter an entity name (e.g. orders, customers, invoices).'),
    primaryKeyField: z.string().trim(),
    jsonContent: z.string(),
    pushMode: z.enum(PUSH_MODE_VALUES),
    manualRecords: z.string(),
    randomMinBatch: z.string(),
    randomMaxBatch: z.string(),
    randomInterval: z.string(),
    constantRate: z.string(),
    poissonMinDelay: z.string(),
    poissonMaxDelay: z.string(),
    poissonMinBatch: z.string(),
    poissonMaxBatch: z.string(),
    cronBatchSize: z.string(),
    cronExpression: z.string(),
    chaosDropRate: z.string(),
    chaosInterval: z.string(),
    chaosBatchSize: z.string(),
    diurnalBaseRate: z.string(),
    diurnalPeakMultiplier: z.string(),
    diurnalPeakHour: z.string(),
    thinInterval: z.string(),
  })
  .superRefine((values, ctx) => {
    const blueprint = parseSimulatorBlueprint(values.jsonContent);
    if (!blueprint.ok) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['jsonContent'],
        message: blueprint.reason,
      });
    }
    const pushOutcome = buildSimulatorPushConfig(values);
    if (!pushOutcome.ok) {
      ctx.addIssue({
        code: z.ZodIssueCode.custom,
        path: ['pushMode'],
        message: pushOutcome.error,
      });
    }
  });

export type SimulatorEntityFormValues = z.infer<typeof simulatorEntityFormSchema>;

export function createInitialSimulatorFormValues(
  editingEntity?: SimulatorEntity | null,
): SimulatorEntityFormValues {
  const cfg: JsonRecord = isJsonRecord(editingEntity?.pushConfig) ? editingEntity.pushConfig : {};
  const mode: PushCadenceModeValue = editingEntity?.pushMode ?? PushCadenceMode.MANUAL;
  return {
    entityName: editingEntity?.entityName ?? '',
    primaryKeyField: editingEntity?.primaryKeyField ?? '',
    jsonContent: editingEntity
      ? JSON.stringify(editingEntity.sampleBlueprint, null, 2)
      : DEFAULT_SIMULATOR_SAMPLE_JSON,
    pushMode: mode,
    manualRecords: String(cfg.records_per_push ?? 1),
    randomMinBatch: String(cfg.min_batch ?? 1),
    randomMaxBatch: String(cfg.max_batch ?? 10),
    randomInterval: String(cfg.interval_seconds ?? 5),
    constantRate: String(cfg.messages_per_second ?? 1),
    poissonMinDelay: String(cfg.min_delay_seconds ?? 1),
    poissonMaxDelay: String(cfg.max_delay_seconds ?? 10),
    poissonMinBatch: String(cfg.min_batch ?? 1),
    poissonMaxBatch: String(cfg.max_batch ?? 5),
    cronBatchSize: String(cfg.batch_size ?? 500),
    cronExpression: String(cfg.cron_expression ?? '*/5 * * * *'),
    chaosDropRate: String(cfg.drop_rate_percent ?? 20),
    chaosInterval: String(cfg.base_interval_seconds ?? 1),
    chaosBatchSize: String(cfg.batch_size ?? 5),
    diurnalBaseRate: String(cfg.base_rate_per_second ?? 1),
    diurnalPeakMultiplier: String(cfg.peak_multiplier ?? 5),
    diurnalPeakHour: String(cfg.peak_hour_utc ?? 14),
    thinInterval: String(cfg.interval_seconds ?? 2),
  };
}

export function buildSimulatorPushConfig(
  values: SimulatorEntityFormValues,
):
  | { readonly ok: true; readonly config: Record<string, unknown> }
  | { readonly ok: false; readonly error: string } {
  switch (values.pushMode) {
    case PushCadenceMode.MANUAL: {
      const count = Number.parseInt(values.manualRecords, 10);
      if (Number.isNaN(count) || count < 1) {
        return { ok: false, error: 'Manual: Records per push must be an integer >= 1.' };
      }
      return { ok: true, config: { records_per_push: count } };
    }
    case PushCadenceMode.RANDOM_BURST: {
      const minB = Number.parseInt(values.randomMinBatch, 10);
      const maxB = Number.parseInt(values.randomMaxBatch, 10);
      const intv = Number.parseFloat(values.randomInterval);
      if (Number.isNaN(minB) || minB < 1) {
        return { ok: false, error: 'Random Burst: Minimum batch must be an integer >= 1.' };
      }
      if (Number.isNaN(maxB) || maxB < 1) {
        return { ok: false, error: 'Random Burst: Maximum batch must be an integer >= 1.' };
      }
      if (minB > maxB) {
        return { ok: false, error: 'Random Burst: Minimum batch cannot exceed Maximum batch.' };
      }
      if (Number.isNaN(intv) || intv <= 0) {
        return { ok: false, error: 'Random Burst: Interval must be greater than 0 seconds.' };
      }
      return {
        ok: true,
        config: { min_batch: minB, max_batch: maxB, interval_seconds: intv },
      };
    }
    case PushCadenceMode.CONSTANT_PACED: {
      const rate = Number.parseFloat(values.constantRate);
      if (Number.isNaN(rate) || rate <= 0) {
        return {
          ok: false,
          error: 'Constant Paced: Messages per second must be greater than 0.',
        };
      }
      return { ok: true, config: { messages_per_second: rate } };
    }
    case PushCadenceMode.POISSON_JITTER: {
      const minD = Number.parseFloat(values.poissonMinDelay);
      const maxD = Number.parseFloat(values.poissonMaxDelay);
      const minB = Number.parseInt(values.poissonMinBatch, 10);
      const maxB = Number.parseInt(values.poissonMaxBatch, 10);
      if (Number.isNaN(minD) || minD < 0) {
        return { ok: false, error: 'Poisson Jitter: Min delay must be a non-negative number.' };
      }
      if (Number.isNaN(maxD) || maxD <= 0) {
        return { ok: false, error: 'Poisson Jitter: Max delay must be greater than 0.' };
      }
      if (minD > maxD) {
        return { ok: false, error: 'Poisson Jitter: Min delay cannot exceed Max delay.' };
      }
      if (Number.isNaN(minB) || minB < 1 || Number.isNaN(maxB) || maxB < 1) {
        return { ok: false, error: 'Poisson Jitter: Batch sizes must be integers >= 1.' };
      }
      if (minB > maxB) {
        return { ok: false, error: 'Poisson Jitter: Min batch cannot exceed Max batch.' };
      }
      return {
        ok: true,
        config: {
          min_delay_seconds: minD,
          max_delay_seconds: maxD,
          min_batch: minB,
          max_batch: maxB,
        },
      };
    }
    case PushCadenceMode.CRON_BATCH: {
      const bSize = Number.parseInt(values.cronBatchSize, 10);
      const cron = values.cronExpression.trim();
      if (Number.isNaN(bSize) || bSize < 1) {
        return { ok: false, error: 'Cron Batch: Batch size must be an integer >= 1.' };
      }
      if (cron.split(/\s+/).length !== 5) {
        return {
          ok: false,
          error: 'Cron Batch: Cron expression must be a standard 5-part string (e.g. */5 * * * *).',
        };
      }
      return { ok: true, config: { batch_size: bSize, cron_expression: cron } };
    }
    case PushCadenceMode.CHAOS_FAULT: {
      const drop = Number.parseFloat(values.chaosDropRate);
      const intv = Number.parseFloat(values.chaosInterval);
      const bSize = Number.parseInt(values.chaosBatchSize, 10);
      if (Number.isNaN(drop) || drop < 0 || drop > 100) {
        return { ok: false, error: 'Chaos Fault: Drop rate must be between 0% and 100%.' };
      }
      if (Number.isNaN(intv) || intv <= 0) {
        return { ok: false, error: 'Chaos Fault: Base interval must be greater than 0.' };
      }
      if (Number.isNaN(bSize) || bSize < 1) {
        return { ok: false, error: 'Chaos Fault: Batch size must be an integer >= 1.' };
      }
      return {
        ok: true,
        config: {
          drop_rate_percent: drop,
          base_interval_seconds: intv,
          batch_size: bSize,
        },
      };
    }
    case PushCadenceMode.DIURNAL_WAVE: {
      const baseRate = Number.parseFloat(values.diurnalBaseRate);
      const peakMult = Number.parseFloat(values.diurnalPeakMultiplier);
      const peakHour = Number.parseInt(values.diurnalPeakHour, 10);
      if (Number.isNaN(baseRate) || baseRate <= 0) {
        return { ok: false, error: 'Diurnal Wave: Base rate must be greater than 0.' };
      }
      if (Number.isNaN(peakMult) || peakMult < 1) {
        return { ok: false, error: 'Diurnal Wave: Peak multiplier must be >= 1.0.' };
      }
      if (Number.isNaN(peakHour) || peakHour < 0 || peakHour > 23) {
        return { ok: false, error: 'Diurnal Wave: Peak hour must be between 0 and 23.' };
      }
      return {
        ok: true,
        config: {
          base_rate_per_second: baseRate,
          peak_multiplier: peakMult,
          peak_hour_utc: peakHour,
        },
      };
    }
    case PushCadenceMode.THIN_PUSH: {
      const intv = Number.parseFloat(values.thinInterval);
      if (Number.isNaN(intv) || intv <= 0) {
        return { ok: false, error: 'Thin Push: Ping interval must be greater than 0.' };
      }
      return { ok: true, config: { interval_seconds: intv } };
    }
    default:
      return { ok: true, config: {} };
  }
}
