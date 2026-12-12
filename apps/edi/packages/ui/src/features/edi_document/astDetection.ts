import { asRecords, asTrimmed, isRecord, type JsonRecord } from './jsonHelpers';
import type {
  DocumentGroupNode,
  DocumentNode,
  EdiDictionary,
  EdiDocumentMetadataHint,
  EdiDocumentStandard,
} from './types';

export const ENVELOPE_SEGMENTS = new Set([
  'ISA',
  'GS',
  'ST',
  'SE',
  'GE',
  'IEA',
  'UNA',
  'UNB',
  'UNG',
  'UNH',
  'UNT',
  'UNZ',
  'UNE',
]);

const CONTAINER_GROUP_PREFIXES = [
  'interchange_',
  'group_',
  'transaction_',
  'message_',
  'loop_',
] as const;

export function isPartyGroupNode(node: DocumentNode): node is DocumentGroupNode {
  return node.kind === 'group' && (node.rawKey === 'loop_N1' || node.rawKey === 'loop_NAD');
}

export function isContainerGroupKey(key: string): boolean {
  return CONTAINER_GROUP_PREFIXES.some((prefix) => key.startsWith(prefix)) || key.includes('_');
}

/** Identifies whether an AST property represents a segment even when dictionary lookup is empty. */
export function isSegmentObject(
  key: string,
  items: readonly JsonRecord[],
  dictionary: EdiDictionary,
): boolean {
  if (isContainerGroupKey(key)) return false;
  if (dictionary.segments[key]) return true;
  return items.every((item) =>
    Object.entries(item).every(([childKey, childVal]) => {
      if (isContainerGroupKey(childKey)) return false;
      if (Array.isArray(childVal)) return childVal.every((el) => !isRecord(el));
      if (isRecord(childVal)) {
        return Object.values(childVal).every(
          (nested) => !isRecord(nested) && !Array.isArray(nested),
        );
      }
      return true;
    }),
  );
}

export function formatEdifactReleaseVersion(
  seg: JsonRecord | undefined,
  verKey: string,
  relKey: string,
): string | null {
  const flatVer = asTrimmed(seg?.[verKey]);
  const flatRel = asTrimmed(seg?.[relKey]);
  if (flatVer && flatRel) return `${flatVer}${flatRel}`.toUpperCase();

  const [compositeKey, subVerKey] = verKey.split('.');
  const [, subRelKey] = relKey.split('.');
  if (compositeKey && subVerKey && subRelKey && seg) {
    const composite = seg[compositeKey];
    if (isRecord(composite)) {
      const nestedVer = asTrimmed(composite[subVerKey]);
      const nestedRel = asTrimmed(composite[subRelKey]);
      if (nestedVer && nestedRel) return `${nestedVer}${nestedRel}`.toUpperCase();
    }
  }
  return null;
}

export function detectDocumentStandard(
  data: unknown,
  hint?: EdiDocumentMetadataHint,
): EdiDocumentStandard {
  const hinted = hint?.standard?.trim().toUpperCase();
  if (hinted === 'EDIFACT') return 'EDIFACT';
  if (hinted === 'X12') return 'X12';

  const doc = Array.isArray(data) ? data[0] : data;
  if (isRecord(doc)) {
    if (
      'interchange_UNB' in doc ||
      'UNB' in doc ||
      'UNG' in doc ||
      'UNH' in doc ||
      'BGM' in doc ||
      'UCI' in doc
    ) {
      return 'EDIFACT';
    }
  }
  return 'X12';
}

export function detectDocumentVersion(
  data: unknown,
  standard: EdiDocumentStandard,
  hint?: EdiDocumentMetadataHint,
): string | null {
  const hintedVer = hint?.version?.trim();
  if (hintedVer) return hintedVer;

  const doc = Array.isArray(data) ? data[0] : data;
  if (!isRecord(doc)) return null;

  if (standard === 'X12') {
    const isaNode = asRecords(doc.interchange_ISA)[0];
    const gsNode = isaNode ? asRecords(isaNode.group_GS)[0] : undefined;
    const gsSeg = gsNode ? asRecords(gsNode.GS)[0] : undefined;
    const gsVer = asTrimmed(gsSeg?.GS08);
    if (gsVer) return gsVer;

    const isaSeg = isaNode ? asRecords(isaNode.ISA)[0] : undefined;
    const isaVer = asTrimmed(isaSeg?.ISA12);
    if (isaVer) return isaVer.length === 5 ? `${isaVer}0` : isaVer;
    return null;
  }

  const unbNode = asRecords(doc.interchange_UNB)[0];
  const unhNode =
    (unbNode
      ? (asRecords(unbNode.transaction_UNH)[0] ?? asRecords(unbNode.message_UNH)[0])
      : null) ??
    (unbNode
      ? (asRecords(asRecords(unbNode.group_UNG)[0]?.transaction_UNH)[0] ??
        asRecords(asRecords(unbNode.group_UNG)[0]?.message_UNH)[0])
      : null);
  const unhSeg = unhNode ? asRecords(unhNode.UNH)[0] : asRecords(doc.UNH)[0];
  return formatEdifactReleaseVersion(unhSeg, 'S009.0052', 'S009.0054');
}
