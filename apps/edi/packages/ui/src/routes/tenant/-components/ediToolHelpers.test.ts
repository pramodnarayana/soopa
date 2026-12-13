import { describe, expect, it } from 'vitest';
import {
  formatDetectedSpecBadge,
  getAvailableVersionsForStandard,
  inferJsonInputStandard,
  inferJsonInputVersion,
  parseTransformSuccessResult,
  resolveCopyableOutput,
} from './ediToolHelpers';

describe('inferJsonInputStandard', () => {
  it('defaults to X12 for standard or empty payloads', () => {
    expect(inferJsonInputStandard('')).toBe('X12');
    expect(inferJsonInputStandard('{"payload":[{"B2":{"B202":"TOHL"}}]}')).toBe('X12');
  });

  it('ignores EDIFACT keywords appearing inside string values of X12 payloads', () => {
    expect(
      inferJsonInputStandard('{"payload":[{"N9":[{"N901":"CO","N902":"REF UNH UNB"}]}]}'),
    ).toBe('X12');
  });

  it('detects EDIFACT when UNB, UNH, or BGM structural keys exist', () => {
    expect(inferJsonInputStandard('{"interchange_UNB":[]}')).toBe('EDIFACT');
    expect(inferJsonInputStandard('{"UNH":{"0062":"1"}}')).toBe('EDIFACT');
    expect(inferJsonInputStandard('{"payload":[{"BGM":{"C002.1001":"220"}}]}')).toBe('EDIFACT');
    expect(inferJsonInputStandard('{"BGM":{"partial":')).toBe('EDIFACT');
  });

  it('keeps X12 when shared segment DTM appears in X12 JSON payloads', () => {
    expect(
      inferJsonInputStandard('{"payload":[{"BEG":{"BEG01":"00"},"DTM":[{"DTM01":"002"}]}]}'),
    ).toBe('X12');
  });

  it('detects EDIFACT from Canonical Business JSON standard field (bare, wrapped, or partial)', () => {
    expect(inferJsonInputStandard('{"standard":"edifact","transaction_type":"ORDERS"}')).toBe(
      'EDIFACT',
    );
    expect(
      inferJsonInputStandard(
        '{"account_id":"ACC-1","transaction_type":"ORDERS","payload":{"standard":"edifact","version":"D96A"}}',
      ),
    ).toBe('EDIFACT');
    expect(inferJsonInputStandard('{"standard":"edifact","partial":')).toBe('EDIFACT');
    expect(inferJsonInputStandard('{"standard":"x12","transaction_type":"204"}')).toBe('X12');
  });
});

describe('inferJsonInputVersion', () => {
  it('extracts X12 GS08 or ISA12 version from full AST payloads', () => {
    const ast = JSON.stringify({
      interchange_ISA: [
        { ISA: { ISA12: '00304' }, group_GS: [{ GS: { GS08: '003040' }, transaction_ST: [] }] },
      ],
    });
    expect(inferJsonInputVersion(ast)).toBe('003040');
  });

  it('extracts EDIFACT release version from UNH S009 metadata', () => {
    const ast = JSON.stringify({
      interchange_UNB: [
        {
          transaction_UNH: [{ UNH: { S009: { '0065': 'ORDERS', '0052': 'D', '0054': '96A' } } }],
        },
      ],
    });
    expect(inferJsonInputVersion(ast)).toBe('D96A');
  });

  it('extracts EDIFACT release version from flattened Bots S009 keys on UNH', () => {
    const ast = JSON.stringify({
      interchange_UNB: [
        {
          message_UNH: [{ UNH: { 'S009.0065': 'ORDERS', 'S009.0052': 'D', 'S009.0054': '01B' } }],
        },
      ],
    });
    expect(inferJsonInputVersion(ast)).toBe('D01B');
  });

  it('extracts version from Canonical Business JSON top-level standard_version or version field', () => {
    expect(
      inferJsonInputVersion(
        JSON.stringify({
          standard: 'x12',
          standard_version: '004010',
          document_type: 'load_tender',
          stops: [],
        }),
      ),
    ).toBe('004010');
    expect(
      inferJsonInputVersion(JSON.stringify({ standard: 'x12', version: '005010', stops: [] })),
    ).toBe('005010');
    expect(
      inferJsonInputVersion(JSON.stringify({ standard: 'edifact', version: 'D96A', lines: [] })),
    ).toBe('D96A');
  });

  it('returns null when version cannot be inferred', () => {
    expect(inferJsonInputVersion('{"payload":[{"B2":{"B202":"TOHL"}}]}')).toBeNull();
  });
});

