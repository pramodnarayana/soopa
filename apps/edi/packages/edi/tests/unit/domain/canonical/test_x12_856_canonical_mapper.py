"""Pure domain unit tests for X12 856 (AdvanceShipNotice) canonical mapper."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset({"extensions", "BSN_extra", "HL_extra", "level_code"})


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


def _sample_bots_856_ast() -> JsonDict:
    return {
        "BSN": {
            "BSN01": "00",
            "BSN02": "ASN-856-1001",
            "BSN03": "20261214",
            "BSN04": "0830",
            "BSN05": "0001",
        },
        "loop_HL": [
            {
                "HL": {"HL01": "1", "HL03": "S"},
                "TD1": [
                    {"TD101": "PLT", "TD102": "4", "TD106": "G", "TD107": "12000", "TD108": "LB"}
                ],
                "TD5": [{"TD502": "2", "TD503": "TOHL", "TD504": "M"}],
                "REF": [{"REF01": "BM", "REF02": "BOL-500"}],
                "DTM": [{"DTM01": "011", "DTM02": "20261214"}],
                "loop_N1": [
                    {
                        "N1": {"N101": "ST", "N102": "Target DC"},
                        "N4": {"N401": "CHICAGO", "N402": "IL", "N403": "60601", "N404": "US"},
                    }
                ],
            },
            {
                "HL": {"HL01": "2", "HL02": "1", "HL03": "O"},
                "PRF": {"PRF01": "PO-99001", "PRF04": "20261210"},
            },
            {
                "HL": {"HL01": "3", "HL02": "2", "HL03": "P"},
                "MAN": [{"MAN01": "GM", "MAN02": "00007340921000000123"}],
            },
            {
                "HL": {"HL01": "4", "HL02": "3", "HL03": "I"},
                "LIN": {
                    "LIN01": "1",
                    "LIN02": "UP",
                    "LIN03": "012345678905",
                    "LIN04": "VN",
                    "LIN05": "SKU-77",
                },
                "SN1": {"SN102": "48", "SN103": "CA"},
                "PID": [{"PID01": "F", "PID05": "FROZEN WAFFLES"}],
            },
        ],
        "CTT": {"CTT01": "4"},
    }


def test_x12_856_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "856", _sample_bots_856_ast(), standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "advance_ship_notice"
    assert mapped.transaction_type == "856"
    assert mapped.search_metadata == {
        "asn_id": "ASN-856-1001",
        "business_reference": "ASN-856-1001",
        "po_number": "PO-99001",
    }

    payload = mapped.payload
    assert payload["asn_id"] == "ASN-856-1001"
    assert len(payload["hierarchy_nodes"]) == 4
    assert payload["hierarchy_nodes"][0]["level"] == "Shipment"
    assert payload["hierarchy_nodes"][1]["purchase_order_number"] == "PO-99001"
    assert payload["hierarchy_nodes"][2]["marks"] == ["00007340921000000123"]
    assert payload["hierarchy_nodes"][3]["quantity_shipped"] == 48
    assert (_collect_keys(payload) & _FORBIDDEN_KEYS) == set()


def test_x12_856_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "856", _sample_bots_856_ast(), standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["BSN"]["BSN02"] == "ASN-856-1001"
    assert len(rebuilt["loop_HL"]) == 4
    assert rebuilt["loop_HL"][1]["PRF"]["PRF01"] == "PO-99001"
    assert rebuilt["loop_HL"][2]["MAN"][0]["MAN02"] == "00007340921000000123"
    assert rebuilt["loop_HL"][3]["LIN"]["LIN03"] == "012345678905"
    assert rebuilt["loop_HL"][3]["SN1"]["SN102"] == "48"


def test_x12_856_rejects_missing_asn_id() -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "advance_ship_notice",
            "standard": "x12",
            "hierarchy_nodes": [{"id": "1", "level": "Shipment"}],
        }
    )
    assert res.is_err
    err = res.unwrap_err()
    assert err.code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
    assert err.details["field_path"] == "asn_id"


@pytest.mark.parametrize("bad_level", ["", "GALAXY"])
def test_x12_856_rejects_invalid_hierarchy_level(bad_level: str) -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "advance_ship_notice",
            "standard": "x12",
            "asn_id": "ASN-1",
            "hierarchy_nodes": [{"id": "1", "level": bad_level}],
        }
    )
    assert res.is_err
