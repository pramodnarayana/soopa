"""Pure domain unit tests for EDIFACT CONTRL (FunctionalAck) canonical mapper."""

from __future__ import annotations

import pytest
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.exceptions import EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

_FORBIDDEN_KEYS = frozenset({"extensions", "UCI_extra", "ack_status_code"})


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


def _sample_bots_contrl_ast() -> JsonDict:
    return {
        "UCI": {"0020": "9002", "0083": "7"},
        "loop_UCM": [
            {
                "UCM": {"0062": "MSG-1", "S009.0065": "IFTSTA", "0083": "7"},
            }
        ],
    }


def test_edifact_contrl_projects_business_json() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.EDIFACT,
        "CONTRL",
        _sample_bots_contrl_ast(),
        standard_version="D96A",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)
    assert mapped.document_type == "functional_acknowledgment"
    assert mapped.transaction_type == "CONTRL"
    assert mapped.standard == EdiStandard.EDIFACT
    assert mapped.payload["interchange_control_number"] == "9002"
    assert mapped.payload["ack_status"] == "Accepted"
    assert mapped.payload["accepted"] is True
    assert (_collect_keys(mapped.payload) & _FORBIDDEN_KEYS) == set()


def test_edifact_contrl_round_trips_to_bots_ast() -> None:
    registry = build_default_canonical_registry()
    fwd_res = registry.map_to_business_json(
        EdiStandard.EDIFACT,
        "CONTRL",
        _sample_bots_contrl_ast(),
        standard_version="D96A",
    )
    assert fwd_res.is_ok
    mapped = fwd_res.unwrap()
    assert isinstance(mapped, CanonicalMappedDocument)

    ast_res = registry.to_bots_ast(mapped.payload)
    assert ast_res.is_ok
    rebuilt = ast_res.unwrap()
    assert rebuilt["UCI"] == {"0020": "9002", "0083": "7"}
    assert rebuilt["loop_UCM"][0]["UCM"]["0062"] == "MSG-1"


@pytest.mark.parametrize("bad_status", ["", "BOGUS"])
def test_edifact_contrl_rejects_unknown_ack_status(bad_status: str) -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "functional_acknowledgment",
            "standard": "edifact",
            "transaction_type": "CONTRL",
            "ack_status": bad_status,
            "accepted": True,
            "interchange_control_number": "9002",
        }
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID


def test_edifact_contrl_rejects_missing_control_number() -> None:
    registry = build_default_canonical_registry()
    res = registry.to_bots_ast(
        {
            "schema_version": "1.0",
            "document_type": "functional_acknowledgment",
            "standard": "edifact",
            "transaction_type": "CONTRL",
            "ack_status": "Accepted",
            "accepted": True,
        }
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
