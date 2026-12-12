"""Use case for listing PUBLIC Workflow Blueprints in the tenant catalog."""

from __future__ import annotations

from dataclasses import dataclass

import structlog

from ip.engine.application.use_cases.stitch.responses import (
    BlueprintSummaryDTO,
    to_blueprint_dto,
)
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ListBlueprintsQuery:
    """Query to list PUBLIC Workflow Blueprints with optional category, lane, and text filters."""

    tenant_id: str
    category: str | None = None
    processing_lane: str | None = None
    search: str | None = None


class ListBlueprintsUseCase:
    """Lists all PUBLIC code-authored Workflow Blueprints selectable by tenant operators."""

    def __init__(self, *, blueprint_registry: BlueprintRegistryPort) -> None:
        self._blueprint_registry = blueprint_registry

    def execute(self, query: ListBlueprintsQuery) -> tuple[BlueprintSummaryDTO, ...]:
        category_filter = query.category.strip().lower() if query.category else None
        lane_filter = query.processing_lane.strip().upper() if query.processing_lane else None
        search_filter = query.search.strip().lower() if query.search else None

        results: list[BlueprintSummaryDTO] = []
        for manifest in self._blueprint_registry.list_public():
            if category_filter and manifest.category.strip().lower() != category_filter:
                continue
            if lane_filter and manifest.processing_lane.value != lane_filter:
                continue
            if search_filter:
                haystack = f"{manifest.name} {manifest.description} {manifest.category}".lower()
                if search_filter not in haystack:
                    continue
            results.append(to_blueprint_dto(manifest))

        results.sort(key=lambda b: (b.category.lower(), b.name.lower(), b.id))
        logger.info(
            "list_blueprints.completed",
            tenant_id=query.tenant_id,
            count=len(results),
        )
        return tuple(results)


__all__ = [
    "ListBlueprintsQuery",
    "ListBlueprintsUseCase",
]
