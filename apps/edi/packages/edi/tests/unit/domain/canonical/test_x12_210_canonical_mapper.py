"""Pure domain unit & round-trip tests for FreightInvoice210 (X12 210)."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import (
    CanonicalMappedDocument,
    build_default_canonical_registry,
)
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset(
    {
        "extensions",
        "B3_extra",
        "L1_extra",
        "L3_extra",
        "rate_code",
        "charge_code",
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


def _sample_bots_210_ast() -> JsonDict:
    return {
        "B3": {
            "B301": "B",
            "B302": "INV-210-8841",
            "B303": "LOAD-30773883",
            "B304": "PP",
            "B306": "20261214",
            "B307": "1425.50",
            "B311": "TOHL",
        },
        "C3": {"C301": "USD"},
        "ITD": {"ITD01": "01", "ITD07": "30", "ITD12": "Net 30 Days"},
        "N9": [{"N901": "BM", "N902": "BOL-9901"}],
        "G62": [{"G6201": "11", "G6202": "20261212"}],
        "R3": [{"R301": "TOHL", "R302": "S", "R303": "CHICAGO", "R304": "M"}],
        "loop_N1": [
            {
                "N1": {"N101": "BT", "N102": "Acme Corp"},
                "N4": {"N401": "CHICAGO", "N402": "IL", "N403": "60601", "N404": "US"},
            }
        ],
        "loop_LX": [
            {
                "LX": {"LX01": "1"},
                "L5": [{"L501": "1", "L502": "Linehaul Freight", "L503": "5001"}],
                "L0": [
                    {
                        "L001": "1",
                        "L004": "41524",
                        "L005": "G",
                        "L008": "24",
                        "L009": "PLT",
                        "L011": "L",
                    }
                ],
                "L1": [
                    {
                        "L101": "1",
                        "L102": "1300.00",
                        "L103": "FR",
                        "L104": "1300.00",
                        "L108": "LIN",
                        "L112": "Base Linehaul",
                    },
                    {
                        "L101": "2",
                        "L102": "125.50",
                        "L103": "FR",
                        "L104": "125.50",
                        "L108": "FUE",
                        "L112": "Fuel Surcharge",
                    },
                ],
                "L7": [{"L701": "1", "L707": "70"}],
            }
        ],
        "L3": {"L301": "41524", "L302": "G", "L305": "1425.50", "L311": "24", "L312": "L"},
    }


def test_x12_210_projects_business_json_preserving_money_decimals() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12,
        "210",
        _sample_bots_210_ast(),
        standard_version="004010",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "freight_invoice"
    assert mapped.transaction_type == "210"
    assert mapped.standard == EdiStandard.X12
    assert mapped.search_metadata == {
        "invoice_number": "INV-210-8841",
        "business_reference": "INV-210-8841",
        "load_number": "LOAD-30773883",
        "carrier_scac": "TOHL",
    }

    payload = mapped.payload
    assert payload["invoice_number"] == "INV-210-8841"
    assert payload["net_amount_due"] == {"amount": "1425.50", "currency": "USD"}
    assert payload["currency"] == "USD"
    assert payload["line_items"][0]["charges"][0]["amount"] == {
        "amount": "1300.00",
        "currency": "USD",
    }
    assert payload["line_items"][0]["charges"][1]["charge_type"] == "Fuel Surcharge"
    assert payload["totals"]["total_charge"] == {"amount": "1425.50", "currency": "USD"}
    assert (_collect_keys(payload) & _FORBIDDEN_KEYS) == set()


def test_x12_210_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12,
        "210",
        _sample_bots_210_ast(),
        standard_version="004010",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["B3"]["B302"] == "INV-210-8841"
    assert rebuilt["B3"]["B307"] == "1425.50"
    assert rebuilt["C3"] == {"C301": "USD"}
    assert rebuilt["loop_LX"][0]["L1"][0]["L104"] == "1300.00"
    assert rebuilt["loop_LX"][0]["L1"][1]["L108"] == "FUE"
    assert rebuilt["L3"]["L305"] == "1425.50"


def test_x12_210_rejects_missing_invoice_number() -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "freight_invoice",
            "net_amount_due": {"amount": "100.00", "currency": "USD"},
            "line_items": [{"line_number": 1}],
        }
    )
    assert res.is_err
    err = res.unwrap_err()
    assert err.code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
    assert err.details["field_path"] == "invoice_number"


@pytest.mark.parametrize("bad_ver", ["", "009999"])
def test_x12_210_rejects_unsupported_standard_version(bad_ver: str) -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "freight_invoice",
            "standard": "x12",
            "transaction_type": "210",
            "invoice_number": "INV-1",
            "net_amount_due": {"amount": "100.00"},
            "line_items": [{"line_number": 1}],
        },
        standard_version=bad_ver,
    )
    assert res.is_err
    assert res.unwrap_err().details.get("field_path") == "standard_version"
