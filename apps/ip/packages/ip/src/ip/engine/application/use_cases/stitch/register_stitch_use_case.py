"""Use case for creating a tenant Stitch activation from a PUBLIC Workflow Blueprint."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import structlog
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id

from ip.engine.application.use_cases.stitch.responses import StitchSummaryDTO, to_stitch_dto
from ip.engine.application.use_cases.stitch.validation import (
    resolve_and_validate_trigger_in_uow,
    resolve_public_blueprint,
    validate_mapping_spec_in_uow,
    validate_stitch_bindings_in_uow,
)
from ip.engine.domain.enums import IpIdPrefix
from ip.engine.domain.exceptions import IpError, IpErrorCode, Result
from ip.engine.domain.stitch.filter_predicate import ConditionGroup, StitchCondition
from ip.engine.domain.stitch.stitch import Stitch, StitchStatus, normalize_bindings
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort
from ip.engine.ports.outbound.catalog_registry_port import CatalogRegistryPort
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class RegisterStitchCommand:
    """Command to create a new tenant Stitch activation for a PUBLIC Blueprint."""

    tenant_id: str
    blueprint_id: str
    name: str = ""
    description: str = ""
    bindings: Mapping[str, Sequence[str]] = field(default_factory=dict)
    source_connection_entity_id: str | None = None
    mapping_spec_id: str | None = None
    condition: JsonDict | None = None
    config: JsonDict = field(default_factory=dict)
    status: StitchStatus = StitchStatus.ACTIVE


class RegisterStitchUseCase:
    """Validates and persists a tenant Stitch activation strictly in Control Plane PostgreSQL."""

    def __init__(
        self,
        *,
        uow: IpControlPlaneUnitOfWorkPort,
        blueprint_registry: BlueprintRegistryPort,
        catalog_registry: CatalogRegistryPort | None = None,
    ) -> None:
        self._uow = uow
        self._blueprint_registry = blueprint_registry
        self._catalog_registry = catalog_registry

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

    async def execute(self, command: RegisterStitchCommand) -> Result[StitchSummaryDTO, IpError]:
        blueprint_id = command.blueprint_id.strip()
        bound = logger.bind(
            tenant_id=command.tenant_id,
            blueprint_id=blueprint_id,
            status=command.status.value,
        )
        bound.info("register_stitch.received")

        blueprint_res = resolve_public_blueprint(self._blueprint_registry, blueprint_id)
        if blueprint_res.is_err:
            err = blueprint_res.unwrap_err()
            bound.error("register_stitch.blueprint_rejected", error_code=err.code.value)
            return Result.err(err)
        blueprint = blueprint_res.unwrap()

        config_res = blueprint.validate_config(command.config)
        if config_res.is_err:
            err = config_res.unwrap_err()
            bound.error("register_stitch.invalid_config", error_code=err.code.value)
            return Result.err(err)
        validated_config = config_res.unwrap()

        parsed_condition: StitchCondition | None = None
        if command.condition is not None:
            cond_res = self._parse_condition(command.condition)
            if cond_res.is_err:
                return Result.err(cond_res.unwrap_err())
            parsed_condition = cond_res.unwrap()

        normalized_bindings = normalize_bindings(command.bindings)
        clean_mapping_spec = (
            command.mapping_spec_id.strip()
            if command.mapping_spec_id and command.mapping_spec_id.strip()
            else None
        )

        async with self._uow:
            bindings_res = await validate_stitch_bindings_in_uow(
                self._uow,
                tenant_id=command.tenant_id,
                blueprint=blueprint,
                bindings=normalized_bindings,
                target_status=command.status,
                catalog_registry=self._catalog_registry,
            )
            if bindings_res.is_err:
                await self._uow.rollback()
                return Result.err(bindings_res.unwrap_err())

            trigger_res = await resolve_and_validate_trigger_in_uow(
                self._uow,
                tenant_id=command.tenant_id,
                blueprint=blueprint,
                source_connection_entity_id=command.source_connection_entity_id,
                target_status=command.status,
            )
            if trigger_res.is_err:
                await self._uow.rollback()
                return Result.err(trigger_res.unwrap_err())
            trigger = trigger_res.unwrap()

            if clean_mapping_spec is not None:
                spec_res = await validate_mapping_spec_in_uow(
                    self._uow,
                    tenant_id=command.tenant_id,
                    blueprint=blueprint,
                    mapping_spec_id=clean_mapping_spec,
                    canonical_event_type=trigger.canonical_event_type,
                    bindings=normalized_bindings,
                )
                if spec_res.is_err:
                    await self._uow.rollback()
                    return Result.err(spec_res.unwrap_err())

            stitch = Stitch(
                id=generate_id(IpIdPrefix.STITCH.value),
                tenant_id=command.tenant_id,
                blueprint_id=blueprint.id,
                blueprint_version=blueprint.version,
                canonical_event_type=trigger.canonical_event_type,
                status=command.status,
                name=command.name.strip() or blueprint.name,
                description=command.description.strip(),
                bindings=normalized_bindings,
                source_connection_entity_id=trigger.source_connection_entity_id,
                source_canonical_type=trigger.source_canonical_type,
                mapping_spec_id=clean_mapping_spec,
                condition=parsed_condition,
                config=validated_config,
                idempotency_key_field=trigger.idempotency_key_field,
                concurrency_key_field=trigger.concurrency_key_field,
                event_routes=trigger.event_routes,
            )
            stitch.record_registered()
            await self._uow.stitches.save(stitch)
            await self._uow.commit()

        bound.info("register_stitch.completed", stitch_id=stitch.id)
        return Result.ok(to_stitch_dto(stitch))


__all__ = [
    "RegisterStitchCommand",
    "RegisterStitchUseCase",
]
