import contextlib
from collections.abc import Callable

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from security.ports.cipher_port import CipherPort
from seedwork.domain.exceptions import ErrorCode

from edi.core.pipeline.delivery.base import (
    BaseDeliveryStrategy,
    TerminalDeliveryError,
    TransientDeliveryError,
)
from edi.domain.routing.enums import WebhookPayloadFormat
from edi.domain.transaction.edi_message import EdiMessage
from edi.ports.outbound.exceptions import (
    PortAuthenticationError,
    PortConnectionError,
    PortTimeoutError,
)
from edi.ports.outbound.sftp_delivery_port import SftpDeliveryPort
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class SftpDeliveryStrategy(BaseDeliveryStrategy):
    def __init__(
        self,
        uow_factory: Callable[[], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]],
        sftp_delivery: SftpDeliveryPort,
        vault: SecretStorePort | None = None,
        field_encryption: CipherPort | None = None,
    ) -> None:
        super().__init__(uow_factory, vault)
        self.sftp_delivery = sftp_delivery
        self.field_encryption = field_encryption

    async def deliver(
        self,
        trace_id: str,
        partner_id: str,
        edi_msg: EdiMessage,
        idempotency_key: str | None = None,
        webhook_payload_format: WebhookPayloadFormat = WebhookPayloadFormat.EDI_JSON,
    ) -> None:
        _ = webhook_payload_format
        async with self.uow_factory() as uow, uow:
            partner = await uow.sftp_connections.get_by_id(edi_msg.tenant_id, partner_id)
            if not partner:
                raise TerminalDeliveryError(
                    message=f"SFTP connection {partner_id} not found.",
                    code=ErrorCode.NOT_FOUND,
                    details={"sftp_connection_id": partner_id},
                )
            if not partner.active:
                raise TerminalDeliveryError(
                    message=f"SFTP connection '{partner_id}' is inactive.",
                    code=ErrorCode.VALIDATION_FAILED,
                    details={"sftp_connection_id": partner_id},
                )
            if not edi_msg.edi_data:
                raise TerminalDeliveryError(
                    message="Empty EDI data", code=ErrorCode.INVALID_PAYLOAD
                )
            raw_payload = edi_msg.edi_data.encode("utf-8")
            filename = f"{trace_id}.edi"

            password: str | None = None
            client_key: str | None = None

            if partner.password_encrypted and self.field_encryption:
                password = self.field_encryption.decrypt_str(partner.password_encrypted)

            if not password and partner.credentials_vault_ref and self.secret_store:
                vault_secret = await self.secret_store.get_secret(partner.credentials_vault_ref)
                client_key = vault_secret
                password = ""

        try:
            await self.sftp_delivery.deliver(
                host=partner.host,
                port=partner.port,
                username=partner.username,
                password=password or "",
                host_key=partner.host_key,
                client_key=client_key,
                remote_path=partner.outbound_remote_path or "/",
                filename=filename,
                payload=raw_payload,
            )
        except (PortConnectionError, PortTimeoutError, PortAuthenticationError) as e:
            logger.error(
                "sftp_delivery_transport_failed",
                trace_id=trace_id,
                error=str(e),
            )
            if isinstance(e, PortAuthenticationError):
                raise TerminalDeliveryError(
                    message=f"SFTP authentication failed: {e}",
                    code=ErrorCode.AUTHENTICATION_FAILED,
                    details={"error": str(e), "host": partner.host},
                ) from e
            error_code = (
                ErrorCode.CONNECTION_TIMEOUT
                if isinstance(e, PortTimeoutError)
                else ErrorCode.CONNECTION_REFUSED
            )
            raise TransientDeliveryError(
                message=f"SFTP delivery failed: {e}",
                code=error_code,
                details={"error": str(e), "host": partner.host},
            ) from e

        logger.info(
            "sftp_delivery_succeeded",
            trace_id=trace_id,
            partner_host=partner.host,
        )
