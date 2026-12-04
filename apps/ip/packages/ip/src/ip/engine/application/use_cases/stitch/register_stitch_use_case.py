"""Use case for registering or updating a Stitch for a tenant."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from identity.domain.identity_context import PLATFORM_TENANT_ID
from orchestration.ports.inbound.handler_registry_port import HandlerRegistryPort
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id
from structlog.typing import FilteringBoundLogger

from ip.engine.application.use_cases.stitch.responses import StitchSummaryDTO, to_stitch_dto
from ip.engine.application.use_cases.stitch.validation import (
    validate_built_in_mapped_delivery_requirements,
    validate_mapping_spec_in_uow,
    validate_target_connection_in_uow,
)
from ip.engine.domain.enums import IpIdPrefix
from ip.engine.domain.exceptions import (
    HandlerNotFoundError,
    InvalidConnectionConfigError,
    IpError,
    IpErrorCode,
    Result,
)
from ip.engine.domain.stitch.filter_predicate import ConditionGroup, StitchCondition
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.stitch_catalog_registry_port import StitchCatalogRegistryPort
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class RegisterStitchCommand:
    """Command to register or update a Stitch for a tenant."""

    tenant_id: str
    canonical_event_type: str
    target_workflow_id: str
    name: str = ""
    description: str = ""
    target_connection_id: str | None = None
    mapping_spec_id: str | None = None
    stitch_id: str | None = None
    condition: JsonDict | None = None
    is_active: bool = True
    idempotency_key_field: str = ""
    concurrency_key_field: str = ""
    linked_stitch_id: str | None = None


class RegisterStitchUseCase:
    """Validates and persists a Stitch connecting a Canonical Event to an automated handler."""

    def __init__(
        self,
        *,
        stitch_catalog: StitchCatalogRegistryPort,
        handler_registry: HandlerRegistryPort,
        uow: IpControlPlaneUnitOfWorkPort | None = None,
    ) -> None:
        self._stitch_catalog = stitch_catalog
        self._handler_registry = handler_registry
        self._uow = uow

    @staticmethod
    def _parse_condition(raw: JsonDict) -> Result[StitchCondition, IpError]:
        parsed = ConditionGroup.from_dict(raw)
        if parsed.is_err:
            err = parsed.unwrap_err()
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message=err.message,
                    http_status=422,
                )
            )
        return Result.ok(parsed.unwrap())

    @staticmethod
    async def _validate_references_in_uow(
        uow: IpControlPlaneUnitOfWorkPort,
        *,
        tenant_id: str,
        canonical_event_type: str,
        target_workflow_id: str,
        target_connection_id: str | None,
        mapping_spec_id: str | None,
    ) -> Result[None, IpError]:
        built_in_res = validate_built_in_mapped_delivery_requirements(
            target_workflow_id=target_workflow_id,
            target_connection_id=target_connection_id,
            mapping_spec_id=mapping_spec_id,
        )
        if built_in_res.is_err:
            return built_in_res
        if target_connection_id is not None:
            conn_res = await validate_target_connection_in_uow(
                uow,
                tenant_id=tenant_id,
                target_connection_id=target_connection_id,
            )
            if conn_res.is_err:
                return conn_res
        if mapping_spec_id is not None:
            spec_res = await validate_mapping_spec_in_uow(
                uow,
                tenant_id=tenant_id,
                mapping_spec_id=mapping_spec_id,
                canonical_event_type=canonical_event_type,
                target_connection_id=target_connection_id,
            )
            if spec_res.is_err:
                return spec_res
        return Result.ok(None)

    @staticmethod
    async def _check_collision_in_uow(
        uow: IpControlPlaneUnitOfWorkPort,
        *,
        stitch_id: str,
        tenant_id: str,
        bound: FilteringBoundLogger,
    ) -> Result[None, IpError]:
        existing = await uow.stitches.get_by_id_global(stitch_id=stitch_id)
        if (
            existing is not None
            and existing.tenant_id != tenant_id
            and existing.tenant_id != PLATFORM_TENANT_ID
        ):
            bound.error(
                "register_stitch.cross_tenant_collision",
                existing_tenant_id=existing.tenant_id,
            )
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message=f"Stitch '{stitch_id}' already exists and belongs to another tenant.",
                    http_status=409,
                    details={"stitch_id": stitch_id, "tenant_id": tenant_id},
                )
            )
        return Result.ok(None)

    def _check_collision_in_catalog(
        self,
        *,
        stitch_id: str,
        tenant_id: str,
        bound: FilteringBoundLogger,
    ) -> Result[None, IpError]:
        existing_in_mem = self._stitch_catalog.find_any_stitch_by_id(stitch_id=stitch_id)
        if (
            existing_in_mem is not None
            and existing_in_mem.tenant_id != tenant_id
            and existing_in_mem.tenant_id != PLATFORM_TENANT_ID
        ):
            bound.error(
                "register_stitch.cross_tenant_collision",
                existing_tenant_id=existing_in_mem.tenant_id,
            )
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message=f"Stitch '{stitch_id}' already exists and belongs to another tenant.",
                    http_status=409,
                    details={"stitch_id": stitch_id, "tenant_id": tenant_id},
                )
            )
        return Result.ok(None)

    async def _persist_stitch(
        self,
        *,
        stitch: Stitch,
        explicit_stitch_id: str | None,
        bound: FilteringBoundLogger,
    ) -> Result[None, IpError]:
        if self._uow is not None:
            async with self._uow:
                if explicit_stitch_id is not None:
                    collision_res = await self._check_collision_in_uow(
                        self._uow,
                        stitch_id=stitch.id,
                        tenant_id=stitch.tenant_id,
                        bound=bound,
                    )
                    if collision_res.is_err:
                        await self._uow.rollback()
                        return Result.err(collision_res.unwrap_err())
                ref_res = await self._validate_references_in_uow(
                    self._uow,
                    tenant_id=stitch.tenant_id,
                    canonical_event_type=stitch.canonical_event_type,
                    target_workflow_id=stitch.target_workflow_id,
                    target_connection_id=stitch.target_connection_id,
                    mapping_spec_id=stitch.mapping_spec_id,
                )
                if ref_res.is_err:
                    await self._uow.rollback()
                    return Result.err(ref_res.unwrap_err())
                await self._uow.stitches.save(stitch)
                await self._uow.commit()
            return Result.ok(None)
        built_in_res = validate_built_in_mapped_delivery_requirements(
            target_workflow_id=stitch.target_workflow_id,
            target_connection_id=stitch.target_connection_id,
            mapping_spec_id=stitch.mapping_spec_id,
        )
        if built_in_res.is_err:
            return built_in_res
        if explicit_stitch_id is not None:
            return self._check_collision_in_catalog(
                stitch_id=stitch.id,
                tenant_id=stitch.tenant_id,
                bound=bound,
            )
        return Result.ok(None)

    async def execute(self, command: RegisterStitchCommand) -> Result[StitchSummaryDTO, IpError]:
        target_wf_id = command.target_workflow_id.strip()
        bound = logger.bind(
            tenant_id=command.tenant_id,
            target_workflow_id=target_wf_id,
            canonical_event_type=command.canonical_event_type,
        )
        bound.info("register_stitch.received")

        if not command.canonical_event_type.strip():
            bound.error("register_stitch.empty_event_type")
            return Result.err(
                InvalidConnectionConfigError(
                    field_name="canonical_event_type",
                    message="canonical_event_type must not be empty.",
                )
            )

        if not target_wf_id:
            bound.error("register_stitch.empty_target_workflow_id")
            return Result.err(
                InvalidConnectionConfigError(
                    field_name="target_workflow_id",
                    message="target_workflow_id must not be empty.",
                )
            )

        handler_res = self._handler_registry.get(target_wf_id)
        if handler_res.is_err:
            bound.error("register_stitch.handler_not_found")
            return Result.err(HandlerNotFoundError.for_id(target_wf_id))

        explicit_stitch_id = (
            command.stitch_id.strip() if command.stitch_id and command.stitch_id.strip() else None
        )
        stitch_id = explicit_stitch_id or generate_id(IpIdPrefix.STITCH.value)

        parsed_condition: StitchCondition | None = None
        if command.condition is not None:
            cond_res = self._parse_condition(command.condition)
            if cond_res.is_err:
                return Result.err(cond_res.unwrap_err())
            parsed_condition = cond_res.unwrap()

        clean_target_conn = (
            command.target_connection_id.strip()
            if command.target_connection_id and command.target_connection_id.strip()
            else None
        )
        clean_mapping_spec = (
            command.mapping_spec_id.strip()
            if command.mapping_spec_id and command.mapping_spec_id.strip()
            else None
        )
        stitch = Stitch(
            id=stitch_id,
            tenant_id=command.tenant_id,
            canonical_event_type=command.canonical_event_type.strip(),
            target_workflow_id=target_wf_id,
            name=command.name.strip(),
            description=command.description.strip(),
            target_connection_id=clean_target_conn,
            mapping_spec_id=clean_mapping_spec,
            condition=parsed_condition,
            is_active=command.is_active,
            idempotency_key_field=command.idempotency_key_field,
            concurrency_key_field=command.concurrency_key_field,
            linked_stitch_id=command.linked_stitch_id,
        )
        stitch.record_registered()
        persist_res = await self._persist_stitch(
            stitch=stitch,
            explicit_stitch_id=explicit_stitch_id,
            bound=bound,
        )
        if persist_res.is_err:
            return Result.err(persist_res.unwrap_err())
        self._stitch_catalog.register_stitch(stitch)
        bound.info("register_stitch.completed", stitch_id=stitch.id)
        return Result.ok(to_stitch_dto(stitch))


__all__ = [
    "RegisterStitchCommand",
    "RegisterStitchUseCase",
]
