import { isRecord, type JsonRecord } from '../../edi_document/jsonHelpers';
import type { EdiMessageDetail, TransactionDetailResponse } from '../types';

const X12_FUNCTIONAL_CODE_BY_TX: Readonly<Record<string, string>> = {
  '204': 'SM',
  '210': 'IM',
  '214': 'QM',
  '304': 'SO',
  '315': 'QO',
  '810': 'IN',
  '850': 'PO',
  '855': 'PR',
  '856': 'SH',
  '940': 'OW',
  '945': 'SW',
  '990': 'GF',
  '997': 'FA',
  '999': 'FA',
};

/** Splits `input` on unescaped `delimiter` tokens, optionally stripping `releaseChar` escapes. */
function splitEscaped(
  input: string,
  delimiter: string | null,
  releaseChar: string | null,
  preserveEscapes: boolean,
): string[] {
  if (!releaseChar) {
    return delimiter === null ? [input] : input.split(delimiter);
  }
  const parts: string[] = [];
  let current = '';
  let escaped = false;
  for (let i = 0; i < input.length; i += 1) {
    const ch = input[i] ?? '';
    if (escaped) {
      current += preserveEscapes ? releaseChar + ch : ch;
      escaped = false;
      continue;
    }
    if (ch === releaseChar) {
      escaped = true;
      continue;
    }
    if (delimiter !== null && ch === delimiter) {
      parts.push(current);
      current = '';
      continue;
    }
    current += ch;
  }
  if (escaped) {
    current += releaseChar;
  }
  parts.push(current);
  return parts;
}

function unescapeLeafValue(input: string, releaseChar: string | null): string {
  return splitEscaped(input, null, releaseChar, false)[0] ?? '';
}

function stripSyntheticFields(payload: JsonRecord): JsonRecord {
  const cleaned: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(payload)) {
    if (k === 'transaction_type') continue;
    cleaned[k] = v;
  }
  return cleaned;
}

interface ExtractedTxItem {
  readonly rawBody: JsonRecord;
  readonly body: JsonRecord;
  readonly transactionType: string | null;
}

function extractTransactionItems(
  payload: unknown,
  fallbackTxType: string | null,
): readonly ExtractedTxItem[] {
  const records = Array.isArray(payload)
    ? payload.filter(isRecord)
    : isRecord(payload)
      ? [payload]
      : [];

  return records.map((rec) => {
    const rawTx = typeof rec.transaction_type === 'string' ? rec.transaction_type.trim() : null;
    return {
      rawBody: rec,
      body: stripSyntheticFields(rec),
      transactionType: rawTx || fallbackTxType,
    };
  });
}

interface ParsedX12Transaction {
  readonly st: JsonRecord;
  se?: JsonRecord;
}

interface ParsedX12Group {
  readonly gs: JsonRecord | null;
  readonly transactions: ParsedX12Transaction[];
}

interface ParsedX12Envelope {
  readonly isa: JsonRecord;
  readonly groups: ParsedX12Group[];
}

function buildIndexedSegment(
  prefix: string,
  elements: readonly string[],
  maxFields: number,
): JsonRecord {
  const rec: Record<string, string> = {};
  const count = Math.min(elements.length - 1, maxFields);
  for (let i = 1; i <= count; i += 1) {
    const val = (elements[i] ?? '').trim();
    if (val) {
      rec[`${prefix}${String(i).padStart(2, '0')}`] = val;
    }
  }
  return rec;
}

