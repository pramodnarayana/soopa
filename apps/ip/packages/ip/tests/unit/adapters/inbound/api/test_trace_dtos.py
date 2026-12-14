"""Pure zero-mock unit tests for IP Trace HTTP DTO mappers."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from ip.engine.adapters.inbound.api.dtos.trace_dtos import (
    TraceProjectionPolicy,
    map_ip_trace_dto_to_http,
    map_lineage_item_to_http,
    map_normalized_record_to_http,
)
from ip.engine.application.responses import (
    CanonicalRecordRefDTO,
    IpTraceDTO,
    IpTraceLineageItemDTO,
)
from ip.engine.domain.dispatch.enums import OutboundDispatchStatus
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.normalization.ledger import NormalizationRejectionEntry
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap, NormalizedRecord
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.replica_record import ReplicaRecord, ReplicaRejection
from ip.engine.domain.trace import IpTraceEventType, TraceEventStatus
from ip.engine.domain.trace import IpTraceStatus as TraceStatus
from ip.engine.domain.trace.trace_event import IpTraceEvent


def _build_sample_normalized_record(
    *,
    tenant_id: str = "ten_01",
    trace_id: str = "ip_trc_unit_01",
) -> NormalizedRecord:
    return NormalizedRecord.create(
        tenant_id=tenant_id,
        connection_id="conn_01",
        canonical_type="canonical.order",
        source_id="ORD-100",
        canonical_data={
            "order_id": "ORD-100",
            "total_amount": Decimal("128.7500"),
            "nested": {"unit_price": "0.15"},
            "line_amounts": ["10.5", "20.25"],
        },
        trace_id=trace_id,
        correlation_id="ORD-100",
    )


def _build_sample_trace_dto(norm: NormalizedRecord) -> IpTraceDTO:
    tenant_id = norm.tenant_id
    trace_id = norm.trace_id

    inb = InboundRecord.create(
        tenant_id=tenant_id,
        connection_id="conn_01",
        app_id="acme_erp",
        stream_name="orders",
        payload_bytes=b'{"order_id":"ORD-100"}',
        is_inlined=True,
        trace_id=trace_id,
        correlation_id="ORD-100",
        request_body={"order_id": "ORD-100"},
    )
    rep = ReplicaRecord.create(
        tenant_id=tenant_id,
        connection_id="conn_01",
        stream="orders",
        primary_key_values=("ORD-100",),
        data={"order_id": "ORD-100", "quantity": 42.5},
        source_inbound_record_id=inb.id,
        trace_id=trace_id,
        correlation_id="ORD-100",
    )
    rep_rej = ReplicaRejection.create(
        tenant_id=tenant_id,
        connection_id="conn_01",
        stream="orders",
        inbound_record_id=inb.id,
        record_index=1,
        reason="MISSING_PK",
        detail="Missing order_id",
        trace_id=trace_id,
    )
    norm_ref = CanonicalRecordRefDTO(
        canonical_type=norm.canonical_type,
        record_id=norm.id,
        replica_record_id=rep.id,
        normalizer_id="acme.orders",
        outcome="NORMALIZED",
        trace_id=trace_id,
        correlation_id="ORD-100",
    )
    norm_rej = NormalizationRejectionEntry.create(
        tenant_id=tenant_id,
        replica_record_id=rep.id,
        stream="orders",
        normalizer_id="acme.orders",
        reason_code="QUALITY_RULE_FAILED",
        field_path="total_amount",
        detail="Negative total amount",
        trace_id=trace_id,
        correlation_id="ORD-100",
    )
    gem = GlobalEntityMap.create(
        tenant_id=tenant_id,
        trace_id=trace_id,
        entity_domain="canonical.order",
        canonical_id="can_ord_100",
        source_connection_id="conn_01",
        source_entity_id="ORD-100",
        dest_connection_id="conn_wms",
        dest_entity_id="WMS-900",
        correlation_id="ORD-100",
    )
    out = OutboundRecord.create_pending(
        tenant_id=tenant_id,
        connection_id="conn_wms",
        app_id="vendor_wms",
        stream_name="order_dispatches",
        target_url="https://wms.example.com/orders",
        http_method="POST",
        payload_bytes=b'{"wms_id":"WMS-900"}',
        is_inlined=True,
        trace_id=trace_id,
        correlation_id="ORD-100",
        request_body={"wms_id": "WMS-900"},
        status=OutboundDispatchStatus.DELIVERED,
    )
    event = IpTraceEvent.create(
        tenant_id=tenant_id,
        trace_id=trace_id,
        correlation_id="ORD-100",
        event_type=IpTraceEventType.DISPATCH_DELIVERED.value,
        actor="SYSTEM",
        stage=PipelineStage.DELIVER,
        status=TraceEventStatus.SUCCESS,
        summary_message="Delivered to destination WMS.",
    )

    return IpTraceDTO(
        trace_id=trace_id,
        tenant_id=tenant_id,
        correlation_id="ORD-100",
        original_trace_id=trace_id,
        parent_trace_id=None,
        replay_count=0,
        status=TraceStatus.DELIVERED,
        inbound_record=inb,
        replica_records=(rep,),
        replica_rejections=(rep_rej,),
        canonical_refs=(norm_ref,),
        normalization_rejections=(norm_rej,),
        entity_mappings=(gem,),
        outbound_records=(out,),
        trace_events=(event,),
    )


def test_map_ip_trace_dto_to_http_maps_all_five_layers() -> None:
    norm = _build_sample_normalized_record()
    trace_dto = _build_sample_trace_dto(norm)

    http_resp = map_ip_trace_dto_to_http(
        trace_dto,
        policy=TraceProjectionPolicy(can_read_raw=True, can_read_canonical=True),
    )
    assert http_resp.trace_id == trace_dto.trace_id
    assert http_resp.status == "DELIVERED"
    assert trace_dto.inbound_record is not None
    assert http_resp.inbound_record is not None
    assert http_resp.inbound_record.id == trace_dto.inbound_record.id
    assert len(http_resp.replica_records) == 1
    assert len(http_resp.replica_rejections) == 1
    assert len(http_resp.canonical_refs) == 1
    assert http_resp.canonical_refs[0].record_id == norm.id
    assert http_resp.canonical_refs[0].canonical_type == "canonical.order"
    assert len(http_resp.normalization_rejections) == 1
    assert len(http_resp.entity_mappings) == 1
    assert http_resp.entity_mappings[0].dest_entity_id == "WMS-900"
    assert len(http_resp.outbound_records) == 1
    assert http_resp.outbound_records[0].status == "DELIVERED"
    assert len(http_resp.trace_events) == 1


def test_map_normalized_record_to_http_serializes_decimals() -> None:
    norm = _build_sample_normalized_record()
    norm_http = map_normalized_record_to_http(norm)
    assert norm_http.canonical_data["total_amount"] == "128.7500"
    assert norm_http.canonical_data["nested"] == {"unit_price": "0.15"}
    assert norm_http.canonical_data["line_amounts"] == ["10.5", "20.25"]


def test_map_lineage_item_to_http() -> None:
    now = datetime.now(UTC)
    lineage_item = IpTraceLineageItemDTO(
        trace_id="ip_trc_child",
        correlation_id="ORD-100",
        status=TraceStatus.INGESTED,
        primary_layer="L1_INGRESS",
        created_at=now,
        replay_count=1,
        parent_trace_id="ip_trc_root",
        original_trace_id="ip_trc_root",
    )
    http_lineage = map_lineage_item_to_http(lineage_item)
    assert http_lineage.trace_id == "ip_trc_child"
    assert http_lineage.status == "INGESTED"
    assert http_lineage.created_at == now.isoformat()
