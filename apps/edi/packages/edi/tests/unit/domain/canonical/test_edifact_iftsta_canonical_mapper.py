"""Pure domain unit tests for EDIFACT IFTSTA (ShipmentStatus) canonical mapper."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset({"extensions", "STS_extra", "status_code", "reason_code"})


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


def _sample_bots_iftsta_d01b_ast() -> JsonDict:
    return {
        "BGM": {"C002.1001": "77", "C106.1004": "IFT-2026-01", "1225": "9"},
        "DTM": [{"C507.2005": "137", "C507.2380": "20261214", "C507.2379": "102"}],
        "loop_NAD": [
            {"NAD": {"3035": "CZ", "C082.3039": "SHIPPER01", "C080.3036#1": "Global Freight"}},
        ],
        "loop_CNI": [
            {
                "CNI": {"1490": "1", "C503.1004": "CONS-8881"},
                "loop_STS": [
                    {
                        "STS": {
                            "C601.9015": "1",
                            "C555.4405": "21",
                            "C555.4404": "Arrived",
                            "C556#1.9013": "12",
                        },
                        "DTM": [
                            {"C507.2005": "334", "C507.2380": "202612141430", "C507.2379": "203"}
                        ],
                        "RFF": [{"C506.1153": "BM", "C506.1154": "BOL-555"}],
                        "LOC": {"3227": "7", "C517.3225": "USMEM", "C517.3224": "Memphis Hub"},
                        "FTX": [{"4451": "AAI", "C108.4440#1": "Cleared customs"}],
                        "loop_TDT": [
                            {
                                "TDT": {
                                    "8051": "20",
                                    "8028": "VOY-42",
                                    "C220.8067": "1",
                                    "C040.3127": "MAEU",
                                    "C222.8212": "MV HORIZON",
                                }
                            }
                        ],
                        "loop_EQD": [
                            {"EQD": {"8053": "CN", "C237.8260": "MSKU9012345", "C224.8155": "42G1"}}
                        ],
                    }
                ],
            }
        ],
    }


def test_edifact_iftsta_d01b_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.EDIFACT,
        "IFTSTA",
        _sample_bots_iftsta_d01b_ast(),
        standard_version="D01B",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "shipment_status"
    assert mapped.transaction_type == "IFTSTA"
    assert mapped.standard == EdiStandard.EDIFACT
    assert mapped.payload["shipment_id"] == "CONS-8881"
    assert mapped.payload["events"][0]["city"] == "Memphis Hub"
    assert mapped.payload["events"][0]["date"] == "2026-12-14"
    assert mapped.payload["events"][0]["time"] == "14:30"
    assert (_collect_keys(mapped.payload) & _FORBIDDEN_KEYS) == set()


def test_edifact_iftsta_d01b_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.EDIFACT,
        "IFTSTA",
        _sample_bots_iftsta_d01b_ast(),
        standard_version="D01B",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["BGM"]["C106.1004"] == "IFT-2026-01"
    assert rebuilt["loop_CNI"][0]["CNI"]["C503.1004"] == "CONS-8881"
    assert rebuilt["loop_CNI"][0]["loop_STS"][0]["STS"]["C555.4405"] == "21"


def test_edifact_iftsta_d96a_encodes_d96a_element_tags() -> None:
    registry = build_default_canonical_registry()
    d96a_ast: JsonDict = {
        "BGM": {"C002.1001": "77", "1004": "IFT-96A-1", "1225": "9"},
        "loop_CNI": [
            {
                "CNI": {"1490": "1", "C503.1004": "CONS-96A"},
                "STS": {"C601.9015": "1", "C555.9011": "21", "C555.9010": "Arrived"},
            }
        ],
    }
    fwd_res = registry.map_to_business_json(
        EdiStandard.EDIFACT,
        "IFTSTA",
        d96a_ast,
        standard_version="D96A",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    rebuilt_res = registry.to_bots_ast(mapped.payload, standard_version="D96A")
    assert rebuilt_res.is_ok
    rebuilt = rebuilt_res.unwrap()
    assert rebuilt["BGM"]["1004"] == "IFT-96A-1"
    assert rebuilt["loop_CNI"][0]["loop_STS"][0]["STS"]["C555.9011"] == "21"


@pytest.mark.parametrize("bad_version", ["", "D99Z", "UNKNOWN"])
def test_edifact_iftsta_rejects_unsupported_standard_version(bad_version: str) -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "shipment_status",
            "transaction_type": "IFTSTA",
            "standard": "edifact",
            "shipment_id": "CONS-1",
            "events": [{"status": "Arrived"}],
        },
        standard_version=bad_version,
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_edifact_iftsta_rejects_unknown_status_event() -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "shipment_status",
            "transaction_type": "IFTSTA",
            "standard": "edifact",
            "shipment_id": "CONS-BAD-STATUS",
            "events": [{"status": "BeamUp"}],
        },
        standard_version="D01B",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_edifact_iftsta_rejects_unknown_status_reason() -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "shipment_status",
            "transaction_type": "IFTSTA",
            "standard": "edifact",
            "shipment_id": "CONS-BAD-REASON",
            "events": [{"status": "Arrived", "reason": "Aliens"}],
        },
        standard_version="D01B",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
