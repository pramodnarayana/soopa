from __future__ import annotations

from collections.abc import MutableMapping, Sequence
from dataclasses import dataclass, field

import structlog
from seedwork.domain.exceptions import Result

from edi.application.responses import (
    AckReceiptDTO,
    ApiGatewayDTO,
    BusinessJsonDTO,
    EdiJsonDTO,
    EdiMessageDTO,
    EdiTraceDTO,
    TraceEventDTO,
    TraceProcessingMetricsDTO,
)
from edi.application.use_cases.routing_resolution_use_case import (
    ResolveRoutingContextQuery,
    RoutingResolutionUnitOfWorkPort,
    RoutingResolutionUseCase,
)
from edi.application.use_cases.trace._lineage_index import (
    MAX_LINEAGE_ATTEMPTS,
    EdiLineageLoadResult,
    load_edi_lineage_index,
)
from edi.domain.exceptions import EdiError, TraceNotFoundEdiError
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.business_json import BusinessJson
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.summary import (
    compute_trace_processing_metrics,
    derive_trace_diagnostics,
)
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, kw_only=True)
class GetEdiTraceQuery:
    tenant_id: str
    trace_id: str


@dataclass(frozen=True)
class _EdiLineageCache:
    """Request-scoped cache preventing duplicate lineage index reads across hydration passes."""

    entries: MutableMapping[tuple[str, str, EdiDirection], EdiLineageLoadResult] = field(
        default_factory=dict
    )


