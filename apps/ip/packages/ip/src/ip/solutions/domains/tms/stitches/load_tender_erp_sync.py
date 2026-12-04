"""TMS load tender ERP sync plain sync handler and Hub-and-Spoke Stitch."""

from __future__ import annotations

from identity.domain.identity_context import PLATFORM_TENANT_ID
from orchestration.domain.handler import HandlerPriority
from seedwork.domain.types import JsonDict

from ip.engine.domain.stitch.stitch import Stitch
from ip.engine.ports.outbound.handler_ports import (
    DeliveryResult,
    HttpClient,
    IpHandlerRegistrarPort,
    NotificationSender,
    ReplicaReader,
)
from ip.solutions.domains.tms.canonical import TmsEntityType

TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID = "tms.load_tender_erp_sync_stitch"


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


def register_tms_handlers(registry: IpHandlerRegistrarPort) -> None:
    """Register TMS plain sync handlers via abstract IpHandlerRegistrarPort."""
    res = registry.register(
        TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID,
        lambda data, p: sync_load_tender_to_erp(data, p.replicas, p.http, p.notify),
        name="TMS Load Tender ERP Sync",
        description=(
            "Validates carrier replica state for a normalized TMS load and dispatches "
            "a freight invoice action to downstream ERP."
        ),
        priority=HandlerPriority.REALTIME,
    )
    if res.is_err:
        raise ValueError(f"Failed to register TMS handler: {res.unwrap_err().message}")


def build_load_tender_erp_sync_stitch() -> Stitch:
    """Build the platform-shared Stitch triggering the ERP sync handler on TMS loads."""
    return Stitch(
        id="ip_stch_default_tms_load_sync",
        tenant_id=PLATFORM_TENANT_ID,
        canonical_event_type=TmsEntityType.TMS_LOAD.value,
        target_workflow_id=TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID,
        name="TMS Load Tender ERP Sync",
        description=(
            "Validates carrier replica state for a normalized TMS load and dispatches "
            "a freight invoice action to downstream ERP."
        ),
        idempotency_key_field="event_id",
        concurrency_key_field="load_reference_number",
        is_active=False,
    )


__all__ = [
    "TMS_LOAD_TENDER_ERP_SYNC_HANDLER_ID",
    "build_load_tender_erp_sync_stitch",
    "register_tms_handlers",
    "sync_load_tender_to_erp",
]
