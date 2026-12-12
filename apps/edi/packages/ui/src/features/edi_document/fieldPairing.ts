import { ENVELOPE_SEGMENTS } from './astDetection';
import type { ParsedEdiError } from './ediErrors';
import { resolveElementMetadata } from './elementResolver';
import { asStr, asTrimmed, isRecord, type JsonRecord } from './jsonHelpers';
import { decodeQualifierValue } from './qualifierRegistry';
import type {
  DocumentSegmentNode,
  EdiDictionary,
  EdiDocumentStandard,
  InterpretedField,
} from './types';
import {
  formatEdiDate,
  formatEdifactDateTime,
  formatEdiTime,
  formatElementDisplayValue,
} from './valueFormatters';

type PairedFieldsBuilder = (
  standard: EdiDocumentStandard,
  rawSegment: JsonRecord,
  fields: readonly InterpretedField[],
) => readonly InterpretedField[];

function findFieldErrors(
  fields: readonly InterpretedField[],
  keys: readonly string[],
): readonly ParsedEdiError[] {
  const keySet = new Set(keys);
  return fields.filter((f) => keySet.has(f.elementKey)).flatMap((f) => f.errors);
}

function pairX12DateSegment(params: {
  readonly raw: JsonRecord;
  readonly fields: readonly InterpretedField[];
  readonly qualKey: string;
  readonly dateKey: string;
  readonly timeKey: string;
  readonly tzKey?: string;
}): readonly InterpretedField[] {
  const { raw, fields, qualKey, dateKey, timeKey, tzKey } = params;
  const qual = asTrimmed(raw[qualKey]);
  const dateRaw = asTrimmed(raw[dateKey]);
  if (!qual || !dateRaw) return fields;

  const qualLabel = decodeQualifierValue('X12', 'F374', qualKey, qual) ?? `Date (${qual})`;
  const formattedDate = formatEdiDate(dateRaw) ?? dateRaw;
  const timeRaw = asTrimmed(raw[timeKey]);
  const tzRaw = tzKey ? asTrimmed(raw[tzKey]) : null;
  const formattedTime = timeRaw ? (formatEdiTime(timeRaw) ?? timeRaw) : null;
  const displayParts = [formattedDate];
  if (formattedTime) {
    displayParts.push(tzRaw ? `${formattedTime} ${tzRaw}` : formattedTime);
  }

  const consumedKeys = [qualKey, dateKey, timeKey, ...(tzKey ? [tzKey] : [])];
  const consumedSet = new Set(consumedKeys);
  const rest = fields.filter((f) => !consumedSet.has(f.elementKey));

  return [
    {
      elementKey: qualKey,
      elementRef: 'F374',
      label: qualLabel,
      rawValue: [qual, dateRaw, timeRaw, tzRaw].filter(Boolean).join(' '),
      displayValue: displayParts.join(' · '),
      codeDescription: qualLabel,
      rawCodeHint: `${qualKey}=${qual}, ${dateKey}=${dateRaw}`,
      errors: findFieldErrors(fields, consumedKeys),
    },
    ...rest,
  ];
}

function pairX12Reference(qualKey: string, valKey: string, refId: string): PairedFieldsBuilder {
  return (_std, raw, fields) => {
    const qual = asTrimmed(raw[qualKey]);
    const val = asTrimmed(raw[valKey]);
    if (!qual || !val) return fields;
    const label = decodeQualifierValue('X12', refId, qualKey, qual) ?? `Reference (${qual})`;
    const rest = fields.filter((f) => f.elementKey !== qualKey && f.elementKey !== valKey);
    return [
      {
        elementKey: valKey,
        elementRef: refId,
        label,
        rawValue: val,
        displayValue: val,
        codeDescription: null,
        rawCodeHint: `${qualKey}=${qual}, ${valKey}=${val}`,
        errors: findFieldErrors(fields, [qualKey, valKey]),
      },
      ...rest,
    ];
  };
}

function pairDtm(
  standard: EdiDocumentStandard,
  raw: JsonRecord,
  fields: readonly InterpretedField[],
): readonly InterpretedField[] {
  if (standard === 'EDIFACT') {
    const qual = asTrimmed(raw['C507.2005']);
    const val = asTrimmed(raw['C507.2380']);
    const fmt = asTrimmed(raw['C507.2379']);
    if (!qual || !val) return fields;
    const label = decodeQualifierValue('EDIFACT', '2005', 'C507.2005', qual) ?? `Date (${qual})`;
    const formatted = formatEdifactDateTime(val, fmt) ?? val;
    const consumedKeys = ['C507.2005', 'C507.2380', 'C507.2379'];
    const consumedSet = new Set(consumedKeys);
    const rest = fields.filter((f) => !consumedSet.has(f.elementKey));
    return [
      {
        elementKey: 'C507.2380',
        elementRef: '2380',
        label,
        rawValue: val,
        displayValue: formatted,
        codeDescription: label,
        rawCodeHint: `2005=${qual}, 2380=${val}`,
        errors: findFieldErrors(fields, consumedKeys),
      },
      ...rest,
    ];
  }
  return pairX12DateSegment({
    raw,
    fields,
    qualKey: 'DTM01',
    dateKey: 'DTM02',
    timeKey: 'DTM03',
  });
}

