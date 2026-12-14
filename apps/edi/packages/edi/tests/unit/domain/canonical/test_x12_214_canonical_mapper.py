"""Pure domain unit tests for X12 214 (ShipmentStatus) canonical mapper."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset(
    {
        "extensions",
        "B10_extra",
        "AT7_extra",
        "status_code",
        "reason_code",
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


def _sample_bots_214_ast() -> JsonDict:
    return {
        "B10": {"B1001": "REF-214-99", "B1002": "LOAD-21401", "B1003": "TOHL"},
        "L11": [{"L1101": "BM-100", "L1102": "BM"}],
        "K1": [{"K101": "On schedule"}],
        "loop_N1": [
            {
                "N1": {"N101": "SH", "N102": "ACME DC"},
                "N4": {"N401": "DALLAS", "N402": "TX", "N403": "75201", "N404": "US"},
            }
        ],
        "MS3": [{"MS301": "TOHL", "MS302": "1", "MS303": "DALLAS", "MS304": "M", "MS305": "TX"}],
        "loop_LX": [
            {
                "LX": {"LX01": "1"},
                "loop_AT7": [
                    {
                        "AT7": {
                            "AT701": "X3",
                            "AT702": "NS",
                            "AT705": "20261214",
                            "AT706": "0930",
                            "AT707": "CT",
                        },
                        "MS1": {"MS101": "MEMPHIS", "MS102": "TN", "MS103": "US"},
                        "MS2": {"MS201": "TOHL", "MS202": "53012", "MS203": "TL"},
                    }
                ],
                "Q7": [{"Q701": "D", "Q702": "CAS", "Q703": "2"}],
                "AT8": {"AT801": "G", "AT802": "L", "AT803": "18500", "AT804": "24"},
                "loop_PRF": [{"PRF": {"PRF01": "PO-9001"}}],
            }
        ],
    }


def test_x12_214_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12,
        "214",
        _sample_bots_214_ast(),
        standard_version="004010",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "shipment_status"
    assert mapped.transaction_type == "214"
    assert mapped.standard == EdiStandard.X12
    assert mapped.search_metadata == {
        "load_number": "LOAD-21401",
        "business_reference": "LOAD-21401",
        "carrier_scac": "TOHL",
    }

    payload = mapped.payload
    assert payload["shipment_id"] == "LOAD-21401"
    assert payload["carrier_scac"] == "TOHL"
    assert isinstance(payload["events"], list)
    assert len(payload["events"]) == 1
    assert payload["events"][0]["status"] == "Arrived at Pick-up Location"
    assert payload["events"][0]["city"] == "MEMPHIS"
    assert payload["events"][0]["equipment"]["number"] == "53012"
    assert (_collect_keys(payload) & _FORBIDDEN_KEYS) == set()


def test_x12_214_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12,
        "214",
        _sample_bots_214_ast(),
        standard_version="004010",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["B10"] == {"B1001": "REF-214-99", "B1002": "LOAD-21401", "B1003": "TOHL"}
    assert rebuilt["loop_LX"][0]["loop_AT7"][0]["AT7"]["AT701"] == "X3"
    assert rebuilt["loop_LX"][0]["loop_AT7"][0]["MS1"]["MS101"] == "MEMPHIS"
    assert rebuilt["loop_LX"][0]["loop_AT7"][0]["MS2"]["MS202"] == "53012"


def test_x12_214_supports_leaf_at7_without_children() -> None:
    registry = build_default_canonical_registry()
    leaf_ast: JsonDict = {
        "B10": {"B1001": "REF-1", "B1002": "LOAD-1", "B1003": "SCAC"},
        "loop_LX": [
            {
                "LX": {"LX01": "1"},
                "AT7": {"AT701": "AF", "AT702": "NS", "AT705": "20261214", "AT706": "1015"},
            }
        ],
    }
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "214", leaf_ast, standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.payload["events"][0]["status"] == "Carrier Departed Pick-up Location"


@pytest.mark.parametrize("bad_status", ["BOGUS_STATUS", "arrived_at_pickup"])
def test_x12_214_rejects_unsupported_status(bad_status: str) -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "shipment_status",
            "transaction_type": "214",
            "standard": "x12",
            "standard_version": "004010",
            "shipment_id": "LOAD-1",
            "events": [{"status": bad_status}],
        }
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
