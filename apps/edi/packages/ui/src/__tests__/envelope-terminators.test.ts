import { describe, expect, it } from 'vitest';
import {
  createEmptyEnvelopeDraft,
  normalizeSegmentTerminator,
  validateAndBuildEnvelopeFields,
} from '../features/edi_envelopes/utils/envelopeDraft';
import { formatEdiEnvelopePreview } from '../features/edi_envelopes/utils/envelopePreview';

describe('EDI envelope segment terminators & preview', () => {
  it('preserves literal newline and tilde+newline terminators in payload builder', () => {
    const lfDraft = {
      ...createEmptyEnvelopeDraft('Carrier'),
      senderId: 'SOOPA_ID',
      receiverId: 'PARTNER_ID',
      segmentTerminator: '\n',
    };
    const lfRes = validateAndBuildEnvelopeFields(lfDraft);
    expect(lfRes.ok).toBe(true);
    if (lfRes.ok) {
      expect(lfRes.payload.segment_terminator).toBe('\n');
    }

    const tildeLfDraft = {
      ...lfDraft,
      segmentTerminator: '~\n',
    };
    const tildeLfRes = validateAndBuildEnvelopeFields(tildeLfDraft);
    expect(tildeLfRes.ok).toBe(true);
    if (tildeLfRes.ok) {
      expect(tildeLfRes.payload.segment_terminator).toBe('~\n');
    }
  });

  it('normalizes escaped terminator sequences and rejects colliding delimiters', () => {
    expect(normalizeSegmentTerminator('\\n', 'X12')).toBe('\n');
    expect(normalizeSegmentTerminator('~\\n', 'X12')).toBe('~\n');

    const bad = validateAndBuildEnvelopeFields({
      ...createEmptyEnvelopeDraft('Carrier'),
      senderId: 'SOOPA_ID',
      receiverId: 'PARTNER_ID',
      segmentTerminator: '~',
      elementSeparator: '~',
    });
    expect(bad.ok).toBe(false);
  });

  it('renders ISA/GS previews reflecting tilde, newline, and tilde+newline terminators', () => {
    const common = {
      standard: 'X12' as const,
      version: '004010',
      usageIndicator: 'P' as const,
      interchangeSenderQualifier: 'ZZ',
      interchangeSenderId: 'SOOPA',
      interchangeReceiverQualifier: 'ZZ',
      interchangeReceiverId: 'PARTNER',
      elementSeparator: '*',
      subelementSeparator: '>',
    };

    const singleLine = formatEdiEnvelopePreview({ ...common, segmentTerminator: '~' });
    expect(singleLine).toContain('>~GS*');

    const lfOnly = formatEdiEnvelopePreview({ ...common, segmentTerminator: '\n' });
    expect(lfOnly).not.toContain('~');
    expect(lfOnly.split('\n')).toHaveLength(2);

    const tildeLf = formatEdiEnvelopePreview({ ...common, segmentTerminator: '~\n' });
    expect(tildeLf).toContain('~\nGS*');
  });
});
