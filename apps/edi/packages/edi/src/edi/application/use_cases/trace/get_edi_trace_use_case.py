from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import structlog
from seedwork.domain.exceptions import Result

from edi.application.responses import (
    ApiGatewayDTO,
    EdiJsonDTO,
    EdiMessageDTO,
    EdiTraceDTO,
    TraceEventDTO,
)
from edi.application.use_cases.routing_resolution_use_case import (
    ResolveRoutingContextQuery,
    RoutingResolutionUnitOfWorkPort,
    RoutingResolutionUseCase,
)
from edi.domain.exceptions import EdiError, TraceNotFoundEdiError
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.summary import derive_trace_diagnostics
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)

_ANCESTOR_BATCH_LIMIT = 100
_MAX_ANCESTOR_HOPS = 10


@dataclass(frozen=True, kw_only=True)
class GetEdiTraceQuery:
    tenant_id: str
    trace_id: str


def _walk_in_memory_ancestor_msg(
    *,
    start_parent_id: str | None,
    orig_id: str | None,
    msg_by_trace: dict[str, EdiMessage],
    jsons_by_trace: dict[str, list[EdiJson]],
) -> EdiMessage | None:
    cursor = start_parent_id
    visited: set[str] = set()
    for _ in range(_MAX_ANCESTOR_HOPS):
        if not cursor or cursor in visited:
            break
        visited.add(cursor)
        parent_msg = msg_by_trace.get(cursor)
        if parent_msg is not None:
            return parent_msg
        parent_jsons = jsons_by_trace.get(cursor, [])
        cursor = parent_jsons[0].parent_trace_id if parent_jsons else None
    return msg_by_trace.get(orig_id) if orig_id else None


def _walk_in_memory_ancestor_jsons(
    *,
    start_parent_id: str | None,
    orig_id: str | None,
    msg_by_trace: dict[str, EdiMessage],
    jsons_by_trace: dict[str, list[EdiJson]],
) -> list[EdiJson]:
    cursor = start_parent_id
    visited: set[str] = set()
    for _ in range(_MAX_ANCESTOR_HOPS):
        if not cursor or cursor in visited:
            break
        visited.add(cursor)
        parent_jsons = jsons_by_trace.get(cursor, [])
        if parent_jsons:
            return parent_jsons
        parent_msg = msg_by_trace.get(cursor)
        cursor = parent_msg.parent_trace_id if parent_msg else None
    return list(jsons_by_trace.get(orig_id, [])) if orig_id else []


