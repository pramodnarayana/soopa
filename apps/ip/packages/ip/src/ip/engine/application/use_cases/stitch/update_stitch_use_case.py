"""Use case for updating mutable Stitch properties."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from seedwork.domain.types import JsonDict

from ip.engine.application.use_cases.stitch.responses import StitchSummaryDTO, to_stitch_dto
from ip.engine.application.use_cases.stitch.validation import (
    validate_built_in_mapped_delivery_requirements,
    validate_mapping_spec_in_uow,
    validate_target_connection_in_uow,
)
from ip.engine.domain.exceptions import (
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
        stitch: Stitch,
        target_connection_id: str | None | _UnsetType,
        mapping_spec_id: str | None | _UnsetType,
        is_activating: bool,
    ) -> Result[None, IpError]:
        effective_target_conn = (
            stitch.target_connection_id
            if isinstance(target_connection_id, _UnsetType)
            else target_connection_id
        )
        effective_mapping_spec = (
            stitch.mapping_spec_id if isinstance(mapping_spec_id, _UnsetType) else mapping_spec_id
        )
        built_in_res = validate_built_in_mapped_delivery_requirements(
            target_workflow_id=stitch.target_workflow_id,
            target_connection_id=effective_target_conn,
            mapping_spec_id=effective_mapping_spec,
        )
        if built_in_res.is_err:
            return built_in_res

        if effective_target_conn is not None and (
            not isinstance(target_connection_id, _UnsetType) or is_activating
        ):
            conn_res = await validate_target_connection_in_uow(
                uow,
                tenant_id=tenant_id,
                target_connection_id=effective_target_conn,
            )
            if conn_res.is_err:
                return conn_res

        if effective_mapping_spec is not None and (
            not isinstance(mapping_spec_id, _UnsetType)
            or not isinstance(target_connection_id, _UnsetType)
            or is_activating
        ):
            spec_res = await validate_mapping_spec_in_uow(
                uow,
                tenant_id=tenant_id,
                mapping_spec_id=effective_mapping_spec,
                canonical_event_type=stitch.canonical_event_type,
                target_connection_id=effective_target_conn,
            )
            if spec_res.is_err:
                return spec_res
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
                is_activating = bool(command.is_active is True and not stitch.is_active)
                ref_res = await self._validate_updated_references(
                    self._uow,
                    tenant_id=command.tenant_id,
                    stitch=stitch,
                    target_connection_id=normalized_target_conn,
                    mapping_spec_id=normalized_mapping_spec,
                    is_activating=is_activating,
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

            effective_target_conn = (
                stitch.target_connection_id
                if isinstance(normalized_target_conn, _UnsetType)
                else normalized_target_conn
            )
            effective_mapping_spec = (
                stitch.mapping_spec_id
                if isinstance(normalized_mapping_spec, _UnsetType)
                else normalized_mapping_spec
            )
            built_in_res = validate_built_in_mapped_delivery_requirements(
                target_workflow_id=stitch.target_workflow_id,
                target_connection_id=effective_target_conn,
                mapping_spec_id=effective_mapping_spec,
            )
            if built_in_res.is_err:
                return Result.err(built_in_res.unwrap_err())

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
