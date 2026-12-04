"""Outbound Stitch adapters for Layer 4 of the Integration Platform."""

from __future__ import annotations

from ip.engine.adapters.outbound.stitches.durable_workflow_orchestrator_adapter import (
    DurableWorkflowOrchestratorAdapter,
)
from ip.engine.adapters.outbound.stitches.ip_handler_ports_adapter import (
    create_ip_handler_ports_factory,
)
from ip.engine.adapters.outbound.stitches.ip_handler_registry import (
    HandlerPortsFactory,
    IpHandlerBinding,
    IpHandlerRegistry,
)
from ip.engine.adapters.outbound.stitches.stitch_adapters import (
    IpStitchCanonicalDispatcherAdapter,
    IpStitchWorkerTickAdapter,
    PerPhaseTenantWorkflowUow,
)
from ip.engine.adapters.outbound.stitches.stitch_catalog_registry import (
    InMemoryStitchCatalogRegistry,
)
from ip.engine.ports.outbound.notification_outbox_port import NotificationOutboxPort
from ip.engine.ports.outbound.replica_lookup_port import ReplicaLookupPort

__all__ = [
    "DurableWorkflowOrchestratorAdapter",
    "HandlerPortsFactory",
    "InMemoryStitchCatalogRegistry",
    "IpHandlerBinding",
    "IpHandlerRegistry",
    "IpStitchCanonicalDispatcherAdapter",
    "IpStitchWorkerTickAdapter",
    "NotificationOutboxPort",
    "PerPhaseTenantWorkflowUow",
    "ReplicaLookupPort",
    "create_ip_handler_ports_factory",
]
