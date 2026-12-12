"""Port contract for storing and querying GlobalEntityMap (GEM) crosswalk entities."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ip.engine.domain.normalization.normalized_record import GlobalEntityMap


class GlobalEntityMapRepositoryPort(Protocol):
    """Outbound repository port for cross-system GlobalEntityMap identity resolution."""

    async def save(self, entity_map: GlobalEntityMap) -> None:
        """Persists or updates a GlobalEntityMap crosswalk entry."""
        ...

    async def get_by_id(
        self,
        tenant_id: str,
        gem_id: str,
    ) -> GlobalEntityMap | None:
        """Retrieves a GlobalEntityMap entry by its primary ID and tenant scope."""
        ...

    async def get_by_source(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
    ) -> GlobalEntityMap | None:
        """Resolves a GlobalEntityMap entry by its source system composite key."""
        ...

    async def get_by_source_and_dest(
        self,
        tenant_id: str,
        entity_domain: str,
        source_connection_id: str,
        source_entity_id: str,
        dest_connection_id: str,
    ) -> GlobalEntityMap | None:
        """Resolves a GlobalEntityMap entry scoped to a specific destination connection."""
        ...

    async def get_by_canonical_id(
        self,
        tenant_id: str,
        canonical_id: str,
    ) -> Sequence[GlobalEntityMap]:
        """Resolves all GlobalEntityMap entries associated with the given canonical ID."""
        ...

    async def list_by_natural_key(
        self,
        tenant_id: str,
        entity_domain: str,
        natural_key: str,
    ) -> Sequence[GlobalEntityMap]:
        """Resolves GlobalEntityMap entries sharing a business natural key within a domain."""
        ...

    async def list_entries(
        self,
        tenant_id: str,
        *,
        entity_domain: str | None = None,
        source_connection_id: str | None = None,
        dest_connection_id: str | None = None,
        match_status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[GlobalEntityMap]:
        """Lists GlobalEntityMap entries filtered by domain, connections, and match status."""
        ...

    async def list_by_source_ids(
        self,
        tenant_id: str,
        *,
        entity_domain: str,
        source_connection_id: str,
        source_entity_ids: Sequence[str],
    ) -> Sequence[GlobalEntityMap]:
        """Batch-fetches GlobalEntityMap entries for a chunk of source entity IDs."""
        ...

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[GlobalEntityMap]:
        """Resolves GlobalEntityMap entries created or updated under a trace ID."""
        ...