describe('getAvailableVersionsForStandard', () => {
  it('includes both modern 005010/004010 and legacy 003040 X12 versions', () => {
    const x12Versions = getAvailableVersionsForStandard('X12');
    expect(x12Versions).toContain('005010');
    expect(x12Versions).toContain('004010');
    expect(x12Versions).toContain('003040');
  });

  it('returns supported EDIFACT versions', () => {
    expect(getAvailableVersionsForStandard('EDIFACT')).toContain('D96A');
  });
});

describe('formatDetectedSpecBadge', () => {
  it('joins detected standard, version, and transaction type with middle dots', () => {
    expect(formatDetectedSpecBadge('X12', '003040', '204')).toBe('X12 · 003040 · 204');
  });

  it('returns null when all metadata fields are missing', () => {
    expect(formatDetectedSpecBadge(null, null, null)).toBeNull();
  });
});

describe('parseTransformSuccessResult', () => {
  it('extracts unwrapped JSON, API payload, and detected metadata from EDI_TO_JSON response', () => {
    const parsed = parseTransformSuccessResult({
      valid: true,
      result: JSON.stringify({
        meta: {
          valid: true,
          validation_errors: [],
          standard: 'X12',
          version: '003040',
          transaction_type: '204',
        },
        data: { interchange_ISA: [] },
      }),
      api_payload: '{"account_id":"<PARTNER_ACCOUNT_ID>","transaction_type":"204","payload":[]}',
      detected_standard: 'X12',
      detected_version: '003040',
      detected_transaction_type: '204',
    });

    expect(parsed.outputResult).toContain('"interchange_ISA"');
    expect(parsed.apiPayload).toContain('"transaction_type":"204"');
    expect(parsed.detectedVersion).toBe('003040');
    expect(parsed.validationErrors).toEqual([]);
  });

  it('extracts businessJson, businessApiPayload, and normalizedEdiJson when returned', () => {
    const parsed = parseTransformSuccessResult({
      valid: true,
      result: 'ISA*00*...~',
      business_json: '{"transaction_type":"204","shipment_id":"LOAD-1"}',
      business_api_payload: '{"account_id":"ACC-1","transaction_type":"204","payload":{}}',
      normalized_edi_json: '{"interchange_ISA":[]}',
    });

    expect(parsed.businessJson).toContain('"shipment_id":"LOAD-1"');
    expect(parsed.businessApiPayload).toContain('"account_id":"ACC-1"');
    expect(parsed.normalizedEdiJson).toContain('"interchange_ISA"');
  });

  it('extracts structured message from invalid JSON error payload when errors array is omitted', () => {
    const parsed = parseTransformSuccessResult({
      valid: false,
      result: '',
      error: JSON.stringify({
        type: 'invalid_json',
        message: 'Invalid JSON syntax: Expecting property name',
      }),
    });

    expect(parsed.validationErrors).toEqual(['Invalid JSON syntax: Expecting property name']);
  });

  it('splits newline-delimited serialization errors into validationErrors when result is empty', () => {
    const parsed = parseTransformSuccessResult({
      valid: false,
      result: '',
      error: '[S02]: Unknown record "H3" in message.\n[S02]: Unknown record "R3" in message.',
    });

    expect(parsed.validationErrors).toEqual([
      '[S02]: Unknown record "H3" in message.',
      '[S02]: Unknown record "R3" in message.',
    ]);
  });
});

describe('resolveCopyableOutput', () => {
  it('returns apiPayload when API Payload tab is active', () => {
    expect(resolveCopyableOutput('API Payload', '{"data":1}', '{"account_id":"A"}')).toEqual({
      content: '{"account_id":"A"}',
      label: 'API Payload',
    });
  });

  it('returns outputResult when JSON or EDI output tabs are active', () => {
    expect(resolveCopyableOutput('JSON', '{"data":1}', '{"account_id":"A"}')).toEqual({
      content: '{"data":1}',
      label: 'Output',
    });
  });

  it('returns businessJson or businessApiPayload based on active tab and API format', () => {
    expect(
      resolveCopyableOutput(
        'Business JSON',
        '{"data":1}',
        '{"api":1}',
        '{"biz":1}',
        '{"biz_api":1}',
      ),
    ).toEqual({
      content: '{"biz":1}',
      label: 'Business JSON',
    });

    expect(
      resolveCopyableOutput(
        'API Payload',
        '{"data":1}',
        '{"api":1}',
        '{"biz":1}',
        '{"biz_api":1}',
        'BUSINESS_JSON',
      ),
    ).toEqual({
      content: '{"biz_api":1}',
      label: 'API Payload',
    });
  });
});
