"""Pure domain unit tests for X12 940 (WarehouseShippingOrder940) canonical mapper."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset({"extensions", "W05_extra", "action_code"})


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


def _sample_bots_940_ast() -> JsonDict:
    return {
        "W05": {"W0501": "N", "W0502": "ORD-940-10", "W0503": "PO-940-7"},
        "loop_N1": [
            {"N1": {"N101": "ST", "N102": "Retail DC"}, "N4": {"N401": "AUSTIN", "N402": "TX"}}
        ],
        "N9": [{"N901": "BM", "N902": "BOL-940"}],
        "G62": [{"G6201": "10", "G6202": "20261215"}],
        "W66": {"W6601": "PP", "W6602": "M", "W6610": "TOHL"},
        "loop_LX": [
            {
                "LX": {"LX01": "1"},
                "MAN": [{"MAN01": "GM", "MAN02": "SSCC-940-1"}],
                "loop_W01": [
                    {
                        "W01": {
                            "W0101": "25",
                            "W0102": "CA",
                            "W0103": "012345678905",
                            "W0104": "VN",
                            "W0105": "SKU-940",
                        },
                        "G69": [{"G6901": "ORGANIC APPLES"}],
                        "N9": [{"N901": "LT", "N902": "LOT-A1"}],
                    }
                ],
            }
        ],
        "W76": {"W7601": "25", "W7602": "500", "W7603": "LB"},
    }


def test_x12_940_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "940", _sample_bots_940_ast(), standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "warehouse_shipping_order"
    assert mapped.transaction_type == "940"
    assert mapped.search_metadata == {
        "depositor_order_number": "ORD-940-10",
        "business_reference": "ORD-940-10",
        "po_number": "PO-940-7",
    }
    assert mapped.payload["action"] == "Original Order"
    assert mapped.payload["line_items"][0]["quantity_ordered"] == 25
    assert (_collect_keys(mapped.payload) & _FORBIDDEN_KEYS) == set()


def test_x12_940_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "940", _sample_bots_940_ast(), standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["W05"]["W0501"] == "N"
    assert rebuilt["W05"]["W0502"] == "ORD-940-10"
    assert rebuilt["loop_LX"][0]["loop_W01"][0]["W01"]["W0105"] == "SKU-940"


@pytest.mark.parametrize("bad_action", ["", "INVALID_ACTION"])
def test_x12_940_rejects_invalid_action(bad_action: str) -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "warehouse_shipping_order",
            "action": bad_action,
            "depositor_order_number": "ORD-1",
        }
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
