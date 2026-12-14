"""Pure domain unit & round-trip tests for Canonical Business JSON & X12 204 mapper."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.core.pipeline.metadata_extractor import MetadataExtractorService
from edi.core.pipeline.transaction_type_resolver import TransactionTypeResolver
from edi.domain.canonical import (
    CanonicalMappedDocument,
    MapperNotRegistered,
    build_default_canonical_registry,
    detect_outbound_payload_format,
    normalize_outbound_batch,
)
from edi.domain.enums import EdiTraceEventType
from edi.domain.exceptions import EdiErrorCode
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.enums import (
    EdiStandard,
    MessageStatus,
    OutboundPayloadFormat,
)
from edi.domain.transaction.events import TransformRequestedEvent

_FORBIDDEN_EDI_KEYS = frozenset(
    {
        "extensions",
        "segments",
        "schedules",
        "OID",
        "LAD",
        "L5",
        "PLD",
        "AT8",
        "B2_extra",
        "B2A_extra",
        "S5_extra",
        "N1_extra",
        "N3_extra",
        "N4_extra",
        "L5_extra",
        "AT8_extra",
        "loop_OID",
        "loop_L5",
        "loop_LX",
        "loop_N7",
        "source",
        "purpose_code",
        "application_type_code",
        "payment_method_code",
        "stop_type_code",
        "role_code",
        "unit_code",
        "event_code",
        "time_code",
        "packaging_code",
        "exchange_code",
        "type_code",
        "function_code",
        "comm_qualifier",
        "comm_value",
        "routing_sequence_code",
        "transport_method_code",
        "volume_unit_code",
        "commodity_code_qualifier",
        "marks_qualifier",
        "weight_qualifier",
        "location_code",
    }
)


def _collect_all_keys(node: JsonValue) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            found.add(key)
            found.update(_collect_all_keys(value))
    elif isinstance(node, list):
        for item in node:
            found.update(_collect_all_keys(item))
    return found


def _sample_bots_204_ast() -> JsonDict:
    return {
        "transaction_type": "204",
        "B2": {"B202": "TYLV", "B204": "20415391", "B206": "PP"},
        "B2A": {"B2A01": "00", "B2A02": "LT"},
        "L11": [{"L1101": "MORG01", "L1102": "CUS"}],
        "G62": {"G6201": "64", "G6202": "20251021", "G6203": "EP", "G6204": "080000"},
        "NTE": [{"NTE02": "STOP SHIPMENT"}],
        "loop_N1": [
            {
                "N1": {"N101": "BT", "N102": "MORGAN FOODS"},
                "N3": [{"N301": "PO BOX 23000"}],
                "N4": {"N401": "HICKORY", "N402": "NC", "N403": "28603"},
            }
        ],
        "loop_N7": [
            {
                "N7": {"N701": "TRLU", "N702": "53012", "N711": "TL", "N715": "53"},
                "M7": [{"M701": "SEAL-101"}],
            }
        ],
        "loop_S5": [
            {
                "S5": {"S501": "1", "S502": "LD"},
                "L11": [{"L1101": "0000442275", "L1102": "CO"}],
                "G62": [{"G6201": "37", "G6202": "20251021"}],
                "PLD": {"PLD01": "6"},
                "loop_N1": {
                    "N1": {"N101": "SF", "N102": "BUSKE WAREHOUSE"},
                    "N3": [{"N301": "300 HILTON DRIVE"}],
                    "N4": {"N401": "JEFFERSONVILLE", "N402": "IN", "N403": "47130"},
                    "G61": [{"G6101": "IC", "G6102": "NONE"}],
                },
                "loop_L5": [
                    {
                        "L5": {"L501": "1", "L502": "CASE ITEM", "L505": "CAS"},
                        "AT8": {"AT801": "G", "AT802": "L", "AT803": "19801.6", "AT804": "24"},
                    }
                ],
            }
        ],
        "L3": {"L301": "41405", "L302": "G", "L311": "2221"},
    }


def _sample_bots_204_ast_with_oid_and_lad() -> JsonDict:
    return {
        "B2": {"B202": "CARR", "B204": "SHIP-900", "B206": "PP"},
        "B2A": {"B2A01": "00", "B2A02": "LT"},
        "loop_S5": [
            {
                "S5": {"S501": "1", "S502": "LD"},
                "G62": [{"G6201": "69", "G6202": "20260301", "G6204": "0900"}],
                "LAD": [
                    {
                        "LAD01": "PLT",
                        "LAD02": "10",
                        "LAD05": "L",
                        "LAD06": "12000",
                        "LAD07": "SK",
                        "LAD08": "SKU-001",
                        "LAD13": "PALLETIZED WIDGETS",
                    }
                ],
                "loop_OID": [
                    {
                        "OID": {
                            "OID01": "ORD-1",
                            "OID02": "PO-777",
                            "OID04": "CTN",
                            "OID05": "50",
                            "OID06": "L",
                            "OID07": "5000",
                        },
                        "G62": [{"G6201": "10", "G6202": "20260228"}],
                        "LAD": [{"LAD01": "CTN", "LAD02": "50", "LAD13": "ORDER CARTONS"}],
                        "loop_L5": [
                            {
                                "L5": {"L501": "1", "L502": "FROZEN WAFFLES", "L505": "CAS"},
                                "AT8": {"AT801": "G", "AT802": "L", "AT803": "5000", "AT804": "50"},
                            }
                        ],
                    }
                ],
            }
        ],
    }


def _sample_canonical_204_dict() -> JsonDict:
    return {
        "schema_version": "1.0",
        "document_type": "load_tender",
        "transaction_type": "204",
        "standard": "x12",
        "shipment_id": "30773883",
        "carrier_scac": "TOHL",
        "purpose": "Original",
        "application_type": "Load Tender",
        "payment_method": "Prepaid (by Seller)",
        "references": [{"type": "Freight Forwarder Number", "value": "030773883"}],
        "dates": [
            {
                "event": "Must Respond By",
                "date": "2026-02-14",
                "time": "17:00",
            }
        ],
        "notes": [{"text": "Load has draught"}],
        "stops": [
            {
                "sequence": 1,
                "stop_type": "Complete Load",
                "weight": {"value": 41524, "unit": "Pounds"},
                "appointments": [
                    {
                        "event": "Scheduled Pick-Up Date",
                        "date": "2026-02-15",
                        "time": "11:00",
                        "timezone": "Local Time",
                    }
                ],
                "location": {
                    "role": "Ship From",
                    "name": "BRWY-- St. Louis",
                    "identification": {
                        "type": "Assigned by Buyer or Buyer's Agent",
                        "value": "STL",
                    },
                    "address": {
                        "lines": ["2814 S SECOND ST"],
                        "city": "ST LOUIS",
                        "state": "MO",
                        "postal_code": "63118",
                    },
                },
            }
        ],
    }


def test_x12_204_forward_mapping_projects_pure_business_vocabulary() -> None:
    registry = build_default_canonical_registry()
    outcome_res = registry.map_to_business_json(
        EdiStandard.X12,
        "204",
        _sample_bots_204_ast(),
        standard_version="004010",
    )

    assert outcome_res.is_ok
    outcome = outcome_res.unwrap()
    assert isinstance(outcome, CanonicalMappedDocument)
    assert outcome.document_type == "load_tender"
    assert outcome.schema_version == "1.0"
    assert outcome.standard == EdiStandard.X12
    assert outcome.transaction_type == "204"
    assert outcome.search_metadata == {
        "load_number": "20415391",
        "business_reference": "20415391",
        "carrier_scac": "TYLV",
    }

    payload = outcome.payload
    assert payload["shipment_id"] == "20415391"
    assert payload["carrier_scac"] == "TYLV"
    assert payload["purpose"] == "Original"
    assert payload["payment_method"] == "Prepaid (by Seller)"
    assert payload["standard_version"] == "004010"
    assert payload["dates"][0]["event"] == "Must Respond By"
    assert payload["equipment"] == [
        {
            "initial": "TRLU",
            "number": "53012",
            "equipment_type": "Trailer",
            "length": 53,
            "seal_numbers": ["SEAL-101"],
        }
    ]
    stop0 = payload["stops"][0]
    assert stop0["appointments"][0]["event"] == "Ship Not Before"
    assert stop0["pallets"] == {"quantity": 6}
    assert stop0["commodities"][0]["description"] == "CASE ITEM"
    assert stop0["commodities"][0]["packaging"] == "Cases"
    assert _collect_all_keys(payload).isdisjoint(_FORBIDDEN_EDI_KEYS)


def test_x12_204_projects_stop_orders_with_handling_units() -> None:
    registry = build_default_canonical_registry()
    mapped_res = registry.map_to_business_json(
        EdiStandard.X12,
        "204",
        _sample_bots_204_ast_with_oid_and_lad(),
        standard_version="004010",
    )
    assert mapped_res.is_ok
    mapped = mapped_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    payload = mapped.payload

    assert _collect_all_keys(payload).isdisjoint(_FORBIDDEN_EDI_KEYS)
    stop0 = payload["stops"][0]
    assert "commodities" not in stop0
    assert stop0["appointments"] == [
        {"event": "Scheduled Pick-Up Date", "date": "2026-03-01", "time": "09:00"}
    ]
    assert stop0["handling_units"] == [
        {
            "packaging": "Pallet",
            "quantity": 10,
            "weight": {"value": 12000, "unit": "Pounds"},
            "product_ids": [{"type": "SKU", "value": "SKU-001"}],
            "description": "PALLETIZED WIDGETS",
        }
    ]
    assert stop0["orders"] == [
        {
            "order_id": "ORD-1",
            "purchase_order_number": "PO-777",
            "packaging": "Carton",
            "quantity": 50,
            "weight": {"value": 5000, "unit": "Pounds"},
            "dates": [{"event": "Requested Ship Date", "date": "2026-02-28"}],
            "handling_units": [
                {"packaging": "Carton", "quantity": 50, "description": "ORDER CARTONS"}
            ],
            "commodities": [
                {
                    "line_number": "1",
                    "description": "FROZEN WAFFLES",
                    "packaging": "Cases",
                    "weight": {"value": 5000, "unit": "Pounds", "type": "Gross Weight"},
                    "quantity": 50,
                }
            ],
        }
    ]

    rebuilt = registry.to_bots_ast(payload).unwrap()
    oid_loop = rebuilt["loop_S5"][0]["loop_OID"][0]
    assert oid_loop["OID"]["OID02"] == "PO-777"
    assert oid_loop["loop_L5"][0]["L5"]["L502"] == "FROZEN WAFFLES"
    assert oid_loop["LAD"][0]["LAD13"] == "ORDER CARTONS"
    assert rebuilt["loop_S5"][0]["LAD"][0]["LAD08"] == "SKU-001"


def test_x12_204_v3040_maps_lx_items_bidirectionally() -> None:
    registry = build_default_canonical_registry()
    ast_3040: JsonDict = {
        "B2": {"B202": "SCAC", "B204": "LOAD-3040", "B206": "PP"},
        "B2A": {"B2A01": "00", "B2A02": "LT"},
        "N9": [{"N901": "BM", "N902": "BOL-3040"}],
        "K1": [{"K101": "CALL BEFORE DELIVERY"}],
        "loop_S5": [{"S5": {"S501": "1", "S502": "LD"}}],
        "loop_LX": [
            {
                "LX": {"LX01": "1"},
                "L5": [{"L501": "1", "L502": "AUTO PARTS", "L505": "CRT"}],
                "LAD": [{"LAD01": "PLT", "LAD02": "4", "LAD13": "WOOD CRATES"}],
            }
        ],
    }

    mapped = registry.map_to_business_json(
        EdiStandard.X12, "204", ast_3040, standard_version="003040"
    ).unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.payload["commodities"] == [
        {"line_number": "1", "description": "AUTO PARTS", "packaging": "Crate"}
    ]
    assert mapped.payload["handling_units"] == [
        {"packaging": "Pallet", "quantity": 4, "description": "WOOD CRATES"}
    ]

    rebuilt = registry.to_bots_ast(mapped.payload).unwrap()
    assert rebuilt["N9"] == [{"N901": "BM", "N902": "BOL-3040"}]
    assert rebuilt["K1"] == [{"K101": "CALL BEFORE DELIVERY"}]
    assert rebuilt["loop_LX"][0]["L5"][0]["L502"] == "AUTO PARTS"
    assert rebuilt["loop_LX"][0]["L5"][0]["L505"] == "CRT"
    assert rebuilt["loop_LX"][0]["LAD"][0]["LAD13"] == "WOOD CRATES"


def test_x12_204_rejects_unknown_stop_type() -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()
    payload["stops"] = [{"sequence": 1, "stop_type": "Teleportation"}]
    res = registry.to_bots_ast(payload)
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_x12_204_round_trips_004010_canonical_ast_fields() -> None:
    registry = build_default_canonical_registry()
    mapped = registry.map_to_business_json(
        EdiStandard.X12,
        "204",
        _sample_bots_204_ast(),
        standard_version="004010",
    ).unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    rebuilt = registry.to_bots_ast(mapped.payload).unwrap()
    assert rebuilt["B2"] == {"B202": "TYLV", "B204": "20415391", "B206": "PP"}
    assert rebuilt["B2A"] == {"B2A01": "00", "B2A02": "LT"}
    assert rebuilt["L11"] == [{"L1101": "MORG01", "L1102": "CUS"}]
    assert rebuilt["G62"] == [
        {"G6201": "64", "G6202": "20251021", "G6203": "EP", "G6204": "080000"}
    ]
    assert rebuilt["NTE"] == [{"NTE02": "STOP SHIPMENT"}]
    assert rebuilt["loop_N7"][0]["N7"]["N702"] == "53012"
    assert rebuilt["loop_N7"][0]["M7"] == [{"M701": "SEAL-101"}]
    assert rebuilt["loop_S5"][0]["PLD"] == {"PLD01": "6"}
    assert rebuilt["loop_S5"][0]["loop_L5"][0]["AT8"]["AT803"] == "19801.6"


def test_registry_returns_explicit_mapper_not_registered_for_unsupported_txn() -> None:
    registry = build_default_canonical_registry()
    outcome_res = registry.map_to_business_json(EdiStandard.X12, "820", {"BPS": {}})

    assert outcome_res.is_ok
    outcome = outcome_res.unwrap()
    assert isinstance(outcome, MapperNotRegistered)
    assert outcome.standard == EdiStandard.X12
    assert outcome.transaction_type == "820"


def test_canonical_validation_rejects_missing_shipment_id() -> None:
    registry = build_default_canonical_registry()
    bad_payload = _sample_canonical_204_dict()
    bad_payload.pop("shipment_id")

    res = registry.validate_business_json(bad_payload)
    assert res.is_err
    err = res.unwrap_err()
    assert err.code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
    assert "shipment_id" in err.message


def test_canonical_validation_rejects_empty_stops() -> None:
    registry = build_default_canonical_registry()
    bad_payload = _sample_canonical_204_dict()
    bad_payload["stops"] = []

    res = registry.validate_business_json(bad_payload)
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_to_bots_ast_translates_hand_crafted_canonical_204() -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(_sample_canonical_204_dict())

    assert res.is_ok
    ast = res.unwrap()
    assert ast["B2"] == {"B202": "TOHL", "B204": "30773883", "B206": "PP"}
    assert ast["B2A"] == {"B2A01": "00", "B2A02": "LT"}
    assert ast["G62"] == [{"G6201": "64", "G6202": "20260214", "G6204": "1700"}]
    loop_s5 = ast["loop_S5"]
    assert isinstance(loop_s5, list) and isinstance(loop_s5[0], dict)
    assert loop_s5[0]["S5"] == {"S501": "1", "S502": "CL", "S503": "41524", "S504": "L"}
    assert loop_s5[0]["G62"] == [
        {"G6201": "69", "G6202": "20260215", "G6204": "1100", "G6205": "LT"}
    ]


def test_format_detector_handles_single_outbound_payload() -> None:
    biz = _sample_canonical_204_dict()
    ast = _sample_bots_204_ast()

    assert detect_outbound_payload_format(biz).unwrap() == OutboundPayloadFormat.BUSINESS_JSON
    assert detect_outbound_payload_format(ast).unwrap() == OutboundPayloadFormat.EDI_JSON


def test_format_detector_handles_batch_outbound_payloads() -> None:
    biz = _sample_canonical_204_dict()

    assert (
        detect_outbound_payload_format([biz, biz]).unwrap() == OutboundPayloadFormat.BUSINESS_JSON
    )
    assert len(normalize_outbound_batch([biz, biz]).unwrap()) == 2


def test_format_detector_rejects_mixed_batch_items() -> None:
    res = detect_outbound_payload_format([_sample_canonical_204_dict(), _sample_bots_204_ast()])
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_format_detector_rejects_conflicting_explicit_format() -> None:
    res = detect_outbound_payload_format(
        _sample_bots_204_ast(),
        explicit_format=OutboundPayloadFormat.BUSINESS_JSON,
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_metadata_extractor_extracts_from_business_json() -> None:
    extractor = MetadataExtractorService()
    meta = extractor.extract_from_business_json(_sample_canonical_204_dict())
    assert meta == {
        "load_number": "30773883",
        "business_reference": "30773883",
        "carrier_scac": "TOHL",
    }


def test_metadata_extractor_extracts_ack_control_references() -> None:
    extractor = MetadataExtractorService()
    assert extractor.extract("999", {"AK1": {"AK102": "4001"}}) == {
        "group_control_number": "4001",
        "business_reference": "4001",
    }
    assert extractor.extract("CONTRL", {"UCI": {"UCI01": "9002"}}) == {
        "control_number": "9002",
        "business_reference": "9002",
    }


def test_transaction_type_resolver_resolves_canonical_doc_without_explicit_txn_type() -> None:
    payload = _sample_canonical_204_dict()
    payload.pop("transaction_type")
    resolved = TransactionTypeResolver.resolve(None, payload)
    assert resolved == "204"


def test_business_json_aggregate_clone_emits_source_format_event() -> None:
    original = BusinessJson(
        id="edi_biz_json_01",
        tenant_id="ten_01",
        trace_id="trace_01",
        direction=EdiDirection.OUTBOUND,
        doc_index=1,
        document_type="load_tender",
        schema_version="1.0",
        trading_partner_id="tp_01",
        transaction_type="204",
        standard="x12",
        status=MessageStatus.DELIVERED,
        business_metadata={"load_number": "30773883", "_idempotency_key": "secret-key"},
        payload=_sample_canonical_204_dict(),
    )

    edited_res = original.clone_with_modified_payload(
        new_id="edi_biz_json_02",
        new_trace_id="trace_02",
        parsed_payload=_sample_canonical_204_dict(),
        actor="user_01",
    )
    assert edited_res.is_ok
    edited = edited_res.unwrap()

    assert edited.parent_trace_id == "trace_01"
    assert edited.original_trace_id == "trace_01"
    assert edited.replay_count == 1
    assert edited.doc_index == 1
    assert edited.status == MessageStatus.RECEIVED
    assert edited.business_metadata == {"load_number": "30773883"}

    events = edited.pull_domain_events()
    assert len(events) == 1
    assert isinstance(events[0], TransformRequestedEvent)
    assert events[0].source_format == OutboundPayloadFormat.BUSINESS_JSON.value

    orig_trace_events = list(original.trace_events)
    original.clear_trace_events()
    assert len(orig_trace_events) == 1
    assert orig_trace_events[0].event_type == EdiTraceEventType.REPLAY_REQUESTED.value
    assert orig_trace_events[0].metadata == {
        "checkpoint": "TRANSFORM",
        "mode": "MODIFIED",
        "new_trace_id": "trace_02",
    }

    edited_trace_events = list(edited.trace_events)
    assert len(edited_trace_events) == 1
    assert edited_trace_events[0].event_type == EdiTraceEventType.RECEIVED.value
    assert edited_trace_events[0].metadata.get("replay_mode") == "MODIFIED"


def test_canonical_204_rejects_mismatched_transaction_type() -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()
    payload["transaction_type"] = "850"
    res = registry.validate_business_json(payload)
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_canonical_204_rejects_unsupported_schema_version() -> None:
    registry = build_default_canonical_registry()
    payload_bad_ver = _sample_canonical_204_dict()
    payload_bad_ver["schema_version"] = "9.9"
    ver_res = registry.validate_business_json(payload_bad_ver)
    assert ver_res.is_err
    assert ver_res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_canonical_204_rejects_non_numeric_totals_weight() -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()
    payload["totals"] = {"weight": "not-a-number"}
    res = registry.validate_business_json(payload)
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_canonical_204_rejects_nan_stop_weight() -> None:
    registry = build_default_canonical_registry()
    nan_payload = _sample_canonical_204_dict()
    nan_stops = nan_payload["stops"]
    assert isinstance(nan_stops, list) and isinstance(nan_stops[0], dict)
    nan_stops[0]["weight"] = {
        "value": float("nan"),
        "unit": "Pounds",
    }
    nan_res = registry.validate_business_json(nan_payload)
    assert nan_res.is_err
    assert nan_res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_canonical_204_resolves_stop_type_labels_to_x12_codes() -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()
    stops = payload["stops"]
    assert isinstance(stops, list) and isinstance(stops[0], dict)
    stops[0]["stop_type"] = "Load"

    ast = registry.to_bots_ast(payload).unwrap()
    assert ast["loop_S5"][0]["S5"]["S502"] == "LD"

    re_validated = registry.validate_business_json(payload).unwrap()
    assert re_validated.payload["stops"][0]["stop_type"] == "Load"


def test_canonical_204_allows_omitted_standard_field() -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()
    payload.pop("standard")

    res = registry.validate_business_json(payload)
    assert res.is_ok
    assert res.unwrap().standard == EdiStandard.X12


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    [
        ("dates", ["not-a-dict"]),
        ("parties", [{"role": "Bill-To Party", "address": "bad-address"}]),
        ("parties", [{"role": "Bill-To Party", "contacts": "bad-contacts"}]),
        ("parties", [{"role": "Bill-To Party", "identification": "bad-loc"}]),
        ("stops", [{"sequence": 1, "stop_type": "Load", "orders": ["bad-order"]}]),
        ("stops", [{"sequence": 1, "stop_type": "Load", "pallets": {"quantity": "many"}}]),
    ],
)
def test_canonical_204_rejects_malformed_nested_envelope_structures(
    field_name: str,
    bad_value: object,
) -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()
    payload[field_name] = bad_value

    res = registry.validate_business_json(payload)
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_business_json_clone_with_modified_payload_rejects_inbound() -> None:
    inbound = BusinessJson(
        id="edi_biz_in_1",
        tenant_id="ten_01",
        trace_id="trace_in_01",
        direction=EdiDirection.INBOUND,
        doc_index=0,
        document_type="load_tender",
        schema_version="1.0",
        status=MessageStatus.DELIVERED,
        payload=_sample_canonical_204_dict(),
    )
    res = inbound.clone_with_modified_payload(
        new_id="edi_biz_in_2",
        new_trace_id="trace_in_02",
        parsed_payload=_sample_canonical_204_dict(),
        actor="user_01",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.INVALID_PAYLOAD


def test_to_bots_ast_uses_explicit_standard_version_fallback_when_omitted_in_payload() -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()
    assert "standard_version" not in payload

    res = registry.to_bots_ast(payload, standard_version="003040")
    assert res.is_ok
    ast = res.unwrap()
    assert "N9" in ast
    assert "K1" in ast


def test_to_bots_ast_rejects_unsupported_standard_version() -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()

    res = registry.to_bots_ast(payload, standard_version="009999")
    assert res.is_err
    err = res.unwrap_err()
    assert err.code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
    assert err.details["field_path"] == "standard_version"


@pytest.mark.parametrize(
    ("field_name", "bad_value"),
    [
        ("standard", ""),
        ("transaction_type", ""),
        ("standard_version", ""),
    ],
)
def test_canonical_envelope_rejects_empty_metadata_strings(
    field_name: str,
    bad_value: str,
) -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()
    payload[field_name] = bad_value

    res = registry.validate_business_json(payload)
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_totals_weight_rejects_missing_unit() -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()
    payload["totals"] = {"weight": {"value": 12000}}

    res = registry.validate_business_json(payload)
    assert res.is_err
    err = res.unwrap_err()
    assert err.code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
    assert err.details["field_path"] == "totals.weight.unit"


def test_totals_weight_rejects_legacy_scalar_number() -> None:
    registry = build_default_canonical_registry()
    payload = _sample_canonical_204_dict()
    payload["totals"] = {"weight": 12000}

    res = registry.validate_business_json(payload)
    assert res.is_err
    err = res.unwrap_err()
    assert err.code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
    assert err.details["field_path"] == "totals.weight"