class GetEdiTraceUseCase:
    def __init__(
        self,
        uow: DataPlaneUnitOfWorkPort,
        *,
        routing_uow: RoutingResolutionUnitOfWorkPort | None = None,
    ) -> None:
        self._uow = uow
        self._routing_uow = routing_uow

    async def _load_lineage_maps(
        self,
        *,
        tenant_id: str,
        orig_id: str,
        direction: EdiDirection,
    ) -> tuple[dict[str, EdiMessage], dict[str, list[EdiJson]]]:
        lineage_msgs = await self._uow.edi_messages.list_by_original_trace_id(
            tenant_id, orig_id, direction, limit=_ANCESTOR_BATCH_LIMIT
        )
        lineage_jsons = await self._uow.edi_jsons.list_by_original_trace_id(
            tenant_id, orig_id, direction, limit=_ANCESTOR_BATCH_LIMIT
        )

        msg_by_trace: dict[str, EdiMessage] = {m.trace_id: m for m in lineage_msgs}
        if orig_id not in msg_by_trace:
            root_msg = await self._uow.edi_messages.get_edi_message(orig_id, tenant_id=tenant_id)
            if root_msg is not None:
                msg_by_trace[root_msg.trace_id] = root_msg

        jsons_by_trace: dict[str, list[EdiJson]] = {}
        seen_json_ids: set[str] = set()
        for j in lineage_jsons:
            if j.id not in seen_json_ids:
                seen_json_ids.add(j.id)
                jsons_by_trace.setdefault(j.trace_id, []).append(j)
        if orig_id not in jsons_by_trace:
            root_jsons = await self._uow.edi_jsons.get_edi_jsons_by_trace_id(
                orig_id, tenant_id=tenant_id
            )
            for j in root_jsons:
                if j.id not in seen_json_ids:
                    seen_json_ids.add(j.id)
                    jsons_by_trace.setdefault(j.trace_id, []).append(j)

        return msg_by_trace, jsons_by_trace

    async def _hydrate_edi_message(
        self, tenant_id: str, edi_jsons: Sequence[EdiJson]
    ) -> EdiMessage | None:
        if not edi_jsons:
            return None
        first_json = edi_jsons[0]
        orig_id = first_json.original_trace_id
        if orig_id:
            msg_by_trace, jsons_by_trace = await self._load_lineage_maps(
                tenant_id=tenant_id,
                orig_id=orig_id,
                direction=first_json.direction,
            )
            return _walk_in_memory_ancestor_msg(
                start_parent_id=first_json.parent_trace_id,
                orig_id=orig_id,
                msg_by_trace=msg_by_trace,
                jsons_by_trace=jsons_by_trace,
            )
        if first_json.parent_trace_id:
            return await self._uow.edi_messages.get_edi_message(
                first_json.parent_trace_id, tenant_id=tenant_id
            )
        return None

    async def _hydrate_edi_jsons(
        self, tenant_id: str, edi_message: EdiMessage | None
    ) -> list[EdiJson]:
        if edi_message is None:
            return []
        orig_id = edi_message.original_trace_id
        if orig_id:
            msg_by_trace, jsons_by_trace = await self._load_lineage_maps(
                tenant_id=tenant_id,
                orig_id=orig_id,
                direction=edi_message.direction,
            )
            return _walk_in_memory_ancestor_jsons(
                start_parent_id=edi_message.parent_trace_id,
                orig_id=orig_id,
                msg_by_trace=msg_by_trace,
                jsons_by_trace=jsons_by_trace,
            )
        if edi_message.parent_trace_id:
            return await self._uow.edi_jsons.get_edi_jsons_by_trace_id(
                edi_message.parent_trace_id, tenant_id=tenant_id
            )
        return []

    async def execute(self, query: GetEdiTraceQuery) -> Result[EdiTraceDTO, EdiError]:
        """
        Assembles the composite EDI trace waterfall from the UoW stage repositories.
        Walks parent_trace_id upstream if an initial stage was not duplicated on replay.
        """
        own_message = await self._uow.edi_messages.get_edi_message(
            query.trace_id, tenant_id=query.tenant_id
        )
        own_jsons = await self._uow.edi_jsons.get_edi_jsons_by_trace_id(
            query.trace_id, tenant_id=query.tenant_id
        )
        api_gateways = await self._uow.api_gateway_receipts.get_api_gateways_by_trace_id(
            query.tenant_id, query.trace_id
        )

        hydrated_message = (
            await self._hydrate_edi_message(query.tenant_id, own_jsons)
            if own_message is None and own_jsons
            else None
        )
        hydrated_jsons = (
            await self._hydrate_edi_jsons(query.tenant_id, own_message)
            if not own_jsons and own_message is not None
            else []
        )

        edi_message = own_message if own_message is not None else hydrated_message
        edi_jsons = own_jsons if own_jsons else hydrated_jsons

        logger.info(
            "get_edi_trace.assembled",
            tenant_id=query.tenant_id,
            trace_id=query.trace_id,
            edi_message_found=edi_message is not None,
            edi_json_count=len(edi_jsons),
            api_gateway_count=len(api_gateways),
        )

        if edi_message is None and not edi_jsons and not api_gateways:
            not_found = TraceNotFoundEdiError.for_trace_id(query.trace_id)
            logger.error(
                "get_edi_trace.not_found",
                tenant_id=query.tenant_id,
                trace_id=query.trace_id,
                error_code=not_found.code,
            )
            return Result.fail(not_found)

        trace_events = await self._uow.traces.list_trace_events(query.tenant_id, query.trace_id)
        raw_direction = (
            edi_message.direction.value
            if edi_message
            else (edi_jsons[0].direction.value if edi_jsons else EdiDirection.INBOUND.value)
        )
        diagnostics = derive_trace_diagnostics(
            direction=raw_direction,
            msg=own_message,
            jsons=own_jsons,
            gateways=api_gateways,
            fallback_msg=hydrated_message,
            fallback_jsons=hydrated_jsons,
        )

        msg_dto = EdiMessageDTO.from_domain(edi_message) if edi_message else None
        json_dtos = tuple(EdiJsonDTO.from_domain(j) for j in edi_jsons)
        resolved_partner_id: str | None = (msg_dto.trading_partner_id if msg_dto else None) or (
            json_dtos[0].trading_partner_id if json_dtos else None
        )
        resolved_partner_name: str | None = None

        if self._routing_uow is not None:
            routing_ctx = await RoutingResolutionUseCase(self._routing_uow).execute(
                ResolveRoutingContextQuery(
                    tenant_id=query.tenant_id,
                    edi_message=msg_dto,
                    edi_jsons=json_dtos,
                )
            )
            msg_dto = routing_ctx.enrich_message(msg_dto)
            resolved_partner_id = routing_ctx.trading_partner_id or resolved_partner_id
            resolved_partner_name = routing_ctx.trading_partner_name

        return Result.ok(
            EdiTraceDTO(
                edi_message=msg_dto,
                edi_jsons=json_dtos,
                api_gateways=tuple(ApiGatewayDTO.from_domain(r) for r in api_gateways),
                trace_events=tuple(TraceEventDTO.from_domain(ev) for ev in trace_events),
                trading_partner_id=resolved_partner_id,
                trading_partner_name=resolved_partner_name,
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
            )
        )