class GetEdiTraceUseCase:
    def __init__(
        self,
        uow: DataPlaneUnitOfWorkPort,
        *,
        routing_uow: RoutingResolutionUnitOfWorkPort | None = None,
    ) -> None:
        self._uow = uow
        self._routing_uow = routing_uow

    async def _load_lineage_once(
        self,
        lineage_cache: _EdiLineageCache,
        *,
        tenant_id: str,
        original_trace_id: str,
        direction: EdiDirection,
        trace_id: str,
    ) -> EdiLineageLoadResult:
        cache_key = (tenant_id, original_trace_id, direction)
        cached = lineage_cache.entries.get(cache_key)
        if cached is not None:
            return cached
        loaded = await load_edi_lineage_index(
            self._uow,
            tenant_id=tenant_id,
            original_trace_id=original_trace_id,
            direction=direction,
            limit=MAX_LINEAGE_ATTEMPTS,
        )
        if loaded.limit_reached:
            logger.warning(
                "get_edi_trace.lineage_attempt_limit_reached",
                tenant_id=tenant_id,
                trace_id=trace_id,
                original_trace_id=original_trace_id,
                limit=MAX_LINEAGE_ATTEMPTS,
            )
        lineage_cache.entries[cache_key] = loaded
        return loaded

    async def _hydrate_edi_message(
        self,
        tenant_id: str,
        edi_jsons: Sequence[EdiJson],
        business_jsons: Sequence[BusinessJson] = (),
        *,
        lineage_cache: _EdiLineageCache | None = None,
    ) -> EdiMessage | None:
        if not edi_jsons and not business_jsons:
            return None
        anchor: EdiJson | BusinessJson = edi_jsons[0] if edi_jsons else business_jsons[0]
        direction = anchor.direction
        if direction != EdiDirection.INBOUND:
            return None

        if anchor.parent_trace_id:
            direct = await self._uow.edi_messages.get_edi_message(
                anchor.parent_trace_id, tenant_id=tenant_id
            )
            if direct is not None and direct.direction == direction:
                return direct

        orig_id = anchor.original_trace_id
        if not orig_id or orig_id in (anchor.trace_id, anchor.parent_trace_id):
            return None

        if not anchor.parent_trace_id:
            root_msg = await self._uow.edi_messages.get_edi_message(orig_id, tenant_id=tenant_id)
            return root_msg if root_msg is not None and root_msg.direction == direction else None

        cache = lineage_cache if lineage_cache is not None else _EdiLineageCache()
        loaded = await self._load_lineage_once(
            cache,
            tenant_id=tenant_id,
            original_trace_id=orig_id,
            direction=direction,
            trace_id=anchor.trace_id,
        )
        resolved = loaded.index.resolve_upstream_message(
            own_msg=None,
            own_jsons=edi_jsons,
            own_business_jsons=business_jsons,
            orig_trace_id=orig_id,
        )
        if resolved is None:
            return None
        if resolved.storage_uri:
            hydrated = await self._uow.edi_messages.get_edi_message(
                resolved.trace_id, tenant_id=tenant_id
            )
            return hydrated if hydrated is not None else resolved
        return resolved

    async def _hydrate_edi_jsons(
        self,
        tenant_id: str,
        edi_message: EdiMessage | None,
        *,
        lineage_cache: _EdiLineageCache | None = None,
    ) -> list[EdiJson]:
        if edi_message is None:
            return []
        direction = edi_message.direction

        if edi_message.parent_trace_id:
            direct = [
                j
                for j in await self._uow.edi_jsons.get_edi_jsons_by_trace_id(
                    edi_message.parent_trace_id, tenant_id=tenant_id
                )
                if j.direction == direction
            ]
            if direct:
                return direct

        orig_id = edi_message.original_trace_id
        if not orig_id or orig_id in (edi_message.trace_id, edi_message.parent_trace_id):
            return []

        if not edi_message.parent_trace_id:
            return [
                j
                for j in await self._uow.edi_jsons.get_edi_jsons_by_trace_id(
                    orig_id, tenant_id=tenant_id
                )
                if j.direction == direction
            ]

        cache = lineage_cache if lineage_cache is not None else _EdiLineageCache()
        loaded = await self._load_lineage_once(
            cache,
            tenant_id=tenant_id,
            original_trace_id=orig_id,
            direction=direction,
            trace_id=edi_message.trace_id,
        )
        resolved_jsons = loaded.index.resolve_upstream_jsons(
            own_msg=edi_message,
            own_jsons=(),
            orig_trace_id=orig_id,
        )
        if not resolved_jsons:
            return []
        if any(j.storage_uri for j in resolved_jsons):
            hydrated = [
                j
                for j in await self._uow.edi_jsons.get_edi_jsons_by_trace_id(
                    resolved_jsons[0].trace_id, tenant_id=tenant_id
                )
                if j.direction == direction
            ]
            if hydrated:
                return hydrated
        return list(resolved_jsons)

    async def _hydrate_business_jsons(
        self,
        tenant_id: str,
        edi_message: EdiMessage | None,
        *,
        lineage_cache: _EdiLineageCache | None = None,
    ) -> list[BusinessJson]:
        if edi_message is None:
            return []
        direction = edi_message.direction

        if edi_message.parent_trace_id:
            direct = [
                b
                for b in await self._uow.business_jsons.get_by_trace_id(
                    edi_message.parent_trace_id, tenant_id=tenant_id
                )
                if b.direction == direction
            ]
            if direct:
                return direct

        orig_id = edi_message.original_trace_id
        if not orig_id or orig_id in (edi_message.trace_id, edi_message.parent_trace_id):
            return []

        if not edi_message.parent_trace_id:
            return [
                b
                for b in await self._uow.business_jsons.get_by_trace_id(
                    orig_id, tenant_id=tenant_id
                )
                if b.direction == direction
            ]

        cache = lineage_cache if lineage_cache is not None else _EdiLineageCache()
        loaded = await self._load_lineage_once(
            cache,
            tenant_id=tenant_id,
            original_trace_id=orig_id,
            direction=direction,
            trace_id=edi_message.trace_id,
        )
        resolved = loaded.index.resolve_upstream_business_jsons(
            own_msg=edi_message,
            own_business_jsons=(),
            orig_trace_id=orig_id,
        )
        if not resolved:
            return []
        if any(b.storage_uri for b in resolved):
            hydrated = [
                b
                for b in await self._uow.business_jsons.get_by_trace_id(
                    resolved[0].trace_id, tenant_id=tenant_id
                )
                if b.direction == direction
            ]
            if hydrated:
                return hydrated
        return list(resolved)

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
        own_business_jsons = await self._uow.business_jsons.get_by_trace_id(
            query.trace_id, tenant_id=query.tenant_id
        )
        api_gateways = await self._uow.api_gateway_receipts.get_api_gateways_by_trace_id(
            query.tenant_id, query.trace_id
        )
        lineage_cache = _EdiLineageCache()

        hydrated_message = (
            await self._hydrate_edi_message(
                query.tenant_id, own_jsons, own_business_jsons, lineage_cache=lineage_cache
            )
            if own_message is None and (own_jsons or own_business_jsons)
            else None
        )
        hydrated_jsons = (
            await self._hydrate_edi_jsons(query.tenant_id, own_message, lineage_cache=lineage_cache)
            if not own_jsons and own_message is not None
            else []
        )
        hydrated_business_jsons = (
            await self._hydrate_business_jsons(
                query.tenant_id, own_message, lineage_cache=lineage_cache
            )
            if not own_business_jsons and own_message is not None
            else []
        )

        edi_message = own_message if own_message is not None else hydrated_message
        edi_jsons = own_jsons if own_jsons else hydrated_jsons
        business_jsons = own_business_jsons if own_business_jsons else hydrated_business_jsons

        logger.info(
            "get_edi_trace.assembled",
            tenant_id=query.tenant_id,
            trace_id=query.trace_id,
            edi_message_found=edi_message is not None,
            edi_json_count=len(edi_jsons),
            business_json_count=len(business_jsons),
            api_gateway_count=len(api_gateways),
        )

        if edi_message is None and not edi_jsons and not business_jsons and not api_gateways:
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
            else (
                edi_jsons[0].direction.value
                if edi_jsons
                else (
                    business_jsons[0].direction.value
                    if business_jsons
                    else EdiDirection.INBOUND.value
                )
            )
        )
        diagnostics = derive_trace_diagnostics(
            direction=raw_direction,
            msg=own_message,
            jsons=own_jsons,
            gateways=api_gateways,
            fallback_msg=hydrated_message,
            fallback_jsons=hydrated_jsons,
            business_jsons=own_business_jsons,
            fallback_business_jsons=hydrated_business_jsons,
        )

        msg_dto = EdiMessageDTO.from_domain(edi_message) if edi_message else None
        json_dtos = tuple(EdiJsonDTO.from_domain(j) for j in edi_jsons)
        business_json_dtos = tuple(BusinessJsonDTO.from_domain(b) for b in business_jsons)
        resolved_partner_id: str | None = (
            (msg_dto.trading_partner_id if msg_dto else None)
            or (json_dtos[0].trading_partner_id if json_dtos else None)
            or (business_json_dtos[0].trading_partner_id if business_json_dtos else None)
        )
        resolved_partner_name: str | None = None

        if self._routing_uow is not None:
            routing_ctx = await RoutingResolutionUseCase(self._routing_uow).execute(
                ResolveRoutingContextQuery(
                    tenant_id=query.tenant_id,
                    edi_message=msg_dto,
                    edi_jsons=json_dtos,
                    business_jsons=business_json_dtos,
                )
            )
            msg_dto = routing_ctx.enrich_message(msg_dto)
            resolved_partner_id = routing_ctx.trading_partner_id or resolved_partner_id
            resolved_partner_name = routing_ctx.trading_partner_name

        metrics = compute_trace_processing_metrics(
            direction=raw_direction,
            pipeline=diagnostics.pipeline,
            msg=own_message or edi_message,
            jsons=own_jsons or edi_jsons or own_business_jsons or business_jsons,
            gateways=api_gateways,
            events=trace_events,
        )
        ack_records = list(
            await self._uow.ack_receipts.get_by_trace_id(query.tenant_id, query.trace_id)
        )
        if not ack_records:
            ack_records = list(
                await self._uow.ack_receipts.get_all_by_ack_trace_id(
                    query.tenant_id, query.trace_id
                )
            )

        return Result.ok(
            EdiTraceDTO(
                edi_message=msg_dto,
                edi_jsons=json_dtos,
                business_jsons=business_json_dtos,
                api_gateways=tuple(ApiGatewayDTO.from_domain(r) for r in api_gateways),
                trace_events=tuple(TraceEventDTO.from_domain(ev) for ev in trace_events),
                ack_receipts=tuple(AckReceiptDTO.from_domain(a) for a in ack_records),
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
                processing_time_ms=metrics.total_duration_ms,
                stage_timings=TraceProcessingMetricsDTO.from_domain(metrics),
            )
        )
