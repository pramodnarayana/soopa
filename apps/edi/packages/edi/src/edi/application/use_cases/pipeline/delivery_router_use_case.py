import contextlib
from collections.abc import Callable

import structlog
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.events import EventEnvelope
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_deterministic_id

from edi.application.use_cases.pipeline.reconcile_inbound_functional_ack_use_case import (
    InboundFunctionalAckReconciler,
)
from edi.application.use_cases.trace._stage_resolution import resolve_stage_edi_message
from edi.domain.exceptions import (
    MissingRoutingInformationError,
    RouteNotFoundError,
    TradingPartnerInactiveError,
)
from edi.domain.partner.enums import TradingPartnerStatus
from edi.domain.routing.enums import EdiConnectionType, EdiDirection
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.outbound_route import OutboundRoute
from edi.domain.transaction.ack_policy import is_functional_acknowledgment
from edi.domain.transaction.edi_json import EdiJson
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus, PipelineEventType
from edi.domain.transaction.functional_ack_parser import extract_x12_gs_headers
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class DeliveryRouterUseCase:
    """
    Resolves the delivery route and emits an EXECUTE_DELIVERY_COMMAND to be picked up
    by the dedicated EDI delivery worker.
    """

    def __init__(
        self,
        uow_factory: Callable[[], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]],
        publisher: OutboxPublisherPort | None = None,
        ack_reconciler: InboundFunctionalAckReconciler | None = None,
    ) -> None:
        self.uow_factory = uow_factory
        self.publisher = publisher
        self._ack_reconciler = ack_reconciler or InboundFunctionalAckReconciler()

    async def deliver(self, trace_id: str, idempotency_key: str | None = None) -> None:
        """
        Looks up the route for the given trace_id and dispatches to the
        correct delivery handler via the strategy registry.
        """
        logger.info("delivery_router.started", trace_id=trace_id)

        async with self.uow_factory() as uow, uow:
            edi_msg, _ = await resolve_stage_edi_message(uow, trace_id)
            if not edi_msg:
                raise ValueError(f"No EDI Message found for trace_id={trace_id}")

            if idempotency_key:
                is_new = await uow.record_idempotency(edi_msg.tenant_id, idempotency_key)
                if not is_new:
                    logger.info("delivery_router.duplicate_skipped", trace_id=trace_id)
                    return

            (
                partner_account_id,
                sample_payload,
                edi_jsons,
            ) = await self._resolve_json_routing_context(trace_id, edi_msg, uow)

            gs_functional_id = (
                extract_x12_gs_headers(edi_msg.edi_data)[0] if edi_msg.edi_data else None
            )
            if edi_msg.direction == EdiDirection.INBOUND and is_functional_acknowledgment(
                edi_msg.transaction_type,
                gs_functional_id=gs_functional_id,
            ):
                reconciled = await self._ack_reconciler.reconcile_in_uow(
                    uow,
                    tenant_id=edi_msg.tenant_id,
                    inbound_trace_id=trace_id,
                    edi_msg=edi_msg,
                    edi_jsons=edi_jsons,
                )
                optional_route = await self._find_optional_inbound_route(
                    edi_msg,
                    uow,
                    partner_account_id=partner_account_id,
                    payload=sample_payload,
                )
                if optional_route is None:
                    has_match = bool(reconciled.reconciled_outbound_trace_ids)
                    primary_outbound_trace = (
                        reconciled.reconciled_outbound_trace_ids[0] if has_match else None
                    )
                    primary_control_no = (
                        reconciled.matched_control_numbers[0]
                        if reconciled.matched_control_numbers
                        else None
                    )
                    edi_msg.mark_inbound_ack_completed(
                        outbound_trace_id=primary_outbound_trace,
                        control_number=primary_control_no,
                        reconciled=has_match,
                    )
                    await uow.edi_messages.update_outbound_delivery_metadata(edi_msg)
                    await uow.edi_messages.flush_events(edi_msg)
                    await uow.edi_jsons.update_edi_json_status(trace_id, MessageStatus.SUCCESS)
                    await uow.business_jsons.update_non_failed_status(
                        trace_id, MessageStatus.SUCCESS
                    )
                    await uow.commit()
                    logger.info(
                        "delivery_router.inbound_ack_completed_without_route",
                        trace_id=trace_id,
                        transaction_type=edi_msg.transaction_type,
                        reconciled=has_match,
                        reconciled_outbound_trace_ids=list(
                            reconciled.reconciled_outbound_trace_ids
                        ),
                        unmatched_control_numbers=list(reconciled.unmatched_control_numbers),
                    )
                    return

                await self._dispatch_to_outbox(
                    trace_id, optional_route, edi_msg, uow, idempotency_key
                )
                await uow.commit()
                return

            route = await self._resolve_route(
                edi_msg,
                uow,
                partner_account_id=partner_account_id,
                payload=sample_payload,
            )

            await self._dispatch_to_outbox(trace_id, route, edi_msg, uow, idempotency_key)
            await uow.commit()

    async def _resolve_json_routing_context(
        self,
        trace_id: str,
        edi_msg: EdiMessage,
        uow: DataPlaneUnitOfWorkPort,
    ) -> tuple[str | None, JsonValue, list[EdiJson]]:
        edi_jsons = await uow.edi_jsons.get_edi_jsons_by_trace_id(trace_id, edi_msg.tenant_id)
        if not edi_jsons:
            return None, None, []

        distinct_ids = sorted({j.partner_account_id for j in edi_jsons if j.partner_account_id})
        if len(distinct_ids) > 1:
            logger.error(
                "delivery_router.mixed_accounts_in_interchange",
                trace_id=trace_id,
                tenant_id=edi_msg.tenant_id,
                partner_account_ids=distinct_ids,
            )
            return None, None, edi_jsons
        resolved_account_id = distinct_ids[0] if len(distinct_ids) == 1 else None
        return resolved_account_id, edi_jsons[0].payload, edi_jsons

    async def _resolve_route(
        self,
        edi_msg: EdiMessage,
        uow: DataPlaneUnitOfWorkPort,
        *,
        partner_account_id: str | None = None,
        payload: JsonValue = None,
    ) -> OutboundRoute | InboundRoute:
        if edi_msg.direction == EdiDirection.OUTBOUND:
            return await self._get_outbound_route(
                edi_msg, uow, partner_account_id=partner_account_id
            )
        return await self._get_inbound_route(
            edi_msg,
            uow,
            partner_account_id=partner_account_id,
            payload=payload,
        )

    async def _ensure_active_trading_partner(
        self,
        edi_msg: EdiMessage,
        trading_partner_id: str,
        uow: DataPlaneUnitOfWorkPort,
    ) -> None:
        partner = await uow.trading_partners.get_by_id(edi_msg.tenant_id, trading_partner_id)
        if partner is None or partner.status != TradingPartnerStatus.ACTIVE:
            status = partner.status.value if partner is not None else "MISSING"
            logger.error(
                "delivery_router.trading_partner_inactive",
                trace_id=edi_msg.trace_id,
                tenant_id=edi_msg.tenant_id,
                trading_partner_id=trading_partner_id,
                status=status,
            )
            raise TradingPartnerInactiveError(
                trading_partner_id=trading_partner_id,
                tenant_id=edi_msg.tenant_id,
                status=status,
            )

    async def _get_outbound_route(
        self,
        edi_msg: EdiMessage,
        uow: DataPlaneUnitOfWorkPort,
        *,
        partner_account_id: str | None = None,
    ) -> OutboundRoute:
        if not edi_msg.trading_partner_id:
            raise ValueError(
                f"EDI Message {edi_msg.trace_id} is missing trading_partner_id for OUTBOUND routing."
            )

        await self._ensure_active_trading_partner(edi_msg, edi_msg.trading_partner_id, uow)

        route = await uow.outbound_routes.get_outbound_route_by_trading_partner_id(
            trading_partner_id=edi_msg.trading_partner_id,
            tenant_id=edi_msg.tenant_id,
            transaction_type=edi_msg.transaction_type,
            partner_account_id=partner_account_id,
        )
        if not route:
            logger.error(
                "delivery_router.outbound_route_not_found",
                trace_id=edi_msg.trace_id,
                tenant_id=edi_msg.tenant_id,
                trading_partner_id=edi_msg.trading_partner_id,
                partner_account_id=partner_account_id,
                transaction_type=edi_msg.transaction_type,
            )
            raise RouteNotFoundError(
                direction=EdiDirection.OUTBOUND.value,
                sender_id=edi_msg.tenant_id,
                receiver_id=edi_msg.trading_partner_id,
            )
        return route

    async def _find_optional_inbound_route(
        self,
        edi_msg: EdiMessage,
        uow: DataPlaneUnitOfWorkPort,
        *,
        partner_account_id: str | None = None,
        payload: JsonValue = None,
    ) -> InboundRoute | None:
        if not edi_msg.trading_partner_id:
            return None

        await self._ensure_active_trading_partner(edi_msg, edi_msg.trading_partner_id, uow)
        return await uow.inbound_routes.get_inbound_route(
            isa_sender_id=edi_msg.sender_id,
            isa_receiver_id=edi_msg.receiver_id,
            tenant_id=str(edi_msg.tenant_id),
            transaction_type=str(edi_msg.transaction_type) if edi_msg.transaction_type else None,
            trading_partner_id=edi_msg.trading_partner_id,
            partner_account_id=partner_account_id,
            gs_sender_id=edi_msg.gs_sender_id,
            gs_receiver_id=edi_msg.gs_receiver_id,
            payload=payload,
        )

    async def _get_inbound_route(
        self,
        edi_msg: EdiMessage,
        uow: DataPlaneUnitOfWorkPort,
        *,
        partner_account_id: str | None = None,
        payload: JsonValue = None,
    ) -> InboundRoute:
        sender_id = edi_msg.sender_id
        receiver_id = edi_msg.receiver_id
        transaction_type = edi_msg.transaction_type

        if not edi_msg.trading_partner_id:
            raise MissingRoutingInformationError(trace_id=edi_msg.trace_id)

        logger.debug(
            "looking_up_inbound_route",
            trading_partner_id=edi_msg.trading_partner_id,
            partner_account_id=partner_account_id,
            sender_id=sender_id,
            receiver_id=receiver_id,
            gs_sender_id=edi_msg.gs_sender_id,
            gs_receiver_id=edi_msg.gs_receiver_id,
            tenant_id=edi_msg.tenant_id,
            transaction_type=transaction_type,
        )

        route = await self._find_optional_inbound_route(
            edi_msg,
            uow,
            partner_account_id=partner_account_id,
            payload=payload,
        )
        if not route:
            logger.error(
                "inbound_route_not_found",
                trading_partner_id=edi_msg.trading_partner_id,
                partner_account_id=partner_account_id,
                sender_id=sender_id,
                receiver_id=receiver_id,
                gs_sender_id=edi_msg.gs_sender_id,
                gs_receiver_id=edi_msg.gs_receiver_id,
            )
            raise RouteNotFoundError(
                direction="INBOUND",
                sender_id=str(sender_id or edi_msg.trading_partner_id or ""),
                receiver_id=str(receiver_id or ""),
            )
        return route

    @staticmethod
    def _resolve_destination(route: OutboundRoute | InboundRoute) -> tuple[str, str | None]:
        if route.connection_type == EdiConnectionType.SFTP:
            return "sftp_connection_id", route.sftp_connection_id
        if route.connection_type == EdiConnectionType.AS2:
            return "as2_connection_id", route.as2_connection_id
        if isinstance(route, InboundRoute) and route.connection_type == EdiConnectionType.WEBHOOK:
            return "webhook_id", route.webhook_id
        raise ValueError(f"Unsupported connection type: {route.connection_type}")

    async def _dispatch_to_outbox(
        self,
        trace_id: str,
        route: OutboundRoute | InboundRoute,
        edi_msg: EdiMessage,
        uow: DataPlaneUnitOfWorkPort,
        idempotency_key: str | None,
    ) -> EventEnvelope:
        if not route.connection_type:
            route_id = route.id if isinstance(route, OutboundRoute) else "inbound_route"
            raise ValueError(f"Route {route_id} does not specify a connection_type.")

        strategy_type, partner_id = self._resolve_destination(route)

        if not partner_id:
            route_id = route.id if isinstance(route, OutboundRoute) else "inbound_route"
            raise ValueError(
                f"Route {route_id} is configured for {route.connection_type} but destination ID is missing."
            )

        if not idempotency_key:
            raise ValueError("idempotency_key is required for strict event chaining")

        command_key = generate_deterministic_id(
            SystemIdPrefix.IDEMPOTENCY, idempotency_key, "EXECUTE_DELIVERY_COMMAND"
        )

        logger.info(
            "routing.delivery_command_emitted",
            trace_id=trace_id,
            partner_id=partner_id,
            strategy_type=strategy_type,
        )

        command_payload: JsonDict = {
            "trace_id": trace_id,
            "tenant_id": edi_msg.tenant_id,
            "partner_id": partner_id,
            "strategy_type": strategy_type,
            "connection_type": route.connection_type,
        }
        if isinstance(route, InboundRoute) and route.connection_type == EdiConnectionType.WEBHOOK:
            command_payload["webhook_payload_format"] = route.webhook_payload_format.value

        envelope = await uow.outbox.append_event(
            tenant_id=edi_msg.tenant_id,
            idempotency_key=command_key,
            event_type=PipelineEventType.EXECUTE_DELIVERY_COMMAND.value,
            payload=command_payload,
        )
        return envelope
