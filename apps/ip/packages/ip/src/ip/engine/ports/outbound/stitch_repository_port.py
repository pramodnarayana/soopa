"""Outbound repository port for Stitch persistence in the Control Plane."""

from __future__ import annotations

from typing import Protocol

from ip.engine.domain.stitch.stitch import Stitch


class StitchRepositoryPort(Protocol):
    """Port for persisting and querying Stitch records in the Control Plane (`ip.stitches`)."""

    async def save(self, stitch: Stitch) -> None:
        """Upserts a Stitch record."""
        ...

    async def get_by_id(
        self,
        *,
        tenant_id: str,
        stitch_id: str,
    ) -> Stitch | None:
        """Retrieves a Stitch by ID for a tenant (or platform-shared scope)."""
        ...

    async def get_by_id_global(
        self,
        *,
        stitch_id: str,
    ) -> Stitch | None:
        """Retrieves a Stitch by ID across all tenants for cross-tenant collision detection."""
        ...

    async def list_owned_by_tenant(
        self,
        *,
        tenant_id: str,
    ) -> list[Stitch]:
        """Lists strictly tenant-owned Stitches (excludes platform-shared blueprints)."""
        ...

    async def list_by_tenant(
        self,
        *,
        tenant_id: str,
    ) -> list[Stitch]:
        """Lists all Stitches visible to a tenant (tenant-specific and platform-shared)."""
        ...

    async def count_active_by_tenant(
        self,
        *,
        tenant_id: str,
    ) -> int:
        """Counts active Stitches visible to a tenant after applying tenant overrides."""
        ...

    async def list_for_event(
        self,
        *,
        tenant_id: str,
        canonical_event_type: str,
    ) -> list[Stitch]:
        """Lists all active Stitches matching a tenant (or platform-shared) and canonical_event_type."""
        ...

    async def list_by_mapping_spec_id(
        self,
        *,
        tenant_id: str,
        mapping_spec_id: str,
    ) -> list[Stitch]:
        """Lists all Stitches referencing a specific mapping_spec_id."""
        ...

    async def delete(
        self,
        *,
        tenant_id: str,
        stitch_id: str,
    ) -> None:
        """Deletes a Stitch record for a tenant."""
        ...


__all__ = ["StitchRepositoryPort"]
