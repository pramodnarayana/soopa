"""Use Case for deleting a non-referenced As2Connection."""

from __future__ import annotations

import structlog
from seedwork.domain.exceptions import Result

from edi.domain.exceptions import (
    As2ConnectionInUseEdiError,
    As2ConnectionNotFoundEdiError,
    EdiError,
)
from edi.ports.outbound.uow import ControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class DeleteAs2ConnectionUseCase:
    def __init__(self, uow: ControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(
        self,
        tenant_id: str,
        connection_id: str,
        *,
        idempotency_key: str | None = None,
    ) -> Result[None, EdiError]:
        connection = await self._uow.as2_connections.get_by_id(tenant_id, connection_id)
        if connection is None:
            return Result.fail(As2ConnectionNotFoundEdiError.for_id(connection_id, tenant_id))

        if await self._uow.as2_connections.is_referenced_by_routes(tenant_id, connection_id):
            return Result.fail(As2ConnectionInUseEdiError.for_id(connection_id, tenant_id))

        connection.mark_deleted(idempotency_key=idempotency_key)
        await self._uow.as2_connections.delete(connection)

        logger.info(
            "as2_connection_deleted",
            tenant_id=tenant_id,
            as2_connection_id=connection_id,
        )
        return Result.ok(None)