function parseX12WireEnvelopes(rawEdi: string): readonly ParsedX12Envelope[] {
  const trimmed = rawEdi.trimStart();
  if (!trimmed.startsWith('ISA') || trimmed.length < 10) return [];

  const elemSep = trimmed[3] ?? '*';
  const hasFixedIsaTerminator = trimmed.length >= 106 && trimmed[103] === elemSep;
  const fixedTerm = hasFixedIsaTerminator ? trimmed[105] : undefined;
  const segTerm =
    fixedTerm && /[^A-Za-z0-9 ]/.test(fixedTerm) && fixedTerm !== elemSep
      ? fixedTerm
      : trimmed.includes('~')
        ? '~'
        : '\n';

  const rawSegments = trimmed
    .split(segTerm)
    .map((s) => s.replace(/^[\r\n]+|[\r\n]+$/g, ''))
    .filter((s) => s.length > 0);

  const interchanges: ParsedX12Envelope[] = [];
  let currentIc: ParsedX12Envelope | null = null;
  let currentGroup: ParsedX12Group | null = null;

  for (const seg of rawSegments) {
    const parts = seg.split(elemSep);
    const tag = parts[0]?.trim();
    if (!tag) continue;

    if (tag === 'ISA') {
      currentIc = { isa: buildIndexedSegment('ISA', parts, 16), groups: [] };
      interchanges.push(currentIc);
      currentGroup = null;
    } else if (tag === 'GS' && currentIc) {
      currentGroup = { gs: buildIndexedSegment('GS', parts, 8), transactions: [] };
      currentIc.groups.push(currentGroup);
    } else if (tag === 'ST' && currentIc) {
      const targetGroup: ParsedX12Group = currentGroup ?? { gs: null, transactions: [] };
      if (!currentGroup) {
        currentGroup = targetGroup;
        currentIc.groups.push(targetGroup);
      }
      targetGroup.transactions.push({ st: buildIndexedSegment('ST', parts, 3) });
    } else if (tag === 'SE' && currentGroup && currentGroup.transactions.length > 0) {
      const lastTx = currentGroup.transactions[currentGroup.transactions.length - 1];
      if (lastTx && !lastTx.se) {
        lastTx.se = buildIndexedSegment('SE', parts, 2);
      }
    } else if (tag === 'GE') {
      currentGroup = null;
    } else if (tag === 'IEA') {
      currentGroup = null;
      currentIc = null;
    }
  }

  return interchanges;
}

interface EdifactDelimiters {
  readonly compSep: string;
  readonly elemSep: string;
  readonly releaseChar: string | null;
  readonly segTerm: string;
}

interface ScannedEdifactSegment {
  readonly delimiters: EdifactDelimiters;
  readonly rawParts: readonly string[];
}

interface ParsedEdifactMessage {
  readonly unh: JsonRecord;
  unt?: JsonRecord;
}

interface ParsedEdifactGroup {
  readonly ung: JsonRecord | null;
  readonly messages: ParsedEdifactMessage[];
}

interface ParsedEdifactEnvelope {
  readonly unb: JsonRecord;
  readonly groups: ParsedEdifactGroup[];
}

/** Scans an EDIFACT transmission segment-by-segment, honoring interleaved `UNA` delimiter switches. */
function scanEdifactSegments(rawEdi: string): readonly ScannedEdifactSegment[] {
  const segments: ScannedEdifactSegment[] = [];
  let delims: EdifactDelimiters = { compSep: ':', elemSep: '+', releaseChar: '?', segTerm: "'" };
  let pos = 0;

  const skipLeadingWs = () => {
    while (pos < rawEdi.length && /\s/.test(rawEdi[pos] ?? '')) {
      pos += 1;
    }
  };

  skipLeadingWs();
  if (!rawEdi.startsWith('UNA', pos) && !rawEdi.startsWith('UNB', pos)) {
    return [];
  }

  while (pos < rawEdi.length) {
    skipLeadingWs();
    if (pos >= rawEdi.length) break;

    if (rawEdi.startsWith('UNA', pos) && pos + 9 <= rawEdi.length) {
      delims = {
        compSep: rawEdi[pos + 3] ?? ':',
        elemSep: rawEdi[pos + 4] ?? '+',
        releaseChar: rawEdi[pos + 6] === ' ' ? null : (rawEdi[pos + 6] ?? '?'),
        segTerm: rawEdi[pos + 8] ?? "'",
      };
      pos += 9;
      continue;
    }

    let seg = '';
    let escaped = false;
    while (pos < rawEdi.length) {
      const ch = rawEdi[pos] ?? '';
      pos += 1;
      if (escaped) {
        seg += (delims.releaseChar ?? '') + ch;
        escaped = false;
        continue;
      }
      if (delims.releaseChar && ch === delims.releaseChar) {
        escaped = true;
        continue;
      }
      if (ch === delims.segTerm) break;
      seg += ch;
    }
    if (escaped && delims.releaseChar) {
      seg += delims.releaseChar;
    }

    const cleaned = seg.replace(/^[\r\n]+|[\r\n]+$/g, '');
    if (!cleaned) continue;
    segments.push({
      delimiters: delims,
      rawParts: splitEscaped(cleaned, delims.elemSep, delims.releaseChar, true),
    });
  }

  return segments;
}

