from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

import structlog
from strace.domain import (
    TraceLineageItemDTO,
    TraceStageAttemptRow,
    TraceStatus,
    aggregate_trace_lineage_attempts,
)

from edi.application.responses import TraceEventDTO
from edi.application.use_cases.trace._lineage_index import (
    MAX_LINEAGE_ATTEMPTS,
    load_edi_lineage_index,
)
from edi.domain.enums import EdiTraceEventType
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import ReplayMode
from edi.domain.transaction.gateway_receipt import ApiGatewayReceipt
from edi.domain.transaction.summary import (
    TransactionOverallStatus,
    TransactionStageState,
    compute_trace_processing_metrics,
    derive_trace_diagnostics,
)
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class ReplayTriggerKind(StrEnum):
    """Canonical trigger labels describing how an execution attempt originated."""

    ORIGINAL = "ORIGINAL"
    TRANSFORM = "TRANSFORM"
    DELIVERY = "DELIVERY"
    MODIFIED = "MODIFIED"


class TraceStageLayer(StrEnum):
    """Primary persistence layer identifier for merged lineage stage rows."""

    EDI_MESSAGE = "EDI_MESSAGE"
    EDI_JSON = "EDI_JSON"
    BUSINESS_JSON = "BUSINESS_JSON"


@dataclass(frozen=True, kw_only=True)
class GetEdiTraceLineageQuery:
    tenant_id: str
    trace_id: str


@dataclass(frozen=True, kw_only=True)
class EdiTraceLineageAttemptDTO:
    """Single execution attempt in a causal EDI lineage chain with stage diagnostics and events."""

    trace_id: str
    correlation_id: str | None = None
    status: str = TraceStatus.UNKNOWN.value
    primary_layer: str = ""
    created_at: datetime | str | None = None
    updated_at: datetime | str | None = None
    replay_count: int = 0
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    overall_status: str = TransactionOverallStatus.IN_PROGRESS.value
    ingest_status: str = TransactionStageState.PENDING.value
    transform_status: str = TransactionStageState.PENDING.value
    delivery_status: str = TransactionStageState.PENDING.value
    failed_stage: str | None = None
    error_code: str | None = None
    status_message: str | None = None
    http_status_code: int | None = None
    mdn_id: str | None = None
    mdn_mode: str | None = None
    processing_time_ms: int | None = None
    replay_trigger: str = ReplayTriggerKind.ORIGINAL.value
    events: tuple[TraceEventDTO, ...] = ()


def _detect_replay_trigger(
    *,
    replay_count: int,
    direction: EdiDirection,
    has_own_msg: bool,
    has_own_jsons: bool,
    events: Sequence[TraceEventDTO],
) -> str:
    for ev in events:
        if ev.event_type == EdiTraceEventType.RECEIVED.value:
            mode = (ev.metadata or {}).get("replay_mode")
            if mode == ReplayMode.MODIFIED.value:
                return ReplayTriggerKind.MODIFIED.value
            checkpoint = (ev.metadata or {}).get("checkpoint")
            if checkpoint in (ReplayTriggerKind.TRANSFORM.value, ReplayTriggerKind.DELIVERY.value):
                return str(checkpoint)
    if replay_count == 0:
        return ReplayTriggerKind.ORIGINAL.value
    if direction == EdiDirection.INBOUND:
        return (
            ReplayTriggerKind.TRANSFORM.value if has_own_msg else ReplayTriggerKind.DELIVERY.value
        )
    return ReplayTriggerKind.TRANSFORM.value if has_own_jsons else ReplayTriggerKind.DELIVERY.value


def _resolve_latest_updated_at(
    *,
    fallback: datetime | str | None,
    own_msg: EdiMessage | None,
    own_jsons: Sequence[EdiJson],
    own_business_jsons: Sequence[BusinessJson] = (),
    gateways: Sequence[ApiGatewayReceipt],
    events: Sequence[TraceEventDTO],
) -> datetime | str | None:
    candidates: list[datetime] = [
        *([own_msg.updated_at] if own_msg is not None and own_msg.updated_at is not None else []),
        *(j.updated_at for j in own_jsons if j.updated_at is not None),
        *(b.updated_at for b in own_business_jsons if b.updated_at is not None),
        *(gw.updated_at for gw in gateways if gw.updated_at is not None),
        *(ev.created_at for ev in events if ev.created_at is not None),
    ]
    return max(candidates) if candidates else fallback


