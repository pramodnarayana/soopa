"""Outbound repository port for tenant-owned Stitch persistence in the Control Plane."""

from __future__ import annotations

from typing import Protocol

from ip.engine.domain.stitch.stitch import Stitch, StitchStatus


class StitchRepositoryPort(Protocol):
    """Port for persisting and querying strictly tenant-owned Stitches (`ip.stitches`)."""

    async def save(self, stitch: Stitch) -> None:
        """Upserts a Stitch aggregate and its normalized slot bindings atomically."""
        ...

    async def get_by_id(
        self,
        *,
        tenant_id: str,
        stitch_id: str,
    ) -> Stitch | None:
        """Retrieves a tenant-owned Stitch by ID (`include_shared=False`)."""
        ...

    async def list_by_tenant(
        self,
        *,
        tenant_id: str,
        connection_id: str | None = None,
        blueprint_id: str | None = None,
        status: StitchStatus | None = None,
    ) -> list[Stitch]:
        """Lists strictly tenant-owned Stitches with optional filter predicates."""
        ...

    async def count_active_by_tenant(
        self,
        *,
        tenant_id: str,
    ) -> int:
        """Counts ACTIVE Stitches owned by a tenant."""
        ...

    async def list_for_event(
        self,
        *,
        tenant_id: str,
        canonical_event_type: str,
    ) -> list[Stitch]:
        """Lists all ACTIVE tenant-owned Stitches matching an event type."""
        ...

    async def list_by_mapping_spec_id(
        self,
        *,
        tenant_id: str,
        mapping_spec_id: str,
    ) -> list[Stitch]:
        """Lists all tenant-owned Stitches referencing a specific mapping_spec_id."""
        ...

    async def list_by_connection_id(
        self,
        *,
        tenant_id: str,
        connection_id: str,
    ) -> list[Stitch]:
        """Lists all tenant-owned Stitches binding a connection in any slot or source entity."""
        ...

    async def list_by_source_connection_entity_id(
        self,
        *,
        tenant_id: str,
        connection_entity_id: str,
    ) -> list[Stitch]:
        """Lists all tenant-owned Stitches sourcing a specific ConnectionEntity."""
        ...

    async def delete(self, stitch: Stitch) -> None:
        """Deletes a tenant-owned Stitch aggregate, draining domain events and changelog delta."""
        ...


__all__ = ["StitchRepositoryPort"]
