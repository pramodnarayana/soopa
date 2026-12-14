import { describe, expect, it } from 'vitest';
import { interpretBusinessJsonToModel, isBusinessJsonDocument } from './interpretBusinessJson';

describe('interpretBusinessJson', () => {
  it('recognizes load_tender_response Business JSON envelopes', () => {
    expect(
      isBusinessJsonDocument({
        schema_version: '1.0',
        document_type: 'load_tender_response',
        transaction_type: '990',
        standard: 'x12',
        shipment_id: '30773883',
        carrier_scac: 'TOHL',
        action: 'Accept',
      }),
    ).toBe(true);
  });

  it('interprets load_tender_response with charges, events, and stop_responses', () => {
    const model = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'load_tender_response',
        transaction_type: '990',
        standard: 'x12',
        standard_version: '004010',
        shipment_id: '30773883',
        carrier_scac: 'TOHL',
        action: 'Accept',
        response_date: '2026-12-14',
        equipment: { initial: 'TRLU', number: '53012', equipment_type: 'Trailer', length: 53 },
        charges: [{ charge_type: 'Fuel Surcharge', amount: { amount: '125.50', currency: 'USD' } }],
        events: [{ reason: 'Normal Appointment', date: '2026-12-15', time: '08:00' }],
        stop_responses: [{ sequence: 1, stop_type: 'Load' }],
      },
      [],
    );

    expect(model.totalErrorCount).toBe(0);
    expect(model.summaries[0]?.transactionType).toBe('990');
    expect(model.summaries[0]?.documentTitle).toBe('Response to Load Tender');
    expect(model.summaries[0]?.highlights).toEqual([
      { label: 'Shipment ID', value: '30773883' },
      { label: 'Decision', value: 'Accept' },
      { label: 'Carrier', value: 'TOHL' },
      { label: 'Response Date', value: '2026-12-14' },
      { label: 'Charges', value: '1' },
    ]);
    expect(model.transactions[0]?.loops.map((loop) => loop.title)).toContain('Stop #1 — Load');
  });

  it('reports explicit error for unregistered document_type instead of silent fallback', () => {
    const model = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'unregistered_custom_doc',
        standard: 'x12',
      },
      [],
    );

    expect(model.totalErrorCount).toBe(1);
    expect(model.parsedErrors[0]?.code).toBe('UNSUPPORTED_DOCUMENT_TYPE');
    expect(model.transactions[0]?.headerSegments[0]?.title).toBe(
      'Unsupported Canonical Document Type',
    );
  });

  it('reports explicit error when load_tender_response omits required fields', () => {
    const model = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'load_tender_response',
        standard: 'x12',
      },
      [],
    );

    expect(model.totalErrorCount).toBe(3);
    expect(model.parsedErrors.map((e) => e.element)).toEqual([
      'shipment_id',
      'carrier_scac',
      'action',
    ]);
  });

  it('interprets shipment_status (X12 214 & EDIFACT IFTSTA) with events and exceptions', () => {
    const model = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'shipment_status',
        transaction_type: 'IFTSTA',
        standard: 'edifact',
        standard_version: 'D01B',
        shipment_id: 'CON-IFTSTA-1',
        reference_id: 'MSG-900',
        carrier_scac: 'MAEU',
        events: [
          {
            sequence: 1,
            status: 'Arrived',
            reason: 'Normal Appointment',
            date: '2026-12-14',
            time: '10:30',
            city: 'Rotterdam',
            country: 'NL',
            exceptions: [{ exception_type: 'Shortage', quantity: 2, packaging: 'Carton' }],
          },
        ],
      },
      [],
    );

    expect(model.totalErrorCount).toBe(0);
    expect(model.summaries[0]?.standard).toBe('EDIFACT');
    expect(model.summaries[0]?.documentTitle).toBe('EDIFACT Shipment Status');
    expect(model.summaries[0]?.highlights).toEqual([
      { label: 'Shipment ID', value: 'CON-IFTSTA-1' },
      { label: 'Reference', value: 'MSG-900' },
      { label: 'Carrier', value: 'MAEU' },
      { label: 'Events', value: '1' },
    ]);
    expect(model.transactions[0]?.loops[0]?.title).toBe('Event #1 — Arrived');
  });

  it('reports explicit errors when shipment_status omits events or event status', () => {
    const emptyEvents = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'shipment_status',
        transaction_type: '214',
        standard: 'x12',
        shipment_id: 'SHP-214',
        events: [],
      },
      [],
    );
    expect(emptyEvents.totalErrorCount).toBe(1);
    expect(emptyEvents.parsedErrors[0]?.element).toBe('events');
  });

  it('interprets freight_invoice (210) with totals and line charges', () => {
    const model = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'freight_invoice',
        transaction_type: '210',
        standard: 'x12',
        invoice_number: 'INV-210-1',
        shipment_id: 'SHP-210',
        carrier_scac: 'FXFE',
        net_amount_due: { amount: '1250.00', currency: 'USD' },
        totals: { weight: { value: 2400, unit: 'pounds' }, lading_quantity: 12 },
        line_items: [
          {
            line_number: '1',
            description: 'Machinery Parts',
            charges: [
              {
                charge_type: 'Linehaul',
                rate_qualifier: 'Flat Rate',
                freight_rate: '1250.00',
                amount: { amount: '1250.00', currency: 'USD' },
              },
            ],
          },
        ],
      },
      [],
    );

    expect(model.totalErrorCount).toBe(0);
    expect(model.summaries[0]?.documentTitle).toBe('Freight Invoice');
    expect(model.summaries[0]?.highlights).toContainEqual({
      label: 'Net Due',
      value: '1250.00 USD',
    });
    expect(model.transactions[0]?.loops[0]?.title).toBe('Line #1 — Machinery Parts');
  });

  it('interprets functional_acknowledgment (997/999/CONTRL) with nested segment errors', () => {
    const model = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'functional_acknowledgment',
        transaction_type: '997',
        standard: 'x12',
        ack_status: 'Rejected',
        accepted: false,
        group_code: 'SM',
        group_control_number: '4401',
        included_transactions: 1,
        received_transactions: 1,
        accepted_transactions: 0,
        transactions: [
          {
            transaction_type: '204',
            control_number: '0001',
            ack_status: 'Rejected',
            accepted: false,
            segment_errors: [
              {
                segment_id: 'S5',
                position: 5,
                error_code: '8',
                element_errors: [{ element_position: 2, error_code: '1' }],
              },
            ],
          },
        ],
      },
      [],
    );

    expect(model.totalErrorCount).toBe(0);
    expect(model.summaries[0]?.documentTitle).toBe('Functional Acknowledgment');
    expect(model.summaries[0]?.highlights).toContainEqual({
      label: 'Sets Accepted',
      value: '0/1',
    });
    expect(model.transactions[0]?.loops[0]?.title).toBe('204 #0001 — Rejected');
  });

  it('interprets advance_ship_notice (856/DESADV) hierarchy nodes', () => {
    const model = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'advance_ship_notice',
        transaction_type: 'DESADV',
        standard: 'edifact',
        asn_id: 'ASN-500',
        purpose: 'Original',
        ship_date: '2026-12-14',
        hierarchy_nodes: [
          { id: '1', level: 'Shipment' },
          {
            id: '2',
            parent_id: '1',
            level: 'Pack / Carton',
            product_ids: [{ type: 'GTIN', value: '01234567890123' }],
            quantity_shipped: 24,
            quantity_unit: 'EA',
          },
        ],
      },
      [],
    );

    expect(model.totalErrorCount).toBe(0);
    expect(model.summaries[0]?.documentTitle).toBe('EDIFACT Despatch Advice');
    expect(model.transactions[0]?.loops.map((l) => l.title)).toEqual([
      'HL #1 — Shipment',
      'HL #2 — Pack / Carton',
    ]);
  });

  it('interprets warehouse_shipping_order (940) and warehouse_shipping_advice (945)', () => {
    const orderModel = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'warehouse_shipping_order',
        transaction_type: '940',
        standard: 'x12',
        action: 'Original Order',
        depositor_order_number: 'ORD-940-1',
        line_items: [{ quantity_ordered: 10, unit: 'CA', product_id: 'SKU-1' }],
      },
      [],
    );
    expect(orderModel.totalErrorCount).toBe(0);
    expect(orderModel.summaries[0]?.documentTitle).toBe('Warehouse Shipping Order');
    expect(orderModel.transactions[0]?.loops[0]?.title).toBe('Item #1 — SKU-1');

    const adviceModel = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'warehouse_shipping_advice',
        transaction_type: '945',
        standard: 'x12',
        reporting_code: 'Confirmation Complete',
        depositor_order_number: 'ORD-940-1',
        shipment_id: 'SHP-945-1',
        line_items: [
          {
            shipment_status: 'CC',
            quantity_ordered: 10,
            quantity_shipped: 10,
            unit: 'CA',
            product_id: 'SKU-1',
          },
        ],
      },
      [],
    );
    expect(adviceModel.totalErrorCount).toBe(0);
    expect(adviceModel.summaries[0]?.documentTitle).toBe('Warehouse Shipping Advice');
  });

  it('interprets ocean_shipment_status (315) and shipping_instructions (304/IFTMIN)', () => {
    const oceanModel = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'ocean_shipment_status',
        transaction_type: '315',
        standard: 'x12',
        status: 'Vessel Departed',
        equipment_initial: 'MSKU',
        equipment_number: '901234',
        vessel: { vessel_name: 'MAERSK SELETAR', voyage_number: '412W' },
        ports: [{ port_function: 'Port of Loading', port_code: 'CNSHA', port_name: 'SHANGHAI' }],
      },
      [],
    );
    expect(oceanModel.totalErrorCount).toBe(0);
    expect(oceanModel.summaries[0]?.documentTitle).toBe('Ocean Shipment Status');
    expect(oceanModel.transactions[0]?.loops[0]?.title).toBe('Port of Loading — SHANGHAI');

    const siModel = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'shipping_instructions',
        transaction_type: 'IFTMIN',
        standard: 'edifact',
        shipment_id: 'BKG-304-99',
        carrier_scac: 'MAEU',
        ports: [
          { port_function: 'Port of Discharge', port_code: 'USLAX', port_name: 'Los Angeles' },
        ],
        goods_items: [{ item_number: '1', description: 'Electronic Parts', package_count: 50 }],
      },
      [],
    );
    expect(siModel.totalErrorCount).toBe(0);
    expect(siModel.summaries[0]?.documentTitle).toBe('EDIFACT Shipping Instructions');
    expect(siModel.transactions[0]?.loops.map((l) => l.title)).toEqual([
      'Port of Discharge — Los Angeles',
      'Goods #1 — Electronic Parts',
    ]);
  });

  it('emits MISSING_REQUIRED_FIELD when both doc.standard and metadata hint omit standard', () => {
    const model = interpretBusinessJsonToModel(
      {
        schema_version: '1.0',
        document_type: 'load_tender',
        transaction_type: '204',
        shipment_id: 'LOAD-NO-STD',
        stops: [{ sequence: 1, stop_type: 'Load' }],
      },
      [],
    );

    expect(model.totalErrorCount).toBeGreaterThanOrEqual(1);
    expect(
      model.parsedErrors.some(
        (err) => err.code === 'MISSING_REQUIRED_FIELD' && err.element === 'standard',
      ),
    ).toBe(true);
  });
});
