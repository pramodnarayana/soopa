"""Port contract for reading typed canonical domain entities (L3 Normalized Layer)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ip.engine.domain.normalization.normalized_record import NormalizedRecord


class CanonicalReaderPort(Protocol):
    """Protocol implemented by domain database adapters to read typed canonical entities."""

    @property
    def canonical_type(self) -> str:
        """Canonical domain entity type handled by this reader (e.g. 'domain.entity_type')."""
        ...

    @property
    def id_prefix(self) -> str | None:
        """Optional unique ID prefix owned exclusively by this reader for O(1) ID routing."""
        return None

    async def get_by_id(
        self,
        session: object,
        *,
        tenant_id: str,
        record_id: str,
    ) -> NormalizedRecord | None:
        """Fetch a single normalized record by canonical ID."""
        ...

    async def get_by_ids(
        self,
        session: object,
        *,
        tenant_id: str,
        record_ids: Sequence[str],
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        """Fetch normalized records by exact canonical IDs (and optional connection_id)."""
        ...

    async def get_by_trace_id(
        self,
        session: object,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[NormalizedRecord]:
        """Fetch normalized records associated with a trace_id."""
        ...

    async def list_records(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        """List normalized records for UI inspection and querying."""
        ...

    async def list_by_source(
        self,
        session: object,
        *,
        tenant_id: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        """Fetch normalized records for a specific source_id (and optional connection_id)."""
        ...

    async def list_latest_by_connection_chunk(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        after_source_id: str | None = None,
        limit: int = 200,
    ) -> Sequence[NormalizedRecord]:
        """Keyset-paginated latest canonical record per distinct source_id for a connection."""
        ...

    async def find_dest_ids_by_natural_keys(
        self,
        session: object,
        *,
        tenant_id: str,
        connection_id: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        """Maps natural_key -> destination source_id for a batch of natural keys."""
        ...


class CanonicalReaderRegistryPort(Protocol):
    """Registry maintaining domain canonical readers by canonical_type."""

    def register(self, reader: CanonicalReaderPort) -> None:
        """Register a reader for a canonical_type."""
        ...

    def get(self, canonical_type: str) -> CanonicalReaderPort | None:
        """Retrieve a registered reader for a canonical_type."""
        ...

    def get_by_record_id(self, record_id: str) -> CanonicalReaderPort | None:
        """Resolve the single owning reader from a unique prefix-based record_id in O(1)."""
        return None

    def all_readers(self) -> Sequence[CanonicalReaderPort]:
        """Retrieve all registered readers."""
        ...
