"""Pure domain unit tests for X12 945 (WarehouseShippingAdvice945) canonical mapper."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset({"extensions", "W06_extra", "action_code"})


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


def _sample_bots_945_ast() -> JsonDict:
    return {
        "W06": {
            "W0601": "F",
            "W0602": "ORD-940-10",
            "W0603": "20261216",
            "W0604": "SHIP-945-1",
            "W0606": "PO-940-7",
        },
        "loop_N1": [{"N1": {"N101": "WH", "N102": "Austin 3PL"}}],
        "W27": {"W2701": "M", "W2702": "TOHL", "W2704": "PP", "W2706": "TRLU", "W2707": "53012"},
        "loop_LX": [
            {
                "LX": {"LX01": "1"},
                "loop_W12": [
                    {
                        "W12": {
                            "W1201": "CC",
                            "W1202": "25",
                            "W1203": "25",
                            "W1204": "0",
                            "W1205": "CA",
                            "W1207": "VN",
                            "W1208": "SKU-940",
                            "W1209": "LOT-A1",
                        },
                        "G69": [{"G6901": "ORGANIC APPLES"}],
                    }
                ],
            }
        ],
        "W03": {"W0301": "25", "W0302": "500", "W0303": "LB"},
    }


def test_x12_945_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "945", _sample_bots_945_ast(), standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "warehouse_shipping_advice"
    assert mapped.transaction_type == "945"
    assert mapped.search_metadata["depositor_order_number"] == "ORD-940-10"
    assert mapped.payload["reporting_code"] == "Confirmation Complete"
    assert mapped.payload["line_items"][0]["quantity_shipped"] == 25
    assert (_collect_keys(mapped.payload) & _FORBIDDEN_KEYS) == set()


def test_x12_945_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "945", _sample_bots_945_ast(), standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["W06"]["W0602"] == "ORD-940-10"
    assert rebuilt["W06"]["W0604"] == "SHIP-945-1"
    assert rebuilt["loop_LX"][0]["loop_W12"][0]["W12"]["W1203"] == "25"


@pytest.mark.parametrize("bad_code", ["", "UNKNOWN"])
def test_x12_945_rejects_invalid_reporting_code(bad_code: str) -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "warehouse_shipping_advice",
            "reporting_code": bad_code,
            "depositor_order_number": "ORD-1",
        }
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
