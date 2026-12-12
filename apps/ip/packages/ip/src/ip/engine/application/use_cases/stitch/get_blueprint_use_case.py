"""Use case for retrieving a single PUBLIC Workflow Blueprint manifest by ID."""

from __future__ import annotations

from dataclasses import dataclass

import structlog

from ip.engine.application.use_cases.stitch.responses import (
    BlueprintSummaryDTO,
    to_blueprint_dto,
)
from ip.engine.domain.exceptions import (
    BlueprintInternalNotSelectableError,
    BlueprintNotFoundError,
    IpError,
    Result,
)
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class GetBlueprintQuery:
    """Query to fetch a single PUBLIC Workflow Blueprint manifest by ID."""

    tenant_id: str
    blueprint_id: str


class GetBlueprintUseCase:
    """Retrieves a single PUBLIC Blueprint manifest; rejects INTERNAL child handlers cleanly."""

    def __init__(self, *, blueprint_registry: BlueprintRegistryPort) -> None:
        self._blueprint_registry = blueprint_registry

    def execute(self, query: GetBlueprintQuery) -> Result[BlueprintSummaryDTO, IpError]:
        blueprint_id = query.blueprint_id.strip()
        manifest = self._blueprint_registry.get_public(blueprint_id)
        if manifest is not None:
            return Result.ok(to_blueprint_dto(manifest))

        internal_or_missing = self._blueprint_registry.get_any(blueprint_id)
        if internal_or_missing is not None:
            logger.error(
                "get_blueprint.internal_not_selectable",
                tenant_id=query.tenant_id,
                blueprint_id=blueprint_id,
            )
            return Result.err(BlueprintInternalNotSelectableError.for_id(blueprint_id))

        logger.error(
            "get_blueprint.not_found",
            tenant_id=query.tenant_id,
            blueprint_id=blueprint_id,
        )
        return Result.err(BlueprintNotFoundError.for_id(blueprint_id))


__all__ = [
    "GetBlueprintQuery",
    "GetBlueprintUseCase",
]