const PAIRED_FIELD_BUILDERS: Readonly<Record<string, PairedFieldsBuilder>> = {
  G62: (_std, raw, fields) =>
    pairX12DateSegment({
      raw,
      fields,
      qualKey: 'G6201',
      dateKey: 'G6202',
      timeKey: 'G6204',
      tzKey: 'G6205',
    }),
  N9: pairX12Reference('N901', 'N902', 'F128'),
  L11: pairX12Reference('L1102', 'L1101', 'F128'),
  REF: pairX12Reference('REF01', 'REF02', 'F128'),
  DTM: pairDtm,
};

function flattenSegmentEntries(
  rawSegment: JsonRecord,
  prefix = '',
): readonly { readonly key: string; readonly value: string }[] {
  const out: { key: string; value: string }[] = [];
  for (const [k, v] of Object.entries(rawSegment)) {
    const fullKey = prefix ? `${prefix}.${k}` : k;
    if (isRecord(v)) {
      out.push(...flattenSegmentEntries(v, fullKey));
    } else if (Array.isArray(v)) {
      v.forEach((item, idx) => {
        const itemKey = `${fullKey}.${idx + 1}`;
        if (isRecord(item)) {
          out.push(...flattenSegmentEntries(item, itemKey));
        } else if (item !== null && item !== undefined) {
          out.push({ key: itemKey, value: asStr(item) });
        }
      });
    } else if (v !== null && v !== undefined) {
      out.push({ key: fullKey, value: asStr(v) });
    }
  }
  return out;
}

function buildRawSegmentPreview(
  standard: EdiDocumentStandard,
  tag: string,
  entries: readonly { readonly key: string; readonly value: string }[],
): string {
  const sep = standard === 'EDIFACT' ? '+' : '*';
  const term = standard === 'EDIFACT' ? "'" : '~';
  const parts = entries.map((e) => e.value).filter((v) => v !== '');
  return parts.length > 0 ? `${tag}${sep}${parts.join(sep)}${term}` : `${tag}${term}`;
}

export function buildSegmentNode(params: {
  readonly id: string;
  readonly tag: string;
  readonly rawSegment: JsonRecord;
  readonly standard: EdiDocumentStandard;
  readonly dictionary: EdiDictionary;
  readonly errorMap: ReadonlyMap<string, readonly ParsedEdiError[]>;
}): DocumentSegmentNode {
  const { id, tag, rawSegment, standard, dictionary, errorMap } = params;
  const segDef = dictionary.segments[tag];
  const segErrors = errorMap.get(tag) ?? [];

  const isSegmentTagTarget = (elem: string | null): boolean =>
    elem !== null && (ENVELOPE_SEGMENTS.has(elem) || Boolean(dictionary.segments[elem]));

  const elemErrors = segErrors.filter((e) => e.element !== null && !isSegmentTagTarget(e.element));
  const segmentErrors = segErrors.filter(
    (e) => e.element === null || isSegmentTagTarget(e.element),
  );

  const flatEntries = flattenSegmentEntries(rawSegment);
  const entryMap = new Map(flatEntries.map((e) => [e.key, e.value]));
  for (const err of elemErrors) {
    if (err.element && !entryMap.has(err.element)) {
      entryMap.set(err.element, '');
    }
  }

  const fields: InterpretedField[] = [];
  for (const [elemKey, rawValue] of entryMap.entries()) {
    const myErrors = elemErrors.filter((e) => e.element === elemKey);
    if (rawValue === '' && myErrors.length === 0) continue;

    const meta = resolveElementMetadata(standard, dictionary, tag, elemKey);
    const codeDescription = decodeQualifierValue(standard, meta.elementRef, elemKey, rawValue);
    const displayValue =
      rawValue === ''
        ? 'Missing'
        : formatElementDisplayValue({
            elementKey: elemKey,
            elementRef: meta.elementRef,
            rawValue,
            codeDescription,
          });
    const rawCodeHint =
      codeDescription || displayValue !== rawValue ? `${elemKey}=${rawValue}` : elemKey;

    fields.push({
      elementKey: elemKey,
      elementRef: meta.elementRef,
      label: meta.label,
      rawValue,
      displayValue,
      codeDescription,
      rawCodeHint,
      errors: myErrors,
    });
  }

  const pairedBuilder = PAIRED_FIELD_BUILDERS[tag];
  const pairedFields = pairedBuilder ? pairedBuilder(standard, rawSegment, fields) : fields;
  const fieldErrorCount = fields.reduce((acc, f) => acc + f.errors.length, 0);

  return {
    kind: 'segment',
    id,
    tag,
    title: segDef?.info ?? tag,
    rawPreview: buildRawSegmentPreview(standard, tag, flatEntries),
    isEnvelope: ENVELOPE_SEGMENTS.has(tag),
    fields,
    pairedFields,
    segmentErrors,
    totalErrorCount: segmentErrors.length + fieldErrorCount,
  };
}