function parseEdifactWireEnvelopes(rawEdi: string): readonly ParsedEdifactEnvelope[] {
  const segments = scanEdifactSegments(rawEdi);
  if (segments.length === 0) return [];

  const interchanges: ParsedEdifactEnvelope[] = [];
  let currentIc: ParsedEdifactEnvelope | null = null;
  let currentGroup: ParsedEdifactGroup | null = null;

  for (const { delimiters, rawParts } of segments) {
    const { compSep, releaseChar } = delimiters;
    const tag = unescapeLeafValue(rawParts[0] ?? '', releaseChar).trim();
    if (!tag) continue;

    if (tag === 'UNB') {
      const s001 = splitEscaped(rawParts[1] ?? '', compSep, releaseChar, false);
      const s002 = splitEscaped(rawParts[2] ?? '', compSep, releaseChar, false);
      const s003 = splitEscaped(rawParts[3] ?? '', compSep, releaseChar, false);
      const s004 = splitEscaped(rawParts[4] ?? '', compSep, releaseChar, false);
      const ctrlRef = unescapeLeafValue(rawParts[5] ?? '', releaseChar);
      const ackReq = unescapeLeafValue(rawParts[9] ?? '', releaseChar);
      const testInd = unescapeLeafValue(rawParts[11] ?? '', releaseChar);
      currentIc = {
        unb: {
          ...(s001[0] ? { 'S001.0001': s001[0] } : {}),
          ...(s001[1] ? { 'S001.0002': s001[1] } : {}),
          ...(s002[0] ? { 'S002.0004': s002[0] } : {}),
          ...(s002[1] ? { 'S002.0007': s002[1] } : {}),
          ...(s003[0] ? { 'S003.0010': s003[0] } : {}),
          ...(s003[1] ? { 'S003.0007': s003[1] } : {}),
          ...(s004[0] ? { 'S004.0017': s004[0] } : {}),
          ...(s004[1] ? { 'S004.0019': s004[1] } : {}),
          ...(ctrlRef ? { '0020': ctrlRef } : {}),
          ...(ackReq ? { '0031': ackReq } : {}),
          ...(testInd ? { '0035': testInd } : {}),
        },
        groups: [],
      };
      interchanges.push(currentIc);
      currentGroup = null;
    } else if (tag === 'UNG' && currentIc) {
      const grpId = unescapeLeafValue(rawParts[1] ?? '', releaseChar);
      const s006 = splitEscaped(rawParts[2] ?? '', compSep, releaseChar, false);
      const s007 = splitEscaped(rawParts[3] ?? '', compSep, releaseChar, false);
      const s004 = splitEscaped(rawParts[4] ?? '', compSep, releaseChar, false);
      const grpRef = unescapeLeafValue(rawParts[5] ?? '', releaseChar);
      const agency = unescapeLeafValue(rawParts[6] ?? '', releaseChar);
      const s008 = splitEscaped(rawParts[7] ?? '', compSep, releaseChar, false);
      currentGroup = {
        ung: {
          ...(grpId ? { '0038': grpId } : {}),
          ...(s006[0] ? { 'S006.0040': s006[0] } : {}),
          ...(s007[0] ? { 'S007.0044': s007[0] } : {}),
          ...(s004[0] ? { 'S004.0017': s004[0] } : {}),
          ...(s004[1] ? { 'S004.0019': s004[1] } : {}),
          ...(grpRef ? { '0048': grpRef } : {}),
          ...(agency ? { '0051': agency } : {}),
          ...(s008[0] ? { 'S008.0052': s008[0] } : {}),
          ...(s008[1] ? { 'S008.0054': s008[1] } : {}),
        },
        messages: [],
      };
      currentIc.groups.push(currentGroup);
    } else if (tag === 'UNH' && currentIc) {
      const msgRef = unescapeLeafValue(rawParts[1] ?? '', releaseChar);
      const s009 = splitEscaped(rawParts[2] ?? '', compSep, releaseChar, false);
      const targetGroup: ParsedEdifactGroup = currentGroup ?? { ung: null, messages: [] };
      if (!currentGroup) {
        currentGroup = targetGroup;
        currentIc.groups.push(targetGroup);
      }
      targetGroup.messages.push({
        unh: {
          ...(msgRef ? { '0062': msgRef } : {}),
          ...(s009[0] ? { 'S009.0065': s009[0] } : {}),
          ...(s009[1] ? { 'S009.0052': s009[1] } : {}),
          ...(s009[2] ? { 'S009.0054': s009[2] } : {}),
        },
      });
    } else if (tag === 'UNT' && currentGroup && currentGroup.messages.length > 0) {
      const lastMsg = currentGroup.messages[currentGroup.messages.length - 1];
      const segCount = unescapeLeafValue(rawParts[1] ?? '', releaseChar);
      const untRef = unescapeLeafValue(rawParts[2] ?? '', releaseChar);
      if (lastMsg && !lastMsg.unt) {
        lastMsg.unt = {
          ...(segCount ? { '0074': segCount } : {}),
          ...(untRef ? { '0062': untRef } : {}),
        };
      }
    } else if (tag === 'UNE') {
      currentGroup = null;
    } else if (tag === 'UNZ') {
      currentGroup = null;
      currentIc = null;
    }
  }

  return interchanges;
}

