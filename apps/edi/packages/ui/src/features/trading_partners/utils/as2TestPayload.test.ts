import { describe, expect, it } from 'vitest';
import {
  buildSampleX12TestPayload,
  formatPayloadByteSize,
  inspectAs2TestPayload,
} from './as2TestPayload';

describe('formatPayloadByteSize', () => {
  it('formats payloads under 1 KB in bytes', () => {
    expect(formatPayloadByteSize('hello')).toBe('5 B');
  });

  it('formats payloads of 1 KB or more in kilobytes', () => {
    expect(formatPayloadByteSize('a'.repeat(2048))).toBe('2.0 KB');
  });
});

describe('inspectAs2TestPayload', () => {
  it('returns null for empty string', () => {
    expect(inspectAs2TestPayload('')).toBeNull();
  });

  it('returns null for whitespace-only payloads', () => {
    expect(inspectAs2TestPayload('   \n\t  ')).toBeNull();
  });

  it('detects X12 transaction set code from ST segment', () => {
    const sample = buildSampleX12TestPayload('GREATLAKES_AS2', 'CHROBINSON_AS2');
    const status = inspectAs2TestPayload(sample);
    expect(status?.valid).toBe(true);
    expect(status?.message).toMatch(/^X12 · 204 · \d+ B$/);
  });

  it('detects X12 envelope when no ST segment is present', () => {
    const ping =
      'ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       *260101*1200*^*00501*000000001*0*T*:~IEA*0*000000001~';
    const status = inspectAs2TestPayload(ping);
    expect(status?.valid).toBe(true);
    expect(status?.message).toMatch(/^X12 Envelope · \d+ B$/);
  });

  it('handles alphabetic and regex-metacharacter ISA separators safely', () => {
    expect(inspectAs2TestPayload('ISAx00*...')?.message).toMatch(/^X12 Envelope · /);
    expect(inspectAs2TestPayload('ISAu00*...')?.message).toMatch(/^X12 Envelope · /);
    expect(inspectAs2TestPayload('ISAdSTd204d0001~')?.message).toMatch(/^X12 Envelope · /);
    expect(inspectAs2TestPayload('ISA|00|...\nST|204|0001~')?.message).toMatch(/^X12 · 204 · /);
  });

  it('detects X12 ST segment with custom ISA16 segment terminator', () => {
    const customTerminatorX12 =
      "ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       *260101*1200*^*00501*000000001*0*T*:'ST*204*0001'";
    expect(inspectAs2TestPayload(customTerminatorX12)?.message).toMatch(/^X12 · 204 · /);
  });

  it('detects EDIFACT payloads', () => {
    expect(inspectAs2TestPayload("UNB+UNOA:1+SENDER+RECEIVER+260101:1200+1'")?.message).toMatch(
      /^EDIFACT · \d+ B$/,
    );
  });

  it('detects valid JSON payloads', () => {
    expect(inspectAs2TestPayload('{"order_id": "PO-1"}')?.message).toMatch(/^JSON · \d+ B$/);
  });

  it('detects XML payloads', () => {
    expect(inspectAs2TestPayload('<Order><Id>PO-1</Id></Order>')?.message).toMatch(/^XML · \d+ B$/);
  });

  it('falls back to Custom payload for malformed JSON text', () => {
    expect(inspectAs2TestPayload('{"order_id":')?.message).toBe('Custom payload · 12 B');
  });

  it('falls back to Custom payload for plain text', () => {
    expect(inspectAs2TestPayload('PING HELLO WORLD')?.message).toBe('Custom payload · 16 B');
  });
});

describe('buildSampleX12TestPayload', () => {
  it('builds a spec-compliant 106-character ISA header addressed to the remote partner', () => {
    const payload = buildSampleX12TestPayload('greatlakes_as2', 'chrobinson_as2');
    const lines = payload.split('\n');
    const isaLine = lines[0] ?? '';

    expect(isaLine).toHaveLength(106);
    expect(
      isaLine.startsWith('ISA*00*          *00*          *ZZ*CHROBINSON_AS2 *ZZ*GREATLAKES_AS2 *'),
    ).toBe(true);
    expect(isaLine.endsWith(':~')).toBe(true);
  });

  it('builds a valid X12 204 Motor Carrier Load Tender transaction body', () => {
    const payload = buildSampleX12TestPayload('greatlakes_as2', 'chrobinson_as2');

    expect(payload).toContain('GS*SM*CHROBINSON_AS2*GREATLAKES_AS2*');
    expect(payload).toContain('ST*204*0001~');
    expect(payload).toContain('B2**CHRO**TEST-LOAD-0001**PP~');
    expect(payload).toContain('B2A*00*LT~');
    expect(payload).toContain('S5*1*LD~');
    expect(payload).toContain('SE*7*0001~');
    expect(payload).toContain('IEA*1*000000001~');
  });

  it('uses fallback SCAC when local AS2 ID has fewer than 2 alphanumeric characters', () => {
    const payload = buildSampleX12TestPayload('GREATLAKES_AS2', 'A');

    expect(payload).toContain('B2**SOOP**TEST-LOAD-0001**PP~');
  });

  it('falls back to defaults and 15-character truncation for blank or oversized AS2 IDs', () => {
    const payload = buildSampleX12TestPayload('  ', 'VERY_LONG_LOCAL_PARTNER_IDENTIFIER');
    const isaLine = payload.split('\n')[0] ?? '';

    expect(isaLine).toHaveLength(106);
    expect(isaLine).toContain('*ZZ*VERY_LONG_LOCAL*ZZ*PARTNER_AS2    *');
  });
});
