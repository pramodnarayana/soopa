import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { filterDocumentNodes } from './DocumentSectionCard';
import { EdiDocumentViewer } from './EdiDocumentViewer';
import { interpretEdiDocument, resolveInitialDocumentSelection } from './interpretEdiDocument';
import { TransactionDocumentPage } from './TransactionDocumentPage';
import { loadStandardDictionary } from './useStandardDictionary';

const SAMPLE_204_AST = {
  interchange_ISA: [
    {
      ISA: {
        ISA05: '02',
        ISA06: 'PARTNER',
        ISA07: 'ZZ',
        ISA08: 'SOOPAEDI',
        ISA09: '261023',
        ISA10: '1518',
        ISA12: '00401',
        ISA13: '000000001',
        ISA14: '0',
        ISA15: 'P',
      },
      group_GS: [
        {
          GS: {
            GS01: 'SM',
            GS02: 'PARTNER',
            GS03: 'SOOPAEDI',
            GS06: '1',
            GS07: 'X',
            GS08: '004010',
          },
          transaction_ST: [
            {
              ST: { ST01: '204', ST02: '0001' },
              B2: { B202: 'TOHL', B204: '30773883', B206: 'PP' },
              B2A: { B2A01: '00', B2A02: 'LT' },
              loop_N1: [
                {
                  N1: { N101: 'SH', N102: 'Acme Shipper' },
                  N3: [{ N301: '100 Main St' }],
                  N4: { N401: 'CHICAGO', N402: 'IL', N403: '60601' },
                },
                {
                  N1: { N101: 'CN', N102: 'Beta Consignee' },
                  N3: [{ N301: '200 Oak Ave' }],
                  N4: { N401: 'DALLAS', N402: 'TX', N403: '75201' },
                },
              ],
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
            },
          ],
        },
      ],
    },
  ],
};

