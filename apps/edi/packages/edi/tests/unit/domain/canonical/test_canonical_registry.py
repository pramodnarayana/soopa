"""Cross-cutting CanonicalMapperRegistry disambiguation & schema resolution tests."""

from __future__ import annotations

from seedwork.domain.exceptions import Result

from edi.domain.canonical import CanonicalMappedDocument, build_default_canonical_registry
from edi.domain.exceptions import EdiErrorCode


def test_shipment_status_requires_standard_disambiguation_when_omitted() -> None:
    registry = build_default_canonical_registry()
    res: Result[CanonicalMappedDocument, object] = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "shipment_status",
            "shipment_id": "LOAD-1",
            "events": [{"status": "Arrived at Pick-up Location"}],
        }
    )
    assert res.is_err
    assert "standard" in res.unwrap_err().message


def test_functional_ack_x12_requires_transaction_type_disambiguation() -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "functional_acknowledgment",
            "standard": "x12",
            "ack_status": "Accepted",
            "accepted": True,
            "group_control_number": "1001",
        }
    )
    assert res.is_err
    assert res.unwrap_err().code == EdiErrorCode.CANONICAL_SCHEMA_INVALID
    assert "transaction_type" in res.unwrap_err().message


def test_advance_ship_notice_requires_standard_disambiguation_when_omitted() -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "advance_ship_notice",
            "asn_id": "ASN-1",
            "hierarchy_nodes": [{"id": "1", "level": "Shipment"}],
        }
    )
    assert res.is_err
    assert "standard" in res.unwrap_err().message


def test_shipping_instructions_requires_standard_disambiguation_when_omitted() -> None:
    registry = build_default_canonical_registry()
    res = registry.validate_business_json(
        {
            "schema_version": "1.0",
            "document_type": "shipping_instructions",
            "shipment_id": "BKG-1",
        }
    )
    assert res.is_err
    assert "standard" in res.unwrap_err().message
