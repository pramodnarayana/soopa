"""Canonical mapping result and error value objects."""

from __future__ import annotations

from dataclasses import dataclass

from seedwork.domain.types import JsonDict

from edi.domain.exceptions import EdiError, EdiErrorCode
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "CanonicalMapOutcome",
    "CanonicalMappedDocument",
    "CanonicalMappingError",
    "MapperNotRegistered",
]


@dataclass(frozen=True, kw_only=True)
class CanonicalMappedDocument:
    """Validated Canonical Business JSON projection and indexed search metadata."""

    document_type: str
    schema_version: str
    standard: EdiStandard
    transaction_type: str
    payload: JsonDict
    search_metadata: JsonDict


@dataclass(frozen=True, kw_only=True)
class MapperNotRegistered:
    """Explicit outcome when no canonical mapper exists for a valid EDI transaction type."""

    standard: EdiStandard
    transaction_type: str


@dataclass(frozen=True, kw_only=True)
class CanonicalMappingError(EdiError):
    """First-class domain error raised when canonical schema validation or coercion fails."""

    code: EdiErrorCode = EdiErrorCode.CANONICAL_SCHEMA_INVALID

    @classmethod
    def invalid_schema(
        cls,
        *,
        message: str,
        details: JsonDict | None = None,
    ) -> CanonicalMappingError:
        """Create a canonical schema validation error with structured field context."""
        return cls(message=message, details=details or {})

    @classmethod
    def missing_field(
        cls,
        *,
        field_path: str,
        document_type: str,
    ) -> CanonicalMappingError:
        """Create an error for a missing or invalid required canonical field."""
        return cls(
            message=f"Canonical '{document_type}' validation failed: missing or invalid '{field_path}'.",
            details={"field_path": field_path, "document_type": document_type},
        )


CanonicalMapOutcome = CanonicalMappedDocument | MapperNotRegistered
