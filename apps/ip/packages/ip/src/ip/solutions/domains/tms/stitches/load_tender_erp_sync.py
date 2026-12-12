"""TMS load tender ERP sync plain sync handler and Blueprint manifest."""

from __future__ import annotations

from orchestration.domain.handler import HandlerPriority
from seedwork.domain.types import JsonDict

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
from ip.engine.ports.outbound.handler_ports import (
    DeliveryResult,
    HandlerPorts,
    HttpClient,
    IpHandlerRegistrarPort,
    NotificationSender,
    ReplicaReader,
)
from ip.solutions.domains.tms.canonical import TmsEntityType

TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID = "tms.load_tender_erp_sync"

TMS_LOAD_TENDER_ERP_SYNC_MANIFEST = BlueprintManifest(
    id=TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID,
    name="TMS Load Tender ERP Sync",
    description=(
        "Validates carrier replica state for a normalized TMS load and dispatches "
        "a freight invoice action to the bound ERP connection."
    ),
    category="Logistics & TMS",
    visibility=BlueprintVisibility.PUBLIC,
    processing_lane=ProcessingLane.GEAR_1_TRANSACTIONAL,
    trigger_mode=BlueprintTriggerMode.FIXED_EVENT,
    event_routes=(
        BlueprintEventRoute(
            canonical_event_type=TmsEntityType.TMS_LOAD.value,
            target_handler_id=TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID,
            idempotency_key_field="event_id",
            concurrency_key_field="load_reference_number",
        ),
    ),
    connection_slots=(
        ConnectionSlotSpec(
            key="destination",
            label="Destination ERP Connection",
            description="Target ERP system receiving freight invoice payloads.",
            role=SlotRole.DESTINATION,
            cardinality=SlotCardinality.SINGLE,
            required=True,
        ),
    ),
    supports_mapping_spec=False,
    supports_filter_condition=True,
    steps=(
        BlueprintStepSpec(
            step_id="sync_load_tender_to_erp",
            label="Enrich Carrier & Dispatch Invoice",
            handler_id=TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID,
        ),
    ),
)


def sync_load_tender_to_erp(
    payload: JsonDict,
    replicas: ReplicaReader,
    erp: HttpClient,
    notify: NotificationSender,
) -> DeliveryResult:
    """Enriches carrier replica state for a normalized TMS load and dispatches freight invoice to ERP."""
    carrier_id = str(payload.get("carrier_id") or "")
    carrier = (
        replicas.get(stream="carriers", external_id=carrier_id) if carrier_id.strip() else None
    )
    result = erp.upsert(
        "/freight-invoices",
        {
            **payload,
            "carrier": carrier,
        },
    )
    if 200 <= result.status_code < 300:
        notify.emit(
            event_type="tms.load_tender.synced",
            payload={
                "load_id": payload.get("load_id") or payload.get("load_reference_number"),
                "carrier_id": carrier_id,
                "external_id": result.external_id,
            },
        )
    return result


def _handle_tms_load_tender_sync(data: JsonDict, ports: HandlerPorts) -> DeliveryResult:
    dest_conn = ports.bindings.get_connection("destination")
    erp_client = ports.http_for(dest_conn.connection_id) if dest_conn is not None else ports.http
    return sync_load_tender_to_erp(data, ports.replicas, erp_client, ports.notify)


def register_tms_handlers(registry: IpHandlerRegistrarPort) -> None:
    """Register TMS plain sync handlers and Blueprint manifests via IpHandlerRegistrarPort."""
    res = registry.register(
        TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID,
        _handle_tms_load_tender_sync,
        name=TMS_LOAD_TENDER_ERP_SYNC_MANIFEST.name,
        description=TMS_LOAD_TENDER_ERP_SYNC_MANIFEST.description,
        priority=HandlerPriority.REALTIME,
        manifest=TMS_LOAD_TENDER_ERP_SYNC_MANIFEST,
    )
    if res.is_err:
        raise ValueError(f"Failed to register TMS handler: {res.unwrap_err().message}")


__all__ = [
    "TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID",
    "TMS_LOAD_TENDER_ERP_SYNC_MANIFEST",
    "register_tms_handlers",
    "sync_load_tender_to_erp",
]
