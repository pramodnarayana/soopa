"""Use case for listing tenant-owned Stitches from Control Plane PostgreSQL."""

from __future__ import annotations

from dataclasses import dataclass

import structlog

from ip.engine.application.use_cases.stitch.responses import StitchSummaryDTO, to_stitch_dto
from ip.engine.domain.stitch.stitch import StitchStatus
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ListStitchesQuery:
    """Query to list tenant Stitches with optional connection, blueprint, and status filters."""

    tenant_id: str
    connection_id: str | None = None
    blueprint_id: str | None = None
    status: StitchStatus | None = None


class ListStitchesUseCase:
    """Lists all tenant-owned Stitches strictly from Control Plane PostgreSQL."""

    def __init__(self, *, uow: IpControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, query: ListStitchesQuery) -> tuple[StitchSummaryDTO, ...]:
        async with self._uow:
            if query.connection_id and query.connection_id.strip():
                db_stitches = await self._uow.stitches.list_by_connection_id(
                    tenant_id=query.tenant_id,
                    connection_id=query.connection_id.strip(),
                )
            else:
                db_stitches = await self._uow.stitches.list_by_tenant(
                    tenant_id=query.tenant_id,
                )

        filtered = []
        for stitch in db_stitches:
            if query.blueprint_id and stitch.blueprint_id != query.blueprint_id.strip():
                continue
            if query.status is not None and stitch.status is not query.status:
                continue
            filtered.append(stitch)

        ordered = sorted(filtered, key=lambda s: s.id)
        dtos = tuple(to_stitch_dto(s) for s in ordered)
        logger.info(
            "list_stitches.completed",
            tenant_id=query.tenant_id,
            count=len(dtos),
        )
        return dtos


__all__ = [
    "ListStitchesQuery",
    "ListStitchesUseCase",
]
