"""Outbound port protocol for persisting and querying Data Plane SyncRun aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from ip.engine.domain.replication.sync_run import SyncRun


class SyncRunRepositoryPort(Protocol):
    """Repository port interface for Tenant Data Plane pull synchronization runs."""

    async def get_by_id(self, run_id: str, tenant_id: str) -> SyncRun | None:
        """Retrieves a sync run by its unique identifier and tenant."""
        ...

    async def get_by_trace_id(self, trace_id: str, tenant_id: str) -> Sequence[SyncRun]:
        """Retrieves sync runs associated with a trace identifier in the tenant Data Plane."""
        ...

    async def get_active_run(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> SyncRun | None:
        """Retrieves the active (PENDING or RUNNING) sync run for a stream, if one exists."""
        ...

    async def get_active_run_for_update(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> SyncRun | None:
        """Retrieves and row-locks the active (PENDING or RUNNING) sync run for a stream."""
        ...

    async def list_active_by_tenant(self, tenant_id: str) -> Sequence[SyncRun]:
        """Lists all currently PENDING or RUNNING sync runs for a tenant."""
        ...

    async def list_stale_active_runs(
        self,
        tenant_id: str,
        *,
        pending_before: datetime,
        running_before: datetime,
    ) -> Sequence[SyncRun]:
        """Lists PENDING runs older than `pending_before` or RUNNING runs stale past `running_before`."""
        ...

    async def get_latest_generation_id(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> int:
        """Retrieves the highest generation_id recorded for a stream (defaults to 0)."""
        ...

    async def list_by_connection(
        self,
        tenant_id: str,
        connection_id: str,
        limit: int = 50,
    ) -> Sequence[SyncRun]:
        """Lists recent sync runs for a connection, ordered newest first."""
        ...

    async def save(self, run: SyncRun) -> None:
        """Persists or updates a sync run, draining domain events and Data Plane trace events."""
        ...
