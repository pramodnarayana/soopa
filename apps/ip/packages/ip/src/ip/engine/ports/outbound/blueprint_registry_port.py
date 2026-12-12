"""Outbound read-only registry port for IP Workflow Blueprint manifests."""

from __future__ import annotations

from typing import Protocol

from ip.engine.domain.stitch.blueprint import BlueprintManifest


class BlueprintRegistryPort(Protocol):
    """Port exposing code-authored BlueprintManifest contracts to Application use cases."""

    def list_public(self) -> tuple[BlueprintManifest, ...]:
        """Lists all PUBLIC Blueprints selectable in the tenant Stitch catalog."""
        ...

    def get_public(self, blueprint_id: str) -> BlueprintManifest | None:
        """Retrieves a single PUBLIC Blueprint by ID (returns None for INTERNAL or unknown IDs)."""
        ...

    def get_any(self, blueprint_id: str) -> BlueprintManifest | None:
        """Retrieves any registered Blueprint (PUBLIC or INTERNAL) for internal routing/validation."""
        ...


__all__ = ["BlueprintRegistryPort"]
