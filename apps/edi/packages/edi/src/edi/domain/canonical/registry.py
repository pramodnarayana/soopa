"""Canonical Mapper Registry & Protocol."""

from __future__ import annotations

from typing import Protocol

from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict

from edi.domain.canonical.envelope import opt_str
from edi.domain.canonical.mappers.x12_204 import X12LoadTender204Mapper
from edi.domain.canonical.outcome import (
    CanonicalMapOutcome,
    CanonicalMappedDocument,
    CanonicalMappingError,
    MapperNotRegistered,
)
from edi.domain.transaction.enums import EdiStandard

__all__ = [
    "CanonicalDocumentMapper",
    "CanonicalMapperRegistry",
    "build_default_canonical_registry",
]


def _normalize_standard(standard: EdiStandard | str) -> EdiStandard | None:
    if isinstance(standard, EdiStandard):
        return standard
    cleaned = standard.strip().lower()
    if cleaned == EdiStandard.X12.value:
        return EdiStandard.X12
    if cleaned == EdiStandard.EDIFACT.value:
        return EdiStandard.EDIFACT
    return None


class CanonicalDocumentMapper(Protocol):
    """Bidirectional translator between Bots AST and Canonical Business JSON."""

    @property
    def standard(self) -> EdiStandard: ...

    @property
    def transaction_type(self) -> str: ...

    @property
    def document_type(self) -> str: ...

    @property
    def schema_version(self) -> str: ...

    def map_from_bots_ast(
        self,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]: ...

    def validate_payload(
        self, business_payload: JsonDict
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]: ...

    def to_bots_ast(
        self, business_payload: JsonDict
    ) -> Result[JsonDict, CanonicalMappingError]: ...


