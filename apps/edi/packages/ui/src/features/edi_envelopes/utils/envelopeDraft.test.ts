import { describe, expect, it } from 'vitest';
import {
  createEmptyEnvelopeDraft,
  envelopeDraftFromItem,
  validateAndBuildEnvelopeFields,
} from './envelopeDraft';
import { formatEdiEnvelopePreview } from './envelopePreview';

describe('envelopeDraft pure helpers', () => {
  it('builds X12 payload defaulting GS IDs to ISA IDs when gsSameAsIsa is enabled', () => {
    const draft = {
      ...createEmptyEnvelopeDraft('OpenAS2'),
      senderId: 'GLTP',
      receiverId: 'OPENAS2EDI',
    };
    const res = validateAndBuildEnvelopeFields(draft, 'OpenAS2');
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.payload).toMatchObject({
        name: 'OpenAS2 Outbound X12',
        standard: 'X12',
        version: '004010',
        usage_indicator: 'P',
        interchange_sender_qualifier: 'ZZ',
        interchange_sender_id: 'GLTP',
        interchange_receiver_qualifier: 'ZZ',
        interchange_receiver_id: 'OPENAS2EDI',
        gs_sender_id: 'GLTP',
        gs_receiver_id: 'OPENAS2EDI',
        syntax_identifier: null,
      });
    }
  });

  it('rejects X12 draft with custom GS mode when GS IDs are blank', () => {
    const draft = {
      ...createEmptyEnvelopeDraft('OpenAS2'),
      senderId: 'GLTP',
      receiverId: 'OPENAS2EDI',
      gsSameAsIsa: false,
      gsSenderId: '',
      gsReceiverId: '',
    };
    const res = validateAndBuildEnvelopeFields(draft, 'OpenAS2');
    expect(res.ok).toBe(false);
    if (!res.ok) {
      expect(res.error).toMatch(/GS02/);
    }
  });

  it('builds EDIFACT payload with null GS fields and syntax identifier', () => {
    const draft = {
      ...createEmptyEnvelopeDraft('EU Partner'),
      standard: 'EDIFACT' as const,
      version: 'D96A',
      senderQualifier: '14',
      senderId: '5012345678900',
      receiverQualifier: '14',
      receiverId: '5098765432100',
      syntaxIdentifier: 'UNOC:3',
    };
    const res = validateAndBuildEnvelopeFields(draft, 'EU Partner');
    expect(res.ok).toBe(true);
    if (res.ok) {
      expect(res.payload.gs_sender_id).toBeNull();
      expect(res.payload.gs_receiver_id).toBeNull();
      expect(res.payload.syntax_identifier).toBe('UNOC:3');
    }
  });

  it('hydrates gsSameAsIsa accurately from an existing EdiEnvelopeItem', () => {
    const draft = envelopeDraftFromItem({
      id: 'edi_env_1',
      trading_partner_id: 'tp_1',
      name: 'Split GS',
      standard: 'X12',
      version: '004010',
      usage_indicator: 'P',
      interchange_sender_qualifier: 'ZZ',
      interchange_sender_id: 'GLTP',
      interchange_receiver_qualifier: 'ZZ',
      interchange_receiver_id: 'OPENAS2EDI',
      gs_sender_id: 'GLTP_GS',
      gs_receiver_id: 'OPENAS2_GS',
      syntax_identifier: null,
      segment_terminator: '~',
      element_separator: '*',
      subelement_separator: '>',
      created_at: '2026-11-29T00:00:00Z',
      updated_at: '2026-11-29T00:00:00Z',
    });
    expect(draft.gsSameAsIsa).toBe(false);
    expect(draft.gsSenderId).toBe('GLTP_GS');
    expect(draft.gsReceiverId).toBe('OPENAS2_GS');
  });

  it('formats X12 and EDIFACT envelope previews with usage indicator and syntax', () => {
    const x12 = formatEdiEnvelopePreview({
      standard: 'X12',
      version: '005010',
      usageIndicator: 'T',
      interchangeSenderQualifier: 'ZZ',
      interchangeSenderId: 'SOOPA',
      interchangeReceiverQualifier: '01',
      interchangeReceiverId: 'WALMART',
      gsSenderId: 'SOOPA',
      gsReceiverId: 'WALMART',
    });
    expect(x12).toContain('ISA*00*');
    expect(x12).toContain('*ZZ*SOOPA          *01*WALMART        *');
    expect(x12).toContain('*0*T*:~');
    expect(x12).toContain('GS*PO*SOOPA*WALMART*');

    const edifact = formatEdiEnvelopePreview({
      standard: 'EDIFACT',
      version: 'D96A',
      usageIndicator: 'T',
      syntaxIdentifier: 'UNOC:3',
      interchangeSenderQualifier: '14',
      interchangeSenderId: '5012345678900',
      interchangeReceiverQualifier: 'ZZZ',
      interchangeReceiverId: 'METRO',
      transactionType: 'DESADV',
    });
    expect(edifact).toContain('UNB+UNOC:3+5012345678900:14+METRO:ZZZ+');
    expect(edifact).toContain("+++++1'");
    expect(edifact).toContain("UNH+1+DESADV:D:96A:UN'");
    expect(edifact).not.toContain('GS*');
  });
});
