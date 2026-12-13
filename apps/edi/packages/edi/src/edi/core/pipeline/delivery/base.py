import contextlib
from collections.abc import Callable

import structlog
from secret_store.ports.secret_store_port import SecretStorePort
from seedwork.domain.exceptions import TerminalDomainError, TransientDomainError
from seedwork.id_registry import SystemIdPrefix
from seedwork.utils import generate_deterministic_id

from edi.domain.routing.enums import WebhookPayloadFormat
from edi.domain.transaction.edi_message import EdiMessage
from edi.domain.transaction.enums import PipelineEventType
from edi.ports.outbound.uow import DataPlaneUnitOfWorkPort

logger = structlog.get_logger(__name__)


class TerminalDeliveryError(TerminalDomainError):
    """Raised when delivery fails fatally and should not be retried."""


class TransientDeliveryError(TransientDomainError):
    """Raised when delivery fails due to a temporary network or transport error, and should be retried."""


class BaseDeliveryStrategy:
    """Base class for delivery strategies."""

    def __init__(
        self,
        uow_factory: Callable[[], contextlib.AbstractAsyncContextManager[DataPlaneUnitOfWorkPort]],
        vault: SecretStorePort | None = None,
    ) -> None:
        self.uow_factory = uow_factory
        self.secret_store = vault

    async def _emit_delivery_completed(
        self,
        uow: DataPlaneUnitOfWorkPort,
        tenant_id: str,
        trace_id: str,
        direction: str,
        status: str,
    ) -> None:
        event_key = generate_deterministic_id(
            SystemIdPrefix.IDEMPOTENCY, trace_id, f"DELIVERY_COMPLETED:{status}"
        )
        await uow.outbox.append_event(
            tenant_id=tenant_id,
            idempotency_key=event_key,
            event_type=PipelineEventType.DELIVERY_COMPLETED.value,
            payload={
                "trace_id": trace_id,
                "tenant_id": tenant_id,
                "direction": direction,
                "status": status,
            },
        )

    async def deliver(
        self,
        trace_id: str,
        partner_id: str,
        edi_msg: EdiMessage,
        idempotency_key: str | None = None,
        webhook_payload_format: WebhookPayloadFormat = WebhookPayloadFormat.EDI_JSON,
    ) -> None:
        raise NotImplementedError
