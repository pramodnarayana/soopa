"""Use case for updating mutable Stitch properties."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from seedwork.domain.types import JsonDict

from ip.engine.application.use_cases.stitch.responses import StitchSummaryDTO, to_stitch_dto
from ip.engine.domain.connection.enums import ConnectionStatus
from ip.engine.domain.exceptions import (
    ConnectionNotFoundError,
    IpError,
    IpErrorCode,
    Result,
    StitchNotFoundError,
)
from ip.engine.domain.stitch.filter_predicate import ConditionGroup, StitchCondition
from ip.engine.domain.stitch.stitch import UNSET, Stitch, _UnsetType
from ip.engine.ports.outbound.stitch_catalog_registry_port import StitchCatalogRegistryPort
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdateStitchCommand:
    """Command to update mutable Stitch properties (name, description, target_connection_id, mapping_spec_id, condition, state)."""

    tenant_id: str
    stitch_id: str
    name: str | None = None
    description: str | None = None
    target_connection_id: str | None | _UnsetType = UNSET
    mapping_spec_id: str | None | _UnsetType = UNSET
    condition: JsonDict | None | _UnsetType = UNSET
    is_active: bool | None = None


class UpdateStitchUseCase:
    """Updates mutable configuration or activation state of an existing tenant-owned Stitch."""

    def __init__(
        self,
        *,
        stitch_catalog: StitchCatalogRegistryPort,
        uow: IpControlPlaneUnitOfWorkPort | None = None,
    ) -> None:
        self._stitch_catalog = stitch_catalog
        self._uow = uow

    @staticmethod
    def _normalize_optional_id(val: str | None | _UnsetType) -> str | None | _UnsetType:
        if isinstance(val, _UnsetType) or val is None:
            return val
        stripped = val.strip()
        return stripped if stripped else None

    @staticmethod
    async def _validate_updated_references(
        uow: IpControlPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        target_connection_id: str | None | _UnsetType,
        mapping_spec_id: str | None | _UnsetType,
    ) -> Result[None, IpError]:
        if not isinstance(target_connection_id, _UnsetType) and target_connection_id is not None:
            conn = await uow.connections.get_by_id(target_connection_id)
            if conn is None or conn.tenant_id != tenant_id:
                return Result.err(ConnectionNotFoundError.for_id(target_connection_id))
            if conn.status != ConnectionStatus.ACTIVE:
                return Result.err(
                    IpError(
                        code=IpErrorCode.VALIDATION_FAILED,
                        message=(
                            f"Target connection '{target_connection_id}' is not ACTIVE "
                            f"(current status: {conn.status.value})."
                        ),
                        http_status=422,
                        details={
                            "target_connection_id": target_connection_id,
                            "status": conn.status.value,
                        },
                    )
                )
        if not isinstance(mapping_spec_id, _UnsetType) and mapping_spec_id is not None:
            spec = await uow.mapping_specs.get_by_id(
                tenant_id=tenant_id,
                mapping_spec_id=mapping_spec_id,
            )
            if spec is None:
                return Result.err(
                    IpError(
                        code=IpErrorCode.VALIDATION_FAILED,
                        message=f"MappingSpec '{mapping_spec_id}' not found for tenant.",
                        http_status=404,
                        details={"mapping_spec_id": mapping_spec_id, "tenant_id": tenant_id},
                    )
                )
        return Result.ok(None)

    async def execute(self, command: UpdateStitchCommand) -> Result[StitchSummaryDTO, IpError]:
        bound = logger.bind(
            tenant_id=command.tenant_id,
            stitch_id=command.stitch_id,
        )
        bound.info("update_stitch.received")

        normalized_target_conn = self._normalize_optional_id(command.target_connection_id)
        normalized_mapping_spec = self._normalize_optional_id(command.mapping_spec_id)

        parsed_condition: StitchCondition | None | _UnsetType
        if isinstance(command.condition, _UnsetType) or command.condition is None:
            parsed_condition = command.condition
        else:
            parsed = ConditionGroup.from_dict(command.condition)
            if parsed.is_err:
                err = parsed.unwrap_err()
                return Result.err(
                    IpError(
                        code=IpErrorCode.VALIDATION_FAILED,
                        message=err.message,
                        http_status=422,
                    )
                )
            parsed_condition = parsed.unwrap()

        stitch: Stitch | None = None
        if self._uow is not None:
            async with self._uow:
                stitch = await self._uow.stitches.get_by_id(
                    tenant_id=command.tenant_id,
                    stitch_id=command.stitch_id,
                )
                if stitch is None or stitch.tenant_id != command.tenant_id:
                    bound.error("update_stitch.not_found_or_not_owned")
                    await self._uow.rollback()
                    return Result.err(StitchNotFoundError.for_id(command.stitch_id))
                ref_res = await self._validate_updated_references(
                    self._uow,
                    tenant_id=command.tenant_id,
                    target_connection_id=normalized_target_conn,
                    mapping_spec_id=normalized_mapping_spec,
                )
                if ref_res.is_err:
                    await self._uow.rollback()
                    return Result.err(ref_res.unwrap_err())
                stitch.update_metadata(
                    name=command.name,
                    description=command.description,
                    target_connection_id=normalized_target_conn,
                    mapping_spec_id=normalized_mapping_spec,
                    condition=parsed_condition,
                    is_active=command.is_active,
                )
                await self._uow.stitches.save(stitch)
                await self._uow.commit()
        else:
            stitch = self._stitch_catalog.get_stitch(
                tenant_id=command.tenant_id,
                stitch_id=command.stitch_id,
            )
            if stitch is None or stitch.tenant_id != command.tenant_id:
                bound.error("update_stitch.not_found")
                return Result.err(StitchNotFoundError.for_id(command.stitch_id))

            stitch.update_metadata(
                name=command.name,
                description=command.description,
                target_connection_id=normalized_target_conn,
                mapping_spec_id=normalized_mapping_spec,
                condition=parsed_condition,
                is_active=command.is_active,
            )

        self._stitch_catalog.register_stitch(stitch)
        bound.info(
            "update_stitch.completed",
            stitch_id=stitch.id,
            is_active=stitch.is_active,
            mapping_spec_id=stitch.mapping_spec_id,
        )
        return Result.ok(to_stitch_dto(stitch))


__all__ = [
    "UpdateStitchCommand",
    "UpdateStitchUseCase",
]
