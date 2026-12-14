"""Pure domain unit tests for X12 315 (OceanShipmentStatus315) canonical mapper."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset({"extensions", "B4_extra", "status_code_raw"})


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


def _sample_bots_315_ast() -> JsonDict:
    return {
        "B4": {
            "B403": "VD",
            "B404": "20261214",
            "B405": "1400",
            "B406": "USLAX",
            "B407": "MSKU",
            "B408": "9012345",
            "B409": "L",
            "B411": "Los Angeles",
        },
        "N9": [{"N901": "BM", "N902": "MAEU123456"}, {"N901": "BN", "N902": "BKG-77"}],
        "Q2": {"Q201": "9321483", "Q209": "422E", "Q211": "MAEU", "Q213": "MAERSK DENVER"},
        "loop_R4": [
            {
                "R4": {
                    "R401": "D",
                    "R402": "UN",
                    "R403": "USLAX",
                    "R404": "Los Angeles",
                    "R405": "US",
                },
                "DTM": [{"DTM01": "140", "DTM02": "20261214"}],
            }
        ],
    }


def test_x12_315_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "315", _sample_bots_315_ast(), standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "ocean_shipment_status"
    assert mapped.transaction_type == "315"
    assert mapped.payload["status"] == "Vessel Departed"
    assert mapped.payload["equipment_number"] == "9012345"
    assert mapped.payload["equipment_status"] == "Loaded"
    assert mapped.payload["vessel"]["vessel_name"] == "MAERSK DENVER"
    assert mapped.payload["ports"][0]["port_function"] == "Port of Discharge"
    assert (_collect_keys(mapped.payload) & _FORBIDDEN_KEYS) == set()


def test_x12_315_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "315", _sample_bots_315_ast(), standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["B4"]["B403"] == "VD"
    assert rebuilt["B4"]["B408"] == "9012345"
    assert rebuilt["B4"]["B409"] == "L"
    assert rebuilt["Q2"]["Q211"] == "MAEU"
    assert rebuilt["Q2"]["Q213"] == "MAERSK DENVER"
    assert rebuilt["loop_R4"][0]["R4"]["R401"] == "D"
    assert rebuilt["loop_R4"][0]["R4"]["R403"] == "USLAX"


@pytest.mark.parametrize("bad_port_fn", ["", "BOGUS_PORT"])
def test_x12_315_rejects_invalid_port_function(bad_port_fn: str) -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "ocean_shipment_status",
            "status": "Vessel Departed",
            "ports": [{"port_function": bad_port_fn, "port_code": "CNSHA"}],
        },
        standard_version="004010",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
