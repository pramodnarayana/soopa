"""Use case for retrieving a single tenant-owned Stitch by ID from Control Plane PostgreSQL."""

from __future__ import annotations

from dataclasses import dataclass

from ip.engine.application.use_cases.stitch.responses import StitchSummaryDTO, to_stitch_dto
from ip.engine.domain.exceptions import IpError, Result, StitchNotFoundError
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort


@dataclass(frozen=True)
class GetStitchQuery:
    """Query to fetch a single Stitch by ID for a tenant."""

    tenant_id: str
    stitch_id: str


class GetStitchUseCase:
    """Retrieves a single tenant-owned Stitch strictly from Control Plane PostgreSQL."""

    def __init__(self, *, uow: IpControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, query: GetStitchQuery) -> Result[StitchSummaryDTO, IpError]:
        async with self._uow:
            stitch = await self._uow.stitches.get_by_id(
                tenant_id=query.tenant_id,
                stitch_id=query.stitch_id,
            )
            if stitch is not None:
                return Result.ok(to_stitch_dto(stitch))
        return Result.err(StitchNotFoundError.for_id(query.stitch_id))


__all__ = [
    "GetStitchQuery",
    "GetStitchUseCase",
]
