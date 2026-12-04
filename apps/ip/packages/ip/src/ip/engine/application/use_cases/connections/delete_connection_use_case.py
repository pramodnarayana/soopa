"""Use case to permanently delete a connection while preserving historical entities & data."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from seedwork.domain.types import JsonValue

from ip.engine.application.responses import ConnectionDTO, ConnectionOperationResultDTO
from ip.engine.domain.connection.enums import EngineConnectorId
from ip.engine.domain.exceptions import ConnectionNotFoundError, IpError, IpErrorCode
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class DeleteConnectionCommand:
    """Command to permanently delete a connection while preserving entities & data."""

    connection_id: str
    tenant_id: str


class DeleteConnectionUseCase:
    """Permanently deletes connection record while keeping entities and data preserved."""

    def __init__(self, uow: IpControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, command: DeleteConnectionCommand) -> ConnectionOperationResultDTO:
        async with self._uow:
            connection = await self._uow.connections.get_by_id(command.connection_id)
            if not connection or connection.tenant_id != command.tenant_id:
                not_found_err = ConnectionNotFoundError.for_id(command.connection_id)
                logger.error(
                    "connection_delete_target_not_found",
                    connection_id=command.connection_id,
                    tenant_id=command.tenant_id,
                    error_code=not_found_err.code.value,
                )
                await self._uow.rollback()
                return ConnectionOperationResultDTO.from_error(not_found_err)

            tenant_stitches = await self._uow.stitches.list_by_tenant(tenant_id=command.tenant_id)
            referencing_stitch_ids: list[str] = [
                s.id
                for s in tenant_stitches
                if s.tenant_id == command.tenant_id and s.target_connection_id == connection.id
            ]
            if referencing_stitch_ids:
                details_ids: list[JsonValue] = list(referencing_stitch_ids)
                conflict_err = IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message=(
                        f"Cannot delete connection '{connection.id}' because it is bound as "
                        f"target_connection_id by stitch(es): {', '.join(referencing_stitch_ids)}."
                    ),
                    http_status=409,
                    details={
                        "connection_id": connection.id,
                        "referencing_stitch_ids": details_ids,
                    },
                )
                logger.error(
                    "connection_delete_blocked_by_stitch_fk",
                    connection_id=connection.id,
                    tenant_id=command.tenant_id,
                    referencing_stitch_ids=referencing_stitch_ids,
                )
                await self._uow.rollback()
                return ConnectionOperationResultDTO.from_error(conflict_err)

            referencing_specs = await self._uow.mapping_specs.list_by_tenant(
                tenant_id=command.tenant_id,
                target_connection_id=connection.id,
            )
            if referencing_specs:
                spec_ids: list[str] = [spec.id for spec in referencing_specs]
                details_spec_ids: list[JsonValue] = list(spec_ids)
                spec_conflict_err = IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message=(
                        f"Cannot delete connection '{connection.id}' because it is bound as "
                        f"target_connection_id by mapping_spec(s): {', '.join(spec_ids)}."
                    ),
                    http_status=409,
                    details={
                        "connection_id": connection.id,
                        "referencing_mapping_spec_ids": details_spec_ids,
                    },
                )
                logger.error(
                    "connection_delete_blocked_by_mapping_spec_fk",
                    connection_id=connection.id,
                    tenant_id=command.tenant_id,
                    referencing_mapping_spec_ids=spec_ids,
                )
                await self._uow.rollback()
                return ConnectionOperationResultDTO.from_error(spec_conflict_err)

            connection.mark_deleted()
            if connection.app_id == EngineConnectorId.WEBHOOK.value:
                endpoints = await self._uow.webhook_endpoints.list_by_tenant(command.tenant_id)
                for ep in endpoints:
                    if ep.bound_connection_id == connection.id:
                        ep.deactivate()
                        await self._uow.webhook_endpoints.save(ep)
            # Explicitly delete any ConnectionPolicy via repository so its DELETE config_changelog
            # delta is emitted before the parent Connection row is deleted.
            await self._uow.connection_policies.delete(command.tenant_id, connection.id)
            await self._uow.connections.delete(connection)
            await self._uow.commit()

            logger.info(
                "connection_deleted",
                connection_id=command.connection_id,
                tenant_id=command.tenant_id,
            )

            return ConnectionOperationResultDTO.ok(ConnectionDTO.from_domain(connection))
