"""Built-in Layer-4 declarative MappingSpec delivery handler (`ip.deliver_mapped_record`)."""

from __future__ import annotations

from ip.engine.domain.constants import (
    BUILT_IN_MAPPED_DELIVERY_HANDLER_ID,
    IP_MAPPING_SPEC_ID_PAYLOAD_KEY,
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


def deliver_mapped_record(
    payload: JsonDict,
    ports: HandlerPorts,
) -> DeliveryResult | WaitForGem:
    """Projects an incoming canonical payload via its Stitch MappingSpec and delivers via HTTP.

    - Resolves `GEM_LOOKUP` rules via `ports.gem.get_id(...)`.
    - Parks durably via `WaitForGem` when a referenced GEM crosswalk has not yet arrived.
    - Delivers projected wire payload via `ports.http.upsert(...)` through the Two-Phase Outbound Ledger.
    """
    raw_spec_id = payload.get(IP_MAPPING_SPEC_ID_PAYLOAD_KEY)
    spec_id = raw_spec_id.strip() if isinstance(raw_spec_id, str) else ""
    if not spec_id:
        raise ValueError(
            "Built-in handler 'ip.deliver_mapped_record' requires a MappingSpec attached to the Stitch."
        )
    if ports.mapping_specs is None:
        raise ValueError("MappingSpecReader port is not configured on HandlerPorts.")

    spec = ports.mapping_specs.get_active_spec(spec_id)
    if spec is None or not spec.is_active:
        raise ValueError(
            f"Active MappingSpec '{spec_id}' was not found in the local Data Plane config registry."
        )

    clean_payload: JsonDict = {
        key: val for key, val in payload.items() if key != IP_MAPPING_SPEC_ID_PAYLOAD_KEY
    }
    projection = spec.project_with_gem(
        clean_payload,
        gem_lookup=lambda entity_domain, source_id: ports.gem.get_id(entity_domain, source_id),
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
        )

    target_path = f"/{spec.target_entity_name.lstrip('/')}"
    return ports.http.upsert(target_path, projection.payload)


def register_engine_built_in_handlers(registry: IpHandlerRegistrarPort) -> None:
    """Idempotently registers generic engine-level built-in Stitch delivery handlers."""
    if any(spec.id == BUILT_IN_MAPPED_DELIVERY_HANDLER_ID for spec in registry.list_handlers()):
        return
    res = registry.register(
        BUILT_IN_MAPPED_DELIVERY_HANDLER_ID,
        deliver_mapped_record,
        name="Deliver Mapped Record (Declarative Field Mapping)",
        description=(
            "Projects incoming canonical records using the Stitch's declarative Field Mapping Spec "
            "(including GEM crosswalk lookups) and delivers them to the target connection."
        ),
        priority=HandlerPriority.REALTIME,
        tags=(HandlerTag.GEM_LINK,),
    )
    if res.is_err:
        raise ValueError(
            f"Failed to register built-in mapped delivery handler: {res.unwrap_err().message}"
        )


__all__ = [
    "deliver_mapped_record",
    "register_engine_built_in_handlers",
]