class GetEdiTraceLineageUseCase:
    """Returns enriched replay attempt lineage and per-attempt diagnostics for an EDI trace."""

    def __init__(self, uow: DataPlaneUnitOfWorkPort) -> None:
        self._uow = uow

    async def execute(self, query: GetEdiTraceLineageQuery) -> Sequence[EdiTraceLineageAttemptDTO]:
        log = logger.bind(tenant_id=query.tenant_id, trace_id=query.trace_id)

        msg_trace = await self._uow.edi_messages.get_edi_message(
            query.trace_id, tenant_id=query.tenant_id
        )
        json_trace = await self._uow.edi_jsons.get_edi_json(
            query.trace_id, tenant_id=query.tenant_id
        )
        business_rows = await self._uow.business_jsons.get_by_trace_id(
            query.trace_id, tenant_id=query.tenant_id
        )
        business_trace = business_rows[0] if business_rows else None

        if not msg_trace and not json_trace and not business_trace:
            log.info("get_edi_trace_lineage.not_found")
            return []

        raw_direction = (
            msg_trace.direction
            if msg_trace
            else (
                json_trace.direction
                if json_trace
                else (business_trace.direction if business_trace else None)
            )
        )
        if not raw_direction:
            return []

        direction = EdiDirection(raw_direction) if isinstance(raw_direction, str) else raw_direction

        orig_trace_id = (
            (msg_trace.original_trace_id or msg_trace.trace_id)
            if msg_trace
            else (
                json_trace.original_trace_id or json_trace.trace_id
                if json_trace
                else (
                    business_trace.original_trace_id or business_trace.trace_id
                    if business_trace
                    else query.trace_id
                )
            )
        )

        loaded = await load_edi_lineage_index(
            self._uow,
            tenant_id=query.tenant_id,
            original_trace_id=orig_trace_id,
            direction=direction,
            limit=MAX_LINEAGE_ATTEMPTS,
        )
        if loaded.limit_reached:
            log.warning(
                "get_edi_trace_lineage.attempt_limit_reached",
                original_trace_id=orig_trace_id,
                limit=MAX_LINEAGE_ATTEMPTS,
            )

        lineage_index = loaded.index

        msg_rows: list[TraceStageAttemptRow] = [
            TraceStageAttemptRow(
                trace_id=m.trace_id,
                status=m.status.value if m.status else TraceStatus.UNKNOWN.value,
                primary_layer=TraceStageLayer.EDI_MESSAGE.value,
                created_at=m.created_at.isoformat() if m.created_at else None,
                replay_count=m.replay_count,
                parent_trace_id=m.parent_trace_id,
                original_trace_id=m.original_trace_id,
            )
            for m in lineage_index.messages_by_trace.values()
        ]
        json_rows: list[TraceStageAttemptRow] = [
            TraceStageAttemptRow(
                trace_id=j.trace_id,
                status=j.status.value if j.status else TraceStatus.UNKNOWN.value,
                primary_layer=TraceStageLayer.EDI_JSON.value,
                created_at=j.created_at.isoformat() if j.created_at else None,
                replay_count=j.replay_count,
                parent_trace_id=j.parent_trace_id,
                original_trace_id=j.original_trace_id,
            )
            for j_list in lineage_index.jsons_by_trace.values()
            for j in j_list
        ]

        business_stage_rows: list[TraceStageAttemptRow] = [
            TraceStageAttemptRow(
                trace_id=b.trace_id,
                status=b.status.value if b.status else TraceStatus.UNKNOWN.value,
                primary_layer=TraceStageLayer.BUSINESS_JSON.value,
                created_at=b.created_at.isoformat() if b.created_at else None,
                replay_count=b.replay_count,
                parent_trace_id=b.parent_trace_id,
                original_trace_id=b.original_trace_id,
            )
            for b_list in lineage_index.business_jsons_by_trace.values()
            for b in b_list
        ]

        stage_batches = (
            (msg_rows, json_rows, business_stage_rows)
            if direction == EdiDirection.INBOUND
            else (business_stage_rows, json_rows, msg_rows)
        )
        raw_items: list[TraceLineageItemDTO] = aggregate_trace_lineage_attempts(
            stage_batches_in_pipeline_order=stage_batches,
            fallback_root_trace_id=orig_trace_id,
        )
        raw_items.sort(key=lambda x: (str(x.created_at or ""), x.replay_count))

        trace_ids = [item.trace_id for item in raw_items]
        gateways_by_trace = await self._uow.api_gateway_receipts.get_api_gateways_by_trace_ids(
            query.tenant_id, trace_ids
        )
        events_by_trace = await self._uow.traces.list_trace_events_by_trace_ids(
            query.tenant_id, trace_ids
        )

        enriched: list[EdiTraceLineageAttemptDTO] = []
        for item in raw_items:
            own_msg = lineage_index.message_for(item.trace_id)
            own_jsons = lineage_index.jsons_for(item.trace_id)
            own_business_jsons = lineage_index.business_jsons_for(item.trace_id)
            effective_msg = lineage_index.resolve_upstream_message(
                own_msg=own_msg,
                own_jsons=own_jsons,
                own_business_jsons=own_business_jsons,
                orig_trace_id=orig_trace_id,
            )
            effective_jsons = (
                own_jsons
                if direction == EdiDirection.INBOUND
                else lineage_index.resolve_upstream_jsons(
                    own_msg=own_msg,
                    own_jsons=own_jsons,
                    orig_trace_id=orig_trace_id,
                )
            )
            effective_business_jsons = (
                own_business_jsons
                if direction == EdiDirection.INBOUND
                else lineage_index.resolve_upstream_business_jsons(
                    own_msg=own_msg,
                    own_business_jsons=own_business_jsons,
                    orig_trace_id=orig_trace_id,
                )
            )
            gateways = gateways_by_trace.get(item.trace_id, [])
            raw_events = events_by_trace.get(item.trace_id, [])
            event_dtos = tuple(TraceEventDTO.from_domain(ev) for ev in raw_events)

            latest_gw = gateways[-1] if gateways else None
            diagnostics = derive_trace_diagnostics(
                direction=direction.value,
                msg=own_msg,
                jsons=own_jsons,
                gateways=gateways,
                fallback_msg=effective_msg,
                fallback_jsons=effective_jsons,
                business_jsons=own_business_jsons,
                fallback_business_jsons=effective_business_jsons,
            )
            metrics = compute_trace_processing_metrics(
                direction=direction.value,
                pipeline=diagnostics.pipeline,
                msg=own_msg or effective_msg,
                jsons=own_jsons
                or effective_jsons
                or own_business_jsons
                or effective_business_jsons,
                gateways=gateways,
                events=raw_events,
            )

            enriched.append(
                EdiTraceLineageAttemptDTO(
                    trace_id=item.trace_id,
                    correlation_id=item.correlation_id,
                    status=str(item.status),
                    primary_layer=item.primary_layer,
                    created_at=item.created_at,
                    updated_at=_resolve_latest_updated_at(
                        fallback=item.created_at,
                        own_msg=own_msg,
                        own_jsons=own_jsons,
                        own_business_jsons=own_business_jsons,
                        gateways=gateways,
                        events=event_dtos,
                    ),
                    replay_count=item.replay_count,
                    parent_trace_id=item.parent_trace_id,
                    original_trace_id=item.original_trace_id,
                    overall_status=diagnostics.pipeline.overall_status.value,
                    ingest_status=diagnostics.pipeline.ingest.value,
                    transform_status=diagnostics.pipeline.transform.value,
                    delivery_status=diagnostics.pipeline.delivery.value,
                    failed_stage=(
                        diagnostics.pipeline.failed_stage.value
                        if diagnostics.pipeline.failed_stage
                        else None
                    ),
                    error_code=diagnostics.error_code,
                    status_message=diagnostics.status_message,
                    http_status_code=latest_gw.http_status_code if latest_gw else None,
                    mdn_id=own_msg.mdn_id if own_msg else None,
                    mdn_mode=own_msg.mdn_mode if own_msg else None,
                    processing_time_ms=metrics.total_duration_ms,
                    replay_trigger=_detect_replay_trigger(
                        replay_count=item.replay_count,
                        direction=direction,
                        has_own_msg=own_msg is not None,
                        has_own_jsons=bool(own_jsons or own_business_jsons),
                        events=event_dtos,
                    ),
                    events=event_dtos,
                )
            )

        return enriched
