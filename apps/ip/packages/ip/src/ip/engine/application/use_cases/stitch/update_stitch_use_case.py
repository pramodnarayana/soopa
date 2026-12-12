"""Use case for updating mutable properties and lifecycle state of a tenant Stitch activation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import structlog
from seedwork.domain.types import JsonDict

from ip.engine.application.use_cases.stitch.responses import StitchSummaryDTO, to_stitch_dto
from ip.engine.application.use_cases.stitch.validation import (
    resolve_and_validate_trigger_in_uow,
    resolve_public_blueprint,
    validate_mapping_spec_in_uow,
    validate_stitch_bindings_in_uow,
)
from ip.engine.domain.exceptions import (
    BlueprintImmutableError,
    IpError,
    IpErrorCode,
    Result,
    StitchNotFoundError,
)
from ip.engine.domain.stitch.filter_predicate import ConditionGroup, StitchCondition
from ip.engine.domain.stitch.stitch import (
    UNSET,
    StitchStatus,
    _UnsetType,
    normalize_bindings,
)
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort
from ip.engine.ports.outbound.catalog_registry_port import CatalogRegistryPort
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class UpdateStitchCommand:
    """Command to update mutable Stitch activation properties in place (blueprint_id is immutable)."""

    tenant_id: str
    stitch_id: str
    blueprint_id: str | None = None
    name: str | None = None
    description: str | None = None
    bindings: Mapping[str, Sequence[str]] | _UnsetType = UNSET
    source_connection_entity_id: str | None | _UnsetType = UNSET
    mapping_spec_id: str | None | _UnsetType = UNSET
    condition: JsonDict | None | _UnsetType = UNSET
    config: JsonDict | _UnsetType = UNSET
    status: StitchStatus | None = None


class UpdateStitchUseCase:
    """Updates mutable configuration, bindings, or status of an existing tenant-owned Stitch."""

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
    def _normalize_optional_id(val: str | None | _UnsetType) -> str | None | _UnsetType:
        if isinstance(val, _UnsetType) or val is None:
            return val
        stripped = val.strip()
        return stripped if stripped else None

    @staticmethod
    def _resolve_condition(
        raw: JsonDict | None | _UnsetType,
    ) -> tuple[StitchCondition | None | _UnsetType, IpError | None]:
        if isinstance(raw, _UnsetType) or raw is None:
            return raw, None
        parsed = ConditionGroup.from_dict(raw)
        if parsed.is_err:
            err = parsed.unwrap_err()
            return UNSET, IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=err.message,
                http_status=422,
            )
        return parsed.unwrap(), None

    async def execute(self, command: UpdateStitchCommand) -> Result[StitchSummaryDTO, IpError]:
        bound = logger.bind(
            tenant_id=command.tenant_id,
            stitch_id=command.stitch_id,
        )
        bound.info("update_stitch.received")

        parsed_condition, cond_err = self._resolve_condition(command.condition)
        if cond_err is not None:
            return Result.err(cond_err)

        normalized_source_entity = self._normalize_optional_id(command.source_connection_entity_id)
        normalized_mapping_spec = self._normalize_optional_id(command.mapping_spec_id)

        async with self._uow:
            stitch = await self._uow.stitches.get_by_id(
                tenant_id=command.tenant_id,
                stitch_id=command.stitch_id,
            )
            if stitch is None or stitch.tenant_id != command.tenant_id:
                bound.error("update_stitch.not_found")
                await self._uow.rollback()
                return Result.err(StitchNotFoundError.for_id(command.stitch_id))

            if (
                command.blueprint_id is not None
                and command.blueprint_id.strip() != stitch.blueprint_id
            ):
                bound.error(
                    "update_stitch.blueprint_immutable",
                    current_blueprint_id=stitch.blueprint_id,
                    requested_blueprint_id=command.blueprint_id,
                )
                await self._uow.rollback()
                return Result.err(
                    BlueprintImmutableError.for_stitch(stitch.id, stitch.blueprint_id)
                )

            blueprint_res = resolve_public_blueprint(self._blueprint_registry, stitch.blueprint_id)
            if blueprint_res.is_err:
                await self._uow.rollback()
                return Result.err(blueprint_res.unwrap_err())
            blueprint = blueprint_res.unwrap()

            effective_status = command.status or stitch.status
            effective_bindings = (
                stitch.bindings
                if isinstance(command.bindings, _UnsetType)
                else normalize_bindings(command.bindings)
            )
            effective_source_entity = (
                stitch.source_connection_entity_id
                if isinstance(normalized_source_entity, _UnsetType)
                else normalized_source_entity
            )
            effective_mapping_spec = (
                stitch.mapping_spec_id
                if isinstance(normalized_mapping_spec, _UnsetType)
                else normalized_mapping_spec
            )
            effective_config = (
                stitch.config if isinstance(command.config, _UnsetType) else command.config
            )

            config_res = blueprint.validate_config(effective_config)
            if config_res.is_err:
                await self._uow.rollback()
                return Result.err(config_res.unwrap_err())
            validated_config = config_res.unwrap()

            bindings_res = await validate_stitch_bindings_in_uow(
                self._uow,
                tenant_id=command.tenant_id,
                blueprint=blueprint,
                bindings=effective_bindings,
                target_status=effective_status,
                catalog_registry=self._catalog_registry,
            )
            if bindings_res.is_err:
                await self._uow.rollback()
                return Result.err(bindings_res.unwrap_err())

            trigger_res = await resolve_and_validate_trigger_in_uow(
                self._uow,
                tenant_id=command.tenant_id,
                blueprint=blueprint,
                source_connection_entity_id=effective_source_entity,
                target_status=effective_status,
            )
            if trigger_res.is_err:
                await self._uow.rollback()
                return Result.err(trigger_res.unwrap_err())
            trigger = trigger_res.unwrap()

            if effective_mapping_spec is not None:
                spec_res = await validate_mapping_spec_in_uow(
                    self._uow,
                    tenant_id=command.tenant_id,
                    blueprint=blueprint,
                    mapping_spec_id=effective_mapping_spec,
                    canonical_event_type=trigger.canonical_event_type,
                    bindings=effective_bindings,
                )
                if spec_res.is_err:
                    await self._uow.rollback()
                    return Result.err(spec_res.unwrap_err())

            stitch.update_activation(
                name=command.name,
                description=command.description,
                bindings=effective_bindings,
                source_connection_entity_id=trigger.source_connection_entity_id,
                source_canonical_type=trigger.source_canonical_type,
                canonical_event_type=trigger.canonical_event_type,
                idempotency_key_field=trigger.idempotency_key_field,
                concurrency_key_field=trigger.concurrency_key_field,
                event_routes=trigger.event_routes,
                mapping_spec_id=effective_mapping_spec,
                condition=parsed_condition,
                config=validated_config,
                status=effective_status,
            )
            await self._uow.stitches.save(stitch)
            await self._uow.commit()

        bound.info(
            "update_stitch.completed",
            stitch_id=stitch.id,
            status=stitch.status.value,
            mapping_spec_id=stitch.mapping_spec_id,
        )
        return Result.ok(to_stitch_dto(stitch))


__all__ = [
    "UpdateStitchCommand",
    "UpdateStitchUseCase",
]
