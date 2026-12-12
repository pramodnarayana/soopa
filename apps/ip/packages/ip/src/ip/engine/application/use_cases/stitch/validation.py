"""Manifest-driven Stitch binding, source entity, MappingSpec, and config validators."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from ip.engine.domain.connection.enums import ConnectionStatus
from ip.engine.domain.exceptions import (
    BlueprintInternalNotSelectableError,
    BlueprintNotFoundError,
    ConnectionNotFoundError,
    InvalidStitchBindingsError,
    IpError,
    IpErrorCode,
    MappingSpecNotFoundError,
    MappingSpecNotSupportedError,
    Result,
    SourceEntityNotFoundError,
)
from ip.engine.domain.stitch.blueprint import (
    BlueprintEventRoute,
    BlueprintManifest,
    BlueprintTriggerMode,
    ConnectionSlotSpec,
    SlotCardinality,
)
from ip.engine.domain.stitch.stitch import StitchStatus
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort
from ip.engine.ports.outbound.catalog_registry_port import CatalogRegistryPort
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort


@dataclass(frozen=True)
class ResolvedTriggerSpec:
    """Server-derived event trigger and route metadata for a Stitch activation."""

    source_connection_entity_id: str | None
    source_canonical_type: str | None
    canonical_event_type: str
    idempotency_key_field: str
    concurrency_key_field: str
    event_routes: tuple[BlueprintEventRoute, ...]


def resolve_public_blueprint(
    blueprint_registry: BlueprintRegistryPort,
    blueprint_id: str,
) -> Result[BlueprintManifest, IpError]:
    """Resolves a PUBLIC BlueprintManifest, rejecting unknown or INTERNAL handlers."""
    cleaned = blueprint_id.strip()
    if not cleaned:
        return Result.err(BlueprintNotFoundError.for_id(blueprint_id))
    manifest = blueprint_registry.get_public(cleaned)
    if manifest is not None:
        return Result.ok(manifest)
    if blueprint_registry.get_any(cleaned) is not None:
        return Result.err(BlueprintInternalNotSelectableError.for_id(cleaned))
    return Result.err(BlueprintNotFoundError.for_id(cleaned))


def _check_slot_compatibility(
    *,
    slot: ConnectionSlotSpec,
    connection_id: str,
    app_id: str,
    catalog_registry: CatalogRegistryPort | None,
) -> Result[None, IpError]:
    if slot.allowed_app_ids and app_id not in slot.allowed_app_ids:
        allowed_str = ", ".join(slot.allowed_app_ids)
        return Result.err(
            InvalidStitchBindingsError.for_reason(
                f"Connection '{connection_id}' (app '{app_id}') is not allowed in slot "
                f"'{slot.key}'. Allowed apps: {allowed_str}.",
                slot_key=slot.key,
                connection_id=connection_id,
            )
        )
    if slot.allowed_categories and catalog_registry is not None:
        app_spec_res = catalog_registry.get_app_spec(app_id)
        if app_spec_res.is_ok:
            category = app_spec_res.unwrap().category
            if category not in slot.allowed_categories:
                allowed_cat = ", ".join(slot.allowed_categories)
                return Result.err(
                    InvalidStitchBindingsError.for_reason(
                        f"Connection '{connection_id}' (category '{category}') is not allowed in "
                        f"slot '{slot.key}'. Allowed categories: {allowed_cat}.",
                        slot_key=slot.key,
                        connection_id=connection_id,
                    )
                )
    return Result.ok(None)


async def _validate_slot_connections_in_uow(
    uow: IpControlPlaneUnitOfWorkPort,
    *,
    tenant_id: str,
    slot: ConnectionSlotSpec,
    conn_ids: tuple[str, ...],
    target_status: StitchStatus,
    catalog_registry: CatalogRegistryPort | None,
) -> Result[None, IpError]:
    if slot.cardinality is SlotCardinality.SINGLE and len(conn_ids) > 1:
        return Result.err(
            InvalidStitchBindingsError.for_reason(
                f"Slot '{slot.key}' accepts at most 1 connection, got {len(conn_ids)}.",
                slot_key=slot.key,
            )
        )
    if slot.required and not conn_ids and target_status is not StitchStatus.DRAFT:
        return Result.err(InvalidStitchBindingsError.missing_required_slot("", slot.key))

    for conn_id in conn_ids:
        conn = await uow.connections.get_by_id(conn_id)
        if conn is None or conn.tenant_id != tenant_id:
            return Result.err(ConnectionNotFoundError.for_id(conn_id))
        if target_status is StitchStatus.ACTIVE and conn.status != ConnectionStatus.ACTIVE:
            return Result.err(
                IpError(
                    code=IpErrorCode.VALIDATION_FAILED,
                    message=(
                        f"Connection '{conn_id}' in slot '{slot.key}' is not ACTIVE "
                        f"(current status: {conn.status.value})."
                    ),
                    http_status=422,
                    details={
                        "slot_key": slot.key,
                        "connection_id": conn_id,
                        "status": conn.status.value,
                    },
                )
            )
        compat_res = _check_slot_compatibility(
            slot=slot,
            connection_id=conn_id,
            app_id=conn.app_id,
            catalog_registry=catalog_registry,
        )
        if compat_res.is_err:
            return compat_res
    return Result.ok(None)


async def validate_stitch_bindings_in_uow(
    uow: IpControlPlaneUnitOfWorkPort,
    *,
    tenant_id: str,
    blueprint: BlueprintManifest,
    bindings: Mapping[str, tuple[str, ...]],
    target_status: StitchStatus,
    catalog_registry: CatalogRegistryPort | None = None,
) -> Result[None, IpError]:
    """Validates Stitch connection slot bindings against the BlueprintManifest and status policy."""
    known_slots = {slot.key: slot for slot in blueprint.connection_slots}
    for slot_key in bindings:
        if slot_key not in known_slots:
            return Result.err(
                InvalidStitchBindingsError.for_reason(
                    f"Unknown connection slot '{slot_key}' for Blueprint '{blueprint.id}'.",
                    slot_key=slot_key,
                )
            )

    for slot in blueprint.connection_slots:
        conn_ids = bindings.get(slot.key, ())
        slot_res = await _validate_slot_connections_in_uow(
            uow,
            tenant_id=tenant_id,
            slot=slot,
            conn_ids=conn_ids,
            target_status=target_status,
            catalog_registry=catalog_registry,
        )
        if slot_res.is_err:
            return slot_res
    return Result.ok(None)


async def resolve_and_validate_trigger_in_uow(
    uow: IpControlPlaneUnitOfWorkPort,
    *,
    tenant_id: str,
    blueprint: BlueprintManifest,
    source_connection_entity_id: str | None,
    target_status: StitchStatus,
) -> Result[ResolvedTriggerSpec, IpError]:
    """Derives event routes and canonical trigger keys strictly from BlueprintManifest + Hub Entity."""
    if blueprint.trigger_mode is BlueprintTriggerMode.HUB_ENTITY_PICKER:
        clean_entity_id = (
            source_connection_entity_id.strip()
            if source_connection_entity_id and source_connection_entity_id.strip()
            else None
        )
        if clean_entity_id is None:
            if target_status is not StitchStatus.DRAFT:
                return Result.err(
                    IpError(
                        code=IpErrorCode.VALIDATION_FAILED,
                        message=(
                            f"Blueprint '{blueprint.id}' requires selecting a Hub source entity "
                            "before activation."
                        ),
                        http_status=422,
                        details={"blueprint_id": blueprint.id},
                    )
                )
            return Result.ok(
                ResolvedTriggerSpec(
                    source_connection_entity_id=None,
                    source_canonical_type=None,
                    canonical_event_type="",
                    idempotency_key_field="event_id",
                    concurrency_key_field="source_id",
                    event_routes=(),
                )
            )
        tenant_entities = await uow.entities.list_by_tenant(tenant_id)
        matched = next((e for e in tenant_entities if e.id == clean_entity_id), None)
        if matched is None:
            return Result.err(SourceEntityNotFoundError.for_entity(clean_entity_id))

        source_canonical_type = (
            matched.canonical_entity_type.strip()
            if matched.canonical_entity_type and matched.canonical_entity_type.strip()
            else None
        )
        event_type = source_canonical_type or f"entity:{matched.id}"
        route = BlueprintEventRoute(
            canonical_event_type=event_type,
            target_handler_id=blueprint.id,
            idempotency_key_field="event_id",
            concurrency_key_field="source_id",
        )
        return Result.ok(
            ResolvedTriggerSpec(
                source_connection_entity_id=matched.id,
                source_canonical_type=source_canonical_type,
                canonical_event_type=event_type,
                idempotency_key_field=route.idempotency_key_field,
                concurrency_key_field=route.concurrency_key_field,
                event_routes=(route,),
            )
        )

    primary_event = blueprint.primary_event_type or ""
    return Result.ok(
        ResolvedTriggerSpec(
            source_connection_entity_id=None,
            source_canonical_type=None,
            canonical_event_type=primary_event,
            idempotency_key_field=blueprint.primary_idempotency_key_field,
            concurrency_key_field=blueprint.primary_concurrency_key_field,
            event_routes=blueprint.event_routes,
        )
    )


async def validate_mapping_spec_in_uow(
    uow: IpControlPlaneUnitOfWorkPort,
    *,
    tenant_id: str,
    blueprint: BlueprintManifest,
    mapping_spec_id: str,
    canonical_event_type: str,
    bindings: Mapping[str, tuple[str, ...]],
) -> Result[None, IpError]:
    """Verifies a Stitch's MappingSpec is allowed by the Blueprint, active, and matches slot/source."""
    if not blueprint.supports_mapping_spec:
        return Result.err(MappingSpecNotSupportedError.for_blueprint(blueprint.id))

    spec = await uow.mapping_specs.get_by_id(
        tenant_id=tenant_id,
        mapping_spec_id=mapping_spec_id,
    )
    if spec is None:
        return Result.err(MappingSpecNotFoundError.for_id(mapping_spec_id))
    if not spec.is_active:
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=f"MappingSpec '{mapping_spec_id}' is not active.",
                http_status=422,
                details={"mapping_spec_id": mapping_spec_id},
            )
        )

    target_slot_key = blueprint.mapping_target_slot_key or "destination"
    bound_targets = bindings.get(target_slot_key, ())
    bound_target_conn = bound_targets[0] if bound_targets else None
    if bound_target_conn is not None and spec.target_connection_id != bound_target_conn:
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=(
                    f"MappingSpec '{mapping_spec_id}' targets connection "
                    f"'{spec.target_connection_id}', not slot '{target_slot_key}' "
                    f"connection '{bound_target_conn}'."
                ),
                http_status=422,
                details={
                    "mapping_spec_id": mapping_spec_id,
                    "spec_target_connection_id": spec.target_connection_id,
                    "bound_connection_id": bound_target_conn,
                    "slot_key": target_slot_key,
                },
            )
        )
    if canonical_event_type and spec.source_type != canonical_event_type:
        return Result.err(
            IpError(
                code=IpErrorCode.VALIDATION_FAILED,
                message=(
                    f"MappingSpec '{mapping_spec_id}' source_type '{spec.source_type}' "
                    f"does not match Stitch trigger event '{canonical_event_type}'."
                ),
                http_status=422,
                details={
                    "mapping_spec_id": mapping_spec_id,
                    "spec_source_type": spec.source_type,
                    "canonical_event_type": canonical_event_type,
                },
            )
        )
    return Result.ok(None)


__all__ = [
    "ResolvedTriggerSpec",
    "resolve_and_validate_trigger_in_uow",
    "resolve_public_blueprint",
    "validate_mapping_spec_in_uow",
    "validate_stitch_bindings_in_uow",
]