function buildFallbackX12Envelope(
  msg: EdiMessageDetail | null,
  txItems: readonly ExtractedTxItem[],
): JsonRecord {
  const firstTx = txItems[0]?.transactionType ?? msg?.transaction_type ?? '';
  const isaCtrl = msg?.interchange_control_no ?? '000000001';
  const gsCode = X12_FUNCTIONAL_CODE_BY_TX[firstTx];
  const version = msg?.envelope_version ?? '';
  const isa: JsonRecord = {
    ...(msg?.sender_id ? { ISA06: msg.sender_id } : {}),
    ...(msg?.receiver_id ? { ISA08: msg.receiver_id } : {}),
    ...(version ? { ISA12: version.slice(0, 5) } : {}),
    ISA13: isaCtrl,
    ...(msg?.usage_indicator ? { ISA15: msg.usage_indicator } : {}),
  };
  const gs: JsonRecord = {
    ...(gsCode ? { GS01: gsCode } : {}),
    ...(msg?.gs_sender_id || msg?.sender_id
      ? { GS02: msg?.gs_sender_id ?? msg?.sender_id ?? '' }
      : {}),
    ...(msg?.gs_receiver_id || msg?.receiver_id
      ? { GS03: msg?.gs_receiver_id ?? msg?.receiver_id ?? '' }
      : {}),
    GS06: isaCtrl,
    ...(version ? { GS08: version } : {}),
  };

  return {
    interchange_ISA: [
      {
        ISA: isa,
        group_GS: [
          {
            GS: gs,
            transaction_ST: txItems.map((item, idx) => ({
              ST: {
                ...(item.transactionType ? { ST01: item.transactionType } : {}),
                ST02: String(idx + 1).padStart(4, '0'),
              },
              ...item.body,
            })),
          },
        ],
      },
    ],
  };
}

function buildFallbackEdifactEnvelope(
  msg: EdiMessageDetail | null,
  txItems: readonly ExtractedTxItem[],
): JsonRecord {
  const unb: JsonRecord = {
    ...(msg?.sender_id ? { 'S002.0004': msg.sender_id } : {}),
    ...(msg?.receiver_id ? { 'S003.0010': msg.receiver_id } : {}),
    ...(msg?.interchange_control_no ? { '0020': msg.interchange_control_no } : {}),
  };
  const ver = (msg?.envelope_version ?? '').trim().toUpperCase();
  const hasDirRel = ver.length >= 2 && /^[A-Z]\d/.test(ver);
  const relVer = hasDirRel ? ver.slice(0, 1) : '';
  const relNum = hasDirRel ? ver.slice(1) : '';

  return {
    interchange_UNB: [
      {
        UNB: unb,
        transaction_UNH: txItems.map((item, idx) => ({
          UNH: {
            '0062': String(idx + 1),
            ...(item.transactionType ? { 'S009.0065': item.transactionType } : {}),
            ...(relVer && relNum ? { 'S009.0052': relVer, 'S009.0054': relNum } : {}),
          },
          ...item.body,
        })),
      },
    ],
  };
}

