"""Port contract for storing and querying Layer 3 NormalizedRecord entities."""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Mapping, Sequence
from typing import Protocol

from ip.engine.domain.normalization.normalized_record import NormalizedRecord


class NormalizedRecordRepositoryPort(Protocol):
    """Outbound repository port for Layer 3 canonical normalized record audit entries."""

    @abstractmethod
    async def save(self, record: NormalizedRecord) -> None:
        """Persists the normalized record and drains trace/domain events into the outbox."""
        ...

    @abstractmethod
    async def get_by_id(
        self,
        record_id: str,
        tenant_id: str,
        *,
        canonical_type: str | None = None,
    ) -> NormalizedRecord | None:
        """Retrieves a normalized record by ID and tenant."""
        ...

    @abstractmethod
    async def list_by_source(
        self,
        tenant_id: str,
        canonical_type: str,
        source_id: str,
        connection_id: str | None = None,
    ) -> Sequence[NormalizedRecord]:
        """Lists normalized audit records for a given canonical entity type and source ID."""
        ...

    async def list_records(
        self,
        tenant_id: str,
        *,
        connection_id: str | None = None,
        canonical_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        """Lists normalized canonical records filtered by connection and/or canonical type."""
        ...

    async def list_latest_by_connection_chunk(
        self,
        tenant_id: str,
        *,
        connection_id: str,
        canonical_type: str,
        after_source_id: str | None = None,
        limit: int = 200,
    ) -> Sequence[NormalizedRecord]:
        """Keyset-paginated latest normalized record per distinct source_id."""
        ...

    async def find_dest_ids_by_natural_keys(
        self,
        tenant_id: str,
        *,
        connection_id: str,
        canonical_type: str,
        natural_key_field: str,
        natural_keys: Sequence[str],
    ) -> dict[str, str]:
        """DB-side batched natural-key lookup returning natural_key -> dest source_id."""
        ...

    async def get_by_ids(
        self,
        tenant_id: str,
        *,
        refs_by_type: Mapping[str, Sequence[str]],
        connection_id: str | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> Sequence[NormalizedRecord]:
        """Retrieves normalized records by exact canonical record IDs grouped by canonical_type."""
        ...

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        canonical_types: Sequence[str] | None = None,
        limit: int | None = None,
    ) -> Sequence[NormalizedRecord]:
        """Retrieves normalized records associated with a trace ID (targeted when canonical_types are supplied)."""
        ...
