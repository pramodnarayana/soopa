"""Application Use Case for Issuing Automated X12 997 Functional Acknowledgments."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from types import TracebackType
from typing import Protocol

import structlog
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.events import EventEnvelope
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_deterministic_id, generate_id

from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.routing.edi_envelope import EdiEnvelope, EdiEnvelopeHeaders
from edi.domain.routing.enums import (
    EdiConnectionType,
    EdiDirection,
    EdiEnvelopeStandard,
    FunctionalAckMode,
)
from edi.domain.routing.inbound_route import InboundRoute
from edi.domain.routing.outbound_route import OutboundRoute
from edi.domain.transaction.ack_policy import (
    resolve_effective_functional_ack_mode,
    should_issue_x12_997,
)
from edi.domain.transaction.ack_receipt import AckReceipt, AckReceiptType
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import EdiStandard, EdiTransactionType, PipelineEventType
from edi.domain.transaction.x12_wire import (
    ParsedX12WireEnvelope,
    normalize_x12_version,
    parse_x12_wire_envelope,
)
from edi.ports.outbound.ack_receipt_repository import AckReceiptRepositoryPort
from edi.ports.outbound.data_plane_outbox_repository_port import DataPlaneOutboxRepositoryPort
from edi.ports.outbound.edi_envelope_repository import EdiEnvelopeRepositoryPort
from edi.ports.outbound.edi_json_repository import EdiJsonRepositoryPort
from edi.ports.outbound.edi_message_repository import EdiMessageRepositoryPort
from edi.ports.outbound.functional_ack_generator_port import (
    FunctionalAckGeneratorPort,
    FunctionalAckRequest,
    GeneratedFunctionalAck,
)
from edi.ports.outbound.inbound_route_repository import InboundRouteRepositoryPort
from edi.ports.outbound.outbound_route_repository import OutboundRouteRepositoryPort
from edi.ports.outbound.trading_partner_repository import TradingPartnerRepositoryPort

logger = structlog.get_logger(__name__)


class FunctionalAckDataPlaneUoWPort(Protocol):
    """Interface-segregated Data Plane UoW surface for Functional Ack generation."""

    edi_messages: EdiMessageRepositoryPort
    edi_jsons: EdiJsonRepositoryPort
    trading_partners: TradingPartnerRepositoryPort
    inbound_routes: InboundRouteRepositoryPort
    outbound_routes: OutboundRouteRepositoryPort
    edi_envelopes: EdiEnvelopeRepositoryPort
    ack_receipts: AckReceiptRepositoryPort
    outbox: DataPlaneOutboxRepositoryPort

    async def __aenter__(self) -> FunctionalAckDataPlaneUoWPort: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool: ...

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None: ...

    async def commit(self) -> None: ...


def _functional_ack_idempotency_key(tenant_id: str, inbound_trace_id: str) -> str:
    return generate_deterministic_id(
        SystemIdPrefix.IDEMPOTENCY,
        f"{tenant_id}:{inbound_trace_id}",
        f"ISSUE_{AckReceiptType.X12_997.value}",
    )


@dataclass(frozen=True, kw_only=True)
class IssueFunctionalAckCommand:
    """Command emitted after inbound transform resolution to evaluate & dispatch Auto-997."""

    tenant_id: str
    inbound_trace_id: str
    transform_succeeded: bool
    failure_reason: str | None = None
    transaction_types: tuple[str, ...] = ()
    gs_functional_id: str | None = None


def functional_ack_command_from_transform_event(
    *,
    tenant_id: str,
    trace_id: str,
    payload: JsonDict,
    transform_succeeded: bool,
) -> IssueFunctionalAckCommand | None:
    """Translate an inbound transform lifecycle event into IssueFunctionalAckCommand, else None."""
    direction_val = payload.get("direction")
    direction = str(direction_val) if direction_val is not None else EdiDirection.INBOUND.value
    if direction != EdiDirection.INBOUND.value:
        return None
    raw_txn = payload.get("transaction_type")
    txn_types = (str(raw_txn),) if raw_txn else ()
    raw_failure = payload.get("failure_reason")
    raw_gs01 = payload.get("gs_functional_id")
    return IssueFunctionalAckCommand(
        tenant_id=tenant_id,
        inbound_trace_id=trace_id,
        transform_succeeded=transform_succeeded,
        failure_reason=str(raw_failure) if raw_failure is not None else None,
        transaction_types=txn_types,
        gs_functional_id=str(raw_gs01) if raw_gs01 is not None else None,
    )


@dataclass(frozen=True, kw_only=True)
class IssueFunctionalAckOutcome:
    """Structured result of automated 997 evaluation and bulkheaded emission."""

    issued: bool
    ack_receipt_id: str | None = None
    ack_trace_id: str | None = None
    skip_reason: str | None = None
    failure_reason: str | None = None


@dataclass(frozen=True, kw_only=True)
class _ReturnChannelTarget:
    strategy_type: str
    connection_type: str
    connection_id: str
    outbound_route: OutboundRoute | None = None


class AckReturnChannelResolver:
    """Resolves outbound transport strategy & return EDI headers for an automated 997."""

    @staticmethod
    async def resolve_target(
        uow: FunctionalAckDataPlaneUoWPort,
        *,
        tenant_id: str,
        trading_partner_id: str | None,
        partner_account_id: str | None,
        edi_msg: EdiMessage,
    ) -> _ReturnChannelTarget | None:
        outbound_route: OutboundRoute | None = None
        if trading_partner_id:
            outbound_route = await uow.outbound_routes.get_outbound_route_by_trading_partner_id(
                tenant_id=tenant_id,
                trading_partner_id=trading_partner_id,
                transaction_type=EdiTransactionType.X12_997.value,
                partner_account_id=partner_account_id,
            )
        if outbound_route is not None:
            if outbound_route.as2_connection_id:
                return _ReturnChannelTarget(
                    strategy_type="as2_connection_id",
                    connection_type=EdiConnectionType.AS2.value,
                    connection_id=outbound_route.as2_connection_id,
                    outbound_route=outbound_route,
                )
            if outbound_route.sftp_connection_id:
                return _ReturnChannelTarget(
                    strategy_type="sftp_connection_id",
                    connection_type=EdiConnectionType.SFTP.value,
                    connection_id=outbound_route.sftp_connection_id,
                    outbound_route=outbound_route,
                )

        if edi_msg.as2_connection_id:
            return _ReturnChannelTarget(
                strategy_type="as2_connection_id",
                connection_type=EdiConnectionType.AS2.value,
                connection_id=edi_msg.as2_connection_id,
                outbound_route=outbound_route,
            )
        return None

    @staticmethod
    async def resolve_ack_headers(
        uow: FunctionalAckDataPlaneUoWPort,
        *,
        tenant_id: str,
        target: _ReturnChannelTarget,
        edi_msg: EdiMessage,
        wire: ParsedX12WireEnvelope,
    ) -> EdiEnvelopeHeaders:
        envelope_id = target.outbound_route.edi_envelope_id if target.outbound_route else None
        envelope: EdiEnvelope | None = None
        if envelope_id:
            envelope = await uow.edi_envelopes.get_by_id(tenant_id, envelope_id)
        if envelope is not None and envelope.standard == EdiEnvelopeStandard.X12:
            headers = envelope.to_envelope_headers(EdiTransactionType.X12_997.value)
            if headers.segment_terminator is None and wire.segment_terminator is not None:
                return EdiEnvelopeHeaders(
                    standard=headers.standard,
                    version=headers.version,
                    transaction_type=headers.transaction_type,
                    usage_indicator=headers.usage_indicator,
                    interchange_sender_qualifier=headers.interchange_sender_qualifier,
                    interchange_sender_id=headers.interchange_sender_id,
                    interchange_receiver_qualifier=headers.interchange_receiver_qualifier,
                    interchange_receiver_id=headers.interchange_receiver_id,
                    gs_sender_id=headers.gs_sender_id,
                    gs_receiver_id=headers.gs_receiver_id,
                    syntax_identifier=headers.syntax_identifier,
                    segment_terminator=wire.segment_terminator,
                    element_separator=headers.element_separator or wire.element_separator,
                    subelement_separator=headers.subelement_separator or wire.subelement_separator,
                )
            return headers

        swapped_sender = (wire.isa_receiver_id or edi_msg.receiver_id or "").strip()
        swapped_receiver = (wire.isa_sender_id or edi_msg.sender_id or "").strip()
        swapped_gs_sender = (
            wire.gs_receiver_id or edi_msg.gs_receiver_id or swapped_sender or ""
        ).strip()
        swapped_gs_receiver = (
            wire.gs_sender_id or edi_msg.gs_sender_id or swapped_receiver or ""
        ).strip()

        return EdiEnvelopeHeaders(
            standard=EdiEnvelopeStandard.X12.value,
            version=normalize_x12_version(wire.x12_version or edi_msg.envelope_version),
            transaction_type=EdiTransactionType.X12_997.value,
            usage_indicator=(wire.usage_indicator or edi_msg.usage_indicator or "P").strip() or "P",
            interchange_sender_qualifier=wire.isa_receiver_qualifier or "ZZ",
            interchange_sender_id=swapped_sender,
            interchange_receiver_qualifier=wire.isa_sender_qualifier or "ZZ",
            interchange_receiver_id=swapped_receiver,
            gs_sender_id=swapped_gs_sender or swapped_sender,
            gs_receiver_id=swapped_gs_receiver or swapped_receiver,
            segment_terminator=wire.segment_terminator,
            element_separator=wire.element_separator,
            subelement_separator=wire.subelement_separator,
        )


def _merge_transaction_types(
    command: IssueFunctionalAckCommand,
    edi_msg: EdiMessage,
    wire: ParsedX12WireEnvelope,
) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            [
                *command.transaction_types,
                *([edi_msg.transaction_type] if edi_msg.transaction_type else []),
                *wire.transaction_types,
            ]
        )
    )


class IssueFunctionalAckUseCase:
    """Evaluates InboundRoute ACK policy and emits a bulkheaded outbound X12 997 trace."""

    def __init__(
        self,
        uow_factory: Callable[[], AbstractAsyncContextManager[FunctionalAckDataPlaneUoWPort]],
        *,
        ack_generator: FunctionalAckGeneratorPort | None = None,
        publisher: OutboxPublisherPort | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._ack_generator = ack_generator
        self._publisher = publisher

    async def execute(self, command: IssueFunctionalAckCommand) -> IssueFunctionalAckOutcome:
        """Evaluate route policy, generate X12 997, and schedule independent outbound delivery."""
        bound_log = logger.bind(
            tenant_id=command.tenant_id,
            inbound_trace_id=command.inbound_trace_id,
            transform_succeeded=command.transform_succeeded,
        )

        try:
            outcome, envelope_to_publish = await self._evaluate_and_emit(command, bound_log)
        except Exception as exc:
            logger.exception(
                "functional_ack.issue_failed",
                tenant_id=command.tenant_id,
                inbound_trace_id=command.inbound_trace_id,
            )
            await self._record_failure_safely(
                tenant_id=command.tenant_id,
                inbound_trace_id=command.inbound_trace_id,
                reason=str(exc),
            )
            return IssueFunctionalAckOutcome(issued=False, failure_reason=str(exc))

        if self._publisher is not None and envelope_to_publish is not None:
            await self._publish_immediately_safely(self._publisher, envelope_to_publish)

        return outcome

    async def _evaluate_and_emit(
        self,
        command: IssueFunctionalAckCommand,
        bound_log: structlog.stdlib.BoundLogger,
    ) -> tuple[IssueFunctionalAckOutcome, EventEnvelope | None]:
        ack_idem_key = _functional_ack_idempotency_key(command.tenant_id, command.inbound_trace_id)
        async with self._uow_factory() as uow, uow:
            is_new = await uow.record_idempotency(command.tenant_id, ack_idem_key)
            if not is_new:
                return IssueFunctionalAckOutcome(
                    issued=False, skip_reason="ack_already_issued"
                ), None

            existing_acks = await uow.ack_receipts.get_by_trace_id(
                command.tenant_id, command.inbound_trace_id
            )
            if any(a.type == AckReceiptType.X12_997 for a in existing_acks):
                return IssueFunctionalAckOutcome(
                    issued=False, skip_reason="ack_already_issued"
                ), None

            edi_msg = await uow.edi_messages.get_edi_message(
                command.inbound_trace_id, tenant_id=command.tenant_id
            )
            if edi_msg is None:
                await uow.release_idempotency(command.tenant_id, ack_idem_key)
                return (
                    IssueFunctionalAckOutcome(
                        issued=False, skip_reason="inbound_edi_message_not_found"
                    ),
                    None,
                )

            wire = parse_x12_wire_envelope(edi_msg.edi_data)
            merged_txn_types = _merge_transaction_types(command, edi_msg, wire)
            effective_standard = edi_msg.format_standard or (
                EdiStandard.X12.value if wire.isa_sender_id else None
            )
            effective_gs01 = command.gs_functional_id or wire.gs_functional_id

            edi_jsons = (
                await uow.edi_jsons.get_edi_jsons_by_trace_id(
                    command.inbound_trace_id, tenant_id=command.tenant_id
                )
                if command.transform_succeeded
                else []
            )
            content_payload: JsonValue = edi_jsons[0].payload if edi_jsons else None

            route = await self._resolve_inbound_route(
                uow=uow,
                tenant_id=command.tenant_id,
                edi_msg=edi_msg,
                wire=wire,
                txn_types=merged_txn_types,
                payload=content_payload,
            )
            trading_partner_id = (
                route.trading_partner_id if route is not None else edi_msg.trading_partner_id
            )
            partner = (
                await uow.trading_partners.get_by_id(command.tenant_id, trading_partner_id)
                if trading_partner_id
                else None
            )
            if route is None and partner is None:
                await uow.release_idempotency(command.tenant_id, ack_idem_key)
                return IssueFunctionalAckOutcome(
                    issued=False, skip_reason="inbound_route_not_found"
                ), None

            effective_ack_mode = resolve_effective_functional_ack_mode(
                route_mode=route.functional_ack_mode if route is not None else None,
                partner_mode=partner.functional_ack_mode
                if partner is not None
                else FunctionalAckMode.NONE,
            )

            decision = should_issue_x12_997(
                ack_mode=effective_ack_mode,
                standard=effective_standard,
                transaction_types=merged_txn_types,
                transform_succeeded=command.transform_succeeded,
                gs_functional_id=effective_gs01,
            )
            if not decision.should_issue:
                await uow.release_idempotency(command.tenant_id, ack_idem_key)
                return IssueFunctionalAckOutcome(
                    issued=False, skip_reason=decision.skip_reason
                ), None

            target = await AckReturnChannelResolver.resolve_target(
                uow,
                tenant_id=command.tenant_id,
                trading_partner_id=trading_partner_id,
                partner_account_id=route.partner_account_id if route is not None else None,
                edi_msg=edi_msg,
            )
            route_ref = route.id if route is not None else None
            if target is None:
                return (
                    await self._fail_with_receipt(
                        uow=uow,
                        bound_log=bound_log,
                        event_name="functional_ack.no_return_channel",
                        tenant_id=command.tenant_id,
                        inbound_trace_id=command.inbound_trace_id,
                        route_id=route_ref,
                        reason="No AS2 or SFTP return channel available for automated 997 acknowledgment.",
                    ),
                    None,
                )

            if self._ack_generator is None:
                return (
                    await self._fail_with_receipt(
                        uow=uow,
                        bound_log=bound_log,
                        event_name="functional_ack.generator_not_configured",
                        tenant_id=command.tenant_id,
                        inbound_trace_id=command.inbound_trace_id,
                        route_id=route_ref,
                        reason="FunctionalAckGeneratorPort is not configured in worker container.",
                    ),
                    None,
                )

            ack_headers = await AckReturnChannelResolver.resolve_ack_headers(
                uow,
                tenant_id=command.tenant_id,
                target=target,
                edi_msg=edi_msg,
                wire=wire,
            )
            errors = (command.failure_reason,) if command.failure_reason else ()
            generated = await self._ack_generator.generate_997(
                FunctionalAckRequest(
                    raw_edi=(edi_msg.edi_data or "").encode("utf-8"),
                    edi_headers=ack_headers,
                    is_accepted=command.transform_succeeded,
                    errors=errors,
                )
            )
            return await self._persist_ack_bundle(
                uow=uow,
                bound_log=bound_log,
                command=command,
                trading_partner_id=trading_partner_id,
                route_id=route_ref,
                target=target,
                ack_headers=ack_headers,
                generated=generated,
            )

    async def _persist_ack_bundle(
        self,
        *,
        uow: FunctionalAckDataPlaneUoWPort,
        bound_log: structlog.stdlib.BoundLogger,
        command: IssueFunctionalAckCommand,
        trading_partner_id: str | None,
        route_id: str | None,
        target: _ReturnChannelTarget,
        ack_headers: EdiEnvelopeHeaders,
        generated: GeneratedFunctionalAck,
    ) -> tuple[IssueFunctionalAckOutcome, EventEnvelope]:
        ack_trace_id = generate_id(SystemIdPrefix.TRACE)
        ack_edi_str = generated.edi_bytes.decode("utf-8")

        ack_msg = EdiMessage.create_outbound(
            id=generate_id(DomainIdPrefix.EDI_MESSAGE.value),
            trace_id=ack_trace_id,
            tenant_id=command.tenant_id,
            parent_trace_id=command.inbound_trace_id,
            original_trace_id=command.inbound_trace_id,
            edi_data=ack_edi_str,
            format_standard=EdiStandard.X12.value,
            transaction_type=EdiTransactionType.X12_997.value,
            sender_id=ack_headers.interchange_sender_id,
            receiver_id=ack_headers.interchange_receiver_id,
            gs_sender_id=ack_headers.gs_sender_id,
            gs_receiver_id=ack_headers.gs_receiver_id,
            trading_partner_id=trading_partner_id,
            envelope_version=ack_headers.version,
            usage_indicator=ack_headers.usage_indicator,
        )
        ack_msg.interchange_control_no = generated.control_number
        ack_msg.connection_type = target.connection_type
        if target.connection_type == EdiConnectionType.AS2.value:
            ack_msg.as2_connection_id = target.connection_id

        await uow.edi_messages.save(ack_msg)
        receipt = AckReceipt.create_outbound_pending(
            tenant_id=command.tenant_id,
            inbound_trace_id=command.inbound_trace_id,
            ack_trace_id=ack_trace_id,
            ack_type=AckReceiptType.X12_997,
            control_number=generated.control_number,
            raw_content=ack_edi_str,
        )
        await uow.ack_receipts.save(receipt)

        deliver_key = generate_deterministic_id(
            SystemIdPrefix.IDEMPOTENCY,
            ack_trace_id,
            PipelineEventType.EXECUTE_DELIVERY_COMMAND.value,
        )
        envelope_to_publish = await uow.outbox.append_event(
            tenant_id=command.tenant_id,
            idempotency_key=deliver_key,
            event_type=PipelineEventType.EXECUTE_DELIVERY_COMMAND.value,
            payload={
                "trace_id": ack_trace_id,
                "tenant_id": command.tenant_id,
                "partner_id": target.connection_id,
                "strategy_type": target.strategy_type,
                "connection_type": target.connection_type,
            },
        )
        await uow.commit()

        bound_log.info(
            "functional_ack.issued",
            route_id=route_id,
            ack_receipt_id=receipt.id,
            ack_trace_id=ack_trace_id,
            ack_code=generated.ack_code,
            control_number=generated.control_number,
            connection_type=target.connection_type,
        )
        return (
            IssueFunctionalAckOutcome(
                issued=True,
                ack_receipt_id=receipt.id,
                ack_trace_id=ack_trace_id,
            ),
            envelope_to_publish,
        )

    async def _fail_with_receipt(
        self,
        *,
        uow: FunctionalAckDataPlaneUoWPort,
        bound_log: structlog.stdlib.BoundLogger,
        event_name: str,
        tenant_id: str,
        inbound_trace_id: str,
        route_id: str | None,
        reason: str,
    ) -> IssueFunctionalAckOutcome:
        bound_log.error(event_name, route_id=route_id)
        failed_receipt = await self._record_failed_receipt(
            uow=uow,
            tenant_id=tenant_id,
            inbound_trace_id=inbound_trace_id,
            raw_content=reason,
        )
        await uow.commit()
        return IssueFunctionalAckOutcome(
            issued=False,
            ack_receipt_id=failed_receipt.id,
            failure_reason=reason,
        )

    async def _resolve_inbound_route(
        self,
        *,
        uow: FunctionalAckDataPlaneUoWPort,
        tenant_id: str,
        edi_msg: EdiMessage,
        wire: ParsedX12WireEnvelope,
        txn_types: Sequence[str],
        payload: JsonValue,
    ) -> InboundRoute | None:
        primary_txn = txn_types[0] if txn_types else edi_msg.transaction_type
        resolution = await uow.inbound_routes.resolve_for_inbound(
            tenant_id,
            trading_partner_id=edi_msg.trading_partner_id,
            isa_sender_id=edi_msg.sender_id or wire.isa_sender_id,
            isa_receiver_id=edi_msg.receiver_id or wire.isa_receiver_id,
            gs_sender_id=edi_msg.gs_sender_id or wire.gs_sender_id,
            gs_receiver_id=edi_msg.gs_receiver_id or wire.gs_receiver_id,
            transaction_type=primary_txn,
            payload=payload,
        )
        route_id = resolution.route_id
        if route_id is None:
            return None
        return await uow.inbound_routes.get_inbound_route_by_id(tenant_id, route_id)

    @staticmethod
    async def _record_failed_receipt(
        *,
        uow: FunctionalAckDataPlaneUoWPort,
        tenant_id: str,
        inbound_trace_id: str,
        raw_content: str | None = None,
    ) -> AckReceipt:
        receipt = AckReceipt.create_outbound_failed(
            tenant_id=tenant_id,
            inbound_trace_id=inbound_trace_id,
            ack_type=AckReceiptType.X12_997,
            raw_content=raw_content,
        )
        return await uow.ack_receipts.save(receipt)

    async def _record_failure_safely(
        self,
        *,
        tenant_id: str,
        inbound_trace_id: str,
        reason: str,
    ) -> None:
        ack_idem_key = _functional_ack_idempotency_key(tenant_id, inbound_trace_id)
        try:
            async with self._uow_factory() as uow, uow:
                is_new = await uow.record_idempotency(tenant_id, ack_idem_key)
                if not is_new:
                    return
                existing = await uow.ack_receipts.get_by_trace_id(tenant_id, inbound_trace_id)
                if not existing:
                    await self._record_failed_receipt(
                        uow=uow,
                        tenant_id=tenant_id,
                        inbound_trace_id=inbound_trace_id,
                        raw_content=reason[:1024],
                    )
                    await uow.commit()
        except Exception:
            logger.exception(
                "functional_ack.failure_receipt_persist_failed",
                tenant_id=tenant_id,
                inbound_trace_id=inbound_trace_id,
            )

    async def _publish_immediately_safely(
        self,
        publisher: OutboxPublisherPort,
        envelope: EventEnvelope,
    ) -> None:
        try:
            await publisher.publish(envelope)
            async with self._uow_factory() as uow, uow:
                await uow.outbox.mark_completed(envelope.id)
                await uow.commit()
        except Exception:
            logger.exception(
                "functional_ack.immediate_publish_failed_outbox_will_retry",
                event_id=envelope.id,
                tenant_id=envelope.tenant_id,
            )


__all__ = [
    "AckReturnChannelResolver",
    "FunctionalAckDataPlaneUoWPort",
    "IssueFunctionalAckCommand",
    "IssueFunctionalAckOutcome",
    "IssueFunctionalAckUseCase",
    "functional_ack_command_from_transform_event",
]
