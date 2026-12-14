"""Pure domain unit & round-trip tests for X12 990 (LoadTenderResponse990) & shared VOs."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import (
    CanonicalMappedDocument,
    build_default_canonical_registry,
)
from edi.domain.canonical.envelope import (
    EquipmentRef,
    MoneyAmount,
    opt_loop_or_segment_list,
)
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_WIRE_KEYS = frozenset(
    {
        "extensions",
        "B1_extra",
        "V9_extra",
        "L9_extra",
        "action_code",
        "decline_reason_code",
    }
)


def _collect_keys(node: JsonValue) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        for k, v in node.items():
            found.add(k)
            found.update(_collect_keys(v))
    elif isinstance(node, list):
        for item in node:
            found.update(_collect_keys(item))
    return found


def _sample_bots_990_ast() -> JsonDict:
    return {
        "B1": {
            "B101": "TOHL",
            "B102": "30773883",
            "B103": "20261214",
            "B104": "A",
        },
        "N9": {"N901": "CN", "N902": "PRO-99102", "N903": "Carrier Pro"},
        "G62": [
            {"G6201": "69", "G6202": "20261215", "G6204": "0800", "G6205": "LT"},
        ],
        "N7": {"N701": "TRLU", "N702": "53012", "N711": "TL", "N715": "53"},
        "L9": [{"L901": "FUE", "L902": "125.50"}],
        "V9": [
            {
                "V901": "NA",
                "V902": "Normal Appointment",
                "V903": "20261215",
                "V904": "0800",
            }
        ],
        "K1": [{"K101": "Driver assigned"}],
        "loop_S5": [
            {
                "S5": {"S501": "1", "S502": "LD"},
                "N9": [{"N901": "BM", "N902": "BOL-100"}],
                "G62": [{"G6201": "69", "G6202": "20261215", "G6204": "0800"}],
                "K1": [{"K101": "Confirmed dock 4"}],
            }
        ],
    }


def test_x12_990_forward_mapping_projects_pure_business_vocabulary() -> None:
    registry = build_default_canonical_registry()
    outcome_res = registry.map_to_business_json(
        EdiStandard.X12,
        "990",
        _sample_bots_990_ast(),
        standard_version="004010",
    )

    assert outcome_res.is_ok
    outcome = outcome_res.unwrap()
    assert isinstance(outcome, CanonicalMappedDocument)
    assert outcome.document_type == "load_tender_response"
    assert outcome.transaction_type == "990"
    assert outcome.standard == EdiStandard.X12
    assert outcome.search_metadata == {
        "load_number": "30773883",
        "business_reference": "30773883",
        "carrier_scac": "TOHL",
        "tender_decision": "A",
    }

    payload = outcome.payload
    assert payload["shipment_id"] == "30773883"
    assert payload["carrier_scac"] == "TOHL"
    assert payload["action"] == "Accept"
    assert payload["response_date"] == "2026-12-14"
    assert payload["equipment"] == {
        "initial": "TRLU",
        "number": "53012",
        "equipment_type": "Trailer",
        "length": 53,
    }
    assert isinstance(payload["stop_responses"], list)
    assert len(payload["stop_responses"]) == 1
    assert (_collect_keys(payload) & _FORBIDDEN_WIRE_KEYS) == set()


def test_x12_990_round_trips_004010_canonical_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12,
        "990",
        _sample_bots_990_ast(),
        standard_version="004010",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt_ast = ast_res.unwrap()

    assert rebuilt_ast["B1"] == {
        "B101": "TOHL",
        "B102": "30773883",
        "B103": "20261214",
        "B104": "A",
    }
    assert rebuilt_ast["N9"] == {"N901": "CN", "N902": "PRO-99102", "N903": "Carrier Pro"}
    assert rebuilt_ast["N7"]["N702"] == "53012"
    assert rebuilt_ast["L9"] == [{"L901": "FUE", "L902": "125.50"}]
    assert rebuilt_ast["loop_S5"][0]["S5"] == {"S501": "1", "S502": "LD"}


def test_x12_990_maps_leaf_s5_segments_without_children() -> None:
    registry = build_default_canonical_registry()
    ast_with_bare_s5: JsonDict = {
        "B1": {"B101": "TOHL", "B102": "30773883", "B104": "D"},
        "S5": [{"S501": "1", "S502": "CL"}],
    }
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12,
        "990",
        ast_with_bare_s5,
        standard_version="004010",
    )
    assert fwd_res.is_ok
    doc = fwd_res.unwrap()
    assert isinstance(doc, CanonicalMappedDocument)
    assert doc.payload["action"] == "Decline"
    assert doc.payload["stop_responses"] == [{"sequence": 1, "stop_type": "Complete Load"}]


def test_x12_990_validation_rejects_missing_shipment_id() -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "load_tender_response",
            "carrier_scac": "TOHL",
            "action": "Accept",
        }
    )
    assert res.is_err
    assert res.unwrap_err().details["field_path"] == "shipment_id"


def test_money_amount_preserves_decimal_strings_without_rescaling() -> None:
    res = MoneyAmount.from_dict(
        {"amount": "1425.50", "currency": "USD"},
        document_type="freight_invoice",
        field_path="net_amount_due",
    )
    assert res.is_ok
    money = res.unwrap()
    assert money.amount == "1425.50"
    assert money.currency == "USD"
    assert money.to_dict() == {"amount": "1425.50", "currency": "USD"}


def test_money_amount_rejects_nan_values() -> None:
    res = MoneyAmount.from_dict(
        {"amount": "NaN"},
        document_type="freight_invoice",
        field_path="net_amount_due",
    )
    assert res.is_err
    assert res.unwrap_err().details["field_path"] == "net_amount_due.amount"


def test_equipment_ref_parses_valid_equipment_payload() -> None:
    res = EquipmentRef.from_dict(
        {
            "initial": "TRLU",
            "number": "53012",
            "equipment_type": "Trailer",
            "length": 53,
            "seal_numbers": ["S-1", "S-2"],
        },
        document_type="load_tender",
        field_path="equipment[0]",
    )
    assert res.is_ok
    eq = res.unwrap()
    assert eq.number == "53012"
    assert eq.seal_numbers == ("S-1", "S-2")


def test_opt_loop_or_segment_list_normalizes_nested_loop_containers() -> None:
    container: JsonDict = {
        "loop_AT7": [{"AT7": {"AT701": "X3"}, "MS1": {"MS101": "DALLAS"}}],
        "AT7": {"AT701": "AF"},
    }
    items = opt_loop_or_segment_list(container, "AT7")
    assert items == [
        {"AT7": {"AT701": "X3"}, "MS1": {"MS101": "DALLAS"}},
        {"AT7": {"AT701": "AF"}},
    ]


@pytest.mark.parametrize("bad_action", ["", "UNKNOWN_ACTION"])
def test_x12_990_rejects_invalid_action(bad_action: str) -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "load_tender_response",
            "carrier_scac": "TOHL",
            "shipment_id": "30773883",
            "action": bad_action,
        }
    )
    assert res.is_err


def test_x12_990_rejects_unknown_charge_type() -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "load_tender_response",
            "transaction_type": "990",
            "standard": "x12",
            "carrier_scac": "TOHL",
            "shipment_id": "30773883",
            "action": "Accept",
            "charges": [{"charge_type": "MagicFee", "amount": {"amount": "15.00"}}],
        }
    )
    assert res.is_err


def test_x12_990_rejects_unknown_decline_reason() -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "load_tender_response",
            "transaction_type": "990",
            "standard": "x12",
            "carrier_scac": "TOHL",
            "shipment_id": "30773883",
            "action": "Decline",
            "events": [{"reason": "Telepathy"}],
        }
    )
    assert res.is_err
