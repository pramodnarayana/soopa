"""Pure format detection and batch normalization for outbound EDI/Business JSON payloads."""

from __future__ import annotations

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue

from edi.domain.canonical.outcome import CanonicalMappingError
from edi.domain.transaction.enums import OutboundPayloadFormat

__all__ = [
    "detect_outbound_payload_format",
    "is_business_json_dict",
    "normalize_outbound_batch",
]


def is_business_json_dict(payload: object) -> bool:
    """Return True when a JSON object carries canonical Business JSON envelope keys."""
    if not isinstance(payload, dict):
        return False
    schema_version = payload.get("schema_version")
    doc_type = payload.get("document_type")
    return (
        isinstance(schema_version, str)
        and bool(schema_version.strip())
        and isinstance(doc_type, str)
        and bool(doc_type.strip())
    )


def normalize_outbound_batch(
    payload: JsonValue,
) -> Result[list[JsonDict], CanonicalMappingError]:
    """Normalize a single JSON object or list of JSON objects into homogeneous list[JsonDict]."""
    if isinstance(payload, dict):
        if not payload:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message="Outbound payload object must not be empty.",
                    details={"field_path": "payload"},
                )
            )
        return Result.ok([dict(payload)])

    if isinstance(payload, list):
        if not payload:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message="Outbound payload array must contain at least one transaction.",
                    details={"field_path": "payload"},
                )
            )
        normalized: list[JsonDict] = []
        for idx, item in enumerate(payload):
            if not isinstance(item, dict) or not item:
                return Result.fail(
                    CanonicalMappingError.invalid_schema(
                        message=f"Outbound batch item at index {idx} must be a non-empty object.",
                        details={"field_path": f"payload[{idx}]"},
                    )
                )
            normalized.append(dict(item))
        return Result.ok(normalized)

    return Result.fail(
        CanonicalMappingError.invalid_schema(
            message="Outbound payload must be a JSON object or array of JSON objects.",
            details={"field_path": "payload"},
        )
    )


def detect_outbound_payload_format(
    payload: JsonValue,
    *,
    explicit_format: OutboundPayloadFormat | None = None,
) -> Result[OutboundPayloadFormat, CanonicalMappingError]:
    """Determine OutboundPayloadFormat and enforce batch homogeneity."""
    batch_res = normalize_outbound_batch(payload)
    if batch_res.is_err:
        return Result.fail(batch_res.unwrap_err())

    items = batch_res.unwrap()
    biz_flags = [is_business_json_dict(item) for item in items]
    has_biz = any(biz_flags)
    has_non_biz = not all(biz_flags)

    if has_biz and has_non_biz:
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message="Mixed Business JSON and EDI JSON items are not allowed within a single batch.",
                details={"field_path": "payload"},
            )
        )

    inferred = OutboundPayloadFormat.BUSINESS_JSON if has_biz else OutboundPayloadFormat.EDI_JSON
    if explicit_format is not None:
        if explicit_format == OutboundPayloadFormat.BUSINESS_JSON and not has_biz:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message="Payload does not declare required Business JSON 'schema_version' and 'document_type'.",
                    details={"expected_format": OutboundPayloadFormat.BUSINESS_JSON.value},
                )
            )
        if explicit_format == OutboundPayloadFormat.EDI_JSON and has_biz:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message="Payload matches Canonical Business JSON, conflicting with payload_format='EDI_JSON'.",
                    details={"expected_format": OutboundPayloadFormat.EDI_JSON.value},
                )
            )
        return Result.ok(explicit_format)

    return Result.ok(inferred)
