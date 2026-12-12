export type JsonRecord = Readonly<Record<string, unknown>>;

export function isRecord(value: unknown): value is JsonRecord {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function asRecords(value: unknown): readonly JsonRecord[] {
  if (Array.isArray(value)) {
    return value.filter(isRecord);
  }
  return isRecord(value) ? [value] : [];
}

export function asStr(value: unknown): string {
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return '';
}

export function asTrimmed(value: unknown): string | null {
  const s = asStr(value).trim();
  return s || null;
}

export function unwrapAstRecord(data: unknown): unknown {
  return isRecord(data) && 'record' in data && data.record !== undefined ? data.record : data;
}
