"""Unit of Work Ports for EDI Control Plane and Sharded Data Plane."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import Protocol

from strace.ports import TraceRepositoryPort

from edi.ports.outbound.ack_receipt_repository import AckReceiptRepositoryPort
from edi.ports.outbound.api_gateway_repository import ApiGatewayRepositoryPort
from edi.ports.outbound.as2_connection_repository import As2ConnectionRepositoryPort
from edi.ports.outbound.business_json_repository import BusinessJsonRepositoryPort
from edi.ports.outbound.control_plane_outbox_repository_port import (
    ControlPlaneOutboxRepositoryPort,
)
from edi.ports.outbound.data_plane_outbox_repository_port import DataPlaneOutboxRepositoryPort
from edi.ports.outbound.edi_envelope_repository import EdiEnvelopeRepositoryPort
from edi.ports.outbound.edi_json_repository import EdiJsonRepositoryPort
from edi.ports.outbound.edi_message_repository import EdiMessageRepositoryPort
from edi.ports.outbound.inbound_route_repository import InboundRouteRepositoryPort
from edi.ports.outbound.local_as2_profile_repository import LocalAs2ProfileRepositoryPort
from edi.ports.outbound.outbound_route_repository import OutboundRouteRepositoryPort
from edi.ports.outbound.partner_account_repository import PartnerAccountRepositoryPort
from edi.ports.outbound.settings_repository import SettingsRepositoryPort
from edi.ports.outbound.sftp_connection_repository import SftpConnectionRepositoryPort
from edi.ports.outbound.tenant_repository import TenantRepositoryPort
from edi.ports.outbound.trading_partner_repository import TradingPartnerRepositoryPort
from edi.ports.outbound.transaction_query_repository import TransactionQueryRepositoryPort
from edi.ports.outbound.webhook_repository import WebhookRepositoryPort


class ControlPlaneUnitOfWorkPort(Protocol):
    """Unit of Work Port for the Control Plane (Global Schema)."""

    local_as2_profiles: LocalAs2ProfileRepositoryPort
    trading_partners: TradingPartnerRepositoryPort
    partner_accounts: PartnerAccountRepositoryPort
    as2_connections: As2ConnectionRepositoryPort
    sftp_connections: SftpConnectionRepositoryPort
    inbound_routes: InboundRouteRepositoryPort
    outbound_routes: OutboundRouteRepositoryPort
    tenants: TenantRepositoryPort
    edi_envelopes: EdiEnvelopeRepositoryPort
    settings: SettingsRepositoryPort
    control_plane_outbox: ControlPlaneOutboxRepositoryPort
    webhooks: WebhookRepositoryPort

    async def __aenter__(self) -> ControlPlaneUnitOfWorkPort: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...

    def add_post_commit_hook(self, hook: Callable[[], Awaitable[None]]) -> None: ...


class DataPlaneUnitOfWorkPort(Protocol):
    """Unit of Work Port for the Data Plane (Tenant Schema)."""

    edi_messages: EdiMessageRepositoryPort
    edi_jsons: EdiJsonRepositoryPort
    business_jsons: BusinessJsonRepositoryPort
    api_gateway_receipts: ApiGatewayRepositoryPort
    ack_receipts: AckReceiptRepositoryPort
    transactions: TransactionQueryRepositoryPort
    traces: TraceRepositoryPort
    outbox: DataPlaneOutboxRepositoryPort

    local_as2_profiles: LocalAs2ProfileRepositoryPort
    trading_partners: TradingPartnerRepositoryPort
    partner_accounts: PartnerAccountRepositoryPort
    as2_connections: As2ConnectionRepositoryPort
    sftp_connections: SftpConnectionRepositoryPort
    inbound_routes: InboundRouteRepositoryPort
    outbound_routes: OutboundRouteRepositoryPort
    webhooks: WebhookRepositoryPort
    edi_envelopes: EdiEnvelopeRepositoryPort

    async def __aenter__(self) -> DataPlaneUnitOfWorkPort: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...

    async def rollback(self) -> None: ...

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool: ...

    async def has_been_processed(self, tenant_id: str, idempotency_key: str) -> bool: ...

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None: ...
