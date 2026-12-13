import type { EdiEnvelopeStandard } from '../../../features/edi_envelopes/types';
import { EDI_VERSIONS_BY_STANDARD } from '../../../features/edi_envelopes/utils/envelopePreview';

export type EdiToolInputFormat = 'EDI' | 'JSON';
export type EdiToolOutputFormat = 'JSON' | 'Business JSON' | 'API Payload' | 'Document' | 'EDI';
export type EdiToolApiPayloadFormat = 'EDI_JSON' | 'BUSINESS_JSON';

const EDIFACT_AST_KEYS = new Set([
  'interchange_UNB',
  'group_UNG',
  'message_UNH',
  'transaction_UNH',
  'UNB',
  'UNG',
  'UNH',
  'BGM',
]);

const EDIFACT_KEY_PATTERN =
  /"(?:interchange_UNB|group_UNG|message_UNH|transaction_UNH|UNB|UNG|UNH|BGM)"\s*:/;

export interface EdiToolTransformResponse {
  readonly valid: boolean;
  readonly result?: string | null;
  readonly error?: string | null;
  readonly detected_standard?: string | null;
  readonly detected_version?: string | null;
  readonly detected_transaction_type?: string | null;
  readonly api_payload?: string | null;
  readonly business_json?: string | null;
  readonly business_api_payload?: string | null;
  readonly normalized_edi_json?: string | null;
}

export interface EdiToolTransformVariables {
  readonly action: 'EDI_TO_JSON' | 'JSON_TO_EDI';
  readonly payload: string;
  readonly standard?: 'x12' | 'edifact';
  readonly version?: string;
}

