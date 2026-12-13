"""Outbound AS2 Delivery Strategy using bilateral As2Connection + LocalAs2Profile."""

from __future__ import annotations

import contextlib
import json
import re
import typing

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import ErrorCode

from edi.core.pipeline.as2_orchestrator import AS2MessageOrchestrator
from edi.core.pipeline.delivery.base import (
    BaseDeliveryStrategy,
    TerminalDeliveryError,
    TransientDeliveryError,
)
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.as2.messages import OutboundAS2Message
from edi.domain.partner.as2.protocol import evaluate_mdn_disposition, parse_mdn
from edi.domain.routing.enums import EdiDirection, WebhookPayloadFormat
from edi.domain.transaction.edi_message import EdiMessage
from edi.ports.outbound.as2_delivery_port import AS2DeliveryPort
from edi.ports.outbound.crypto_service_port import CryptoServicePort
from edi.ports.outbound.exceptions import PortConnectionError, PortTimeoutError
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class As2DeliveryStrategy(BaseDeliveryStrategy):
    def __init__(
        self,
        uow_factory: typing.Callable[
            [], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]
        ],
        as2_delivery: AS2DeliveryPort,
        vault: SecretStorePort | None = None,
        crypto_service: CryptoServicePort | None = None,
    ) -> None:
        super().__init__(uow_factory, vault)
        self.as2_delivery = as2_delivery
        self._as2_orchestrator = AS2MessageOrchestrator(vault=vault, crypto_service=crypto_service)

    async def _process_mdn_response(
        self,
        trace_id: str,
        direction: str,
        as2_msg: OutboundAS2Message,
        status_code: int,
        response_headers: dict[str, str],
        response_body: bytes,
        idempotency_key: str | None = None,
        edi_msg: EdiMessage | None = None,
    ) -> None:
        del direction, idempotency_key
        if not (200 <= status_code < 300):
            logger.error(
                "as2_delivery_http_failed",
                trace_id=trace_id,
                status_code=status_code,
            )
            raise TransientDeliveryError(
                message=f"AS2 Delivery failed with HTTP {status_code}",
                code=ErrorCode.UNKNOWN_TRANSPORT_ERROR,
                details={"status_code": status_code},
            )

        try:
            mdn = parse_mdn(response_headers, response_body)
        except ValueError as e:
            logger.error(
                "as2_mdn_parse_failed",
                trace_id=trace_id,
                error=str(e),
            )
            raise TerminalDeliveryError(
                message=f"AS2 MDN parsing or processing failed: {e}",
                code=ErrorCode.VALIDATION_FAILED,
                details={"error": str(e)},
            ) from e

        disposition = mdn.disposition
        received_mic = mdn.mic

        if edi_msg:
            edi_msg.mdn_mode = "SYNC"
            edi_msg.mdn_response = response_body.decode("utf-8", errors="ignore").replace(
                "\x00", ""
            )
            edi_msg.mdn_id = response_headers.get("Message-ID") or response_headers.get(
                "message-id"
            )

        mdn_ok, _parsed_disposition, _mdn_reason = evaluate_mdn_disposition(disposition)
        is_success = mdn_ok
        if (
            is_success
            and as2_msg.mic
            and (not received_mic or as2_msg.mic.replace(" ", "") != received_mic.replace(" ", ""))
        ):
            is_success = False
            logger.error(
                "as2_mdn_mic_mismatch",
                trace_id=trace_id,
                expected_mic=as2_msg.mic,
                received_mic=received_mic,
            )

        if is_success:
            logger.info(
                "as2_delivery_succeeded",
                trace_id=trace_id,
                status_code=status_code,
                mic=as2_msg.mic,
            )
            return

        logger.error(
            "as2_mdn_failure",
            trace_id=trace_id,
            disposition=disposition,
            received_mic=received_mic,
            expected_mic=as2_msg.mic,
        )
        raise TerminalDeliveryError(
            message=f"Sync MDN indicates failure: {disposition}",
            code=ErrorCode.VALIDATION_FAILED,
            details={"disposition": disposition},
        )

    async def _fetch_connection_and_profile(
        self, tenant_id: str, as2_connection_id: str
    ) -> tuple[As2Connection, LocalAs2Profile]:
        async with self.uow_factory() as uow, uow:
            pair = await uow.as2_connections.get_with_local_profile(tenant_id, as2_connection_id)
            if pair is None:
                raise TerminalDeliveryError(
                    message=f"AS2 connection '{as2_connection_id}' not found.",
                    code=ErrorCode.NOT_FOUND,
                    details={"as2_connection_id": as2_connection_id},
                )
            as2_connection, local_profile = pair
            if not as2_connection.active:
                raise TerminalDeliveryError(
                    message=f"AS2 connection '{as2_connection_id}' is inactive.",
                    code=ErrorCode.VALIDATION_FAILED,
                    details={"as2_connection_id": as2_connection_id},
                )
            if not local_profile.active:
                raise TerminalDeliveryError(
                    message=f"Local AS2 profile '{local_profile.id}' is inactive.",
                    code=ErrorCode.VALIDATION_FAILED,
                    details={"local_profile_id": local_profile.id},
                )
            if not as2_connection.remote_url:
                raise TerminalDeliveryError(
                    message=f"AS2 connection '{as2_connection_id}' has no remote_url configured.",
                    code=ErrorCode.VALIDATION_FAILED,
                    details={"as2_connection_id": as2_connection_id},
                )
            return as2_connection, local_profile

    async def deliver(
        self,
        trace_id: str,
        partner_id: str,
        edi_msg: EdiMessage,
        idempotency_key: str | None = None,
        webhook_payload_format: WebhookPayloadFormat = WebhookPayloadFormat.EDI_JSON,
    ) -> None:
        _ = webhook_payload_format
        direction = str(edi_msg.direction) if edi_msg.direction else EdiDirection.OUTBOUND.value
        as2_connection_id = partner_id

        try:
            as2_connection, local_profile = await self._fetch_connection_and_profile(
                edi_msg.tenant_id, as2_connection_id
            )
            remote_url = as2_connection.remote_url

            if not edi_msg.edi_data:
                raise TerminalDeliveryError(
                    message="Empty EDI data", code=ErrorCode.INVALID_PAYLOAD
                )
            raw_payload = edi_msg.edi_data.encode("utf-8")

            as2_msg = await self._as2_orchestrator.build(
                raw_payload=raw_payload,
                local_profile=local_profile,
                as2_connection=as2_connection,
                idempotency_key=idempotency_key,
            )

            edi_msg.trading_partner_id = as2_connection.trading_partner_id
            edi_msg.as2_connection_id = as2_connection.id
            edi_msg.message_id = as2_msg.headers.get("Message-ID")
            edi_msg.as2_sender_id = as2_msg.headers.get("AS2-From")
            edi_msg.as2_receiver_id = as2_msg.headers.get("AS2-To")
            edi_msg.content_type = as2_msg.headers.get("Content-Type")
            edi_msg.signature_algorithm = as2_connection.signature_algorithm
            edi_msg.encryption_algorithm = as2_connection.encryption_algorithm
            edi_msg.msg_headers = json.dumps(as2_msg.headers).replace("\x00", "")
            content_disposition = as2_msg.headers.get("Content-Disposition")
            if content_disposition:
                match = re.search(r'filename="([^"]+)"', content_disposition, re.IGNORECASE)
                edi_msg.file_name = match.group(1) if match else content_disposition

        except ValueError as e:
            logger.error(
                "as2_message_build_terminal_failure",
                trace_id=trace_id,
                as2_connection_id=as2_connection_id,
                error=str(e),
            )
            raise TerminalDeliveryError(
                message=f"AS2 message build error: {e}",
                code=ErrorCode.VALIDATION_FAILED,
                details={"error": str(e)},
            ) from e

        try:
            status_code, response_headers, response_body = await self.as2_delivery.deliver(
                url=remote_url,
                body=as2_msg.body,
                headers=as2_msg.headers,
            )
        except (PortConnectionError, PortTimeoutError) as e:
            logger.error(
                "as2_http_transmission_failed",
                trace_id=trace_id,
                remote_url=remote_url,
                error=str(e),
            )
            error_code = (
                ErrorCode.CONNECTION_TIMEOUT
                if isinstance(e, PortTimeoutError)
                else ErrorCode.CONNECTION_REFUSED
            )
            raise TransientDeliveryError(
                message=f"AS2 transmission error: {e}",
                code=error_code,
                details={"error": str(e), "remote_url": remote_url},
            ) from e

        await self._process_mdn_response(
            trace_id,
            direction,
            as2_msg,
            status_code,
            response_headers,
            response_body,
            idempotency_key,
            edi_msg,
        )
