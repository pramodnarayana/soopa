import type { EdiEnvelopeItem, EdiEnvelopeStandard, EdiUsageIndicator } from '../types';

export interface EdiEnvelopeDraft {
  readonly name: string;
  readonly standard: EdiEnvelopeStandard;
  readonly version: string;
  readonly usageIndicator: EdiUsageIndicator;
  readonly senderQualifier: string;
  readonly senderId: string;
  readonly receiverQualifier: string;
  readonly receiverId: string;
  readonly gsSameAsIsa: boolean;
  readonly gsSenderId: string;
  readonly gsReceiverId: string;
  readonly syntaxIdentifier: string;
  readonly segmentTerminator: string;
  readonly elementSeparator: string;
  readonly subelementSeparator: string;
}

export function normalizeSegmentTerminator(
  rawValue: string | null | undefined,
  standard: EdiEnvelopeStandard,
): string {
  const defaultTerm = standard === 'EDIFACT' ? "'" : '~';
  if (!rawValue) return defaultTerm;
  if (rawValue === '\\n') return '\n';
  if (rawValue === '~\\n') return '~\n';
  if (rawValue === '~\\r\\n' || rawValue === '\\r\\n') return '~\r\n';
  if (rawValue === "'\\n") return "'\n";
  if (rawValue === "'\\r\\n") return "'\r\n";
  return rawValue;
}

export function createEmptyEnvelopeDraft(partnerName?: string): EdiEnvelopeDraft {
  return {
    name: partnerName ? `${partnerName} Outbound X12` : '',
    standard: 'X12',
    version: '004010',
    usageIndicator: 'P',
    senderQualifier: 'ZZ',
    senderId: '',
    receiverQualifier: 'ZZ',
    receiverId: '',
    gsSameAsIsa: true,
    gsSenderId: '',
    gsReceiverId: '',
    syntaxIdentifier: 'UNOA:3',
    segmentTerminator: '~',
    elementSeparator: '*',
    subelementSeparator: '>',
  };
}

export function envelopeDraftFromItem(env: EdiEnvelopeItem): EdiEnvelopeDraft {
  const gsSame =
    env.standard === 'X12'
      ? env.gs_sender_id === env.interchange_sender_id &&
        env.gs_receiver_id === env.interchange_receiver_id
      : true;

  return {
    name: env.name,
    standard: env.standard,
    version: env.version,
    usageIndicator: env.usage_indicator,
    senderQualifier: env.interchange_sender_qualifier,
    senderId: env.interchange_sender_id,
    receiverQualifier: env.interchange_receiver_qualifier,
    receiverId: env.interchange_receiver_id,
    gsSameAsIsa: gsSame,
    gsSenderId: env.gs_sender_id ?? '',
    gsReceiverId: env.gs_receiver_id ?? '',
    syntaxIdentifier: env.syntax_identifier ?? 'UNOA:3',
    segmentTerminator: normalizeSegmentTerminator(env.segment_terminator, env.standard),
    elementSeparator: env.element_separator ?? (env.standard === 'EDIFACT' ? '+' : '*'),
    subelementSeparator: env.subelement_separator ?? (env.standard === 'EDIFACT' ? ':' : '>'),
  };
}

export interface EnvelopeFieldsPayload {
  readonly name: string;
  readonly standard: EdiEnvelopeStandard;
  readonly version: string;
  readonly usage_indicator: EdiUsageIndicator;
  readonly interchange_sender_qualifier: string;
  readonly interchange_sender_id: string;
  readonly interchange_receiver_qualifier: string;
  readonly interchange_receiver_id: string;
  readonly gs_sender_id: string | null;
  readonly gs_receiver_id: string | null;
  readonly syntax_identifier: string | null;
  readonly segment_terminator: string | null;
  readonly element_separator: string | null;
  readonly subelement_separator: string | null;
}

