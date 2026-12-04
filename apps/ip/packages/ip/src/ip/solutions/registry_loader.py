"""Default L4 Hub-and-Spoke Handler and Stitch registry loader across all domain bounded contexts."""

from __future__ import annotations

from identity.domain.identity_context import PLATFORM_TENANT_ID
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
from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.handler_ports import (
    DeliveryResult,
    HandlerPorts,
    HandlerPortsFactory,
    HandlerTag,
    IpHandlerRegistrarPort,
)
from ip.engine.ports.outbound.stitch_catalog_registry_port import (
    StitchCatalogRegistryPort,
)
from ip.solutions.domains.energy.handlers import (
    build_energy_stitches,
    register_energy_handlers,
)
from ip.solutions.domains.tms.stitches import (
    build_tms_stitches,
    register_tms_handlers,
)


def _unconfigured_ports_factory(scope: HandlerExecutionScope, payload: JsonDict) -> HandlerPorts:
    _ = payload
    raise RuntimeError(
        f"HandlerPortsFactory is not bound on this API-only registry (handler='{scope.handler_id}')."
    )


def _sync_shopify_order_to_sap(payload: JsonDict, ports: HandlerPorts) -> DeliveryResult:
    return ports.http.upsert("/sap/orders", dict(payload))


def _sync_alpha_to_sink(payload: JsonDict, ports: HandlerPorts) -> DeliveryResult:
    return ports.http.upsert("/sink/records", dict(payload))


def register_transactional_handlers(registry: IpHandlerRegistrarPort) -> None:
    """Register built-in transactional order-to-cash sync handlers."""
    registrations = (
        registry.register(
            "workflow.shopify_orders_to_sap",
            _sync_shopify_order_to_sap,
            name="Shopify Orders to SAP S/4HANA",
            description=("Maps incoming Shopify orders via GEM and dispatches to SAP S/4HANA ERP."),
            priority=HandlerPriority.REALTIME,
            tags=(HandlerTag.GEM_LINK,),
        ),
        registry.register(
            "workflow.sync_alpha_to_sink",
            _sync_alpha_to_sink,
            name="Sync Alpha to Globex Sink",
            description="Dispatches canonical alpha records to Globex Sink.",
            priority=HandlerPriority.REALTIME,
        ),
    )
    for res in registrations:
        if res.is_err:
            raise ValueError(
                f"Failed to register transactional handler: {res.unwrap_err().message}"
            )


def build_transactional_stitches() -> tuple[Stitch, ...]:
    """Return built-in platform-shared Stitches connecting transactional canonical events to handlers."""
    return (
        Stitch(
            id="ip_stch_default_shopify_orders_to_sap",
            tenant_id=PLATFORM_TENANT_ID,
            canonical_event_type="canonical.order.v1",
            target_workflow_id="workflow.shopify_orders_to_sap",
            name="Shopify Orders to SAP S/4HANA",
            description=("Maps incoming Shopify orders via GEM and dispatches to SAP S/4HANA ERP."),
            idempotency_key_field="event_id",
            concurrency_key_field="order_id",
            is_active=False,
        ),
        Stitch(
            id="ip_stch_default_sync_alpha_to_sink",
            tenant_id=PLATFORM_TENANT_ID,
            canonical_event_type="canonical.record_alpha.v1",
            target_workflow_id="workflow.sync_alpha_to_sink",
            name="Sync Alpha to Globex Sink",
            description="Dispatches canonical alpha records to Globex Sink.",
            idempotency_key_field="event_id",
            concurrency_key_field="record_id",
            is_active=False,
        ),
    )


def register_solution_handlers(registry: IpHandlerRegistrarPort) -> None:
    """Register all engine built-in and vertical solution plain sync handlers into IpHandlerRegistrarPort."""
    register_engine_built_in_handlers(registry)
    register_transactional_handlers(registry)
    register_energy_handlers(registry)
    register_tms_handlers(registry)


def create_solution_handler_registry(
    *,
    definition_registry: WorkflowDefinitionRegistryPort,
    ports_factory: HandlerPortsFactory | None = None,
) -> HandlerRegistryPort:
    """Create and populate an InMemoryHandlerRegistry synchronized with definition_registry."""
    base_registry = InMemoryHandlerRegistry(definition_registry=definition_registry)
    ip_registry = IpHandlerRegistry(
        registry=base_registry,
        ports_factory=ports_factory or _unconfigured_ports_factory,
    )
    register_solution_handlers(ip_registry)
    return base_registry


def create_default_workflow_definition_registry() -> InMemoryWorkflowDefinitionRegistry:
    """Create an InMemoryWorkflowDefinitionRegistry populated via Hub-and-Spoke HandlerSpecs."""
    definition_registry = InMemoryWorkflowDefinitionRegistry()
    create_solution_handler_registry(definition_registry=definition_registry)
    return definition_registry


def build_default_stitches() -> tuple[Stitch, ...]:
    """Return built-in platform-shared Stitches connecting canonical events to handlers."""
    return (
        *build_transactional_stitches(),
        *build_energy_stitches(),
        *build_tms_stitches(),
    )


def register_default_stitches(registry: StitchCatalogRegistryPort) -> None:
    """Register all built-in Stitches into the provided stitch catalog registry."""
    for stitch in build_default_stitches():
        registry.register_stitch(stitch)


__all__ = [
    "build_default_stitches",
    "build_transactional_stitches",
    "create_default_workflow_definition_registry",
    "create_solution_handler_registry",
    "register_default_stitches",
    "register_solution_handlers",
    "register_transactional_handlers",
]
