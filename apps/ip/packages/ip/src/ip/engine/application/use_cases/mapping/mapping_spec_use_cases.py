"""Application Use Cases and Command/Query DTOs for declarative Field Mapping Specs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

import structlog
from ip.engine.domain.enums import IpIdPrefix
from ip.engine.domain.exceptions import (
    ConnectionNotFoundError,
    InvalidConnectionConfigError,
    IpError,
    MappingSpecConflictError,
    MappingSpecInUseError,
    MappingSpecNotFoundError,
    Result,
)
from ip.engine.domain.mapping.enums import MappingRuleType
from ip.engine.domain.mapping.mapping_spec import MappingRule, MappingSpec
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.utils import generate_id

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class MappingRuleDTO:
    """Pure boundary DTO representing a single field mapping rule."""

    target_field: str
    rule_type: str = MappingRuleType.DIRECT.value
    source_field: str | None = None
    constant_value: JsonValue = None
    gem_entity_domain: str | None = None


@dataclass(frozen=True)
class MappingSpecDTO:
    """Pure boundary DTO representing a saved MappingSpec."""

    id: str
    tenant_id: str
    name: str
    description: str
    source_type: str
    target_connection_id: str
    target_entity_name: str
    rules: tuple[MappingRuleDTO, ...]
    is_active: bool


@dataclass(frozen=True)
class SaveMappingSpecCommand:
    """Command to create or update a MappingSpec in the Control Plane."""

    tenant_id: str
    name: str
    source_type: str
    target_connection_id: str
    target_entity_name: str
    rules: tuple[MappingRuleDTO, ...]
    description: str = ""
    mapping_spec_id: str | None = None
    is_active: bool = True


@dataclass(frozen=True)
class GetMappingSpecQuery:
    """Query to retrieve a MappingSpec by ID."""

    tenant_id: str
    mapping_spec_id: str


@dataclass(frozen=True)
class ListMappingSpecsQuery:
    """Query to list MappingSpecs for a tenant."""

    tenant_id: str
    source_type: str | None = None
    target_connection_id: str | None = None


@dataclass(frozen=True)
class DeleteMappingSpecCommand:
    """Command to delete a MappingSpec if no active stitches reference it."""

    tenant_id: str
    mapping_spec_id: str


@dataclass(frozen=True)
class UnresolvedGemFieldDTO:
    """Preview diagnostic describing a GEM_LOOKUP field without a sample mapping."""

    target_field: str
    entity_domain: str
    source_value: str


@dataclass(frozen=True)
class PreviewMappingSpecCommand:
    """Command to dry-run a set of declarative field mapping rules against a sample payload."""

    rules: tuple[MappingRuleDTO, ...]
    sample_payload: JsonDict
    gem_sample_overrides: Mapping[str, str] = field(default_factory=dict)
    tenant_id: str | None = None
    source_connection_id: str | None = None
    target_connection_id: str | None = None


@dataclass(frozen=True)
class PreviewMappingSpecResultDTO:
    """Outcome of a declarative field mapping preview projection."""

    projected_payload: JsonDict
    unresolved_gem_fields: tuple[UnresolvedGemFieldDTO, ...] = ()


def _to_rule_domain(dto: MappingRuleDTO) -> Result[MappingRule, IpError]:
    try:
        rule_type = MappingRuleType(dto.rule_type.strip().upper())
    except ValueError:
        return Result.err(
            InvalidConnectionConfigError(
                field_name="rules",
                message=f"Unsupported mapping rule_type '{dto.rule_type}'.",
            )
        )

    target_field = dto.target_field.strip()
    if not target_field:
        return Result.err(
            InvalidConnectionConfigError(
                field_name="rules",
                message="MappingRule target_field must not be empty.",
            )
        )

    gem_domain = dto.gem_entity_domain.strip() if dto.gem_entity_domain else None
    if rule_type is MappingRuleType.GEM_LOOKUP and not gem_domain:
        return Result.err(
            InvalidConnectionConfigError(
                field_name="rules",
                message=f"GEM_LOOKUP rule for target_field '{target_field}' requires gem_entity_domain.",
            )
        )

    return Result.ok(
        MappingRule(
            target_field=target_field,
            rule_type=rule_type,
            source_field=dto.source_field.strip() if dto.source_field else None,
            constant_value=dto.constant_value,
            gem_entity_domain=gem_domain,
        )
    )


def _to_spec_dto(spec: MappingSpec) -> MappingSpecDTO:
    return MappingSpecDTO(
        id=spec.id,
        tenant_id=spec.tenant_id,
        name=spec.name,
        description=spec.description,
        source_type=spec.source_type,
        target_connection_id=spec.target_connection_id,
        target_entity_name=spec.target_entity_name,
        rules=tuple(
            MappingRuleDTO(
                target_field=r.target_field,
                rule_type=r.rule_type.value,
                source_field=r.source_field,
                constant_value=r.constant_value,
                gem_entity_domain=r.gem_entity_domain,
            )
            for r in spec.rules
        ),
        is_active=spec.is_active,
    )


def _parse_unique_rules(
    rules: tuple[MappingRuleDTO, ...],
) -> Result[tuple[MappingRule, ...], IpError]:
    domain_rules: list[MappingRule] = []
    seen_target_fields: set[str] = set()
    for rule_dto in rules:
        rule_res = _to_rule_domain(rule_dto)
        if rule_res.is_err:
            return Result.err(rule_res.unwrap_err())
        domain_rule = rule_res.unwrap()
        if domain_rule.target_field in seen_target_fields:
            return Result.err(
                InvalidConnectionConfigError(
                    field_name="rules",
                    message=(
                        f"Duplicate mapping rule for target_field '{domain_rule.target_field}'."
                    ),
                )
            )
        seen_target_fields.add(domain_rule.target_field)
        domain_rules.append(domain_rule)
    return Result.ok(tuple(domain_rules))


def _validate_save_command(
    cmd: SaveMappingSpecCommand,
) -> Result[tuple[str, str, str, str, str], IpError]:
    clean_name = cmd.name.strip()
    if not clean_name:
        return Result.err(
            InvalidConnectionConfigError(
                field_name="name",
                message="MappingSpec name must not be empty.",
            )
        )
    clean_source_type = cmd.source_type.strip()
    if not clean_source_type:
        return Result.err(
            InvalidConnectionConfigError(
                field_name="source_type",
                message="source_type must not be empty.",
            )
        )
    clean_target_conn = cmd.target_connection_id.strip()
    if not clean_target_conn:
        return Result.err(
            InvalidConnectionConfigError(
                field_name="target_connection_id",
                message="target_connection_id must not be empty.",
            )
        )
    clean_target_entity = cmd.target_entity_name.strip()
    if not clean_target_entity:
        return Result.err(
            InvalidConnectionConfigError(
                field_name="target_entity_name",
                message="target_entity_name must not be empty.",
            )
        )
    return Result.ok(
        (
            clean_name,
            cmd.description.strip(),
            clean_source_type,
            clean_target_conn,
            clean_target_entity,
        )
    )


class SaveMappingSpecUseCase:
    """Creates or updates a declarative Field Mapping Spec in the Control Plane."""

    def __init__(self, *, uow: IpControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, cmd: SaveMappingSpecCommand) -> Result[MappingSpecDTO, IpError]:
        bound = logger.bind(
            tenant_id=cmd.tenant_id,
            name=cmd.name,
            source_type=cmd.source_type,
            target_connection_id=cmd.target_connection_id,
            target_entity_name=cmd.target_entity_name,
        )
        bound.info("save_mapping_spec.received")

        validated = _validate_save_command(cmd)
        if validated.is_err:
            return Result.err(validated.unwrap_err())
        clean_name, clean_desc, clean_source_type, clean_target_conn, clean_target_entity = (
            validated.unwrap()
        )

        rules_res = _parse_unique_rules(cmd.rules)
        if rules_res.is_err:
            return Result.err(rules_res.unwrap_err())
        domain_rules = rules_res.unwrap()

        async with self._uow:
            conn = await self._uow.connections.get_by_id(clean_target_conn)
            if conn is None or conn.tenant_id != cmd.tenant_id:
                return Result.err(ConnectionNotFoundError.for_id(clean_target_conn))

            existing_for_target = await self._uow.mapping_specs.get_by_target(
                tenant_id=cmd.tenant_id,
                source_type=clean_source_type,
                target_connection_id=clean_target_conn,
                target_entity_name=clean_target_entity,
            )

            spec_res = await self._resolve_or_build_spec(
                cmd=cmd,
                existing_for_target=existing_for_target,
                clean_name=clean_name,
                clean_desc=clean_desc,
                clean_source_type=clean_source_type,
                clean_target_conn=clean_target_conn,
                clean_target_entity=clean_target_entity,
                domain_rules=domain_rules,
            )
            if spec_res.is_err:
                return Result.err(spec_res.unwrap_err())
            spec = spec_res.unwrap()

            await self._uow.mapping_specs.save(spec)
            await self._uow.commit()

        bound.info("save_mapping_spec.completed", mapping_spec_id=spec.id)
        return Result.ok(_to_spec_dto(spec))

    async def _resolve_or_build_spec(
        self,
        *,
        cmd: SaveMappingSpecCommand,
        existing_for_target: MappingSpec | None,
        clean_name: str,
        clean_desc: str,
        clean_source_type: str,
        clean_target_conn: str,
        clean_target_entity: str,
        domain_rules: tuple[MappingRule, ...],
    ) -> Result[MappingSpec, IpError]:
        if cmd.mapping_spec_id:
            existing = await self._uow.mapping_specs.get_by_id(
                tenant_id=cmd.tenant_id,
                mapping_spec_id=cmd.mapping_spec_id,
            )
            if existing is None:
                return Result.err(MappingSpecNotFoundError.for_id(cmd.mapping_spec_id))
            if existing_for_target is not None and existing_for_target.id != existing.id:
                return Result.err(
                    MappingSpecConflictError(
                        mapping_spec_id=existing_for_target.id,
                        message=(
                            f"A MappingSpec ('{existing_for_target.id}') already exists for "
                            f"({clean_source_type} -> {clean_target_conn}/{clean_target_entity})."
                        ),
                        details={
                            "conflicting_mapping_spec_id": existing_for_target.id,
                            "source_type": clean_source_type,
                            "target_connection_id": clean_target_conn,
                            "target_entity_name": clean_target_entity,
                        },
                    )
                )
            breaks_contract = (
                not cmd.is_active
                or existing.source_type != clean_source_type
                or existing.target_connection_id != clean_target_conn
            )
            if breaks_contract:
                referencing = await self._uow.stitches.list_by_mapping_spec_id(
                    tenant_id=cmd.tenant_id,
                    mapping_spec_id=existing.id,
                )
                active_ids = [s.id for s in referencing if s.is_active]
                if active_ids:
                    return Result.err(MappingSpecInUseError.for_stitches(existing.id, active_ids))
            existing.update_spec(
                name=clean_name,
                description=clean_desc,
                source_type=clean_source_type,
                target_connection_id=clean_target_conn,
                target_entity_name=clean_target_entity,
                rules=domain_rules,
                is_active=cmd.is_active,
            )
            return Result.ok(existing)

        if existing_for_target is not None:
            if not cmd.is_active:
                referencing = await self._uow.stitches.list_by_mapping_spec_id(
                    tenant_id=cmd.tenant_id,
                    mapping_spec_id=existing_for_target.id,
                )
                active_ids = [s.id for s in referencing if s.is_active]
                if active_ids:
                    return Result.err(
                        MappingSpecInUseError.for_stitches(existing_for_target.id, active_ids)
                    )
            existing_for_target.update_spec(
                name=clean_name,
                description=clean_desc,
                rules=domain_rules,
                is_active=cmd.is_active,
            )
            return Result.ok(existing_for_target)

        spec = MappingSpec(
            id=generate_id(IpIdPrefix.MAPPING_SPEC.value),
            tenant_id=cmd.tenant_id,
            name=clean_name,
            description=clean_desc,
            source_type=clean_source_type,
            target_connection_id=clean_target_conn,
            target_entity_name=clean_target_entity,
            rules=domain_rules,
            is_active=cmd.is_active,
        )
        spec.record_saved()
        return Result.ok(spec)


class PreviewMappingSpecUseCase:
    """Dry-run preview projecting a sample payload through MappingRules with optional live GEM lookup."""

    def __init__(
        self,
        *,
        uow_provider: IpDataPlaneUnitOfWorkProviderPort | None = None,
    ) -> None:
        self._uow_provider = uow_provider

    async def _resolve_live_gem_entries(
        self,
        *,
        cmd: PreviewMappingSpecCommand,
        domain_rules: list[MappingRule],
    ) -> Mapping[tuple[str, str], str]:
        if (
            self._uow_provider is None
            or not cmd.tenant_id
            or not cmd.source_connection_id
            or not cmd.target_connection_id
        ):
            return {}

        lookups_needed: list[tuple[str, str]] = []
        for rule in domain_rules:
            if rule.rule_type is not MappingRuleType.GEM_LOOKUP or not rule.gem_entity_domain:
                continue
            src_key = rule.source_field or rule.target_field
            raw_val = cmd.sample_payload.get(src_key)
            if raw_val is None or not str(raw_val).strip():
                continue
            source_id_str = str(raw_val).strip()
            composite_key = f"{rule.gem_entity_domain}:{source_id_str}"
            if (
                composite_key in cmd.gem_sample_overrides
                or source_id_str in cmd.gem_sample_overrides
            ):
                continue
            lookups_needed.append((rule.gem_entity_domain, source_id_str))

        if not lookups_needed:
            return {}

        shard_res = await self._uow_provider.resolve_shard_info(cmd.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            logger.error(
                "preview_mapping_spec.gem_shard_resolution_failed",
                tenant_id=cmd.tenant_id,
                error_code=err.code.value,
                message=err.message,
            )
            return {}
        shard_id, shard_dsn = shard_res.unwrap()

        resolved: dict[tuple[str, str], str] = {}
        async with self._uow_provider.get_data_plane_uow(
            cmd.tenant_id, shard_id, shard_dsn
        ) as dp_uow:
            for entity_domain, source_id_str in set(lookups_needed):
                entry = await dp_uow.entity_maps.get_by_source_and_dest(
                    tenant_id=cmd.tenant_id,
                    entity_domain=entity_domain,
                    source_connection_id=cmd.source_connection_id.strip(),
                    source_entity_id=source_id_str,
                    dest_connection_id=cmd.target_connection_id.strip(),
                )
                if entry is not None and entry.dest_entity_id and entry.dest_entity_id.strip():
                    resolved[(entity_domain, source_id_str)] = entry.dest_entity_id.strip()
        return resolved

    async def execute(
        self, cmd: PreviewMappingSpecCommand
    ) -> Result[PreviewMappingSpecResultDTO, IpError]:
        rules_res = _parse_unique_rules(cmd.rules)
        if rules_res.is_err:
            return Result.err(rules_res.unwrap_err())
        domain_rules = list(rules_res.unwrap())

        live_gem_entries = await self._resolve_live_gem_entries(
            cmd=cmd,
            domain_rules=domain_rules,
        )

        spec = MappingSpec(
            id="preview",
            tenant_id=cmd.tenant_id or "preview",
            name="preview",
            source_type="preview",
            target_connection_id=cmd.target_connection_id or "preview",
            target_entity_name="preview",
            rules=tuple(domain_rules),
        )

        def _preview_gem_lookup(entity_domain: str, source_value: str) -> str | None:
            composite_key = f"{entity_domain}:{source_value}"
            if composite_key in cmd.gem_sample_overrides:
                return cmd.gem_sample_overrides[composite_key]
            if source_value in cmd.gem_sample_overrides:
                return cmd.gem_sample_overrides[source_value]
            return live_gem_entries.get((entity_domain, source_value))

        projection = spec.project_with_gem(
            cmd.sample_payload,
            gem_lookup=_preview_gem_lookup,
        )
        return Result.ok(
            PreviewMappingSpecResultDTO(
                projected_payload=projection.payload,
                unresolved_gem_fields=tuple(
                    UnresolvedGemFieldDTO(
                        target_field=ref.target_field,
                        entity_domain=ref.entity_domain,
                        source_value=ref.source_value,
                    )
                    for ref in projection.unresolved_gem_refs
                ),
            )
        )


class GetMappingSpecUseCase:
    """Retrieves a MappingSpec by ID."""

    def __init__(self, *, uow: IpControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, query: GetMappingSpecQuery) -> Result[MappingSpecDTO, IpError]:
        async with self._uow:
            spec = await self._uow.mapping_specs.get_by_id(
                tenant_id=query.tenant_id,
                mapping_spec_id=query.mapping_spec_id,
            )
            if spec is None:
                return Result.err(MappingSpecNotFoundError.for_id(query.mapping_spec_id))
            return Result.ok(_to_spec_dto(spec))


class ListMappingSpecsUseCase:
    """Lists MappingSpecs for a tenant."""

    def __init__(self, *, uow: IpControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, query: ListMappingSpecsQuery) -> tuple[MappingSpecDTO, ...]:
        async with self._uow:
            specs = await self._uow.mapping_specs.list_by_tenant(
                tenant_id=query.tenant_id,
                source_type=query.source_type,
                target_connection_id=query.target_connection_id,
            )
            return tuple(_to_spec_dto(s) for s in specs)


class DeleteMappingSpecUseCase:
    """Deletes a MappingSpec from the Control Plane if no active Stitches reference it."""

    def __init__(self, *, uow: IpControlPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, cmd: DeleteMappingSpecCommand) -> Result[None, IpError]:
        bound = logger.bind(
            tenant_id=cmd.tenant_id,
            mapping_spec_id=cmd.mapping_spec_id,
        )
        bound.info("delete_mapping_spec.received")

        async with self._uow:
            existing = await self._uow.mapping_specs.get_by_id(
                tenant_id=cmd.tenant_id,
                mapping_spec_id=cmd.mapping_spec_id,
            )
            if existing is None:
                bound.error("delete_mapping_spec.not_found")
                return Result.err(MappingSpecNotFoundError.for_id(cmd.mapping_spec_id))

            referencing = await self._uow.stitches.list_by_mapping_spec_id(
                tenant_id=cmd.tenant_id,
                mapping_spec_id=cmd.mapping_spec_id,
            )
            active_referencing = [s.id for s in referencing if s.is_active]
            if active_referencing:
                bound.error(
                    "delete_mapping_spec.in_use",
                    referencing_stitch_ids=active_referencing,
                )
                return Result.err(
                    MappingSpecInUseError.for_stitches(cmd.mapping_spec_id, active_referencing)
                )

            for inactive_stitch in referencing:
                inactive_stitch.update_activation(mapping_spec_id=None)
                await self._uow.stitches.save(inactive_stitch)

            existing.mark_deleted()
            await self._uow.mapping_specs.delete(existing)
            await self._uow.commit()

        bound.info("delete_mapping_spec.completed")
        return Result.ok(None)