function isEnvelopedPayload(payload: unknown): payload is JsonRecord {
  return isRecord(payload) && ('interchange_ISA' in payload || 'interchange_UNB' in payload);
}

function mergeAlreadyEnvelopedPayloads(enveloped: readonly JsonRecord[]): JsonRecord | null {
  if (enveloped.length === 0) return null;
  if (enveloped.length === 1) return enveloped[0] ?? null;

  const isaEntries = enveloped.flatMap((p) =>
    Array.isArray(p.interchange_ISA) ? p.interchange_ISA : [],
  );
  const unbEntries = enveloped.flatMap((p) =>
    Array.isArray(p.interchange_UNB) ? p.interchange_UNB : [],
  );

  if (isaEntries.length > 0 && unbEntries.length > 0) {
    return { interchange_ISA: isaEntries, interchange_UNB: unbEntries };
  }
  if (isaEntries.length > 0) {
    return { interchange_ISA: isaEntries };
  }
  if (unbEntries.length > 0) {
    return { interchange_UNB: unbEntries };
  }
  return enveloped[0] ?? null;
}

function wrapMultiUnenvelopedItems(
  items: readonly ExtractedTxItem[],
  isEdifact: boolean,
): JsonRecord {
  if (isEdifact) {
    return {
      transaction_UNH: items.map((item, idx) =>
        'UNH' in item.rawBody
          ? item.rawBody
          : {
              UNH: {
                '0062': String(idx + 1),
                ...(item.transactionType ? { 'S009.0065': item.transactionType } : {}),
              },
              ...item.body,
            },
      ),
    };
  }
  return {
    transaction_ST: items.map((item, idx) =>
      'ST' in item.rawBody
        ? item.rawBody
        : {
            ST: {
              ...(item.transactionType ? { ST01: item.transactionType } : {}),
              ST02: String(idx + 1).padStart(4, '0'),
            },
            ...item.body,
          },
    ),
  };
}

function assembleEdifactFromWire(
  interchanges: readonly ParsedEdifactEnvelope[],
  txItems: readonly ExtractedTxItem[],
): JsonRecord | null {
  const populatedInterchanges = interchanges.filter((ic) =>
    ic.groups.some((grp) => grp.messages.length > 0),
  );
  const totalWireMsgs = populatedInterchanges.reduce(
    (sum, ic) => sum + ic.groups.reduce((gSum, grp) => gSum + grp.messages.length, 0),
    0,
  );
  if (totalWireMsgs === 0 || totalWireMsgs < txItems.length) {
    return null;
  }

  let docCursor = 0;
  return {
    interchange_UNB: populatedInterchanges.map((ic) => {
      const ungGroups = ic.groups.filter((grp) => grp.ung !== null && grp.messages.length > 0);
      const ungroupedMessages = ic.groups.filter(
        (grp) => grp.ung === null && grp.messages.length > 0,
      );

      const mapMsg = (m: ParsedEdifactMessage): JsonRecord => {
        const item = txItems[docCursor];
        docCursor += 1;
        return {
          UNH: m.unh,
          ...(item?.body ?? {}),
          ...(m.unt ? { UNT: m.unt } : {}),
        };
      };

      return {
        UNB: ic.unb,
        ...(ungGroups.length > 0
          ? {
              group_UNG: ungGroups.map((grp) => ({
                ...(grp.ung ? { UNG: grp.ung } : {}),
                transaction_UNH: grp.messages.map(mapMsg),
              })),
            }
          : {}),
        ...(ungroupedMessages.length > 0
          ? {
              transaction_UNH: ungroupedMessages.flatMap((grp) => grp.messages.map(mapMsg)),
            }
          : {}),
      };
    }),
  };
}

