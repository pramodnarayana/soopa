"""Registries for canonical entity specifications, canonical writers, and internal L3 stream normalizers."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Generic, Protocol, TypeVar

from ip.engine.domain.normalization.dtos import (
    CanonicalDraft,
    CanonicalEntityDefinition,
    ReplicaSnapshot,
    TransformationContext,
    TransformationResult,
)
from ip.engine.domain.normalization.protocols import StreamNormalizerProtocol

GENERIC_SCHEMA_NORMALIZER_ID = "ip.generic_schema_normalizer"


class GenericSchemaNormalizer:
    """Built-in fallback L3 normalizer converting any discovered custom/simulator replica into a canonical draft."""

    def __init__(self, *, canonical_type: str = "") -> None:
        self._canonical_type = canonical_type.strip()

    @property
    def normalizer_id(self) -> str:
        return GENERIC_SCHEMA_NORMALIZER_ID

    @property
    def target_types(self) -> tuple[str, ...]:
        return (self._canonical_type,) if self._canonical_type else ()

    def normalize(
        self, replica: ReplicaSnapshot, context: TransformationContext
    ) -> TransformationResult:
        _ = context
        resolved_type = self._canonical_type or replica.stream.strip().upper()
        return TransformationResult(
            drafts=(
                CanonicalDraft(
                    canonical_type=resolved_type,
                    source_id=replica.record_key or replica.id,
                    fields=dict(replica.data),
                ),
            )
        )


class CanonicalEntityRegistry:
    """Registry maintaining domain canonical entity specifications and quality rules."""

    def __init__(self) -> None:
        self._definitions: dict[str, CanonicalEntityDefinition] = {}

    def register(self, definition: CanonicalEntityDefinition) -> None:
        """Register a canonical entity definition by canonical_type."""
        self._definitions[definition.canonical_type] = definition

    def get(self, canonical_type: str) -> CanonicalEntityDefinition | None:
        """Retrieve the canonical entity definition for a canonical_type."""
        return self._definitions.get(canonical_type)


class CanonicalTypeIdentifiable(Protocol):
    """Protocol for any writer or handler identified by a canonical_type."""

    @property
    def canonical_type(self) -> str:
        """Canonical domain entity type identifier."""
        ...


_WriterT = TypeVar("_WriterT", bound=CanonicalTypeIdentifiable)


class CanonicalWriterRegistry(Generic[_WriterT]):
    """Registry of domain canonical writers keyed by canonical_type."""

    def __init__(self) -> None:
        self._writers: dict[str, _WriterT] = {}

    def register(self, writer: _WriterT) -> None:
        """Register a writer for a canonical_type."""
        self._writers[writer.canonical_type] = writer

    def get(self, canonical_type: str) -> _WriterT | None:
        """Retrieve a registered writer for a canonical_type."""
        return self._writers.get(canonical_type)


_ReaderT = TypeVar("_ReaderT", bound=CanonicalTypeIdentifiable)


class CanonicalReaderRegistry(Generic[_ReaderT]):
    """Registry of domain canonical readers keyed by canonical_type."""

    def __init__(self) -> None:
        self._readers: dict[str, _ReaderT] = {}

    def register(self, reader: _ReaderT) -> None:
        """Register a reader for a canonical_type."""
        self._readers[reader.canonical_type] = reader

    def get(self, canonical_type: str) -> _ReaderT | None:
        """Retrieve a registered reader for a canonical_type."""
        return self._readers.get(canonical_type)

    def all_readers(self) -> tuple[_ReaderT, ...]:
        """Retrieve all registered readers."""
        return tuple(self._readers.values())


class StreamNormalizerRegistry:
    """Unversioned in-process registry resolving internal L3 normalizers by (app_id, stream_name) or normalizer_id."""

    def __init__(self) -> None:
        self._by_id: dict[str, StreamNormalizerProtocol] = {}
        self._by_app_stream: dict[tuple[str, str], str] = {}
        self._by_stream_default: dict[str, str] = {}

    def register(
        self,
        normalizer: StreamNormalizerProtocol,
        *,
        app_streams: Sequence[tuple[str, str]] = (),
        default_streams: Sequence[str] = (),
    ) -> None:
        """Register a single active normalizer and bind its internal (app_id, stream_name) routes."""
        nid = normalizer.normalizer_id
        self._by_id[nid] = normalizer
        for app_id, stream_name in app_streams:
            self._by_app_stream[(app_id.strip().lower(), stream_name.strip().lower())] = nid
        for stream_name in default_streams:
            self._by_stream_default[stream_name.strip().lower()] = nid

    def get(self, normalizer_id: str) -> StreamNormalizerProtocol | None:
        """Retrieve a registered normalizer by its unique normalizer_id."""
        return self._by_id.get(normalizer_id)

    def resolve_for_stream(
        self,
        *,
        app_id: str,
        stream_name: str,
        canonical_entity_type: str | None = None,
    ) -> StreamNormalizerProtocol:
        """Deterministically resolves the internal L3 normalizer with zero Control Plane DB lookups.

        Resolution order:
        1. Exact `(app_id, stream_name)` binding registered by connector/domain plugins.
        2. Stream-name default binding (e.g. `records_alpha` on generic/simulator connections).
        3. Built-in `GenericSchemaNormalizer` fallback so every enabled entity normalizes cleanly.
        """
        norm_app = app_id.strip().lower()
        norm_stream = stream_name.strip().lower()

        by_pair = self._by_app_stream.get((norm_app, norm_stream))
        if by_pair and by_pair in self._by_id:
            return self._by_id[by_pair]

        by_stream = self._by_stream_default.get(norm_stream)
        if by_stream and by_stream in self._by_id:
            return self._by_id[by_stream]

        return GenericSchemaNormalizer(canonical_type=canonical_entity_type or "")

    def has_app_specific_bindings(self, stream_name: str) -> bool:
        """Return True when at least one app-specific normalizer handles `stream_name`."""
        norm_stream = stream_name.strip().lower()
        return any(bound_stream == norm_stream for (_, bound_stream) in self._by_app_stream)

    def has_ambiguous_app_bindings(self, stream_name: str) -> bool:
        """Return True when multiple distinct app-specific normalizers handle `stream_name`."""
        norm_stream = stream_name.strip().lower()
        matching = {
            nid
            for (_, bound_stream), nid in self._by_app_stream.items()
            if bound_stream == norm_stream
        }
        return len(matching) > 1

    def list_normalizers(self) -> tuple[StreamNormalizerProtocol, ...]:
        """List all registered internal normalizers."""
        return tuple(self._by_id.values())


__all__ = [
    "GENERIC_SCHEMA_NORMALIZER_ID",
    "CanonicalEntityRegistry",
    "CanonicalReaderRegistry",
    "CanonicalTypeIdentifiable",
    "CanonicalWriterRegistry",
    "GenericSchemaNormalizer",
    "StreamNormalizerRegistry",
]
