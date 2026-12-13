from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

import structlog
from outbox.ports.outbox_publisher_port import OutboxPublisherPort
from seedwork.domain.types import JsonDict
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_deterministic_id

from edi.application.use_cases.pipeline.classify_inbound_accounts_service import (
    ClassifyInboundAccountsService,
)
from edi.domain.routing.enums import EdiDirection
from edi.domain.transaction.ack_receipt import AckReceiptStatus
from edi.domain.transaction.enums import MessageStatus, PipelineEventType
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class PipelineLifecycleUseCase:
    """
    Application Use Case — Saga Coordinator for the Pipeline Lifecycle.

    Listens to domain events (TRANSFORMATION_COMPLETED, DELIVERY_COMPLETED) and
    coordinates state transitions across the layers (EdiMessage, EdiJson, ApiGateway)
    to ensure strict SRP in the workers.
    """

    def __init__(
        self,
        uow_factory: Callable[[], AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]],
        publisher: OutboxPublisherPort | None = None,
        account_classifier: ClassifyInboundAccountsService | None = None,
    ) -> None:
        self.uow_factory = uow_factory
        self.publisher = publisher
        self._account_classifier = account_classifier or ClassifyInboundAccountsService()

    async def handle_transform_successful(
        self, tenant_id: str, idempotency_key: str | None, payload: JsonDict
    ) -> None:
        """
        Triggered when a TransformUseCase finishes successfully transforming a payload.
        """
        trace_id = str(payload["trace_id"])
        direction_val = payload.get("direction")
        direction = str(direction_val) if direction_val is not None else EdiDirection.INBOUND.value
        logger.info(
            "pipeline_lifecycle.transform_successful",
            trace_id=trace_id,
        )

        async with self.uow_factory() as uow, uow:
            if idempotency_key:
                is_new = await uow.record_idempotency(tenant_id, idempotency_key)
                if not is_new:
                    logger.info("pipeline_lifecycle.duplicate_skipped", trace_id=trace_id)
                    return

            transaction_type: str | None = None
            if direction == EdiDirection.INBOUND.value:
                isa_sender_val = payload.get("isa_sender_id")
                isa_receiver_val = payload.get("isa_receiver_id")
                gs_sender_val = payload.get("gs_sender_id")
                gs_receiver_val = payload.get("gs_receiver_id")
                txn_val = payload.get("transaction_type")

                isa_sender_id = str(isa_sender_val) if isa_sender_val else None
                isa_receiver_id = str(isa_receiver_val) if isa_receiver_val else None
                gs_sender_id = str(gs_sender_val) if gs_sender_val else None
                gs_receiver_id = str(gs_receiver_val) if gs_receiver_val else None
                transaction_type = str(txn_val) if txn_val else None

                if gs_sender_id and gs_receiver_id:
                    await uow.edi_messages.update_edi_message_metadata(
                        trace_id=trace_id,
                        gs_sender_id=gs_sender_id,
                        gs_receiver_id=gs_receiver_id,
                        transaction_type=transaction_type,
                    )
                await uow.edi_messages.update_edi_message_status(
                    trace_id, MessageStatus.TRANSFORMED
                )
                await self._account_classifier.classify_trace(
                    uow=uow,
                    tenant_id=tenant_id,
                    trace_id=trace_id,
                    isa_sender_id=isa_sender_id,
                    isa_receiver_id=isa_receiver_id,
                    gs_sender_id=gs_sender_id,
                    gs_receiver_id=gs_receiver_id,
                    transaction_type=transaction_type,
                )
                await uow.business_jsons.update_non_failed_status(
                    trace_id, MessageStatus.TRANSFORMED
                )
            else:
                trading_partner_id = (
                    str(payload.get("trading_partner_id"))
                    if payload.get("trading_partner_id")
                    else None
                )
                standard_val = (
                    str(payload["standard"])
                    if "standard" in payload and payload["standard"] is not None
                    else None
                )

                if trading_partner_id is not None or standard_val is not None:
                    await uow.edi_jsons.update_edi_json_routing_metadata(
                        trace_id,
                        trading_partner_id=trading_partner_id,
                        standard=standard_val,
                    )
                    await uow.business_jsons.update_routing_metadata(
                        trace_id,
                        trading_partner_id=trading_partner_id,
                        standard=standard_val,
                    )

                await uow.edi_jsons.update_edi_json_status(trace_id, MessageStatus.TRANSFORMED)
                await uow.business_jsons.update_non_failed_status(
                    trace_id, MessageStatus.TRANSFORMED
                )

            deliver_key_seed = idempotency_key if idempotency_key else trace_id
            deliver_idempotency_key = generate_deterministic_id(
                SystemIdPrefix.IDEMPOTENCY, deliver_key_seed, "DELIVER"
            )
            await uow.outbox.append_event(
                tenant_id=tenant_id,
                idempotency_key=deliver_idempotency_key,
                event_type=PipelineEventType.DELIVERY_REQUESTED.value,
                payload={
                    "trace_id": trace_id,
                    "tenant_id": tenant_id,
                },
            )
            await uow.commit()

        logger.info("pipeline_lifecycle.deliver_event_triggered", trace_id=trace_id)

    async def handle_transform_failed(
        self, tenant_id: str, idempotency_key: str | None, payload: JsonDict
    ) -> None:
        """
        Triggered when a TransformUseCase fails fatally.
        """
        trace_id = str(payload["trace_id"])
        direction_val = payload.get("direction")
        direction = str(direction_val) if direction_val is not None else EdiDirection.INBOUND.value
        failure_reason = payload.get("failure_reason", "Unknown failure")

        logger.error(
            "pipeline_lifecycle.transform_failed",
            trace_id=trace_id,
            failure_reason=failure_reason,
        )

        async with self.uow_factory() as uow, uow:
            if idempotency_key:
                is_new = await uow.record_idempotency(tenant_id, idempotency_key)
                if not is_new:
                    logger.info("pipeline_lifecycle.duplicate_skipped", trace_id=trace_id)
                    return

            if direction == EdiDirection.INBOUND.value:
                await uow.edi_messages.update_edi_message_status(trace_id, MessageStatus.FAILED)
            else:
                await uow.edi_jsons.update_edi_json_status(trace_id, MessageStatus.FAILED)
                await uow.business_jsons.update_status(trace_id, MessageStatus.FAILED)
            await uow.commit()

    async def handle_delivery_successful(
        self, tenant_id: str, idempotency_key: str | None, payload: JsonDict
    ) -> None:
        """
        Triggered when a DeliveryUseCase completes its delivery attempt successfully.
        """
        trace_id = str(payload["trace_id"])
        direction_val = payload.get("direction")
        direction = str(direction_val) if direction_val is not None else EdiDirection.INBOUND.value

        logger.info(
            "pipeline_lifecycle.delivery_successful",
            trace_id=trace_id,
        )

        async with self.uow_factory() as uow, uow:
            if idempotency_key:
                is_new = await uow.record_idempotency(tenant_id, idempotency_key)
                if not is_new:
                    logger.info("pipeline_lifecycle.duplicate_skipped", trace_id=trace_id)
                    return

            if direction == EdiDirection.INBOUND.value:
                await uow.api_gateway_receipts.update_api_payload_status(
                    trace_id, MessageStatus.DELIVERED
                )
                await uow.edi_jsons.update_edi_json_status(trace_id, MessageStatus.DELIVERED)
                await uow.business_jsons.update_non_failed_status(trace_id, MessageStatus.DELIVERED)
            else:
                await uow.edi_messages.update_edi_message_status(trace_id, MessageStatus.DELIVERED)
                await uow.ack_receipts.update_status_by_ack_trace_id(
                    tenant_id, trace_id, AckReceiptStatus.SENT
                )
            await uow.commit()

    async def handle_delivery_failed(
        self, tenant_id: str, idempotency_key: str | None, payload: JsonDict
    ) -> None:
        """
        Triggered when a DeliveryUseCase encounters a terminal delivery failure.
        """
        trace_id = str(payload["trace_id"])
        direction_val = payload.get("direction")
        direction = str(direction_val) if direction_val is not None else EdiDirection.INBOUND.value
        failure_reason = payload.get("failure_reason", "Unknown failure")

        logger.error(
            "pipeline_lifecycle.delivery_failed",
            trace_id=trace_id,
            failure_reason=failure_reason,
        )

        async with self.uow_factory() as uow, uow:
            if idempotency_key:
                is_new = await uow.record_idempotency(tenant_id, idempotency_key)
                if not is_new:
                    logger.info("pipeline_lifecycle.duplicate_skipped", trace_id=trace_id)
                    return

            if direction == EdiDirection.INBOUND.value:
                await uow.api_gateway_receipts.update_api_payload_status(
                    trace_id, MessageStatus.FAILED
                )
                await uow.edi_jsons.update_edi_json_status(trace_id, MessageStatus.FAILED)
                await uow.business_jsons.update_status(trace_id, MessageStatus.FAILED)
            else:
                await uow.edi_messages.update_edi_message_status(trace_id, MessageStatus.FAILED)
                await uow.ack_receipts.update_status_by_ack_trace_id(
                    tenant_id, trace_id, AckReceiptStatus.FAILED
                )
            await uow.commit()