function assembleX12FromWire(
  interchanges: readonly ParsedX12Envelope[],
  txItems: readonly ExtractedTxItem[],
): JsonRecord | null {
  const populatedInterchanges = interchanges.filter((ic) =>
    ic.groups.some((grp) => grp.transactions.length > 0),
  );
  const totalWireTxs = populatedInterchanges.reduce(
    (sum, ic) => sum + ic.groups.reduce((gSum, grp) => gSum + grp.transactions.length, 0),
    0,
  );
  if (totalWireTxs === 0 || totalWireTxs < txItems.length) {
    return null;
  }

  let docCursor = 0;
  return {
    interchange_ISA: populatedInterchanges.map((ic) => {
      const realGroups = ic.groups.filter((grp) => grp.gs !== null && grp.transactions.length > 0);
      const ungrouped = ic.groups.filter((grp) => grp.gs === null && grp.transactions.length > 0);

      const mapTx = (slot: ParsedX12Transaction): JsonRecord => {
        const item = txItems[docCursor];
        docCursor += 1;
        return {
          ST: slot.st,
          ...(item?.body ?? {}),
          ...(slot.se ? { SE: slot.se } : {}),
        };
      };

      return {
        ISA: ic.isa,
        ...(realGroups.length > 0
          ? {
              group_GS: realGroups.map((grp) => ({
                GS: grp.gs ?? {},
                transaction_ST: grp.transactions.map(mapTx),
              })),
            }
          : {}),
        ...(ungrouped.length > 0
          ? {
              transaction_ST: ungrouped.flatMap((grp) => grp.transactions.map(mapTx)),
            }
          : {}),
      };
    }),
  };
}

/** Wraps `detail.edi_json` transaction payloads with Interchange/Group/Transaction envelopes matching EDI Tool. */
export function assembleTransactionEnvelopeAst(
  detail: TransactionDetailResponse,
): Record<string, unknown> | readonly unknown[] | null {
  const jsons = detail.edi_json;
  if (jsons.length === 0 || jsons.every((d) => !d.payload)) return null;

  const msg = detail.edi_message;
  const rawStandard = (msg?.format_standard ?? jsons[0]?.standard ?? 'X12').toUpperCase();
  const isEdifact = rawStandard === 'EDIFACT';

  const envelopedPayloads: JsonRecord[] = [];
  const rawTxItems: ExtractedTxItem[] = [];

  for (const doc of jsons) {
    if (!doc.payload) continue;
    if (isEnvelopedPayload(doc.payload)) {
      envelopedPayloads.push(doc.payload);
    } else {
      rawTxItems.push(...extractTransactionItems(doc.payload, doc.transaction_type));
    }
  }

  if (envelopedPayloads.length > 0) {
    if (rawTxItems.length === 0) {
      return mergeAlreadyEnvelopedPayloads(envelopedPayloads);
    }
    const extraEnvelope = isEdifact
      ? buildFallbackEdifactEnvelope(msg, rawTxItems)
      : buildFallbackX12Envelope(msg, rawTxItems);
    return mergeAlreadyEnvelopedPayloads([...envelopedPayloads, extraEnvelope]);
  }

  if (rawTxItems.length === 0) return null;

  if (msg?.edi_data) {
    if (isEdifact) {
      const parsed = parseEdifactWireEnvelopes(msg.edi_data);
      const assembled = parsed.length > 0 ? assembleEdifactFromWire(parsed, rawTxItems) : null;
      if (assembled) return assembled;
    } else {
      const parsed = parseX12WireEnvelopes(msg.edi_data);
      const assembled = parsed.length > 0 ? assembleX12FromWire(parsed, rawTxItems) : null;
      if (assembled) return assembled;
    }
  }

  const hasEnvelopeFields = Boolean(
    msg?.interchange_control_no || msg?.sender_id || msg?.receiver_id,
  );
  if (hasEnvelopeFields) {
    return isEdifact
      ? buildFallbackEdifactEnvelope(msg, rawTxItems)
      : buildFallbackX12Envelope(msg, rawTxItems);
  }

  if (rawTxItems.length === 1 && rawTxItems[0]) {
    return rawTxItems[0].rawBody;
  }

  return wrapMultiUnenvelopedItems(rawTxItems, isEdifact);
}
