"""Built-in Layer-4 Generic Gear-1 Entity Destination Sync Blueprint (`platform.entity_destination_sync`)."""

from __future__ import annotations

from ip.engine.domain.constants import BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID
from ip.engine.domain.stitch.blueprint import (
    BlueprintConfigFieldSpec,
    BlueprintManifest,
    BlueprintStepSpec,
    BlueprintTriggerMode,
    BlueprintVisibility,
    ConfigFieldType,
    ConnectionSlotSpec,
    ProcessingLane,
    SlotCardinality,
    SlotRole,
)
from ip.engine.ports.outbound.handler_ports import (
    DeliveryResult,
    HandlerPorts,
    HandlerTag,
    IpHandlerRegistrarPort,
    WaitForGem,
)
from orchestration.domain.handler import HandlerPriority
from seedwork.domain.types import JsonDict

ENTITY_DESTINATION_SYNC_MANIFEST = BlueprintManifest(
    id=BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID,
    name="Sync Hub Entity to Destination",
    description=(
        "Streams any normalized Hub Entity or Replica stream to a bound destination connection "
        "with optional declarative field mapping, GEM crosswalk lookups, and filter rules."
    ),
    category="Data Sync",
    visibility=BlueprintVisibility.PUBLIC,
    processing_lane=ProcessingLane.GEAR_1_TRANSACTIONAL,
    trigger_mode=BlueprintTriggerMode.HUB_ENTITY_PICKER,
    connection_slots=(
        ConnectionSlotSpec(
            key="destination",
            label="Destination Connection",
            description="Target system receiving projected records from the Hub.",
            role=SlotRole.DESTINATION,
            cardinality=SlotCardinality.SINGLE,
            required=True,
        ),
    ),
    supports_mapping_spec=True,
    mapping_target_slot_key="destination",
    supports_filter_condition=True,
    config_fields=(
        BlueprintConfigFieldSpec(
            key="target_path",
            label="Destination Endpoint Path",
            field_type=ConfigFieldType.STRING,
            description=(
                "Optional API path override on the destination connection (e.g. /orders). "
                "Defaults to the Field Mapping Spec target entity when attached."
            ),
            required=False,
        ),
        BlueprintConfigFieldSpec(
            key="write_operation",
            label="Write Operation",
            field_type=ConfigFieldType.SELECT,
            description="HTTP write semantics used when delivering records to the destination.",
            required=False,
            default="UPSERT",
            enum_values=("UPSERT", "CREATE", "UPDATE"),
        ),
        BlueprintConfigFieldSpec(
            key="response_id_path",
            label="Response External ID Path",
            field_type=ConfigFieldType.STRING,
            description=(
                "Optional dot-delimited JSON path in the destination response used to record "
                "the external ID in the Global Entity Map (e.g. data.id)."
            ),
            required=False,
        ),
    ),
    steps=(
        BlueprintStepSpec(
            step_id="project_and_deliver",
            label="Project & Deliver Record",
            handler_id=BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID,
            description=(
                "Projects incoming records via the attached Field Mapping Spec (if any), resolves "
                "GEM crosswalks, and delivers them through the Two-Phase Outbound Ledger."
            ),
        ),
    ),
    tags=(HandlerTag.GEM_LINK.value,),
)


def _resolve_target_path(
    ports: HandlerPorts,
    payload: JsonDict,
    default_path: str,
) -> str:
    raw_target_path = ports.bindings.config.get("target_path")
    configured_path = raw_target_path.strip() if isinstance(raw_target_path, str) else ""
    if configured_path:
        return f"/{configured_path.lstrip('/')}"
    if default_path:
        return default_path
    raw_canonical = str(payload.get("canonical_type") or "records").strip().lstrip("/")
    return f"/{raw_canonical.lower() or 'records'}"


