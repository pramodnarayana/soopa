"""Use cases for introspecting registered Hub-and-Spoke Job Handlers."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from orchestration.domain.handler import HandlerSpec
from orchestration.ports.inbound.handler_registry_port import HandlerRegistryPort

from ip.engine.domain.exceptions import HandlerNotFoundError, IpError, Result

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class HandlerSummaryDTO:
    """Read-only summary of a registered Hub-and-Spoke integration handler."""

    id: str
    name: str
    description: str
    priority: str
    timeout_seconds: int
    tags: tuple[str, ...] = ()


def to_handler_summary_dto(spec: HandlerSpec) -> HandlerSummaryDTO:
    """Projects a domain HandlerSpec into an immutable HandlerSummaryDTO."""
    return HandlerSummaryDTO(
        id=spec.id,
        name=spec.name,
        description=spec.description,
        priority=spec.priority.value,
        timeout_seconds=int(spec.timeout.total_seconds()),
        tags=tuple(spec.tags),
    )


class ListHandlersUseCase:
    """Lists all registered Hub-and-Spoke integration handlers sorted by ID."""

    def __init__(self, *, handler_registry: HandlerRegistryPort) -> None:
        self._handler_registry = handler_registry

    def execute(self) -> tuple[HandlerSummaryDTO, ...]:
        specs = self._handler_registry.list_handlers()
        dtos = [to_handler_summary_dto(spec) for spec in specs]
        dtos.sort(key=lambda item: item.id)
        logger.info("list_handlers.completed", count=len(dtos))
        return tuple(dtos)


@dataclass(frozen=True)
class GetHandlerQuery:
    """Query to retrieve metadata for a single registered Hub-and-Spoke handler."""

    handler_id: str


class GetHandlerUseCase:
    """Retrieves metadata for a specific registered Hub-and-Spoke handler by ID."""

    def __init__(self, *, handler_registry: HandlerRegistryPort) -> None:
        self._handler_registry = handler_registry

    def execute(self, query: GetHandlerQuery) -> Result[HandlerSummaryDTO, IpError]:
        clean_id = query.handler_id.strip()
        spec_res = self._handler_registry.get(clean_id)
        if spec_res.is_err:
            logger.error("get_handler.not_found", handler_id=clean_id)
            return Result.err(HandlerNotFoundError.for_id(clean_id))
        dto = to_handler_summary_dto(spec_res.unwrap())
        logger.info("get_handler.completed", handler_id=dto.id)
        return Result.ok(dto)


__all__ = [
    "GetHandlerQuery",
    "GetHandlerUseCase",
    "HandlerSummaryDTO",
    "ListHandlersUseCase",
    "to_handler_summary_dto",
]
