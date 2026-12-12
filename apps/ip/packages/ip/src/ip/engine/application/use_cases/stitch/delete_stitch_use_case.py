"""Use case for permanently deleting a tenant-owned Stitch from Control Plane PostgreSQL."""

from __future__ import annotations

from dataclasses import dataclass

import structlog

from ip.engine.domain.exceptions import IpError, Result, StitchNotFoundError
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class DeleteStitchCommand:
    """Command to permanently delete a tenant Stitch activation."""

    tenant_id: str
    stitch_id: str


class DeleteStitchUseCase:
    """Permanently deletes a Stitch from Control Plane PostgreSQL and emits its DELETE changelog."""

    def __init__(self, *, uow: IpControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, command: DeleteStitchCommand) -> Result[None, IpError]:
        bound = logger.bind(
            tenant_id=command.tenant_id,
            stitch_id=command.stitch_id,
        )
        bound.info("delete_stitch.received")

        async with self._uow:
            existing = await self._uow.stitches.get_by_id(
                tenant_id=command.tenant_id,
                stitch_id=command.stitch_id,
            )
            if existing is None:
                bound.error("delete_stitch.not_found")
                await self._uow.rollback()
                return Result.err(StitchNotFoundError.for_id(command.stitch_id))

            existing.mark_deleted()
            await self._uow.stitches.delete(existing)
            await self._uow.commit()

        bound.info("delete_stitch.completed", stitch_id=command.stitch_id)
        return Result.ok(None)


__all__ = [
    "DeleteStitchCommand",
    "DeleteStitchUseCase",
]
