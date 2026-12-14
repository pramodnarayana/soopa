"""Pure domain unit tests for X12 997 & 999 (FunctionalAck) canonical mappers."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset({"extensions", "AK1_extra", "AK9_extra", "ack_status_code"})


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


def _sample_bots_997_ast() -> JsonDict:
    return {
        "AK1": {"AK101": "SM", "AK102": "1001", "AK103": "004010"},
        "loop_AK2": [
            {
                "AK2": {"AK201": "204", "AK202": "0001"},
                "loop_AK3": [
                    {
                        "AK3": {"AK301": "S5", "AK302": "8", "AK304": "8"},
                        "AK4": [{"AK401": "2", "AK402": "163", "AK403": "7", "AK404": "BAD"}],
                    }
                ],
                "AK5": {"AK501": "R", "AK502": "5"},
            }
        ],
        "AK9": {"AK901": "R", "AK902": "1", "AK903": "1", "AK904": "0"},
    }


def _sample_bots_999_ast() -> JsonDict:
    return {
        "AK1": {"AK101": "SM", "AK102": "4001", "AK103": "005010"},
        "loop_AK2": [
            {
                "AK2": {"AK201": "204", "AK202": "0002", "AK203": "005010X222"},
                "loop_IK3": [
                    {
                        "IK3": {"IK301": "N7", "IK302": "12", "IK304": "8"},
                        "CTX": [{"CTX01": "TRLU53012"}],
                        "loop_IK4": [
                            {
                                "IK4": {"IK401": "2", "IK402": "207", "IK403": "1", "IK404": "X"},
                                "CTX": [{"CTX01": "N702"}],
                            }
                        ],
                    }
                ],
                "IK5": {"IK501": "E", "IK502": "2"},
            }
        ],
        "AK9": {"AK901": "E", "AK902": "1", "AK903": "1", "AK904": "1"},
    }


def test_x12_997_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12,
        "997",
        _sample_bots_997_ast(),
        standard_version="004010",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "functional_acknowledgment"
    assert mapped.transaction_type == "997"
    assert mapped.search_metadata == {
        "group_control_number": "1001",
        "business_reference": "1001",
        "ack_status": "Rejected",
    }

    payload = mapped.payload
    assert payload["group_control_number"] == "1001"
    assert payload["ack_status"] == "Rejected"
    assert payload["accepted"] is False
    assert (
        payload["transactions"][0]["segment_errors"][0]["element_errors"][0]["bad_value"] == "BAD"
    )
    assert (_collect_keys(payload) & _FORBIDDEN_KEYS) == set()


def test_x12_997_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12,
        "997",
        _sample_bots_997_ast(),
        standard_version="004010",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["AK1"] == {"AK101": "SM", "AK102": "1001", "AK103": "004010"}
    assert rebuilt["loop_AK2"][0]["AK5"] == {"AK501": "R", "AK502": "5"}
    assert rebuilt["AK9"] == {"AK901": "R", "AK902": "1", "AK903": "1", "AK904": "0"}


def test_x12_999_projects_business_json_with_ctx_segments() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12,
        "999",
        _sample_bots_999_ast(),
        standard_version="005010",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.transaction_type == "999"
    assert mapped.payload["ack_status"] == "Accepted with Errors"
    assert mapped.payload["accepted"] is True
    assert mapped.payload["transactions"][0]["implementation_guide"] == "005010X222"
    assert mapped.payload["transactions"][0]["segment_errors"][0]["contexts"] == ["TRLU53012"]


def test_x12_999_round_trips_to_bots_ast_with_ctx_segments() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.X12,
        "999",
        _sample_bots_999_ast(),
        standard_version="005010",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["loop_AK2"][0]["IK5"] == {"IK501": "E", "IK502": "2"}
    assert rebuilt["loop_AK2"][0]["loop_IK3"][0]["CTX"] == [{"CTX01": "TRLU53012"}]


@pytest.mark.parametrize("bad_status", ["", "BOGUS"])
def test_x12_ack_rejects_unknown_ack_status(bad_status: str) -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "functional_acknowledgment",
            "standard": "x12",
            "transaction_type": "997",
            "ack_status": bad_status,
            "accepted": True,
            "group_control_number": "1001",
        }
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
