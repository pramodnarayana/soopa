"""Outbound port protocol for persisting and querying Data Plane StreamSyncState watermarks."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ip.engine.domain.replication.stream_sync_state import StreamSyncState


class StreamSyncStateRepositoryPort(Protocol):
    """Repository port interface for Tenant Data Plane stream sync watermarks."""

    async def get_by_stream(
        self,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
    ) -> StreamSyncState | None:
        """Retrieves runtime sync watermark state for a single stream."""
        ...

    async def list_by_connection(
        self,
        tenant_id: str,
        connection_id: str,
    ) -> Sequence[StreamSyncState]:
        """Lists runtime sync watermark states for all streams on a connection."""
        ...

    async def list_by_tenant(
        self,
        tenant_id: str,
    ) -> Sequence[StreamSyncState]:
        """Lists all runtime sync watermark states for a tenant."""
        ...

    async def save(self, state: StreamSyncState) -> None:
        """Upserts a StreamSyncState aggregate and drains its domain events into Data Plane outbox."""
        ...

    async def delete_by_stream(
        self,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
    ) -> None:
        """Deletes the runtime sync watermark row for an unsubscribed stream."""
        ...


__all__ = ["StreamSyncStateRepositoryPort"]
