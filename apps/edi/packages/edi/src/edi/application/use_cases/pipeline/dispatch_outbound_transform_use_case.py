"""Use Case for dispatching Outbound EDI JSON or Business JSON transforms to Compute Worker."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol

import structlog
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.events import EventEnvelope
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_deterministic_id

from edi.application.use_cases.pipeline.canonical_projection_service import (
    load_outbound_source_batch,
)
from edi.core.pipeline.transaction_type_resolver import TransactionTypeResolver
from edi.domain.canonical import CanonicalMapperRegistry, build_default_canonical_registry
from edi.domain.exceptions import (
    OutboundRouteNotFoundError,
    TraceNotFoundError,
    TradingPartnerInactiveError,
    UnresolvableTransactionTypeError,
)
from edi.domain.partner.enums import TradingPartnerStatus
from edi.domain.routing.constants import WILDCARD_TRANSACTION_TYPE
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.domain.routing.enums import EdiDirection, EdiEnvelopeStandard
from edi.domain.routing.outbound_route import OutboundRoute
from edi.domain.transaction.enums import EdiStandard, OutboundPayloadFormat, PipelineEventType
from edi.ports.outbound.transformer_port import TransformerPort
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class OutboundTransformSettingsPort(Protocol):
    @property
    def edi_environment(self) -> str: ...


class _OutboundRecordProtocol(Protocol):
    @property
    def tenant_id(self) -> str: ...
    @property
    def trace_id(self) -> str: ...
    @property
    def trading_partner_id(self) -> str | None: ...
    @property
    def partner_account_id(self) -> str | None: ...
    @property
    def transaction_type(self) -> str | None: ...
    @property
    def business_metadata(self) -> JsonDict | None: ...


class DispatchOutboundTransformUseCase:
    """Orchestrates outbound JSON (EDI JSON or Business JSON) to EDI transformation."""

    def __init__(
        self,
        uow_factory: Callable[[], AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]],
        transformer: TransformerPort,
        settings: OutboundTransformSettingsPort,
        publisher: OutboxPublisherPort | None = None,
        canonical_registry: CanonicalMapperRegistry | None = None,
    ) -> None:
        self.uow_factory = uow_factory
        self.transformer = transformer
        self._settings = settings
        self.publisher = publisher
        self._canonical_registry = canonical_registry or build_default_canonical_registry()

    async def _resolve_envelope_for_outbound(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        trading_partner_id: str,
        partner_account_id: str | None,
        outbound_route: OutboundRoute,
        uow: DataPlaneUnitOfWorkPort,
    ) -> EdiEnvelope | None:
        if outbound_route.edi_envelope_id:
            env = await uow.edi_envelopes.get_by_id(
                tenant_id=tenant_id, envelope_id=outbound_route.edi_envelope_id
            )
            if env is not None:
                return env

        partner_envelopes = await uow.edi_envelopes.list_by_partner(
            tenant_id=tenant_id, trading_partner_id=trading_partner_id
        )
        if len(partner_envelopes) == 1:
            return partner_envelopes[0]
        if len(partner_envelopes) > 1:
            logger.error(
                "outbound_transform.ambiguous_unlinked_edi_envelopes",
                trace_id=trace_id,
                tenant_id=tenant_id,
                trading_partner_id=trading_partner_id,
                partner_account_id=partner_account_id,
                outbound_route_id=outbound_route.id,
                candidate_envelope_ids=[e.id for e in partner_envelopes],
            )
        return None

    async def _resolve_route_config(
        self,
        record: _OutboundRecordProtocol,
        trace_id: str,
        transaction_type: str | None,
        uow: DataPlaneUnitOfWorkPort,
    ) -> tuple[str, EdiEnvelope, OutboundRoute]:
        trading_partner_id = record.trading_partner_id
        tenant_id = record.tenant_id

        business_metadata = record.business_metadata or {}
        routing_meta = business_metadata.get("_routing")
        if isinstance(routing_meta, dict) and not trading_partner_id:
            tp_id = routing_meta.get("trading_partner_id")
            trading_partner_id = str(tp_id) if tp_id else None

        if not trading_partner_id or not tenant_id:
            raise TraceNotFoundError(trace_id)

        partner = await uow.trading_partners.get_by_id(tenant_id, trading_partner_id)
        if partner is None or partner.status != TradingPartnerStatus.ACTIVE:
            status = partner.status.value if partner is not None else "MISSING"
            logger.error(
                "outbound_transform.trading_partner_inactive",
                trace_id=trace_id,
                tenant_id=tenant_id,
                trading_partner_id=trading_partner_id,
                status=status,
            )
            raise TradingPartnerInactiveError(
                trading_partner_id=trading_partner_id,
                tenant_id=tenant_id,
                status=status,
            )

        outbound_route = await uow.outbound_routes.get_outbound_route_by_trading_partner_id(
            trading_partner_id=trading_partner_id,
            tenant_id=tenant_id,
            transaction_type=transaction_type,
            partner_account_id=record.partner_account_id,
        )
        if not outbound_route:
            raise OutboundRouteNotFoundError(
                trading_partner_id=trading_partner_id,
                tenant_id=tenant_id,
            )

        envelope = await self._resolve_envelope_for_outbound(
            tenant_id=tenant_id,
            trace_id=trace_id,
            trading_partner_id=trading_partner_id,
            partner_account_id=record.partner_account_id,
            outbound_route=outbound_route,
            uow=uow,
        )
        if envelope is None:
            raise OutboundRouteNotFoundError(
                trading_partner_id=trading_partner_id,
                tenant_id=tenant_id,
            )

        return trading_partner_id, envelope, outbound_route

    async def _offload_to_compute_queue(
        self,
        trace_id: str,
        tenant_id: str,
        standard: str,
        transaction_type: str,
        envelope: EdiEnvelope,
        uow: DataPlaneUnitOfWorkPort,
        trading_partner_id: str,
        idempotency_key: str | None = None,
        source_format: str = OutboundPayloadFormat.EDI_JSON.value,
    ) -> EventEnvelope:
        logger.info(
            "outbound_transform.offloaded_to_compute_queue",
            trace_id=trace_id,
            standard=standard,
            source_format=source_format,
        )
        if not idempotency_key:
            raise ValueError("idempotency_key is required for strict event chaining")

        compute_key = generate_deterministic_id(
            SystemIdPrefix.IDEMPOTENCY, idempotency_key, "COMPUTE_TRANSFORMATION_COMMAND"
        )

        if envelope.standard == EdiEnvelopeStandard.X12:
            if not envelope.gs_sender_id or not envelope.gs_sender_id.strip():
                raise ValueError(
                    f"Mandatory GS Sender ID is missing for trading partner {trading_partner_id}"
                )
            if not envelope.gs_receiver_id or not envelope.gs_receiver_id.strip():
                raise ValueError(
                    f"Mandatory GS Receiver ID is missing for trading partner {trading_partner_id}"
                )
        elif envelope.standard == EdiEnvelopeStandard.EDIFACT and (
            not envelope.syntax_identifier or not envelope.syntax_identifier.strip()
        ):
            raise ValueError(
                f"Mandatory EDIFACT syntax_identifier is missing for trading partner {trading_partner_id}"
            )

        usage_indicator = envelope.usage_indicator.value or self._settings.edi_environment
        if not usage_indicator or not usage_indicator.strip():
            raise ValueError(
                f"Mandatory Usage Indicator is missing for trading partner {trading_partner_id}"
            )

        return await uow.outbox.append_event(
            tenant_id=tenant_id,
            idempotency_key=compute_key,
            event_type=PipelineEventType.COMPUTE_TRANSFORMATION_COMMAND.value,
            payload={
                "trace_id": trace_id,
                "tenant_id": tenant_id,
                "direction": EdiDirection.OUTBOUND.value,
                "standard": standard,
                "source_format": source_format,
                "version": envelope.version,
                "transaction_type": transaction_type,
                "interchange_sender_qualifier": envelope.interchange_sender_qualifier,
                "interchange_sender_id": envelope.interchange_sender_id,
                "interchange_receiver_qualifier": envelope.interchange_receiver_qualifier,
                "interchange_receiver_id": envelope.interchange_receiver_id,
                "gs_sender_id": envelope.gs_sender_id,
                "gs_receiver_id": envelope.gs_receiver_id,
                "syntax_identifier": envelope.syntax_identifier,
                "usage_indicator": usage_indicator,
                "segment_terminator": envelope.segment_terminator,
                "element_separator": envelope.element_separator,
                "subelement_separator": envelope.subelement_separator,
            },
        )

    def _resolve_transaction_type(
        self,
        outbound_route: OutboundRoute | None,
        record: _OutboundRecordProtocol,
        payload: JsonValue | None,
        trace_id: str,
        trading_partner_id: str | None,
    ) -> str:
        route_txn_type = (
            outbound_route.transaction_type
            if outbound_route and outbound_route.transaction_type != WILDCARD_TRANSACTION_TYPE
            else None
        )
        explicit_txn_type = record.transaction_type or route_txn_type

        transaction_type = TransactionTypeResolver.resolve(
            explicit_type=explicit_txn_type,
            payload=payload,
            canonical_registry=self._canonical_registry,
        )

        if not transaction_type:
            raise UnresolvableTransactionTypeError(trace_id)

        if not route_txn_type and not record.transaction_type:
            logger.info(
                "outbound_transform.transaction_type_inferred_from_payload",
                trace_id=trace_id,
                resolved_type=transaction_type,
                trading_partner_id=trading_partner_id,
            )
        return transaction_type

    def _validate_payload_exists(self, json_payload: JsonValue | None, trace_id: str) -> None:
        if isinstance(json_payload, dict):
            if not json_payload:
                raise TraceNotFoundError(trace_id)
            return
        if isinstance(json_payload, list):
            if not json_payload or not all(
                isinstance(item, dict) and item for item in json_payload
            ):
                raise TraceNotFoundError(trace_id)
            return
        raise TraceNotFoundError(trace_id)

    async def execute(
        self,
        trace_id: str,
        idempotency_key: str | None = None,
        *,
        source_format: str | None = None,
    ) -> None:
        """Orchestrates outbound JSON (EDI JSON or Business JSON) to EDI transformation."""
        logger.info("outbound_transform.started", trace_id=trace_id, source_format=source_format)

        async with self.uow_factory() as uow, uow:
            biz_rows, edi_rows, resolved_format = await load_outbound_source_batch(
                uow, trace_id, source_format=source_format
            )
            primary_record: _OutboundRecordProtocol = biz_rows[0] if biz_rows else edi_rows[0]
            json_payload: JsonValue | None = (
                biz_rows[0].payload if biz_rows else edi_rows[0].payload
            )

            if idempotency_key:
                is_new = await uow.record_idempotency(primary_record.tenant_id, idempotency_key)
                if not is_new:
                    logger.info("outbound_transform.duplicate_skipped", trace_id=trace_id)
                    return

            self._validate_payload_exists(json_payload, trace_id)

            inferred_txn = TransactionTypeResolver.resolve(
                explicit_type=primary_record.transaction_type,
                payload=json_payload,
                canonical_registry=self._canonical_registry,
            )

            trading_partner_id, envelope, outbound_route = await self._resolve_route_config(
                primary_record, trace_id, inferred_txn, uow=uow
            )

            standard = (
                EdiStandard.EDIFACT.value
                if envelope.standard == EdiEnvelopeStandard.EDIFACT
                else EdiStandard.X12.value
            )
            transaction_type = self._resolve_transaction_type(
                outbound_route=outbound_route,
                record=primary_record,
                payload=json_payload,
                trace_id=trace_id,
                trading_partner_id=trading_partner_id,
            )

            await self._offload_to_compute_queue(
                trace_id,
                primary_record.tenant_id or "",
                standard,
                transaction_type,
                envelope,
                uow,
                trading_partner_id,
                idempotency_key,
                source_format=resolved_format,
            )
            await uow.commit()

        logger.info("outbound_transform.completed", trace_id=trace_id)