export type EnvelopeFieldsValidationResult =
  | { readonly ok: true; readonly payload: EnvelopeFieldsPayload }
  | { readonly ok: false; readonly error: string };

export function validateAndBuildEnvelopeFields(
  draft: EdiEnvelopeDraft,
  fallbackPartnerName?: string,
): EnvelopeFieldsValidationResult {
  const trimmedSender = draft.senderId.trim();
  const trimmedReceiver = draft.receiverId.trim();

  if (!trimmedSender || !trimmedReceiver) {
    return {
      ok: false,
      error:
        draft.standard === 'X12'
          ? 'ISA06 Sender ID and ISA08 Receiver ID are required.'
          : 'UNB Sender ID and UNB Receiver ID are required.',
    };
  }

  const effectiveGsSender =
    draft.standard === 'X12' ? (draft.gsSameAsIsa ? trimmedSender : draft.gsSenderId.trim()) : null;
  const effectiveGsReceiver =
    draft.standard === 'X12'
      ? draft.gsSameAsIsa
        ? trimmedReceiver
        : draft.gsReceiverId.trim()
      : null;

  if (draft.standard === 'X12' && (!effectiveGsSender || !effectiveGsReceiver)) {
    return { ok: false, error: 'GS02 Sender ID and GS03 Receiver ID are required for ANSI X12.' };
  }

  const effectiveSyntax = draft.standard === 'EDIFACT' ? draft.syntaxIdentifier.trim() || '' : null;
  if (draft.standard === 'EDIFACT' && !effectiveSyntax) {
    return { ok: false, error: 'UNB Syntax Identifier (e.g. UNOA:3) is required for EDIFACT.' };
  }

  const fallbackName = fallbackPartnerName
    ? `${fallbackPartnerName} ${draft.standard} ${draft.usageIndicator === 'T' ? 'Test' : 'Prod'}`
    : `Outbound ${draft.standard} Envelope`;
  const finalName = draft.name.trim() || fallbackName;

  const resolvedSegTerm =
    draft.segmentTerminator && draft.segmentTerminator.length > 0
      ? normalizeSegmentTerminator(draft.segmentTerminator, draft.standard)
      : draft.standard === 'EDIFACT'
        ? "'"
        : '~';
  const resolvedElemSep = draft.standard === 'X12' ? draft.elementSeparator.trim() || '*' : null;
  const resolvedSubSep = draft.standard === 'X12' ? draft.subelementSeparator.trim() || '>' : null;

  if (draft.standard === 'X12' && resolvedElemSep && resolvedSubSep) {
    const baseRecordSep = resolvedSegTerm.startsWith('~') ? '~' : resolvedSegTerm;
    if (
      resolvedElemSep === resolvedSubSep ||
      baseRecordSep === resolvedElemSep ||
      baseRecordSep === resolvedSubSep
    ) {
      return {
        ok: false,
        error: 'Segment terminator, element separator, and subelement separator must be distinct.',
      };
    }
  }

  return {
    ok: true,
    payload: {
      name: finalName,
      standard: draft.standard,
      version: draft.version.trim() || (draft.standard === 'EDIFACT' ? 'D96A' : '004010'),
      usage_indicator: draft.usageIndicator,
      interchange_sender_qualifier:
        draft.senderQualifier.trim() || (draft.standard === 'EDIFACT' ? '14' : 'ZZ'),
      interchange_sender_id: trimmedSender,
      interchange_receiver_qualifier:
        draft.receiverQualifier.trim() || (draft.standard === 'EDIFACT' ? '14' : 'ZZ'),
      interchange_receiver_id: trimmedReceiver,
      gs_sender_id: effectiveGsSender,
      gs_receiver_id: effectiveGsReceiver,
      syntax_identifier: effectiveSyntax,
      segment_terminator: resolvedSegTerm,
      element_separator: resolvedElemSep,
      subelement_separator: resolvedSubSep,
    },
  };
}