def _project_with_optional_spec(
    *,
    payload: JsonDict,
    ports: HandlerPorts,
    dest_conn_id: str,
) -> tuple[JsonDict, str] | WaitForGem:
    spec_id = (ports.bindings.mapping_spec_id or "").strip()
    if not spec_id:
        return dict(payload), ""
    if ports.mapping_specs is None:
        raise ValueError("MappingSpecReader port is not configured on HandlerPorts.")
    spec = ports.mapping_specs.get_active_spec(spec_id)
    if spec is None or not spec.is_active:
        raise ValueError(
            f"Active MappingSpec '{spec_id}' was not found in the local Data Plane config registry."
        )
    projection = spec.project_with_gem(
        dict(payload),
        gem_lookup=lambda entity_domain, source_id: ports.gem.get_id(
            entity_domain,
            source_id,
            dest_connection_id=dest_conn_id,
        ),
    )
    if projection.has_unresolved_gem_refs:
        missing = projection.unresolved_gem_refs[0]
        if not missing.entity_domain:
            raise ValueError(
                f"MappingRule for target_field '{missing.target_field}' is missing gem_entity_domain."
            )
        return WaitForGem(
            entity=missing.entity_domain,
            source_id=missing.source_value,
            dest_connection_id=dest_conn_id,
        )
    return projection.payload, f"/{spec.target_entity_name.lstrip('/')}"


def sync_entity_to_destination(
    payload: JsonDict,
    ports: HandlerPorts,
) -> DeliveryResult | WaitForGem:
    """Projects an incoming Hub entity record (optionally via MappingSpec) and delivers to destination."""
    dest_res = ports.bindings.require_connection("destination")
    if dest_res.is_err:
        raise ValueError(dest_res.unwrap_err().message)
    dest_conn_id = dest_res.unwrap().connection_id

    projected = _project_with_optional_spec(
        payload=payload,
        ports=ports,
        dest_conn_id=dest_conn_id,
    )
    if isinstance(projected, WaitForGem):
        return projected
    wire_payload, default_path = projected

    target_path = _resolve_target_path(ports, payload, default_path)
    raw_response_id_path = ports.bindings.config.get("response_id_path")
    response_id_path = (
        raw_response_id_path.strip()
        if isinstance(raw_response_id_path, str) and raw_response_id_path.strip()
        else None
    )
    raw_write_op = ports.bindings.config.get("write_operation")
    write_operation = (
        raw_write_op.strip().upper()
        if isinstance(raw_write_op, str) and raw_write_op.strip()
        else "UPSERT"
    )

    dest_http = ports.http_for(dest_conn_id)
    if write_operation in ("CREATE", "UPDATE"):
        req: JsonDict = {
            "method": "POST" if write_operation == "CREATE" else "PATCH",
            "path": target_path,
            "body": wire_payload,
        }
        if response_id_path is not None:
            req["response_id_path"] = response_id_path
        return dest_http.send(req)
    return dest_http.upsert(target_path, wire_payload, response_id_path=response_id_path)


def register_engine_built_in_handlers(registry: IpHandlerRegistrarPort) -> None:
    """Idempotently registers generic engine-level built-in Stitch Blueprints."""
    if any(spec.id == BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID for spec in registry.list_handlers()):
        return
    res = registry.register(
        BUILT_IN_ENTITY_SYNC_BLUEPRINT_ID,
        sync_entity_to_destination,
        name=ENTITY_DESTINATION_SYNC_MANIFEST.name,
        description=ENTITY_DESTINATION_SYNC_MANIFEST.description,
        priority=HandlerPriority.REALTIME,
        tags=(HandlerTag.GEM_LINK,),
        manifest=ENTITY_DESTINATION_SYNC_MANIFEST,
    )
    if res.is_err:
        raise ValueError(
            f"Failed to register built-in entity sync Blueprint: {res.unwrap_err().message}"
        )


__all__ = [
    "ENTITY_DESTINATION_SYNC_MANIFEST",
    "register_engine_built_in_handlers",
    "sync_entity_to_destination",
]
