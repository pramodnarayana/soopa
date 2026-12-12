"""In-memory Data-Plane adapter implementing StitchCatalogRegistryPort (multi-route aware)."""

from __future__ import annotations

from collections.abc import Sequence

from ip.engine.domain.stitch.blueprint import BlueprintEventRoute
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.stitch_catalog_registry_port import (
    StitchCatalogRegistryPort,
)


class InMemoryStitchCatalogRegistry(StitchCatalogRegistryPort):
    """Stores strictly tenant-owned replicated Stitches indexed across all BlueprintEventRoutes."""

    def __init__(self) -> None:
        self._stitches: list[Stitch] = []

    def register_stitch(self, stitch: Stitch) -> None:
        self._stitches = [
            s for s in self._stitches if not (s.id == stitch.id and s.tenant_id == stitch.tenant_id)
        ]
        self._stitches.append(stitch)

    def list_stitch_routes_for_event(
        self,
        *,
        tenant_id: str,
        canonical_event_type: str,
    ) -> Sequence[tuple[Stitch, BlueprintEventRoute]]:
        matched: list[tuple[Stitch, BlueprintEventRoute]] = []
        for stitch in self._stitches:
            if stitch.tenant_id != tenant_id or not stitch.is_active:
                continue
            route = stitch.route_for_event(canonical_event_type)
            if route is not None:
                matched.append((stitch, route))
        return tuple(matched)

    def list_stitches_for_event(
        self,
        *,
        tenant_id: str,
        canonical_event_type: str,
    ) -> Sequence[Stitch]:
        return tuple(
            stitch
            for stitch, _ in self.list_stitch_routes_for_event(
                tenant_id=tenant_id,
                canonical_event_type=canonical_event_type,
            )
        )

    def list_stitches(
        self,
        *,
        tenant_id: str,
    ) -> Sequence[Stitch]:
        return tuple(s for s in self._stitches if s.tenant_id == tenant_id)

    def get_stitch(
        self,
        *,
        tenant_id: str,
        stitch_id: str,
    ) -> Stitch | None:
        for stitch in self._stitches:
            if stitch.id == stitch_id and stitch.tenant_id == tenant_id:
                return stitch
        return None

    def unregister_stitch(
        self,
        *,
        tenant_id: str,
        stitch_id: str,
    ) -> bool:
        before = len(self._stitches)
        self._stitches = [
            s for s in self._stitches if not (s.id == stitch_id and s.tenant_id == tenant_id)
        ]
        return len(self._stitches) < before


__all__ = ["InMemoryStitchCatalogRegistry"]
