"""Default L4 Hub-and-Spoke Handler and Blueprint registry loader across all domain bounded contexts."""

from __future__ import annotations

from orchestration.application.services import (
    InMemoryHandlerRegistry,
    InMemoryWorkflowDefinitionRegistry,
)
from orchestration.domain.handler import HandlerExecutionScope, HandlerPriority
from orchestration.ports.inbound.handler_registry_port import HandlerRegistryPort
from orchestration.ports.inbound.step_handler_port import WorkflowDefinitionRegistryPort
from seedwork.domain.types import JsonDict

from ip.engine.adapters.outbound.stitches.ip_handler_registry import IpHandlerRegistry
from ip.engine.adapters.outbound.stitches.mapped_delivery_handler import (
    register_engine_built_in_handlers,
)
from ip.engine.domain.stitch.blueprint import (
    BlueprintEventRoute,
    BlueprintManifest,
    BlueprintStepSpec,
    BlueprintTriggerMode,
    BlueprintVisibility,
    ConnectionSlotSpec,
    ProcessingLane,
    SlotCardinality,
    SlotRole,
)
from ip.engine.ports.outbound.blueprint_registry_port import BlueprintRegistryPort
from ip.engine.ports.outbound.handler_ports import (
    DeliveryResult,
    HandlerPorts,
    HandlerPortsFactory,
    HandlerTag,
    IpHandlerRegistrarPort,
)
from ip.solutions.domains.energy.handlers import register_energy_handlers
from ip.solutions.domains.tms.stitches import register_tms_handlers


def _unconfigured_ports_factory(scope: HandlerExecutionScope, payload: JsonDict) -> HandlerPorts:
    _ = payload
    raise RuntimeError(
        f"HandlerPortsFactory is not bound on this API-only registry (handler='{scope.handler_id}')."
    )


def _sync_shopify_order_to_sap(payload: JsonDict, ports: HandlerPorts) -> DeliveryResult:
    dest = ports.bindings.get_connection("destination")
    client = ports.http_for(dest.connection_id) if dest is not None else ports.http
    return client.upsert("/sap/orders", dict(payload))


def _sync_alpha_to_sink(payload: JsonDict, ports: HandlerPorts) -> DeliveryResult:
    dest = ports.bindings.get_connection("destination")
    client = ports.http_for(dest.connection_id) if dest is not None else ports.http
    return client.upsert("/sink/records", dict(payload))


SHOPIFY_ORDERS_TO_SAP_MANIFEST = BlueprintManifest(
    id="workflow.shopify_orders_to_sap",
    name="Shopify Orders to SAP S/4HANA",
    description="Maps incoming Shopify orders via GEM and dispatches to SAP S/4HANA ERP.",
    category="Commerce & ERP",
    visibility=BlueprintVisibility.PUBLIC,
    processing_lane=ProcessingLane.GEAR_1_TRANSACTIONAL,
    trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
    event_routes=(
        BlueprintEventRoute(
            canonical_event_type="canonical.order.v1",
            target_handler_id="workflow.shopify_orders_to_sap",
            idempotency_key_field="event_id",
            concurrency_key_field="order_id",
        ),
    ),
    connection_slots=(
        ConnectionSlotSpec(
            key="destination",
            label="SAP S/4HANA Destination",
            description="Target SAP S/4HANA ERP connection receiving normalized orders.",
            role=SlotRole.DESTINATION,
            cardinality=SlotCardinality.SINGLE,
            required=True,
        ),
    ),
    supports_mapping_spec=False,
    supports_filter_condition=True,
    steps=(
        BlueprintStepSpec(
            step_id="sync_shopify_order_to_sap",
            label="Upsert Order to SAP",
            handler_id="workflow.shopify_orders_to_sap",
        ),
    ),
    tags=(HandlerTag.GEM_LINK.value,),
)

