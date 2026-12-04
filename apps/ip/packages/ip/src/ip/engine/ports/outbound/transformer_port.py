"""StreamNormalizerPort and StreamNormalizerRegistryPort for pure internal L3 normalizers."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ip.engine.domain.normalization.dtos import (
    ReplicaSnapshot,
    TransformationContext,
    TransformationResult,
)


class StreamNormalizerPort(Protocol):
    """Unversioned boundary contract every internal L2 -> L3 stream normalizer must satisfy."""

    @property
    def normalizer_id(self) -> str:
        """Unique internal identifier of the normalizer (e.g. 'acme.order')."""
        ...

    @property
    def target_types(self) -> tuple[str, ...]:
        """Canonical domain entity types produced by this normalizer."""
        ...

    def normalize(
        self, replica: ReplicaSnapshot, context: TransformationContext
    ) -> TransformationResult:
        """Pure normalization function converting an L2 replica into canonical drafts and rejections."""
        ...


class StreamNormalizerRegistryPort(Protocol):
    """In-process registry resolving internal L3 stream normalizers with zero Control Plane DB lookups."""

    def register(
        self,
        normalizer: StreamNormalizerPort,
        *,
        app_streams: Sequence[tuple[str, str]] = (),
        default_streams: Sequence[str] = (),
    ) -> None:
        """Register an unversioned normalizer and bind its internal (app_id, stream_name) routes."""
        ...

    def get(self, normalizer_id: str) -> StreamNormalizerPort | None:
        """Retrieve a registered normalizer by its unique normalizer_id."""
        ...

    def resolve_for_stream(
        self,
        *,
        app_id: str,
        stream_name: str,
        canonical_entity_type: str | None = None,
    ) -> StreamNormalizerPort:
        """Resolve the active normalizer for (app_id, stream_name), falling back to GenericSchemaNormalizer."""
        ...

    def has_app_specific_bindings(self, stream_name: str) -> bool:
        """Return True when at least one app-specific normalizer handles `stream_name`."""
        ...

    def has_ambiguous_app_bindings(self, stream_name: str) -> bool:
        """Return True when multiple distinct vendor normalizers share `stream_name`."""
        ...

    def list_normalizers(self) -> tuple[StreamNormalizerPort, ...]:
        """List all registered internal normalizers."""
        ...


__all__ = [
    "StreamNormalizerPort",
    "StreamNormalizerRegistryPort",
]
