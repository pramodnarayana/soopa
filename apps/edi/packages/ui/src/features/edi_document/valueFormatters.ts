const MONTHS_SHORT = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
] as const;

const X12_DATE_REFS = new Set(['F373', 'FI08', 'F1251']);
const X12_TIME_REFS = new Set(['F337', 'FI09']);
const X12_DATE_KEYS = new Set([
  'ISA09',
  'GS04',
  'G6202',
  'DTM02',
  'B2A04',
  'B1004',
  'BEG05',
  'BIG01',
  'BIG03',
]);
const X12_TIME_KEYS = new Set(['ISA10', 'GS05', 'G6204', 'DTM03', 'AT706']);

function isValidCalendarDate(year: number, month: number, day: number): boolean {
  if (month < 1 || month > 12 || day < 1 || day > 31) return false;
  const dt = new Date(Date.UTC(year, month - 1, day));
  return dt.getUTCFullYear() === year && dt.getUTCMonth() === month - 1 && dt.getUTCDate() === day;
}

/** Formats 6-digit YYMMDD or 8-digit CCYYMMDD EDI dates into readable strings. */
export function formatEdiDate(raw: string): string | null {
  const clean = raw.trim();
  if (/^\d{8}$/.test(clean)) {
    const year = Number.parseInt(clean.slice(0, 4), 10);
    const month = Number.parseInt(clean.slice(4, 6), 10);
    const day = Number.parseInt(clean.slice(6, 8), 10);
    if (!isValidCalendarDate(year, month, day)) return null;
    return `${MONTHS_SHORT[month - 1]} ${day}, ${year}`;
  }
  if (/^\d{6}$/.test(clean)) {
    const yy = Number.parseInt(clean.slice(0, 2), 10);
    const year = yy >= 70 ? 1900 + yy : 2000 + yy;
    const month = Number.parseInt(clean.slice(2, 4), 10);
    const day = Number.parseInt(clean.slice(4, 6), 10);
    if (!isValidCalendarDate(year, month, day)) return null;
    return `${MONTHS_SHORT[month - 1]} ${day}, ${year}`;
  }
  return null;
}

/** Formats 4-digit HHMM or 6-digit HHMMSS EDI times into readable 12-hour strings. */
export function formatEdiTime(raw: string): string | null {
  const clean = raw.trim();
  if (!/^\d{4}(\d{2})?$/.test(clean)) return null;
  const hour24 = Number.parseInt(clean.slice(0, 2), 10);
  const minute = Number.parseInt(clean.slice(2, 4), 10);
  const second = clean.length === 6 ? Number.parseInt(clean.slice(4, 6), 10) : null;
  if (hour24 > 23 || minute > 59 || (second !== null && second > 59)) return null;
  const period = hour24 >= 12 ? 'PM' : 'AM';
  const hour12 = hour24 % 12 === 0 ? 12 : hour24 % 12;
  const minPad = String(minute).padStart(2, '0');
  if (second !== null) {
    return `${hour12}:${minPad}:${String(second).padStart(2, '0')} ${period}`;
  }
  return `${hour12}:${minPad} ${period}`;
}

/** Formats EDIFACT DTM 2380 values guided by format qualifier 2379 (e.g., 102 = CCYYMMDD, 203 = CCYYMMDDHHMM). */
export function formatEdifactDateTime(raw: string, formatCode?: string | null): string | null {
  const clean = raw.trim();
  if (formatCode === '203' && /^\d{12}$/.test(clean)) {
    const datePart = formatEdiDate(clean.slice(0, 8));
    const timePart = formatEdiTime(clean.slice(8, 12));
    return datePart && timePart ? `${datePart} · ${timePart}` : null;
  }
  if (formatCode === '102' || /^\d{8}$/.test(clean)) {
    return formatEdiDate(clean.slice(0, 8));
  }
  if (/^\d{6}$/.test(clean)) {
    return formatEdiDate(clean);
  }
  return null;
}

/** Formats an element value based on its element key/ref and optional decoded code meaning. */
export function formatElementDisplayValue(params: {
  readonly elementKey: string;
  readonly elementRef: string | null;
  readonly rawValue: string;
  readonly codeDescription: string | null;
}): string {
  const { elementKey, elementRef, rawValue, codeDescription } = params;
  if (codeDescription) {
    return codeDescription;
  }
  const normalizedKey = elementKey.toUpperCase();
  if ((elementRef && X12_DATE_REFS.has(elementRef)) || X12_DATE_KEYS.has(normalizedKey)) {
    return formatEdiDate(rawValue) ?? rawValue;
  }
  if ((elementRef && X12_TIME_REFS.has(elementRef)) || X12_TIME_KEYS.has(normalizedKey)) {
    return formatEdiTime(rawValue) ?? rawValue;
  }
  if (normalizedKey === '0017' || normalizedKey.endsWith('.0017')) {
    return formatEdiDate(rawValue) ?? rawValue;
  }
  if (normalizedKey === '0019' || normalizedKey.endsWith('.0019')) {
    return formatEdiTime(rawValue) ?? rawValue;
  }
  return rawValue;
}