SYNC_ALPHA_TO_SINK_MANIFEST = BlueprintManifest(
    id="workflow.sync_alpha_to_sink",
    name="Sync Alpha to Globex Sink",
    description="Dispatches canonical alpha records to a bound downstream HTTP sink.",
    category="Data Sync",
    visibility=BlueprintVisibility.PUBLIC,
    processing_lane=ProcessingLane.GEAR_1_TRANSACTIONAL,
    trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
    event_routes=(
        BlueprintEventRoute(
            canonical_event_type="canonical.record_alpha.v1",
            target_handler_id="workflow.sync_alpha_to_sink",
            idempotency_key_field="event_id",
            concurrency_key_field="record_id",
        ),
    ),
    connection_slots=(
        ConnectionSlotSpec(
            key="destination",
            label="Destination Sink Connection",
            description="Downstream HTTP sink receiving canonical alpha records.",
            role=SlotRole.DESTINATION,
            cardinality=SlotCardinality.SINGLE,
            required=True,
        ),
    ),
    supports_mapping_spec=False,
    supports_filter_condition=True,
    steps=(
        BlueprintStepSpec(
            step_id="sync_alpha_to_sink",
            label="Upsert Record to Sink",
            handler_id="workflow.sync_alpha_to_sink",
        ),
    ),
)


def register_transactional_handlers(registry: IpHandlerRegistrarPort) -> None:
    """Register built-in transactional order-to-cash sync Blueprints."""
    registrations = (
        registry.register(
            SHOPIFY_ORDERS_TO_SAP_MANIFEST.id,
            _sync_shopify_order_to_sap,
            name=SHOPIFY_ORDERS_TO_SAP_MANIFEST.name,
            description=SHOPIFY_ORDERS_TO_SAP_MANIFEST.description,
            priority=HandlerPriority.REALTIME,
            tags=(HandlerTag.GEM_LINK,),
            manifest=SHOPIFY_ORDERS_TO_SAP_MANIFEST,
        ),
        registry.register(
            SYNC_ALPHA_TO_SINK_MANIFEST.id,
            _sync_alpha_to_sink,
            name=SYNC_ALPHA_TO_SINK_MANIFEST.name,
            description=SYNC_ALPHA_TO_SINK_MANIFEST.description,
            priority=HandlerPriority.REALTIME,
            manifest=SYNC_ALPHA_TO_SINK_MANIFEST,
        ),
    )
    for res in registrations:
        if res.is_err:
            raise ValueError(
                f"Failed to register transactional handler: {res.unwrap_err().message}"
            )


def register_solution_handlers(registry: IpHandlerRegistrarPort) -> None:
    """Register all engine built-in and vertical solution plain sync Blueprints."""
    register_engine_built_in_handlers(registry)
    register_transactional_handlers(registry)
    register_energy_handlers(registry)
    register_tms_handlers(registry)


def create_solution_registries(
    *,
    definition_registry: WorkflowDefinitionRegistryPort,
    ports_factory: HandlerPortsFactory | None = None,
) -> tuple[HandlerRegistryPort, BlueprintRegistryPort]:
    """Create and populate synchronized HandlerRegistryPort and BlueprintRegistryPort."""
    base_registry = InMemoryHandlerRegistry(definition_registry=definition_registry)
    ip_registry = IpHandlerRegistry(
        registry=base_registry,
        ports_factory=ports_factory or _unconfigured_ports_factory,
    )
    register_solution_handlers(ip_registry)
    return base_registry, ip_registry


def create_solution_handler_registry(
    *,
    definition_registry: WorkflowDefinitionRegistryPort,
    ports_factory: HandlerPortsFactory | None = None,
) -> HandlerRegistryPort:
    """Create and populate an InMemoryHandlerRegistry synchronized with definition_registry."""
    base_registry, _ = create_solution_registries(
        definition_registry=definition_registry,
        ports_factory=ports_factory,
    )
    return base_registry


def create_default_workflow_definition_registry() -> InMemoryWorkflowDefinitionRegistry:
    """Create an InMemoryWorkflowDefinitionRegistry populated via Hub-and-Spoke Blueprints."""
    definition_registry = InMemoryWorkflowDefinitionRegistry()
    create_solution_registries(definition_registry=definition_registry)
    return definition_registry


__all__ = [
    "SHOPIFY_ORDERS_TO_SAP_MANIFEST",
    "SYNC_ALPHA_TO_SINK_MANIFEST",
    "create_default_workflow_definition_registry",
    "create_solution_handler_registry",
    "create_solution_registries",
    "register_solution_handlers",
    "register_transactional_handlers",
]
