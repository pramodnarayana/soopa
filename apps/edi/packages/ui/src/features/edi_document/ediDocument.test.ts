import { describe, expect, it } from 'vitest';
import edifactDictionaryJson from './dictionaries/edifact.json';
import x12DictionaryJson from './dictionaries/x12.json';
import { resolveElementMetadata } from './elementResolver';
import { interpretEdiDocument } from './interpretEdiDocument';
import { unwrapAstRecord } from './jsonHelpers';
import { decodeQualifierValue } from './qualifierRegistry';
import type { DocumentGroupNode, DocumentNode, DocumentSegmentNode } from './types';
import { EMPTY_DICTIONARY, unwrapDictionaryModule } from './useStandardDictionary';
import { formatEdiDate, formatEdiTime } from './valueFormatters';

const X12_DICT = unwrapDictionaryModule(x12DictionaryJson);
const EDIFACT_DICT = unwrapDictionaryModule(edifactDictionaryJson);

function mustFind<T>(value: T | undefined, description: string): T {
  if (value === undefined) {
    throw new Error(`Expected ${description} to be defined`);
  }
  return value;
}

function mustBeGroupNode(value: DocumentNode | undefined, description: string): DocumentGroupNode {
  if (value?.kind === 'group') {
    return value;
  }
  throw new Error(`Expected ${description} to be a DocumentGroupNode`);
}

describe('valueFormatters', () => {
  it('formats 6-digit YYMMDD and 8-digit CCYYMMDD dates cleanly', () => {
    expect(formatEdiDate('260215')).toBe('Feb 15, 2026');
    expect(formatEdiDate('20251021')).toBe('Oct 21, 2025');
    expect(formatEdiDate('991231')).toBe('Dec 31, 1999');
    expect(formatEdiDate('invalid')).toBeNull();
  });

  it('formats 4-digit HHMM and 6-digit HHMMSS times into 12-hour strings', () => {
    expect(formatEdiTime('1525')).toBe('3:25 PM');
    expect(formatEdiTime('080000')).toBe('8:00:00 AM');
    expect(formatEdiTime('0015')).toBe('12:15 AM');
    expect(formatEdiTime('1200')).toBe('12:00 PM');
  });
});

describe('qualifierRegistry & elementResolver', () => {
  it('decodes standard X12 qualifier values into plain English', () => {
    expect(decodeQualifierValue('X12', 'F98', 'N101', 'SF')).toBe('Ship From');
    expect(decodeQualifierValue('X12', 'F163', 'S502', 'CL')).toBe('Complete Load');
    expect(decodeQualifierValue('X12', 'F374', 'G6201', '69')).toBe('Scheduled Pick-Up Date');
    expect(decodeQualifierValue('X12', 'F715', 'AK901', 'A')).toBe('Accepted');
  });

  it('decodes standard EDIFACT qualifier values into plain English', () => {
    expect(decodeQualifierValue('EDIFACT', '1001', 'C002.1001', '220')).toBe('Purchase Order');
    expect(decodeQualifierValue('EDIFACT', '0083', '0083', '7')).toBe(
      'Accepted (This level acknowledged)',
    );
  });

  it('resolves EDIFACT composite keys and 4-digit tags without Unknown Element', () => {
    expect(resolveElementMetadata('EDIFACT', EDIFACT_DICT, 'UNH', 'S009.0065').label).toBe(
      'Message Type',
    );
    expect(resolveElementMetadata('EDIFACT', EDIFACT_DICT, 'UNH', '0062').label).toBe(
      'Message Reference Number',
    );
    expect(resolveElementMetadata('EDIFACT', EDIFACT_DICT, 'BGM', 'C002.1001').label).toBe(
      'Document Name Code',
    );
  });
});