describe('EdiDocumentViewer', () => {
  it('opens single-ST X12 directly on Transaction View with breadcrumb and side-by-side parties', async () => {
    await loadStandardDictionary('X12');

    const html = renderToStaticMarkup(
      <EdiDocumentViewer
        data={SAMPLE_204_AST}
        validationErrors={[]}
        metadata={{ standard: 'X12', version: '004010', transactionType: '204' }}
      />,
    );

    expect(html).toContain('Interchange');
    expect(html).toContain('Group (SM)');
    expect(html).not.toContain('Interchange #');
    expect(html).not.toContain('Group #');
    expect(html).toContain('Load Tender');
    expect(html).toContain('General Information');
    expect(html).toContain('Shipment ID');
    expect(html).toContain('30773883');
    expect(html).toContain('Shipper:');
    expect(html).toContain('Acme Shipper');
    expect(html).toContain('Consignee:');
    expect(html).toContain('Beta Consignee');
    expect(html).toContain('Stop #1 — Complete Load');
    expect(html).toContain('Ship From:');
    expect(html).toContain('BRWY-- St. Louis');
    expect(html).toContain('Feb 15, 2026 · 11:00 AM LT');
    expect(html).not.toContain('Expand All');
    expect(html).not.toContain('Collapse All');
    expect(html).not.toContain('#0001');
    expect(html).not.toContain('Loop loop_S5');
    expect(html).not.toContain('Loop interchange_ISA');
    expect(html).not.toContain('G62*69*260215*1100*LT~');
  });

  it('surfaces validation errors in summary alert banner and inline segment view', async () => {
    await loadStandardDictionary('X12');

    const html = renderToStaticMarkup(
      <EdiDocumentViewer
        data={SAMPLE_204_AST}
        validationErrors={['[B44] Record "S5-G62" field "G6202" is mandatory']}
        metadata={{ standard: 'X12', version: '004010', transactionType: '204' }}
      />,
    );

    expect(html).toContain('Validation Errors (1)');
    expect(html).toContain('G6202 is missing');
  });

  it('filters sections cleanly in Business View vs Show EDI Codes mode', async () => {
    const dict = await loadStandardDictionary('X12');
    const model = interpretEdiDocument(SAMPLE_204_AST, dict, []);

    const businessNodes = filterDocumentNodes(model.nodes, '', false);
    expect(businessNodes).toHaveLength(1);
    expect(businessNodes[0]?.kind).toBe('group');
    if (businessNodes[0]?.kind === 'group') {
      expect(businessNodes[0].title).toBe('Transaction #0001 · 204 Load Tender');
    }

    const filteredStop = filterDocumentNodes(model.nodes, 'St. Louis', false);
    expect(filteredStop).toHaveLength(1);

    const emptyFilter = filterDocumentNodes(model.nodes, 'nonexistent-xyz', true);
    expect(emptyFilter).toHaveLength(0);

    const fullEnvelopeNodes = filterDocumentNodes(model.nodes, '', true);
    expect(fullEnvelopeNodes).toHaveLength(1);
    if (fullEnvelopeNodes[0]?.kind === 'group') {
      expect(fullEnvelopeNodes[0].rawKey).toBe('interchange_ISA');
    }
  });

  it('lands multi-ST 204 interchange on Functional Group Information with Transactions table', async () => {
    const dict = await loadStandardDictionary('X12');

    const multiSt204 = {
      interchange_ISA: [
        {
          ISA: { ISA06: 'PARTNER', ISA08: 'SOOPAEDI', ISA12: '00401', ISA13: '000000001' },
          group_GS: [
            {
              GS: {
                GS01: 'SM',
                GS02: 'PARTNER',
                GS03: 'SOOPAEDI',
                GS06: '1',
                GS07: 'X',
                GS08: '004010',
              },
              transaction_ST: [
                {
                  ST: { ST01: '204', ST02: '0001' },
                  B2: { B202: 'TOHL', B204: 'LOAD-ONE', B206: 'PP' },
                  loop_S5: [{ S5: { S501: '1', S502: 'CL' } }],
                },
                {
                  ST: { ST01: '204', ST02: '0002' },
                  B2: { B202: 'TOHL', B204: 'LOAD-TWO', B206: 'PP' },
                  loop_S5: [{ S5: { S501: '1', S502: 'CU' } }],
                },
              ],
            },
          ],
        },
      ],
    };

    const model = interpretEdiDocument(multiSt204, dict, []);
    expect(resolveInitialDocumentSelection(model)).toEqual({
      level: 'group',
      interchangeIndex: 0,
      groupIndex: 0,
      transactionIndex: 0,
    });

    const html = renderToStaticMarkup(
      <EdiDocumentViewer
        data={multiSt204}
        validationErrors={[]}
        metadata={{ standard: 'X12', version: '004010', transactionType: '204' }}
      />,
    );

    expect(html).toContain('Functional Group Information');
    expect(html).toContain('Transactions');
    expect(html).not.toContain('>Summary<');
    const row1Idx = html.indexOf('0001');
    const doc1Idx = html.indexOf('204 — Load Tender', row1Idx);
    const row2Idx = html.indexOf('0002', doc1Idx);
    const doc2Idx = html.indexOf('204 — Load Tender', row2Idx);
    expect(row1Idx).toBeGreaterThan(-1);
    expect(doc1Idx).toBeGreaterThan(row1Idx);
    expect(row2Idx).toBeGreaterThan(doc1Idx);
    expect(doc2Idx).toBeGreaterThan(row2Idx);
  });

  it('lands multi-GS interchange on Interchange Information with clickable Groups table', async () => {
    const dict = await loadStandardDictionary('X12');
    const multiGs = {
      interchange_ISA: [
        {
          ISA: {
            ISA05: '02',
            ISA06: 'FWWF',
            ISA07: 'ZZ',
            ISA08: 'PINNACLEDATA',
            ISA12: '00401',
            ISA13: '099180301',
            ISA14: '0',
            ISA15: 'P',
          },
          group_GS: [
            {
              GS: { GS01: 'IM', GS02: 'FWWF', GS03: 'PINNACLEDATA', GS06: '10', GS08: '004010' },
              transaction_ST: [{ ST: { ST01: '210', ST02: '0001' } }],
            },
            {
              GS: { GS01: 'SM', GS02: 'FWWF', GS03: 'PINNACLEDATA', GS06: '11', GS08: '004010' },
              transaction_ST: [{ ST: { ST01: '204', ST02: '0002' } }],
            },
          ],
        },
      ],
    };

    const model = interpretEdiDocument(multiGs, dict, []);
    expect(resolveInitialDocumentSelection(model).level).toBe('interchange');

    const html = renderToStaticMarkup(<EdiDocumentViewer data={multiGs} validationErrors={[]} />);
    expect(html).toContain('Interchange Information');
    expect(html).toContain('02/FWWF');
    expect(html).toContain('ZZ/PINNACLEDATA');
    expect(html).toContain('Groups');
    expect(html).toContain('10');
    expect(html).toContain('11');
  });

  it('omits Group breadcrumb for 2-level EDIFACT UNB to UNH interchanges', async () => {
    const edifactDict = await loadStandardDictionary('EDIFACT');
    const edifactTwoLevel = {
      interchange_UNB: [
        {
          UNB: {
            'S001.0001': 'UNOC',
            'S001.0002': '3',
            'S002.0004': 'SENDER1',
            'S003.0010': 'RECV1',
            '0020': '777',
          },
          transaction_UNH: [
            {
              UNH: { '0062': 'M1', 'S009.0065': 'APERAK' },
              BGM: { 'C106.1004': 'ACK-99' },
            },
          ],
        },
      ],
    };

    const edifactModel = interpretEdiDocument(edifactTwoLevel, edifactDict, []);
    expect(edifactModel.interchanges[0]?.groups[0]?.hasGroupEnvelope).toBe(false);
    expect(resolveInitialDocumentSelection(edifactModel).level).toBe('transaction');

    const edifactHtml = renderToStaticMarkup(
      <EdiDocumentViewer
        data={edifactTwoLevel}
        validationErrors={[]}
        metadata={{ standard: 'EDIFACT' }}
      />,
    );
    expect(edifactHtml).toContain('Interchange');
    expect(edifactHtml).not.toContain('Interchange #');
    expect(edifactHtml).not.toContain('Group');
  });

  it('renders unwrapped JSON payloads cleanly on TransactionDocumentPage', async () => {
    const x12Dict = await loadStandardDictionary('X12');
    const unwrapped = {
      B2: { B202: 'TOHL', B204: 'UNWRAPPED-1' },
      B2A: { B2A01: '00' },
    };
    const unwrappedModel = interpretEdiDocument(unwrapped, x12Dict, [], {
      standard: 'X12',
      transactionType: '204',
    });
    expect(unwrappedModel.interchanges).toHaveLength(0);
    expect(resolveInitialDocumentSelection(unwrappedModel).level).toBe('transaction');

    const firstTx = unwrappedModel.transactions[0];
    expect(firstTx).toBeDefined();
    if (firstTx) {
      const txHtml = renderToStaticMarkup(
        <TransactionDocumentPage transaction={firstTx} showEdiCodes={false} />,
      );
      expect(txHtml).toContain('UNWRAPPED-1');
      expect(txHtml).toContain('General Information');

      const codesHtml = renderToStaticMarkup(
        <TransactionDocumentPage transaction={firstTx} showEdiCodes={true} />,
      );
      expect(codesHtml).toContain('B2*TOHL*UNWRAPPED-1~');
      expect(codesHtml).toContain('B204');
    }
  });

  it('renders empty segments notice when payload object has no segments', async () => {
    await loadStandardDictionary('X12');
    const emptyHtml = renderToStaticMarkup(
      <EdiDocumentViewer
        data={{}}
        validationErrors={[]}
        metadata={{ standard: 'X12', transactionType: '204' }}
      />,
    );
    expect(emptyHtml).toContain('No segments found in this EDI payload.');
  });

  it('renders accessible h3 headings and @soopa/ui Table headers on FunctionalGroupOverviewPage', async () => {
    await loadStandardDictionary('X12');
    const multiSt204 = {
      interchange_ISA: [
        {
          ISA: { ISA06: 'PARTNER', ISA08: 'SOOPAEDI', ISA12: '00401', ISA13: '000000001' },
          group_GS: [
            {
              GS: { GS01: 'SM', GS06: '1', GS08: '004010' },
              transaction_ST: [
                { ST: { ST01: '204', ST02: '0001' }, B2: { B204: 'LOAD-ONE' } },
                { ST: { ST01: '204', ST02: '0002' }, B2: { B204: 'LOAD-TWO' } },
              ],
            },
          ],
        },
      ],
    };

    const html = renderToStaticMarkup(
      <EdiDocumentViewer
        data={multiSt204}
        validationErrors={[]}
        metadata={{ standard: 'X12', version: '004010', transactionType: '204' }}
      />,
    );

    expect(html).toContain('aria-current="step"');
    expect(html).toContain('<h3');
    expect(html).toContain('scope="col"');
    expect(html).toContain('Inspect transaction 0001');
  });

  it('filters nestedParties cleanly inside stop loops when searching', async () => {
    const dict = await loadStandardDictionary('X12');
    const model = interpretEdiDocument(SAMPLE_204_AST, dict, []);

    const dateFiltered = filterDocumentNodes(model.nodes, 'Scheduled', false);
    const txNode = dateFiltered[0];
    expect(txNode?.kind).toBe('group');
    if (txNode?.kind === 'group') {
      const stopNode = txNode.children.find((c) => c.kind === 'group' && c.rawKey === 'loop_S5');
      expect(stopNode?.kind).toBe('group');
      if (stopNode?.kind === 'group') {
        expect(stopNode.nestedParties).toHaveLength(0);
      }
    }

    const partyFiltered = filterDocumentNodes(model.nodes, 'St. Louis', false);
    const pTxNode = partyFiltered[0];
    if (pTxNode?.kind === 'group') {
      const stopNode = pTxNode.children.find((c) => c.kind === 'group' && c.rawKey === 'loop_S5');
      if (stopNode?.kind === 'group') {
        expect(stopNode.nestedParties).toHaveLength(1);
        expect(stopNode.nestedParties[0]?.name).toBe('BRWY-- St. Louis');
      }
    }
  });
});
