import { describe, expect, it } from 'vitest';
import { describeContentMatchRule, ProcessingMode } from '../types';
import {
  classifyInboundRouteScope,
  findConflictingInboundRouteIds,
  findConflictsForDraft,
  findOutboundConflictForDraft,
} from './routeRules';

describe('routeRules', () => {
  it('classifies partner-scoped inbound route scopes into unified tiers 1 through 8', () => {
    const l11Rule = {
      rule_type: 'SEGMENT_QUALIFIER' as const,
      transaction_type: '204',
      segment: 'L11',
      qualifier_element: 'L1102',
      qualifier_value: 'CR',
      value_element: 'L1101',
      equals: 'BLUEBUFFALO',
    };

    expect(
      classifyInboundRouteScope({
        trading_partner_id: 'tp_1',
        isa_sender_id: 'OPENAS2EDI',
        isa_receiver_id: 'GLTP',
        transaction_type: '204',
        content_match_rule: l11Rule,
      }).tier,
    ).toBe(1);

    expect(
      classifyInboundRouteScope({
        trading_partner_id: 'tp_1',
        isa_sender_id: 'OPENAS2EDI',
        isa_receiver_id: 'GLTP',
        transaction_type: '*',
        content_match_rule: l11Rule,
      }).tier,
    ).toBe(2);

    expect(
      classifyInboundRouteScope({
        trading_partner_id: 'tp_1',
        transaction_type: '204',
        content_match_rule: l11Rule,
      }).tier,
    ).toBe(3);

    expect(
      classifyInboundRouteScope({
        trading_partner_id: 'tp_1',
        transaction_type: '*',
        content_match_rule: l11Rule,
      }).tier,
    ).toBe(4);

    expect(
      classifyInboundRouteScope({
        trading_partner_id: 'tp_1',
        isa_sender_id: 'SAIA',
        isa_receiver_id: 'GLTP',
        gs_sender_id: 'SAIA',
        gs_receiver_id: 'GLTP',
        transaction_type: '204',
      }).tier,
    ).toBe(5);

    expect(
      classifyInboundRouteScope({
        trading_partner_id: 'tp_1',
        isa_sender_id: 'SAIA',
        isa_receiver_id: 'GLTP',
        transaction_type: '*',
      }).tier,
    ).toBe(6);

    expect(
      classifyInboundRouteScope({
        trading_partner_id: 'tp_1',
        transaction_type: '204',
      }).tier,
    ).toBe(7);

    expect(
      classifyInboundRouteScope({
        trading_partner_id: 'tp_1',
        transaction_type: '*',
      }).tier,
    ).toBe(8);
  });

  it('allows shared ISA/GS headers when differentiated by distinct content match rules', () => {
    const base = {
      destination_type: 'WEBHOOK',
      destination_name: 'Greatlakes Webhook',
      status: 'ACTIVE',
      processing_mode: ProcessingMode.TRANSFORM,
      trading_partner_id: 'tp_openas2',
      isa_sender_id: 'OPENAS2EDI',
      isa_receiver_id: 'GLTP',
      gs_sender_id: 'OPENAS2EDI',
      gs_receiver_id: 'GLTP',
      transaction_type: '204',
      active: true,
    };

    const routes = [
      {
        ...base,
        route_id: 'r_bb',
        name: 'Blue Buffalo 204',
        partner_account_id: 'edi_acct_bb',
        content_match_rule: {
          rule_type: 'SEGMENT_QUALIFIER' as const,
          transaction_type: '204',
          segment: 'L11',
          qualifier_element: 'L1102',
          qualifier_value: 'CR',
          value_element: 'L1101',
          equals: 'BLUEBUFFALO',
        },
      },
      {
        ...base,
        route_id: 'r_mf',
        name: 'Morgan Foods 204',
        partner_account_id: 'edi_acct_mf',
        content_match_rule: {
          rule_type: 'SEGMENT_QUALIFIER' as const,
          transaction_type: '204',
          segment: 'L11',
          qualifier_element: 'L1102',
          qualifier_value: 'CR',
          value_element: 'L1101',
          equals: 'MORGAN',
        },
      },
    ];

    expect(findConflictingInboundRouteIds(routes).size).toBe(0);
  });

  it('flags active inbound routes with colliding matching criteria', () => {
    const base = {
      destination_type: 'WEBHOOK',
      destination_name: 'ERP',
      status: 'ACTIVE',
      processing_mode: ProcessingMode.TRANSFORM,
    };

    const routes = [
      {
        ...base,
        route_id: 'r1',
        name: 'Walmart 850 A',
        trading_partner_id: 'tp_1',
        transaction_type: '850',
        active: true,
      },
      {
        ...base,
        route_id: 'r2',
        name: 'Walmart 850 B',
        trading_partner_id: 'tp_1',
        transaction_type: '850',
        active: true,
      },
      {
        ...base,
        route_id: 'r4',
        name: 'Walmart Catch-all',
        trading_partner_id: 'tp_1',
        transaction_type: '*',
        active: true,
      },
    ];

    const conflicts = findConflictingInboundRouteIds(routes);
    expect(conflicts.has('r1')).toBe(true);
    expect(conflicts.has('r2')).toBe(true);
    expect(conflicts.has('r4')).toBe(false);

    const draftConflicts = findConflictsForDraft(
      routes,
      { trading_partner_id: 'tp_1', transaction_type: '850' },
      'r1',
    );
    expect(draftConflicts.map((r) => r.route_id)).toEqual(['r2']);
  });

  it('ignores paused inbound routes during conflict detection', () => {
    const base = {
      destination_type: 'WEBHOOK',
      destination_name: 'ERP',
      status: 'ACTIVE',
      processing_mode: ProcessingMode.TRANSFORM,
    };

    const routes = [
      {
        ...base,
        route_id: 'r1',
        name: 'Walmart 850 Active',
        trading_partner_id: 'tp_1',
        transaction_type: '850',
        active: true,
      },
      {
        ...base,
        route_id: 'r3',
        name: 'Walmart 850 Paused',
        trading_partner_id: 'tp_1',
        transaction_type: '850',
        active: false,
      },
    ];

    const conflicts = findConflictingInboundRouteIds(routes);
    expect(conflicts.has('r1')).toBe(false);
    expect(conflicts.has('r3')).toBe(false);
  });

  it('formats SEGMENT_QUALIFIER and JSONPATH content match rule descriptions', () => {
    expect(
      describeContentMatchRule({
        rule_type: 'SEGMENT_QUALIFIER',
        transaction_type: '204',
        segment: 'L11',
        qualifier_element: 'L1102',
        qualifier_value: 'CR',
        value_element: 'L1101',
        equals: 'BLUEBUFFALO',
      }),
    ).toBe('204 · L11 (L1102=CR → L1101=BLUEBUFFALO)');

    expect(
      describeContentMatchRule({
        rule_type: 'JSONPATH',
        transaction_type: '*',
        path: '$.L11[0].L1101',
        equals: 'PURINA',
      }),
    ).toBe('$.L11[0].L1101 == PURINA');
  });

  it('detects outbound route conflicts per (partner, account, transaction_type)', () => {
    const outbound = [
      {
        route_id: 'out_1',
        trading_partner_id: 'tp_1',
        partner_account_id: 'edi_acct_1',
        name: 'OpenAS2 BlueBuffalo 990',
        destination_type: 'AS2',
        destination_name: 'OpenAS2',
        transaction_type: '990',
        status: 'ACTIVE',
        active: true,
      },
    ];

    expect(
      findOutboundConflictForDraft(outbound, 'tp_1', '990', undefined, 'edi_acct_1')?.route_id,
    ).toBe('out_1');
    expect(
      findOutboundConflictForDraft(outbound, 'tp_1', '990', undefined, 'edi_acct_2'),
    ).toBeNull();
    expect(
      findOutboundConflictForDraft(outbound, 'tp_1', '214', undefined, 'edi_acct_1'),
    ).toBeNull();
    expect(findOutboundConflictForDraft(outbound, 'tp_1', '990', 'out_1', 'edi_acct_1')).toBeNull();
  });
});