describe('interpretEdiDocument', () => {
  it('interprets full X12 204 AST with business headings, paired dates, and stop summaries', () => {
    const ast = {
      interchange_ISA: [
        {
          ISA: {
            ISA06: 'PARTNER        ',
            ISA08: 'SOOPAEDI       ',
            ISA09: '260210',
            ISA10: '1200',
            ISA12: '00401',
            ISA13: '000000001',
          },
          group_GS: [
            {
              GS: { GS01: 'SM', GS02: 'PARTNER', GS03: 'SOOPAEDI', GS06: '1', GS08: '004010' },
              transaction_ST: [
                {
                  ST: { ST01: '204', ST02: '0001' },
                  B2: { B202: 'TOHL', B204: '30773883', B206: 'PP' },
                  B2A: { B2A01: '00', B2A02: 'LT' },
                  G62: [{ G6201: '64', G6202: '260210', G6204: '1222', G6205: 'LT' }],
                  loop_S5: [
                    {
                      S5: {
                        S501: '1',
                        S502: 'CL',
                        S503: '41524',
                        S504: 'L',
                        S505: '1202',
                        S506: 'PL',
                      },
                      G62: [{ G6201: '69', G6202: '260215', G6204: '1100', G6205: 'LT' }],
                      loop_N1: [
                        {
                          N1: { N101: 'SF', N102: 'BRWY-- St. Louis', N103: '92', N104: 'STL' },
                          N3: [{ N301: '2814 S SECOND ST' }],
                          N4: { N401: 'ST LOUIS', N402: 'MO', N403: '63118' },
                        },
                      ],
                    },
                  ],
                  L3: { L301: '41524', L302: 'E', L311: '1202' },
                  SE: { SE01: '12', SE02: '0001' },
                },
              ],
              GE: { GE01: '1', GE02: '1' },
            },
          ],
          IEA: { IEA01: '1', IEA02: '000000001' },
        },
      ],
    };

    const model = interpretEdiDocument(ast, X12_DICT, []);
    expect(model.standard).toBe('X12');
    expect(model.version).toBe('004010');
    expect(model.summaries).toHaveLength(1);
    expect(model.summaries[0]?.transactionType).toBe('204');
    expect(model.summaries[0]?.documentTitle).toBe('Load Tender');
    expect(model.summaries[0]?.highlights).toEqual(
      expect.arrayContaining([
        { label: 'Shipment ID', value: '30773883' },
        { label: 'Purpose', value: 'Original' },
        { label: 'Stops', value: '1' },
      ]),
    );

    const interchange = mustBeGroupNode(model.nodes[0], 'root interchange');
    expect(interchange.title).toContain('PARTNER');
    expect(interchange.title).toContain('SOOPAEDI');

    const group = mustFind(
      interchange.children.find(
        (c): c is DocumentGroupNode => c.kind === 'group' && c.groupType === 'functional_group',
      ),
      'functional group',
    );
    const tx = mustFind(
      group.children.find(
        (c): c is DocumentGroupNode => c.kind === 'group' && c.groupType === 'transaction',
      ),
      'transaction node',
    );
    expect(tx.title).toBe('Transaction #0001 · 204 Load Tender');

    const stopGroup = mustFind(
      tx.children.find((c): c is DocumentGroupNode => c.kind === 'group' && c.rawKey === 'loop_S5'),
      'stop loop_S5',
    );
    expect(stopGroup.title).toBe('Stop #1 — Complete Load');
    expect(stopGroup.nestedParties).toHaveLength(1);
    expect(stopGroup.nestedParties[0]?.roleLabel).toBe('Ship From');
    expect(stopGroup.nestedParties[0]?.name).toBe('BRWY-- St. Louis');

    const partyGroup = mustFind(
      stopGroup.children.find(
        (c): c is DocumentGroupNode => c.kind === 'group' && c.rawKey === 'loop_N1',
      ),
      'party loop_N1',
    );
    expect(partyGroup.title).toBe('Ship From — BRWY-- St. Louis');

    const stopG62 = mustFind(
      stopGroup.children.find(
        (c): c is DocumentSegmentNode => c.kind === 'segment' && c.tag === 'G62',
      ),
      'stop G62 segment',
    );
    expect(stopG62.pairedFields[0]?.label).toBe('Scheduled Pick-Up Date');
    expect(stopG62.pairedFields[0]?.displayValue).toBe('Feb 15, 2026 · 11:00 AM LT');
    expect(stopG62.rawPreview).toBe('G62*69*260215*1100*LT~');
  });

  it('interprets unwrapped EdiJson payload using explicit metadata hint', () => {
    const unwrapped = {
      B2: { B202: 'TYLV', B204: '20415391', B206: 'PP' },
      B2A: { B2A01: '00', B2A02: 'LT' },
      loop_S5: [{ S5: { S501: '1', S502: 'LD' } }],
    };

    const model = interpretEdiDocument(unwrapped, X12_DICT, [], {
      standard: 'X12',
      version: '004010',
      transactionType: '204',
    });

    expect(model.summaries).toHaveLength(1);
    expect(model.summaries[0]?.transactionType).toBe('204');
    expect(model.summaries[0]?.highlights).toEqual(
      expect.arrayContaining([{ label: 'Shipment ID', value: '20415391' }]),
    );
  });

  it('interprets multi-transaction batch interchanges independently', () => {
    const batchAst = {
      interchange_ISA: [
        {
          ISA: { ISA06: 'A', ISA08: 'B', ISA12: '00501', ISA13: '1' },
          group_GS: [
            {
              GS: { GS01: 'FA', GS06: '1', GS08: '005010' },
              transaction_ST: [
                {
                  ST: { ST01: '997', ST02: '0001' },
                  AK1: { AK101: 'SM', AK102: '42' },
                  AK9: { AK901: 'A' },
                },
                { ST: { ST01: '204', ST02: '0002' }, B2: { B204: 'LOAD-9' } },
              ],
            },
          ],
        },
      ],
    };
    const batchModel = interpretEdiDocument(batchAst, X12_DICT, []);
    expect(batchModel.summaries.map((s) => s.transactionType)).toEqual(['997', '204']);
  });

  it('interprets EDIFACT AST with paired DTM dates', () => {
    const edifactAst = {
      interchange_UNB: [
        {
          UNB: { 'S001.0001': 'UNOC', 'S002.0004': 'SENDER', 'S003.0010': 'RECEIVER', '0020': '1' },
          transaction_UNH: [
            {
              UNH: { '0062': '1', 'S009.0065': 'APERAK', 'S009.0052': 'D', 'S009.0054': '96A' },
              BGM: { 'C002.1001': '23', 'C106.1004': 'ACK001', '1225': '9' },
              DTM: [{ 'C507.2005': '137', 'C507.2380': '20260101', 'C507.2379': '102' }],
              UNT: { '0074': '4', '0062': '1' },
            },
          ],
          UNZ: { '0036': '1', '0020': '1' },
        },
      ],
    };

    const model = interpretEdiDocument(edifactAst, EDIFACT_DICT, []);
    expect(model.standard).toBe('EDIFACT');
    expect(model.version).toBe('D96A');

    const unbGroup = mustBeGroupNode(model.nodes[0], 'root UNB group');
    const tx = mustFind(
      unbGroup.children.find((c): c is DocumentGroupNode => c.kind === 'group'),
      'EDIFACT message node',
    );
    const dtmSeg = mustFind(
      tx.children.find((c): c is DocumentSegmentNode => c.kind === 'segment' && c.tag === 'DTM'),
      'DTM segment',
    );
    expect(dtmSeg.pairedFields[0]?.label).toBe('Document / Message Date');
    expect(dtmSeg.pairedFields[0]?.displayValue).toBe('Jan 1, 2026');
  });

  it('injects missing mandatory field errors onto missing segment elements', () => {
    const edifactAst = {
      interchange_UNB: [
        {
          UNB: { 'S001.0001': 'UNOC', 'S002.0004': 'SENDER', 'S003.0010': 'RECEIVER', '0020': '1' },
          transaction_UNH: [
            {
              UNH: { '0062': '1', 'S009.0065': 'APERAK', 'S009.0052': 'D', 'S009.0054': '96A' },
              BGM: { 'C002.1001': '23', 'C106.1004': 'ACK001' },
            },
          ],
        },
      ],
    };

    const model = interpretEdiDocument(edifactAst, EDIFACT_DICT, [
      '[B44] Record "UNH-BGM" field "1225" is mandatory',
    ]);
    expect(model.totalErrorCount).toBe(1);

    const unbGroup = mustBeGroupNode(model.nodes[0], 'root UNB group');
    const tx = mustFind(
      unbGroup.children.find((c): c is DocumentGroupNode => c.kind === 'group'),
      'EDIFACT message node',
    );
    const bgmSeg = mustFind(
      tx.children.find((c): c is DocumentSegmentNode => c.kind === 'segment' && c.tag === 'BGM'),
      'BGM segment',
    );
    expect(bgmSeg.totalErrorCount).toBe(1);
    const errField = bgmSeg.fields.find((f) => f.elementKey === '1225');
    expect(errField?.displayValue).toBe('Missing');
    expect(errField?.errors[0]?.localMessage).toBe('Missing');
  });

  it('does not fall back B204 Shipment ID to B206 Shipment Method of Payment in 204 summaries', () => {
    const partial204 = {
      B2: { B202: 'TOHL', B206: 'DF' },
      B2A: { B2A01: '00' },
    };

    const model = interpretEdiDocument(partial204, X12_DICT, [], {
      standard: 'X12',
      transactionType: '204',
    });

    const highlights = model.summaries[0]?.highlights ?? [];
    expect(highlights.some((h) => h.label === 'Shipment ID')).toBe(false);
    expect(highlights).toEqual(
      expect.arrayContaining([
        { label: 'Purpose', value: 'Original' },
        { label: 'Carrier', value: 'TOHL' },
      ]),
    );
  });

  it('preserves segment structure and decoded qualifiers when dictionary is empty', () => {
    const wrappedRecord = {
      record: {
        B2: { B202: 'TOHL', B204: '30773883' },
        loop_S5: [
          {
            S5: { S501: '1', S502: 'CL' },
            loop_N1: [{ N1: { N101: 'SF', N102: 'Acme Warehouse' } }],
          },
        ],
      },
    };

    expect(unwrapAstRecord(wrappedRecord)).toBe(wrappedRecord.record);
    const model = interpretEdiDocument(wrappedRecord, EMPTY_DICTIONARY, []);
    expect(model.transactions[0]?.headerSegments[0]?.tag).toBe('B2');
    expect(model.transactions[0]?.loops[0]?.nestedParties[0]?.roleLabel).toBe('Ship From');
  });

  it('treats ISA-IEA segment count mismatches as segment errors rather than bogus missing fields', () => {
    const isaAst = {
      interchange_ISA: [
        {
          ISA: { ISA06: 'PARTNER', ISA08: 'SOOPAEDI', ISA12: '00401', ISA13: '000000001' },
          group_GS: [
            {
              GS: { GS01: 'SM', GS06: '1', GS08: '004010' },
              transaction_ST: [{ ST: { ST01: '204', ST02: '0001' } }],
            },
          ],
        },
      ],
    };

    const model = interpretEdiDocument(isaAst, X12_DICT, [
      '[C99] Count in ISA-IEA is 1; should be equal to number of segments 5',
    ]);
    const isaNode = mustBeGroupNode(model.nodes[0], 'root ISA group');
    const isaSeg = mustFind(
      isaNode.children.find(
        (c): c is DocumentSegmentNode => c.kind === 'segment' && c.tag === 'ISA',
      ),
      'ISA segment',
    );
    expect(isaSeg.segmentErrors).toHaveLength(1);
    expect(isaSeg.segmentErrors[0]?.localMessage).toBe('Must be 5');
    expect(isaSeg.fields.some((f) => f.elementKey === 'IEA')).toBe(false);
  });

  it('preserves DTM03 time and unconsumed errored fields when pairing X12 DTM dates', () => {
    const dtmPayload = {
      DTM: [{ DTM01: '002', DTM02: '20260215', DTM03: '1430', DTM04: 'LT' }],
    };
    const model = interpretEdiDocument(
      dtmPayload,
      X12_DICT,
      ['[B44] Record "DTM" field "DTM04" has invalid time code'],
      { standard: 'X12', transactionType: '204' },
    );
    const dtmSeg = mustFind(model.transactions[0]?.headerSegments[0], 'DTM segment');
    expect(dtmSeg.pairedFields[0]?.displayValue).toBe('Feb 15, 2026 · 2:30 PM');
    const extraErrField = dtmSeg.pairedFields.find((f) => f.elementKey === 'DTM04');
    expect(extraErrField?.errors[0]?.localMessage).toBe('Has invalid time code');
  });
});
