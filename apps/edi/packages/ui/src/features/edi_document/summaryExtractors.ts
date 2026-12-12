import { EDI_DOC_TYPE_LABELS } from './constants';
import { asRecords, asTrimmed, type JsonRecord } from './jsonHelpers';
import { decodeQualifierValue } from './qualifierRegistry';
import type {
  DocumentSummaryHighlight,
  EdiDocumentStandard,
  TransactionDocumentSummary,
} from './types';
import { formatEdiDate } from './valueFormatters';

export interface RawTransactionContext {
  readonly id: string;
  readonly standard: EdiDocumentStandard;
  readonly version: string | null;
  readonly transactionType: string | null;
  readonly controlNumber: string | null;
  readonly body: JsonRecord;
}

type DocumentSummaryExtractor = (ctx: RawTransactionContext) => readonly DocumentSummaryHighlight[];

function extractSegment(body: JsonRecord, tag: string): JsonRecord | null {
  const first = asRecords(body[tag])[0];
  return first ?? null;
}

function extract204Highlights(ctx: RawTransactionContext): readonly DocumentSummaryHighlight[] {
  const highlights: DocumentSummaryHighlight[] = [];
  const b2 = extractSegment(ctx.body, 'B2');
  const b2a = extractSegment(ctx.body, 'B2A');
  const l3 = extractSegment(ctx.body, 'L3');
  const stops = asRecords(ctx.body.loop_S5);

  const shipmentId = asTrimmed(b2?.B204);
  if (shipmentId) highlights.push({ label: 'Shipment ID', value: shipmentId });

  const purposeCode = asTrimmed(b2a?.B2A01);
  if (purposeCode) {
    highlights.push({
      label: 'Purpose',
      value: decodeQualifierValue('X12', 'F353', 'B2A01', purposeCode) ?? purposeCode,
    });
  }

  const scac = asTrimmed(b2?.B202);
  if (scac) highlights.push({ label: 'Carrier', value: scac });

  if (stops.length > 0) {
    highlights.push({ label: 'Stops', value: String(stops.length) });
  }

  const weight = asTrimmed(l3?.L301);
  const weightUnit = asTrimmed(l3?.L312);
  if (weight) {
    const unitLabel = weightUnit
      ? (decodeQualifierValue('X12', 'F188', 'L312', weightUnit) ?? weightUnit)
      : 'lb';
    highlights.push({ label: 'Weight', value: `${weight} ${unitLabel}` });
  }

  return highlights;
}

function extract997Highlights(ctx: RawTransactionContext): readonly DocumentSummaryHighlight[] {
  const highlights: DocumentSummaryHighlight[] = [];
  const ak1 = extractSegment(ctx.body, 'AK1');
  const ak9 = extractSegment(ctx.body, 'AK9');

  const groupId = asTrimmed(ak1?.AK101);
  const groupCtrl = asTrimmed(ak1?.AK102);
  if (groupCtrl) {
    highlights.push({
      label: 'Acknowledged Group',
      value: groupId ? `${groupId} #${groupCtrl}` : `#${groupCtrl}`,
    });
  }

  const ackCode = asTrimmed(ak9?.AK901);
  if (ackCode) {
    highlights.push({
      label: 'Status',
      value: `${decodeQualifierValue('X12', 'F715', 'AK901', ackCode) ?? ackCode} (${ackCode})`,
    });
  }

  const accepted = asTrimmed(ak9?.AK904);
  const received = asTrimmed(ak9?.AK903);
  if (accepted && received) {
    highlights.push({ label: 'Transactions', value: `${accepted} / ${received} accepted` });
  }

  return highlights;
}

function extract850Highlights(ctx: RawTransactionContext): readonly DocumentSummaryHighlight[] {
  const highlights: DocumentSummaryHighlight[] = [];
  const beg = extractSegment(ctx.body, 'BEG');
  const lines = asRecords(ctx.body.loop_PO1);

  const poNum = asTrimmed(beg?.BEG03);
  if (poNum) highlights.push({ label: 'PO Number', value: poNum });

  const poDate = asTrimmed(beg?.BEG05);
  if (poDate) highlights.push({ label: 'Order Date', value: formatEdiDate(poDate) ?? poDate });

  if (lines.length > 0) highlights.push({ label: 'Line Items', value: String(lines.length) });
  return highlights;
}

function extract810Highlights(ctx: RawTransactionContext): readonly DocumentSummaryHighlight[] {
  const highlights: DocumentSummaryHighlight[] = [];
  const big = extractSegment(ctx.body, 'BIG');
  const tds = extractSegment(ctx.body, 'TDS');

  const invNum = asTrimmed(big?.BIG02);
  if (invNum) highlights.push({ label: 'Invoice #', value: invNum });

  const invDate = asTrimmed(big?.BIG01);
  if (invDate) highlights.push({ label: 'Date', value: formatEdiDate(invDate) ?? invDate });

  const centsRaw = asTrimmed(tds?.TDS01);
  if (centsRaw && /^\d+$/.test(centsRaw)) {
    highlights.push({ label: 'Total', value: `$${(Number(centsRaw) / 100).toFixed(2)}` });
  }

  return highlights;
}

function extractEdifactGenericHighlights(
  ctx: RawTransactionContext,
): readonly DocumentSummaryHighlight[] {
  const highlights: DocumentSummaryHighlight[] = [];
  const bgm = extractSegment(ctx.body, 'BGM');
  const docNum = asTrimmed(bgm?.['C106.1004']) ?? asTrimmed(bgm?.BGM02);
  if (docNum) highlights.push({ label: 'Document #', value: docNum });

  const docCode = asTrimmed(bgm?.['C002.1001']);
  if (docCode) {
    highlights.push({
      label: 'Document',
      value: decodeQualifierValue('EDIFACT', '1001', 'C002.1001', docCode) ?? docCode,
    });
  }

  return highlights;
}

const DOCUMENT_SUMMARY_EXTRACTORS: Readonly<Record<string, DocumentSummaryExtractor>> = {
  '204': extract204Highlights,
  '997': extract997Highlights,
  '999': extract997Highlights,
  '850': extract850Highlights,
  '810': extract810Highlights,
  APERAK: extractEdifactGenericHighlights,
  ORDERS: extractEdifactGenericHighlights,
  INVOIC: extractEdifactGenericHighlights,
  DESADV: extractEdifactGenericHighlights,
  CONTRL: extractEdifactGenericHighlights,
};

/** Open-Closed builder generating plain-English summary highlights per transaction set. */
export function buildTransactionSummary(ctx: RawTransactionContext): TransactionDocumentSummary {
  const txUpper = ctx.transactionType?.toUpperCase() ?? null;
  const extractor = txUpper ? DOCUMENT_SUMMARY_EXTRACTORS[txUpper] : undefined;
  const extracted = extractor ? extractor(ctx) : [];
  const highlights: DocumentSummaryHighlight[] = [...extracted];

  if (highlights.length === 0 && ctx.controlNumber) {
    highlights.push({ label: 'Control #', value: ctx.controlNumber });
  }
  if (ctx.version) {
    highlights.push({ label: 'Spec', value: `${ctx.standard} ${ctx.version}` });
  }

  return {
    id: ctx.id,
    standard: ctx.standard,
    version: ctx.version,
    transactionType: ctx.transactionType,
    controlNumber: ctx.controlNumber,
    documentTitle:
      (txUpper ? EDI_DOC_TYPE_LABELS[txUpper] : undefined) ??
      (txUpper ? `${ctx.standard} ${txUpper}` : `${ctx.standard} Document`),
    highlights,
  };
}
