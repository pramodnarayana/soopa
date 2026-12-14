"""Pure domain unit tests for EDIFACT IFTMIN (ShippingInstructions) canonical mapper."""

from __future__ import annotations

from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.canonical.envelope import MeasureQuantity
from edi.domain.canonical.mappers._edifact_common import (
    mea_quantity_to_bots,
    parse_mea_quantity,
)
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset({"extensions", "BGM_extra"})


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


def _sample_bots_iftmin_d01b_ast() -> JsonDict:
    return {
        "BGM": {"C002.1001": "700", "C106.1004": "IFTMIN-99", "1225": "9"},
        "DTM": [{"C507.2005": "137", "C507.2380": "20261214", "C507.2379": "102"}],
        "loop_RFF": [{"RFF": {"C506.1153": "BM", "C506.1154": "BOL-IFTMIN"}}],
        "loop_NAD": [{"NAD": {"3035": "CZ", "C080.3036#1": "Euro Exporter"}}],
        "loop_TDT": [
            {
                "TDT": {
                    "8051": "20",
                    "8028": "422E",
                    "C220.8067": "1",
                    "C040.3127": "MAEU",
                    "C222.8212": "MAERSK DENVER",
                },
                "loop_LOC": [{"LOC": {"3227": "9", "C517.3225": "CNSHA", "C517.3224": "Shanghai"}}],
            }
        ],
        "loop_GID": [
            {
                "GID": {"1496": "1", "C213.7224": "400", "C213.7065": "CT"},
                "FTX": [{"4451": "AAA", "C108.4440#1": "ELECTRONIC PARTS"}],
                "loop_MEA": [
                    {
                        "MEA": {
                            "6311": "AAE",
                            "C502.6313": "WT",
                            "C174.6411": "KGM",
                            "C174.6314": "18000",
                        }
                    }
                ],
            }
        ],
        "loop_EQD": [{"EQD": {"8053": "CN", "C237.8260": "MSKU9012345", "C224.8155": "42G1"}}],
    }


def test_edifact_iftmin_d01b_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.EDIFACT, "IFTMIN", _sample_bots_iftmin_d01b_ast(), standard_version="D01B"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "shipping_instructions"
    assert mapped.transaction_type == "IFTMIN"
    assert mapped.standard == EdiStandard.EDIFACT
    assert mapped.payload["shipment_id"] == "IFTMIN-99"
    assert mapped.payload["ports"][0]["port_function"] == "Place/Port of Loading"
    assert mapped.payload["goods_items"][0]["description"] == "ELECTRONIC PARTS"
    assert (_collect_keys(mapped.payload) & _FORBIDDEN_KEYS) == set()


def test_edifact_iftmin_d01b_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.EDIFACT, "IFTMIN", _sample_bots_iftmin_d01b_ast(), standard_version="D01B"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["BGM"]["C106.1004"] == "IFTMIN-99"
    assert rebuilt["loop_TDT"][0]["TDT"]["C222.8212"] == "MAERSK DENVER"
    assert rebuilt["loop_TDT"][0]["loop_LOC"][0]["LOC"]["3227"] == "9"
    assert rebuilt["loop_EQD"][0]["EQD"]["C237.8260"] == "MSKU9012345"


def test_edifact_iftmin_rejects_unsupported_version() -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "shipping_instructions",
            "transaction_type": "IFTMIN",
            "standard": "edifact",
            "shipment_id": "IFTMIN-1",
        },
        standard_version="BADVER",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_edifact_iftmin_rejects_unknown_port_function() -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "shipping_instructions",
            "transaction_type": "IFTMIN",
            "standard": "edifact",
            "shipment_id": "IFTMIN-BAD-PORT",
            "ports": [{"port_function": "Mars Orbit Port", "port_code": "MARS1"}],
        },
        standard_version="D01B",
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_edifact_mea_helpers_preserve_absent_unit() -> None:
    parsed = parse_mea_quantity({"6311": "AAE", "C174.6314": "12"})
    assert parsed is not None
    assert parsed[1].unit is None

    ok_res = mea_quantity_to_bots(MeasureQuantity(value=12))
    assert ok_res.is_ok
    assert "C174.6411" not in ok_res.unwrap()


def test_edifact_mea_to_bots_rejects_unknown_unit() -> None:
    bad_res = mea_quantity_to_bots(MeasureQuantity(value=12, unit="Lightyears"))
    assert bad_res.is_err
    assert bad_res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
