"""Pure domain unit tests for X12 304 (ShippingInstructions) canonical mapper."""

from __future__ import annotations

from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset({"extensions", "B2_extra"})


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


def _sample_bots_304_ast() -> JsonDict:
    return {
        "B2": {"B202": "MAEU", "B204": "SI-304-55", "B206": "PP"},
        "B2A": {"B2A01": "00"},
        "V1": [{"V101": "9321483", "V102": "MAERSK DENVER", "V104": "422E", "V105": "MAEU"}],
        "N9": [{"N901": "BN", "N902": "BKG-304"}],
        "loop_N1": [{"N1": {"N101": "SH", "N102": "Global Exporter"}}],
        "loop_R4": [{"R4": {"R401": "L", "R402": "UN", "R403": "CNSHA", "R404": "Shanghai"}}],
        "L5": [{"L501": "1", "L502": "ELECTRONIC PARTS"}],
        "loop_LX": [
            {
                "LX": {"LX01": "1"},
                "loop_N7": [{"N7": {"N701": "MSKU", "N702": "9012345", "N711": "CN"}}],
            }
        ],
        "L3": {"L301": "18000", "L311": "400", "L312": "K"},
    }


def test_x12_304_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "304", _sample_bots_304_ast(), standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "shipping_instructions"
    assert mapped.transaction_type == "304"
    assert mapped.payload["shipment_id"] == "SI-304-55"
    assert mapped.payload["ports"][0]["port_function"] == "Port of Loading"
    assert (_collect_keys(mapped.payload) & _FORBIDDEN_KEYS) == set()


def test_x12_304_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12, "304", _sample_bots_304_ast(), standard_version="004010"
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["B2"]["B204"] == "SI-304-55"
    assert rebuilt["V1"][0]["V102"] == "MAERSK DENVER"
    assert rebuilt["loop_R4"][0]["R4"]["R401"] == "L"
    assert rebuilt["loop_LX"][0]["loop_N7"][0]["N7"]["N702"] == "9012345"


def test_x12_304_rejects_missing_shipment_id() -> None:
    registry = build_default_canonical_registry()
    res = registry.map_to_business_json(
        EdiStandard.X12, "304", {"B2": {}}, standard_version="004010"
    )
    assert res.is_err
    err = res.unwrap_err()
    assert err.code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
    assert err.details["field_path"] == "B2.B204"
