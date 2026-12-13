import contextlib
import json
from collections.abc import Callable

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import ErrorCode
from seedwork.domain.types import JsonValue
from seedwork.utils import generate_id

from edi.core.pipeline.delivery.base import (
    BaseDeliveryStrategy,
    TerminalDeliveryError,
    TransientDeliveryError,
)
from edi.core.pipeline.delivery.webhook_payload_selector import WebhookPayloadSelector
from edi.core.pipeline.webhook_payload import EdiWebhookEnvelopeMetadata, EdiWebhookPayload
from edi.domain.constants import EdiIdPrefix as DomainIdPrefix
from edi.domain.routing.enums import EdiDirection, WebhookPayloadFormat
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import MessageStatus
from edi.domain.transaction.gateway_receipt import ApiGatewayReceipt
from edi.ports.outbound.exceptions import PortConnectionError, PortTimeoutError
from edi.ports.outbound.http_delivery_port import HttpDeliveryPort
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class WebhookDeliveryStrategy(BaseDeliveryStrategy):
    def __init__(
        self,
        uow_factory: Callable[[], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]],
        http_delivery: HttpDeliveryPort,
        vault: SecretStorePort | None = None,
        payload_selector: WebhookPayloadSelector | None = None,
    ) -> None:
        super().__init__(uow_factory, vault)
        self.http_delivery = http_delivery
        self._payload_selector = payload_selector or WebhookPayloadSelector()

    async def _build_payload(
        self,
        trace_id: str,
        partner_id: str,
        edi_msg: EdiMessage,
        uow: DataPlaneUnitOfWorkPort,
        payload_format: WebhookPayloadFormat = WebhookPayloadFormat.EDI_JSON,
    ) -> tuple[str, EdiWebhookPayload, str | None, str]:
        partner = await uow.webhooks.get_webhook(edi_msg.tenant_id, partner_id)
        if not partner:
            raise TerminalDeliveryError(
                message=f"Webhook partner {partner_id} not found.",
                code=ErrorCode.NOT_FOUND,
                details={"partner_id": partner_id},
            )

        selected = await self._payload_selector.select(
            uow=uow,
            trace_id=trace_id,
            tenant_id=edi_msg.tenant_id,
            payload_format=payload_format,
        )

        direction_val = edi_msg.direction.value if edi_msg.direction else EdiDirection.INBOUND.value

        envelope_meta = EdiWebhookEnvelopeMetadata(
            standard=edi_msg.format_standard or selected.standard,
            version=edi_msg.envelope_version,
            usage_indicator=edi_msg.usage_indicator,
            isa_sender_id=edi_msg.sender_id,
            isa_receiver_id=edi_msg.receiver_id,
            gs_sender_id=edi_msg.gs_sender_id,
            gs_receiver_id=edi_msg.gs_receiver_id,
            control_number=edi_msg.interchange_control_no,
        )

        envelope = EdiWebhookPayload.build(
            trace_id=trace_id,
            direction=direction_val,
            sender_id=edi_msg.sender_id,
            receiver_id=edi_msg.receiver_id,
            trading_partner_id=edi_msg.trading_partner_id or selected.trading_partner_id,
            format_standard=selected.standard,
            transactions=selected.transactions,
            account_id=selected.account_id,
            account_name=selected.account_name,
            payload_format=selected.payload_format.value,
            envelope=envelope_meta,
        )
        return partner.url, envelope, partner.auth_header_vault_ref, selected.standard

    async def _get_auth_token(self, auth_header_vault_ref: str | None) -> str | None:
        if not auth_header_vault_ref:
            return None
        if not self.secret_store:
            raise TerminalDeliveryError(
                message="Secret store is not configured but webhook partner requires an auth token.",
                code=ErrorCode.INTERNAL_ERROR,
            )
        return await self.secret_store.get_secret(auth_header_vault_ref)

    async def _record_api_gateway(
        self,
        trace_id: str,
        edi_msg: EdiMessage,
        envelope_payload: dict[str, JsonValue],
        partner_url: str,
        status_code: int | None,
        response_text: str | None,
        error_msg: str | None,
        standard: str,
    ) -> None:
        async with self.uow_factory() as uow, uow:
            final_status = MessageStatus.FAILED
            if status_code is not None and 200 <= status_code < 300:
                final_status = MessageStatus.DELIVERED

            direction = edi_msg.direction if edi_msg.direction else EdiDirection.INBOUND

            await uow.api_gateway_receipts.save(
                ApiGatewayReceipt(
                    id=generate_id(DomainIdPrefix.EDI_API_GATEWAY.value),
                    trace_id=trace_id,
                    tenant_id=edi_msg.tenant_id,
                    direction=direction,
                    payload=envelope_payload,
                    status=final_status,
                    transaction_type=standard,
                    webhook_url=partner_url,
                    http_status_code=status_code,
                    response=response_text or error_msg,
                    replay_count=edi_msg.replay_count,
                    parent_trace_id=edi_msg.parent_trace_id,
                    original_trace_id=edi_msg.original_trace_id or trace_id,
                )
            )
            await uow.commit()

    async def deliver(
        self,
        trace_id: str,
        partner_id: str,
        edi_msg: EdiMessage,
        idempotency_key: str | None = None,
        webhook_payload_format: WebhookPayloadFormat = WebhookPayloadFormat.EDI_JSON,
    ) -> None:
        async with self.uow_factory() as uow, uow:
            partner_url, envelope, auth_vault_ref, standard = await self._build_payload(
                trace_id, partner_id, edi_msg, uow, webhook_payload_format
            )

        envelope_payload = envelope.model_dump()
        raw_payload = json.dumps(envelope_payload).encode("utf-8")
        auth_token = await self._get_auth_token(auth_vault_ref)
        status_code = None
        response_text = None
        error_msg = None
        terminal_error_code: ErrorCode | str = ErrorCode.VALIDATION_FAILED
        try:
            status_code, response_text = await self.http_delivery.deliver(
                url=partner_url,
                payload=raw_payload,
                auth_token=auth_token,
                idempotency_key=idempotency_key,
            )
        except ValueError as e:
            logger.error(
                "webhook_delivery_configuration_error",
                trace_id=trace_id,
                error=str(e),
            )
            error_msg = str(e)
        except (PortConnectionError, PortTimeoutError) as e:
            logger.error(
                "webhook_delivery_transient_transport_error",
                trace_id=trace_id,
                error=str(e),
            )
            error_code = (
                ErrorCode.CONNECTION_TIMEOUT
                if isinstance(e, PortTimeoutError)
                else ErrorCode.CONNECTION_REFUSED
            )
            raise TransientDeliveryError(
                message=str(e),
                code=error_code,
                details={"error": str(e), "partner_url": partner_url},
            ) from e
        except TerminalDeliveryError as e:
            logger.error(
                "webhook_delivery_terminal_error",
                trace_id=trace_id,
                error=str(e),
                error_code=str(e.code),
            )
            error_msg = str(e)
            terminal_error_code = e.code

        # Re-raise any other unexpected exception instead of converting to TerminalDeliveryError
        # (This is implicitly handled by not having a generic `except Exception` here)

        await self._record_api_gateway(
            trace_id,
            edi_msg,
            envelope_payload,
            partner_url,
            status_code,
            response_text,
            error_msg,
            standard,
        )

        if status_code is not None and (status_code in (429, 529) or 500 <= status_code < 600):
            logger.warning(
                "webhook_delivery_transient_http_error",
                status_code=status_code,
                trace_id=trace_id,
            )
            raise TransientDeliveryError(
                message=f"Webhook delivery received transient HTTP {status_code}: {response_text}",
                code=ErrorCode.UNKNOWN_TRANSPORT_ERROR,
                details={"status_code": status_code, "response": response_text},
            )

        if error_msg:
            raise TerminalDeliveryError(
                message=f"Webhook delivery failed: {error_msg}",
                code=terminal_error_code,
                details={"error_msg": error_msg},
            )
        elif status_code is None or not (200 <= status_code < 300):
            logger.error(
                "webhook_delivery_http_failed",
                trace_id=trace_id,
                status_code=status_code,
            )
            raise TerminalDeliveryError(
                message=f"Webhook delivery failed with HTTP {status_code}: {response_text}",
                code=ErrorCode.VALIDATION_FAILED,
                details={"status_code": status_code, "response": response_text},
            )

        logger.info(
            "webhook_delivery_succeeded",
            trace_id=trace_id,
            partner_url=partner_url,
        )