class CanonicalMapperRegistry:
    """In-memory pure domain registry keyed by (EdiStandard, transaction_type) & document_type."""

    def __init__(self) -> None:
        self._by_txn_key: dict[tuple[EdiStandard, str], CanonicalDocumentMapper] = {}
        self._by_doc_key: dict[tuple[str, EdiStandard], CanonicalDocumentMapper] = {}
        self._doc_types: dict[str, list[CanonicalDocumentMapper]] = {}

    def register(self, mapper: CanonicalDocumentMapper) -> None:
        """Register a bidirectional canonical document mapper."""
        txn_key = (mapper.standard, mapper.transaction_type.strip().upper())
        doc_key = (mapper.document_type.strip().lower(), mapper.standard)
        self._by_txn_key[txn_key] = mapper
        self._by_doc_key[doc_key] = mapper
        existing = self._doc_types.setdefault(mapper.document_type.strip().lower(), [])
        if mapper not in existing:
            existing.append(mapper)

    def _resolve_mapper_for_business_json(
        self, business_payload: JsonDict
    ) -> Result[CanonicalDocumentMapper, CanonicalMappingError]:
        doc_type = opt_str(business_payload, "document_type")
        if doc_type is None:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message="Canonical Business JSON must include a non-empty 'document_type'.",
                    details={"field_path": "document_type"},
                )
            )
        normalized_doc = doc_type.lower()

        std_str = opt_str(business_payload, "standard")
        txn_str = opt_str(business_payload, "transaction_type")

        if std_str is not None:
            std = _normalize_standard(std_str)
            if std is None:
                return Result.fail(
                    CanonicalMappingError.invalid_schema(
                        message=f"Unsupported canonical standard '{std_str}'.",
                        details={"standard": std_str, "document_type": doc_type},
                    )
                )
            if txn_str is not None:
                by_txn = self._by_txn_key.get((std, txn_str.upper()))
                if by_txn is None or by_txn.document_type != normalized_doc:
                    return Result.fail(
                        CanonicalMappingError.invalid_schema(
                            message=(
                                f"Canonical document_type '{doc_type}' does not match "
                                f"standard '{std.value}' transaction_type '{txn_str}'."
                            ),
                            details={
                                "document_type": doc_type,
                                "standard": std.value,
                                "transaction_type": txn_str,
                            },
                        )
                    )
                return Result.ok(by_txn)
            by_doc = self._by_doc_key.get((normalized_doc, std))
            if by_doc is not None:
                return Result.ok(by_doc)
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"No canonical schema registered for document_type '{doc_type}' "
                        f"and standard '{std.value}'."
                    ),
                    details={"document_type": doc_type, "standard": std.value},
                )
            )

        candidates = self._doc_types.get(normalized_doc, [])
        if len(candidates) == 1:
            candidate = candidates[0]
            if txn_str is not None and txn_str.upper() != candidate.transaction_type.upper():
                return Result.fail(
                    CanonicalMappingError.invalid_schema(
                        message=(
                            f"Canonical document_type '{doc_type}' does not match "
                            f"transaction_type '{txn_str}'."
                        ),
                        details={"document_type": doc_type, "transaction_type": txn_str},
                    )
                )
            return Result.ok(candidate)
        if len(candidates) > 1:
            return Result.fail(
                CanonicalMappingError.invalid_schema(
                    message=(
                        f"Canonical document_type '{doc_type}' spans multiple EDI standards; "
                        "'standard' is required."
                    ),
                    details={"document_type": doc_type},
                )
            )
        return Result.fail(
            CanonicalMappingError.invalid_schema(
                message=f"No canonical schema registered for document_type '{doc_type}'.",
                details={"document_type": doc_type, "standard": std_str},
            )
        )

    def map_to_business_json(
        self,
        standard: EdiStandard | str,
        transaction_type: str,
        ast_dict: JsonDict,
        *,
        standard_version: str | None = None,
    ) -> Result[CanonicalMapOutcome, CanonicalMappingError]:
        """Project Bots AST into Canonical Business JSON or explicit MapperNotRegistered."""
        norm_std = _normalize_standard(standard)
        norm_txn = transaction_type.strip().upper()
        if norm_std is None or not norm_txn:
            fallback_std = norm_std or EdiStandard.X12
            return Result.ok(MapperNotRegistered(standard=fallback_std, transaction_type=norm_txn))

        mapper = self._by_txn_key.get((norm_std, norm_txn))
        if mapper is None:
            return Result.ok(MapperNotRegistered(standard=norm_std, transaction_type=norm_txn))
        return mapper.map_from_bots_ast(ast_dict, standard_version=standard_version)

    def validate_business_json(
        self, business_payload: JsonDict
    ) -> Result[CanonicalMappedDocument, CanonicalMappingError]:
        """Synchronously validate a Canonical Business JSON payload and extract metadata."""
        mapper_res = self._resolve_mapper_for_business_json(business_payload)
        if mapper_res.is_err:
            return Result.fail(mapper_res.unwrap_err())
        return mapper_res.unwrap().validate_payload(business_payload)

    def to_bots_ast(self, business_payload: JsonDict) -> Result[JsonDict, CanonicalMappingError]:
        """Convert a Canonical Business JSON payload back into lossless Bots AST."""
        mapper_res = self._resolve_mapper_for_business_json(business_payload)
        if mapper_res.is_err:
            return Result.fail(mapper_res.unwrap_err())
        return mapper_res.unwrap().to_bots_ast(business_payload)

    def resolve_transaction_type(self, business_payload: JsonDict) -> str | None:
        """Deterministically resolve the protocol transaction_type for a Business JSON payload."""
        mapper_res = self._resolve_mapper_for_business_json(business_payload)
        if mapper_res.is_err:
            return None
        return mapper_res.unwrap().transaction_type


def build_default_canonical_registry() -> CanonicalMapperRegistry:
    """Build the default canonical mapper registry with active transaction mappers."""
    registry = CanonicalMapperRegistry()
    registry.register(X12LoadTender204Mapper())
    return registry
