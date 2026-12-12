import type { DropzoneValidationStatus } from '../../../components/ui/dropzone-textarea';

const ISA_ID_WIDTH = 15;
const STANDARD_ISA_LENGTH = 106;

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Formats a UTF-8 byte size into a compact human-readable string.
 */
export function formatPayloadByteSize(payload: string): string {
  const bytes = new TextEncoder().encode(payload).length;
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  return `${(bytes / 1024).toFixed(1)} KB`;
}

function padIsaPartyId(value: string, fallback: string): string {
  const cleaned = value.trim().toUpperCase().slice(0, ISA_ID_WIDTH);
  const resolved = cleaned.length > 0 ? cleaned : fallback;
  return resolved.padEnd(ISA_ID_WIDTH, ' ');
}

function trimIsaPartyId(value: string, fallback: string): string {
  const cleaned = value.trim().toUpperCase().slice(0, ISA_ID_WIDTH);
  return cleaned.length > 0 ? cleaned : fallback;
}

/**
 * Inspects a custom AS2 test payload to display format and byte-size feedback
 * without blocking arbitrary payloads (EDI X12, EDIFACT, JSON, XML, or plain text).
 */
export function inspectAs2TestPayload(payload: string): DropzoneValidationStatus | null {
  const trimmed = payload.trim();
  if (!trimmed) {
    return null;
  }

  const sizeLabel = formatPayloadByteSize(payload);

  if (trimmed.startsWith('ISA') && trimmed.length >= 4) {
    const elementSep = trimmed[3];
    const escapedSep = escapeRegExp(elementSep);
    const segmentSep =
      trimmed.length >= STANDARD_ISA_LENGTH ? trimmed[STANDARD_ISA_LENGTH - 1] : '~';
    const escapedSegmentSep = escapeRegExp(segmentSep);
    const stPattern = new RegExp(
      `(?:^|[~\\r\\n]|${escapedSegmentSep})ST${escapedSep}(\\d{3})(?:${escapedSep}|$)`,
    );
    const match = stPattern.exec(trimmed);
    if (match?.[1]) {
      return { valid: true, message: `X12 · ${match[1]} · ${sizeLabel}` };
    }
    return { valid: true, message: `X12 Envelope · ${sizeLabel}` };
  }

  if (trimmed.startsWith('UNA') || trimmed.startsWith('UNB+') || trimmed.startsWith('UNB:')) {
    return { valid: true, message: `EDIFACT · ${sizeLabel}` };
  }

  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    try {
      JSON.parse(trimmed);
      return { valid: true, message: `JSON · ${sizeLabel}` };
    } catch {
      // Fall through to generic custom payload label for partial/invalid JSON text.
    }
  }

  if (trimmed.startsWith('<')) {
    return { valid: true, message: `XML · ${sizeLabel}` };
  }

  return { valid: true, message: `Custom payload · ${sizeLabel}` };
}

/**
 * Generates a spec-compliant sample X12 204 Motor Carrier Load Tender with a 106-byte ISA header
 * addressed to the connection's Remote AS2 ID so users can test full EDI processing.
 */
export function buildSampleX12TestPayload(remoteAs2Id: string, localAs2Id = 'SOOPA_TEST'): string {
  const isaSender = padIsaPartyId(localAs2Id, 'SOOPA_TEST');
  const isaReceiver = padIsaPartyId(remoteAs2Id, 'PARTNER_AS2');
  const gsSender = trimIsaPartyId(localAs2Id, 'SOOPA_TEST');
  const gsReceiver = trimIsaPartyId(remoteAs2Id, 'PARTNER_AS2');
  const rawScac = gsSender.replace(/[^A-Z0-9]/g, '').slice(0, 4);
  const scac = rawScac.length >= 2 ? rawScac : 'SOOP';

  return [
    `ISA*00*          *00*          *ZZ*${isaSender}*ZZ*${isaReceiver}*260101*1200*^*00501*000000001*0*T*:~`,
    `GS*SM*${gsSender}*${gsReceiver}*20260101*1200*1*X*005010~`,
    'ST*204*0001~',
    `B2**${scac}**TEST-LOAD-0001**PP~`,
    'B2A*00*LT~',
    'L11*TEST-BOL-0001*BM~',
    'G62*10*20260101~',
    'S5*1*LD~',
    'SE*7*0001~',
    'GE*1*1~',
    'IEA*1*000000001~',
  ].join('\n');
}