export interface ParsedEdiToolResult {
  readonly outputResult: string;
  readonly apiPayload: string;
  readonly businessJson: string;
  readonly businessApiPayload: string;
  readonly normalizedEdiJson: string;
  readonly validationErrors: string[];
  readonly detectedStandard: string | null;
  readonly detectedVersion: string | null;
  readonly detectedTransactionType: string | null;
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

const EDIFACT_STANDARD_PATTERN = /"standard"\s*:\s*"edifact"/i;

function inferStandardFromValue(value: unknown, depth: number): EdiEnvelopeStandard | null {
  if (depth > 4 || value === null || typeof value !== 'object') {
    return null;
  }
  if (Array.isArray(value)) {
    for (const item of value) {
      const detected = inferStandardFromValue(item, depth + 1);
      if (detected) return detected;
    }
    return null;
  }
  const record = value as Record<string, unknown>;
  if (typeof record.standard === 'string') {
    const normalized = record.standard.trim().toLowerCase();
    if (normalized === 'edifact') return 'EDIFACT';
    if (normalized === 'x12') return 'X12';
  }
  for (const key of Object.keys(record)) {
    if (EDIFACT_AST_KEYS.has(key)) {
      return 'EDIFACT';
    }
  }
  for (const containerKey of ['data', 'payload'] as const) {
    if (record[containerKey] !== undefined) {
      const detected = inferStandardFromValue(record[containerKey], depth + 1);
      if (detected) return detected;
    }
  }
  return null;
}

export function inferJsonInputStandard(payload: string): EdiEnvelopeStandard {
  const trimmed = payload.trim();
  if (!trimmed) return 'X12';
  try {
    const parsed: unknown = JSON.parse(trimmed);
    return inferStandardFromValue(parsed, 0) ?? 'X12';
  } catch {
    return EDIFACT_KEY_PATTERN.test(trimmed) || EDIFACT_STANDARD_PATTERN.test(trimmed)
      ? 'EDIFACT'
      : 'X12';
  }
}

function normalizeX12Version(raw: unknown): string | null {
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (trimmed.length === 5 && /^\d{5}$/.test(trimmed)) {
    return `${trimmed}0`;
  }
  if (EDI_VERSIONS_BY_STANDARD.X12.includes(trimmed)) {
    return trimmed;
  }
  return null;
}

function extractEdifactVersionFromUnh(unhNode: unknown): string | null {
  if (!isPlainRecord(unhNode)) return null;
  const s009 = isPlainRecord(unhNode.S009)
    ? unhNode.S009
    : isPlainRecord(unhNode.UNH02)
      ? unhNode.UNH02
      : null;
  const ver =
    unhNode['S009.0052'] ??
    unhNode['UNH02.02'] ??
    unhNode.UNH0202 ??
    s009?.['0052'] ??
    s009?.['UNH02.02'] ??
    s009?.UNH0202;
  const rel =
    unhNode['S009.0054'] ??
    unhNode['UNH02.03'] ??
    unhNode.UNH0203 ??
    s009?.['0054'] ??
    s009?.['UNH02.03'] ??
    s009?.UNH0203;
  if (typeof ver !== 'string' || typeof rel !== 'string') return null;
  const candidate = `${ver.trim()}${rel.trim()}`.toUpperCase();
  return EDI_VERSIONS_BY_STANDARD.EDIFACT.includes(candidate) ? candidate : null;
}

function unwrapJsonPayloadRoot(parsed: unknown): unknown {
  if (!isPlainRecord(parsed)) return parsed;
  if (parsed.data !== undefined && parsed.meta !== undefined) {
    return parsed.data;
  }
  if (parsed.payload !== undefined) {
    return parsed.payload;
  }
  return parsed;
}

export function inferJsonInputVersion(payload: string): string | null {
  const trimmed = payload.trim();
  if (!trimmed) return null;
  try {
    const root = unwrapJsonPayloadRoot(JSON.parse(trimmed));
    const doc = Array.isArray(root) ? root[0] : root;
    if (!isPlainRecord(doc)) return null;

    const rawVer = doc.standard_version ?? doc.version;
    if (typeof rawVer === 'string') {
      const x12Canonical = normalizeX12Version(rawVer);
      if (x12Canonical) return x12Canonical;
      const edifactCanonical = rawVer.trim().toUpperCase();
      if (EDI_VERSIONS_BY_STANDARD.EDIFACT.includes(edifactCanonical)) {
        return edifactCanonical;
      }
    }

    const interchanges = Array.isArray(doc.interchange_ISA) ? doc.interchange_ISA : [doc];
    for (const ic of interchanges) {
      if (!isPlainRecord(ic)) continue;
      const groups = Array.isArray(ic.group_GS) ? ic.group_GS : [ic];
      for (const grp of groups) {
        if (!isPlainRecord(grp)) continue;
        const gs = isPlainRecord(grp.GS) ? grp.GS : null;
        const gsVer = normalizeX12Version(gs?.GS08);
        if (gsVer) return gsVer;
      }
      const isa = isPlainRecord(ic.ISA) ? ic.ISA : null;
      const isaVer = normalizeX12Version(isa?.ISA12);
      if (isaVer) return isaVer;
    }

    const edifactInterchanges = Array.isArray(doc.interchange_UNB) ? doc.interchange_UNB : [doc];
    for (const ic of edifactInterchanges) {
      if (!isPlainRecord(ic)) continue;
      const directMsgs = Array.isArray(ic.transaction_UNH)
        ? ic.transaction_UNH
        : Array.isArray(ic.message_UNH)
          ? ic.message_UNH
          : [ic];
      for (const msg of directMsgs) {
        if (!isPlainRecord(msg)) continue;
        const v = extractEdifactVersionFromUnh(msg.UNH ?? msg);
        if (v) return v;
      }
      if (Array.isArray(ic.group_UNG)) {
        for (const grp of ic.group_UNG) {
          if (!isPlainRecord(grp)) continue;
          const msgs = Array.isArray(grp.transaction_UNH)
            ? grp.transaction_UNH
            : Array.isArray(grp.message_UNH)
              ? grp.message_UNH
              : [];
          for (const msg of msgs) {
            if (!isPlainRecord(msg)) continue;
            const v = extractEdifactVersionFromUnh(msg.UNH ?? msg);
            if (v) return v;
          }
        }
      }
    }
  } catch {
    return null;
  }
  return null;
}

export function getAvailableVersionsForStandard(standard: EdiEnvelopeStandard): readonly string[] {
  return EDI_VERSIONS_BY_STANDARD[standard];
}

export function formatDetectedSpecBadge(
  standard: string | null,
  version: string | null,
  transactionType: string | null,
): string | null {
  const parts = [standard, version, transactionType].filter(
    (part): part is string => typeof part === 'string' && part.trim().length > 0,
  );
  return parts.length > 0 ? parts.join(' · ') : null;
}

export function parseTransformSuccessResult(data: EdiToolTransformResponse): ParsedEdiToolResult {
  const detectedStandard = data.detected_standard ?? null;
  const detectedVersion = data.detected_version ?? null;
  const detectedTransactionType = data.detected_transaction_type ?? null;
  const apiPayload = data.api_payload ?? '';
  const businessJson = data.business_json ?? '';
  const businessApiPayload = data.business_api_payload ?? '';
  const normalizedEdiJson = data.normalized_edi_json ?? '';

  if (!data.result) {
    let parsedErrors: string[] = [];
    if (data.error) {
      try {
        const parsedError = JSON.parse(data.error) as { errors?: unknown; message?: unknown };
        if (Array.isArray(parsedError.errors)) {
          parsedErrors = parsedError.errors.map(String);
        } else if (
          typeof parsedError.message === 'string' &&
          parsedError.message.trim().length > 0
        ) {
          parsedErrors = [parsedError.message.trim()];
        }
      } catch {
        parsedErrors = data.error
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean);
      }
    }
    return {
      outputResult: data.valid ? 'Valid format.' : data.error || 'Unknown error occurred.',
      apiPayload,
      businessJson,
      businessApiPayload,
      normalizedEdiJson,
      validationErrors: parsedErrors,
      detectedStandard,
      detectedVersion,
      detectedTransactionType,
    };
  }

