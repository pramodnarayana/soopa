"""Real Bots EDI wire-format round-trip tests across logistics transactions."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict

from edi.adapters.outbound.transformer.bots_transformer_adapter import BotsTransformerAdapter
from edi.adapters.outbound.transformer.infrastructure.adapters.bots_adapter import BotsEDIAdapter
from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.routing.edi_envelope import EdiEnvelopeHeaders
from edi.domain.transaction.enums import EdiStandard

pytestmark = pytest.mark.asyncio


def _make_headers(standard: str, version: str, transaction_type: str) -> EdiEnvelopeHeaders:
    if standard == EdiStandard.EDIFACT.value:
        return EdiEnvelopeHeaders(
            standard="EDIFACT",
            version=version,
            transaction_type=transaction_type,
            usage_indicator="T",
            interchange_sender_qualifier="14",
            interchange_sender_id="5012345678900",
            interchange_receiver_qualifier="14",
            interchange_receiver_id="5098765432100",
            syntax_identifier="UNOA:2",
        )
    return EdiEnvelopeHeaders(
        standard="X12",
        version=version,
        transaction_type=transaction_type,
        usage_indicator="T",
        interchange_sender_qualifier="ZZ",
        interchange_sender_id="SHIPPER01",
        interchange_receiver_qualifier="ZZ",
        interchange_receiver_id="CARRIER01",
        gs_sender_id="SHIPPER01",
        gs_receiver_id="CARRIER01",
    )


def _wire_cases() -> list[tuple[str, str, str, str, JsonDict]]:
    """Return representative (standard, version, txn_type, doc_type, business_payload) cases."""
    return [
        (
            EdiStandard.X12.value,
            "004010",
            "204",
            "load_tender",
            {
                "schema_version": "1.0",
                "document_type": "load_tender",
                "standard": "x12",
                "transaction_type": "204",
                "standard_version": "004010",
                "shipment_id": "SHP-204-WIRE",
                "purpose": "Original",
                "carrier_scac": "SCAC",
                "payment_method": "prepaid",
                "stops": [
                    {
                        "sequence": 1,
                        "stop_type": "Load",
                        "location": {
                            "role": "Ship From",
                            "name": "Origin DC",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60601",
                            "country": "US",
                        },
                    },
                    {
                        "sequence": 2,
                        "stop_type": "Unload",
                        "location": {
                            "role": "Ship To",
                            "name": "Dest DC",
                            "city": "Dallas",
                            "state": "TX",
                            "postal_code": "75201",
                            "country": "US",
                        },
                    },
                ],
                "totals": {"weight": {"value": 1200, "unit": "pounds"}, "pieces": 10},
            },
        ),
        (
            EdiStandard.X12.value,
            "004010",
            "990",
            "load_tender_response",
            {
                "schema_version": "1.0",
                "document_type": "load_tender_response",
                "standard": "x12",
                "transaction_type": "990",
                "standard_version": "004010",
                "shipment_id": "SHP-204-WIRE",
                "carrier_scac": "SCAC",
                "response_date": "2026-12-14",
                "action": "accept",
            },
        ),
        (
            EdiStandard.X12.value,
            "004010",
            "214",
            "shipment_status",
            {
                "schema_version": "1.0",
                "document_type": "shipment_status",
                "standard": "x12",
                "transaction_type": "214",
                "standard_version": "004010",
                "reference_id": "PRO-214-WIRE",
                "shipment_id": "SHP-214-WIRE",
                "carrier_scac": "SCAC",
                "events": [
                    {
                        "sequence": 1,
                        "status": "Arrived at Pick-up Location",
                        "reason": "Normal Status",
                        "date": "2026-12-14",
                        "time": "10:15",
                        "city": "Dallas",
                        "state": "TX",
                        "country": "US",
                    }
                ],
            },
        ),
        (
            EdiStandard.EDIFACT.value,
            "D01B",
            "IFTSTA",
            "shipment_status",
            {
                "schema_version": "1.0",
                "document_type": "shipment_status",
                "standard": "edifact",
                "transaction_type": "IFTSTA",
                "standard_version": "D01B",
                "reference_id": "MSG-IFTSTA-WIRE",
                "shipment_id": "SHP-IFTSTA-WIRE",
                "consignment_number": "1",
                "events": [
                    {
                        "sequence": 1,
                        "status": "arrived",
                        "date": "2026-12-14",
                        "time": "10:30",
                    }
                ],
            },
        ),
        (
            EdiStandard.X12.value,
            "004010",
            "210",
            "freight_invoice",
            {
                "schema_version": "1.0",
                "document_type": "freight_invoice",
                "standard": "x12",
                "transaction_type": "210",
                "standard_version": "004010",
                "invoice_number": "INV-210-WIRE",
                "shipment_id": "SHP-210-WIRE",
                "carrier_scac": "SCAC",
                "payment_method": "prepaid",
                "invoice_date": "2026-12-14",
                "net_amount_due": {"amount": "450.00"},
                "totals": {
                    "total_charge": {"amount": "450.00"},
                    "weight": {"value": 1500, "unit": "pounds", "type": "Gross Weight"},
                },
                "line_items": [
                    {
                        "line_number": "1",
                        "description": "Palletized Freight",
                        "weight": {"value": 1500, "unit": "pounds"},
                        "charges": [
                            {
                                "line_number": 1,
                                "freight_rate": "450.00",
                                "rate_qualifier": "Flat Rate",
                                "amount": {"amount": "450.00"},
                                "charge_type": "Linehaul",
                            }
                        ],
                    }
                ],
            },
        ),
        (
            EdiStandard.X12.value,
            "004010",
            "997",
            "functional_acknowledgment",
            {
                "schema_version": "1.0",
                "document_type": "functional_acknowledgment",
                "standard": "x12",
                "transaction_type": "997",
                "standard_version": "004010",
                "group_code": "SM",
                "group_control_number": "1001",
                "ack_status": "accepted",
                "accepted": True,
                "included_transactions": 1,
                "received_transactions": 1,
                "accepted_transactions": 1,
            },
        ),
        (
            EdiStandard.X12.value,
            "005010",
            "999",
            "functional_acknowledgment",
            {
                "schema_version": "1.0",
                "document_type": "functional_acknowledgment",
                "standard": "x12",
                "transaction_type": "999",
                "standard_version": "005010",
                "group_code": "SM",
                "group_control_number": "1002",
                "ack_status": "accepted",
                "accepted": True,
                "included_transactions": 1,
                "received_transactions": 1,
                "accepted_transactions": 1,
            },
        ),
        (
            EdiStandard.X12.value,
            "004010",
            "856",
            "advance_ship_notice",
            {
                "schema_version": "1.0",
                "document_type": "advance_ship_notice",
                "standard": "x12",
                "transaction_type": "856",
                "standard_version": "004010",
                "purpose": "original",
                "asn_id": "ASN-856-WIRE",
                "ship_date": "2026-12-14",
                "ship_time": "09:30",
                "hierarchy_nodes": [
                    {"id": "1", "level": "shipment"},
                    {
                        "id": "2",
                        "parent_id": "1",
                        "level": "order",
                        "purchase_order_number": "PO-856-1",
                    },
                ],
            },
        ),
        (
            EdiStandard.EDIFACT.value,
            "D01B",
            "DESADV",
            "advance_ship_notice",
            {
                "schema_version": "1.0",
                "document_type": "advance_ship_notice",
                "standard": "edifact",
                "transaction_type": "DESADV",
                "standard_version": "D01B",
                "asn_id": "DESADV-WIRE-1",
                "purpose": "original",
                "ship_date": "2026-12-14",
                "hierarchy_nodes": [
                    {
                        "id": "1",
                        "level": "pack",
                        "line_number": "1",
                        "product_ids": [{"type": "GTIN", "value": "01234567890123"}],
                        "quantity_shipped": 12,
                        "quantity_unit": "PCE",
                    }
                ],
            },
        ),
        (
            EdiStandard.X12.value,
            "004010",
            "940",
            "warehouse_shipping_order",
            {
                "schema_version": "1.0",
                "document_type": "warehouse_shipping_order",
                "standard": "x12",
                "transaction_type": "940",
                "standard_version": "004010",
                "action": "original",
                "depositor_order_number": "ORD-940-WIRE",
                "purchase_order_number": "PO-940-WIRE",
                "parties": [
                    {"role": "ship_to", "name": "Retail DC"},
                ],
                "line_items": [
                    {
                        "quantity_ordered": 10,
                        "unit": "CA",
                        "product_id_type": "VN",
                        "product_id": "SKU-940",
                    }
                ],
            },
        ),
        (
            EdiStandard.X12.value,
            "004010",
            "945",
            "warehouse_shipping_advice",
            {
                "schema_version": "1.0",
                "document_type": "warehouse_shipping_advice",
                "standard": "x12",
                "transaction_type": "945",
                "standard_version": "004010",
                "reporting_code": "complete",
                "depositor_order_number": "ORD-940-WIRE",
                "ship_date": "2026-12-14",
                "shipment_id": "SHP-945-WIRE",
                "parties": [
                    {"role": "warehouse", "name": "Austin 3PL"},
                ],
                "line_items": [
                    {
                        "shipment_status": "CC",
                        "quantity_ordered": 10,
                        "quantity_shipped": 10,
                        "unit": "CA",
                        "product_id_type": "VN",
                        "product_id": "SKU-945",
                    }
                ],
            },
        ),
        (
            EdiStandard.X12.value,
            "005010",
            "304",
            "shipping_instructions",
            {
                "schema_version": "1.0",
                "document_type": "shipping_instructions",
                "standard": "x12",
                "transaction_type": "304",
                "standard_version": "005010",
                "shipment_id": "BKG-304-WIRE",
                "carrier_scac": "MAEU",
                "payment_method": "prepaid",
                "parties": [
                    {"role": "shipper", "name": "Export Corp"},
                ],
                "goods_items": [
                    {
                        "item_number": "1",
                        "description": "Electronic Components",
                    }
                ],
            },
        ),
        (
            EdiStandard.X12.value,
            "004010",
            "315",
            "ocean_shipment_status",
            {
                "schema_version": "1.0",
                "document_type": "ocean_shipment_status",
                "standard": "x12",
                "transaction_type": "315",
                "standard_version": "004010",
                "status": "Arrived at Delivery Location",
                "status_date": "2026-12-14",
                "status_time": "14:00",
                "equipment_initial": "MSKU",
                "equipment_number": "901234",
                "equipment_status": "Loaded",
                "vessel": {
                    "vessel_code": "9321483",
                    "voyage_number": "412W",
                    "vessel_name": "MAERSK SELETAR",
                    "carrier_scac": "MAEU",
                },
                "ports": [
                    {
                        "port_function": "Port of Loading",
                        "port_code": "CNSHA",
                        "port_name": "SHANGHAI",
                    },
                ],
            },
        ),
        (
            EdiStandard.EDIFACT.value,
            "D01B",
            "IFTMIN",
            "shipping_instructions",
            {
                "schema_version": "1.0",
                "document_type": "shipping_instructions",
                "standard": "edifact",
                "transaction_type": "IFTMIN",
                "standard_version": "D01B",
                "shipment_id": "IFTMIN-WIRE-1",
                "parties": [
                    {"role": "consignor", "name": "Euro Export"},
                ],
                "goods_items": [
                    {"item_number": "1", "description": "Industrial Pumps", "pieces": 4}
                ],
            },
        ),
    ]


@pytest.mark.parametrize(
    ("standard", "version", "txn_type", "doc_type", "business_payload"),
    _wire_cases(),
    ids=[case[2] for case in _wire_cases()],
)
async def test_logistics_canonical_round_trip_through_real_bots_wire(
    standard: str,
    version: str,
    txn_type: str,
    doc_type: str,
    business_payload: JsonDict,
) -> None:
    """Every grammar-backed logistics doc serializes to valid EDI wire and parses back cleanly."""
    registry = build_default_canonical_registry()
    adapter = BotsTransformerAdapter(adapter=BotsEDIAdapter())
    headers = _make_headers(standard, version, txn_type)

    ast_res = registry.to_bots_ast(
        business_payload,
        standard_version=version,
    )
    assert ast_res.is_ok, f"to_bots_ast failed for {txn_type}: {ast_res.unwrap_err().message}"

    wire_bytes = await adapter.transform_json_to_edi(
        ast_res.unwrap(), standard.upper(), txn_type, headers
    )
    assert len(wire_bytes) > 0

    parsed_txns = await adapter.transform_edi_to_json(wire_bytes, standard.upper(), txn_type)
    assert len(parsed_txns) == 1
    assert parsed_txns[0].transaction_type == txn_type

    mapped_res = registry.map_to_business_json(
        standard,
        txn_type,
        parsed_txns[0].payload,
        standard_version=version,
    )
    assert mapped_res.is_ok, (
        f"map_to_business_json failed for {txn_type}: {mapped_res.unwrap_err().message}"
    )
    outcome = mapped_res.unwrap()
    assert isinstance(outcome, CanonicalMappedDocument)
    assert outcome.document_type == doc_type
    assert outcome.transaction_type == txn_type
