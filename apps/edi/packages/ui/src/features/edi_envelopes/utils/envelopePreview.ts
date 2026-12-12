import type { EdiEnvelopeStandard, EdiUsageIndicator } from '../types';

export const X12_QUALIFIERS = [
  { value: 'ZZ', label: 'ZZ — Mutually Defined' },
  { value: '01', label: '01 — D-U-N-S Number' },
  { value: '12', label: '12 — Telephone Number' },
  { value: '14', label: '14 — D-U-N-S + Suffix' },
  { value: '08', label: '08 — UCC EDI Comm ID' },
  { value: '02', label: '02 — SCAC' },
] as const;

export const EDIFACT_QUALIFIERS = [
  { value: '14', label: '14 — EAN / GLN' },
  { value: 'ZZ', label: 'ZZ — Mutually Defined' },
  { value: 'ZZZ', label: 'ZZZ — Mutually Defined (4-char)' },
  { value: '01', label: '01 — D-U-N-S Number' },
  { value: '30', label: '30 — ISO 6523' },
] as const;

export const EDIFACT_SYNTAX_IDENTIFIERS = [
  { value: 'UNOA:3', label: 'UNOA:3 — Level A (Uppercase ASCII)' },
  { value: 'UNOB:3', label: 'UNOB:3 — Level B (Mixed-case ASCII)' },
  { value: 'UNOC:3', label: 'UNOC:3 — Level C (ISO 8859-1 Latin)' },
  { value: 'UNOA:4', label: 'UNOA:4 — Level A (Syntax v4)' },
] as const;

export const EDI_VERSIONS_BY_STANDARD: Record<EdiEnvelopeStandard, readonly string[]> = {
  X12: ['005010', '004010', '004030', '006020', '003070', '003060', '003050', '003040'],
  EDIFACT: ['D96A', 'D01B', 'D03A', 'D93A'],
};

export const X12_SEGMENT_TERMINATORS = [
  { value: '~', label: '~ — Tilde (~)' },
  { value: '\n', label: '\\n — Line Feed (LF)' },
  { value: '~\n', label: '~\\n — Tilde + Newline (~\\n)' },
] as const;

export const EDIFACT_SEGMENT_TERMINATORS = [
  { value: "'", label: "' — Apostrophe (')" },
  { value: "'\n", label: "'\\n — Apostrophe + Newline ('\\n)" },
] as const;

export interface EnvelopePreviewInput {
  readonly standard: EdiEnvelopeStandard;
  readonly version: string;
  readonly usageIndicator?: EdiUsageIndicator;
  readonly syntaxIdentifier?: string | null;
  readonly interchangeSenderQualifier: string;
  readonly interchangeSenderId: string;
  readonly interchangeReceiverQualifier: string;
  readonly interchangeReceiverId: string;
  readonly gsSenderId?: string | null;
  readonly gsReceiverId?: string | null;
  readonly transactionType?: string | null;
  readonly segmentTerminator?: string | null;
  readonly elementSeparator?: string | null;
  readonly subelementSeparator?: string | null;
}

function normalizePreviewTxType(value: string | null | undefined): string {
  const trimmed = (value ?? '').trim();
  return trimmed === '' || trimmed === '*' ? '*' : trimmed.toUpperCase();
}

/**
 * Generates a realistic 2-line ANSI X12 (ISA/GS) or EDIFACT (UNB/UNH) envelope preview.
 */
export function formatEdiEnvelopePreview(input: EnvelopePreviewInput): string {
  const usage: EdiUsageIndicator = input.usageIndicator === 'T' ? 'T' : 'P';
  const senderId = (input.interchangeSenderId || 'SENDER_ID').trim().toUpperCase();
  const receiverId = (input.interchangeReceiverId || 'RECEIVER_ID').trim().toUpperCase();
  const tx = normalizePreviewTxType(input.transactionType);

  if (input.standard === 'EDIFACT') {
    const ver = (input.version || 'D96A').trim().toUpperCase() || 'D96A';
    const syntax = (input.syntaxIdentifier || 'UNOA:3').trim().toUpperCase() || 'UNOA:3';
    const sQual = (input.interchangeSenderQualifier || '14').trim().toUpperCase();
    const rQual = (input.interchangeReceiverQualifier || '14').trim().toUpperCase();
    const msgType = tx === '*' ? 'ORDERS' : tx;
    const release = ver.length >= 2 && /^[A-Z]\d/.test(ver) ? `${ver[0]}:${ver.slice(1)}` : ver;
    const testSuffix = usage === 'T' ? '+++++1' : '';
    const edifactTerm =
      input.segmentTerminator && input.segmentTerminator.length > 0 ? input.segmentTerminator : "'";
    const displayEdifactTerm = edifactTerm.replace(/\r?\n$/, '');

    return [
      `UNB+${syntax}+${senderId}:${sQual}+${receiverId}:${rQual}+261129:0001+000000001${testSuffix}${displayEdifactTerm}`,
      `UNH+1+${msgType}:${release}:UN${displayEdifactTerm}`,
    ].join('\n');
  }

  const ver = (input.version || '005010').trim() || '005010';
  const sQual = (input.interchangeSenderQualifier || 'ZZ')
    .trim()
    .toUpperCase()
    .padEnd(2, ' ')
    .slice(0, 2);
  const rQual = (input.interchangeReceiverQualifier || '01')
    .trim()
    .toUpperCase()
    .padEnd(2, ' ')
    .slice(0, 2);
  const gsS = (input.gsSenderId || senderId).trim().toUpperCase();
  const gsR = (input.gsReceiverId || receiverId).trim().toUpperCase();
  const isaVersion = ver.slice(0, 5).padEnd(5, '0');
  const paddedS = senderId.padEnd(15, ' ').slice(0, 15);
  const paddedR = receiverId.padEnd(15, ' ').slice(0, 15);
  const elemSep = input.elementSeparator?.trim() || '*';
  const subSep = input.subelementSeparator?.trim() || ':';
  const segTerm =
    input.segmentTerminator && input.segmentTerminator.length > 0 ? input.segmentTerminator : '~';
  const visibleTerm = segTerm.replace(/\r?\n$/, '');

  if (segTerm === '~') {
    return (
      `ISA${elemSep}00${elemSep}          ${elemSep}00${elemSep}          ${elemSep}${sQual}${elemSep}${paddedS}${elemSep}${rQual}${elemSep}${paddedR}${elemSep}261129${elemSep}0001${elemSep}U${elemSep}${isaVersion}${elemSep}000000001${elemSep}0${elemSep}${usage}${elemSep}${subSep}~` +
      `GS${elemSep}PO${elemSep}${gsS}${elemSep}${gsR}${elemSep}20261129${elemSep}0001${elemSep}1${elemSep}X${elemSep}${ver}~`
    );
  }

  return [
    `ISA${elemSep}00${elemSep}          ${elemSep}00${elemSep}          ${elemSep}${sQual}${elemSep}${paddedS}${elemSep}${rQual}${elemSep}${paddedR}${elemSep}261129${elemSep}0001${elemSep}U${elemSep}${isaVersion}${elemSep}000000001${elemSep}0${elemSep}${usage}${elemSep}${subSep}${visibleTerm}`,
    `GS${elemSep}PO${elemSep}${gsS}${elemSep}${gsR}${elemSep}20261129${elemSep}0001${elemSep}1${elemSep}X${elemSep}${ver}${visibleTerm}`,
  ].join('\n');
}