  try {
    const parsed = JSON.parse(data.result) as {
      data?: unknown;
      meta?: {
        validation_errors?: string[];
        standard?: string | null;
        version?: string | null;
        transaction_type?: string | null;
      };
    };

    if (parsed.data !== undefined && parsed.meta) {
      const resultString =
        typeof parsed.data === 'string' ? parsed.data : JSON.stringify(parsed.data, null, 2);
      return {
        outputResult: resultString,
        apiPayload,
        businessJson,
        businessApiPayload,
        normalizedEdiJson,
        validationErrors: parsed.meta.validation_errors || [],
        detectedStandard: detectedStandard ?? parsed.meta.standard ?? null,
        detectedVersion: detectedVersion ?? parsed.meta.version ?? null,
        detectedTransactionType: detectedTransactionType ?? parsed.meta.transaction_type ?? null,
      };
    }
  } catch {
    // Result is raw EDI text rather than wrapped JSON envelope.
  }

  const lineErrors =
    !data.valid && data.error
      ? data.error
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean)
      : [];

  return {
    outputResult: data.result,
    apiPayload,
    businessJson,
    businessApiPayload,
    normalizedEdiJson,
    validationErrors: lineErrors,
    detectedStandard,
    detectedVersion,
    detectedTransactionType,
  };
}

export function resolveCopyableOutput(
  outputFormat: EdiToolOutputFormat,
  outputResult: string,
  apiPayload: string,
  businessJson = '',
  businessApiPayload = '',
  apiPayloadFormat: EdiToolApiPayloadFormat = 'EDI_JSON',
): { readonly content: string; readonly label: string } {
  if (outputFormat === 'Business JSON') {
    return { content: businessJson, label: 'Business JSON' };
  }
  if (outputFormat === 'API Payload') {
    const content = apiPayloadFormat === 'BUSINESS_JSON' ? businessApiPayload : apiPayload;
    return { content, label: 'API Payload' };
  }
  return { content: outputResult, label: 'Output' };
}
