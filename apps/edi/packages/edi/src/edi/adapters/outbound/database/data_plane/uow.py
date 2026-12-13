"""Concrete Unit of Work for the EDI Worker Data Plane."""

from __future__ import annotations

from sqlalchemy import CursorResult, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from strace.ports import TraceRepositoryPort

from database.uow import BaseSqlAlchemyUnitOfWork
from edi.adapters.outbound.database.models.data_plane import ProcessedEvent
from edi.ports.outbound.ack_receipt_repository import AckReceiptRepositoryPort
from edi.ports.outbound.api_gateway_repository import ApiGatewayRepositoryPort
from edi.ports.outbound.as2_connection_repository import As2ConnectionRepositoryPort
from edi.ports.outbound.business_json_repository import BusinessJsonRepositoryPort
from edi.ports.outbound.data_plane_outbox_repository_port import DataPlaneOutboxRepositoryPort
from edi.ports.outbound.edi_envelope_repository import EdiEnvelopeRepositoryPort
from edi.ports.outbound.edi_json_repository import EdiJsonRepositoryPort
from edi.ports.outbound.edi_message_repository import EdiMessageRepositoryPort
from edi.ports.outbound.inbound_route_repository import InboundRouteRepositoryPort
from edi.ports.outbound.local_as2_profile_repository import LocalAs2ProfileRepositoryPort
from edi.ports.outbound.outbound_route_repository import OutboundRouteRepositoryPort
from edi.ports.outbound.partner_account_repository import PartnerAccountRepositoryPort
from edi.ports.outbound.sftp_connection_repository import SftpConnectionRepositoryPort
from edi.ports.outbound.trading_partner_repository import TradingPartnerRepositoryPort
from edi.ports.outbound.transaction_query_repository import TransactionQueryRepositoryPort
from edi.ports.outbound.webhook_repository import WebhookRepositoryPort


class SqlAlchemyDataPlaneUnitOfWork(BaseSqlAlchemyUnitOfWork):
    """
    Concrete Unit of Work for the EDI Worker Data Plane.
    Collaborating repositories are injected via Ports from the Composition Root.
    """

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

    def __init__(
        self,
        tenant_session: AsyncSession,
        *,
        edi_messages: EdiMessageRepositoryPort,
        edi_jsons: EdiJsonRepositoryPort,
        business_jsons: BusinessJsonRepositoryPort,
        api_gateway_receipts: ApiGatewayRepositoryPort,
        ack_receipts: AckReceiptRepositoryPort,
        transactions: TransactionQueryRepositoryPort,
        traces: TraceRepositoryPort,
        outbox: DataPlaneOutboxRepositoryPort,
        local_as2_profiles: LocalAs2ProfileRepositoryPort,
        trading_partners: TradingPartnerRepositoryPort,
        partner_accounts: PartnerAccountRepositoryPort,
        as2_connections: As2ConnectionRepositoryPort,
        sftp_connections: SftpConnectionRepositoryPort,
        inbound_routes: InboundRouteRepositoryPort,
        outbound_routes: OutboundRouteRepositoryPort,
        webhooks: WebhookRepositoryPort,
        edi_envelopes: EdiEnvelopeRepositoryPort,
    ) -> None:
        super().__init__(tenant_session)
        self.edi_messages = edi_messages
        self.edi_jsons = edi_jsons
        self.business_jsons = business_jsons
        self.api_gateway_receipts = api_gateway_receipts
        self.ack_receipts = ack_receipts
        self.transactions = transactions
        self.traces = traces
        self.outbox = outbox
        self.local_as2_profiles = local_as2_profiles
        self.trading_partners = trading_partners
        self.partner_accounts = partner_accounts
        self.as2_connections = as2_connections
        self.sftp_connections = sftp_connections
        self.inbound_routes = inbound_routes
        self.outbound_routes = outbound_routes
        self.webhooks = webhooks
        self.edi_envelopes = edi_envelopes

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool:
        if not tenant_id or not idempotency_key:
            return True

        stmt = (
            insert(ProcessedEvent)
            .values(tenant_id=tenant_id, idempotency_key=idempotency_key)
            .on_conflict_do_nothing(index_elements=["tenant_id", "idempotency_key"])
        )
        result = await self.session.execute(stmt)
        return type(result) is CursorResult and result.rowcount > 0

    async def has_been_processed(self, tenant_id: str, idempotency_key: str) -> bool:
        if not tenant_id or not idempotency_key:
            return False

        stmt = select(ProcessedEvent).where(
            ProcessedEvent.tenant_id == tenant_id,
            ProcessedEvent.idempotency_key == idempotency_key,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None:
        if not tenant_id or not idempotency_key:
            return

        stmt = delete(ProcessedEvent).where(
            ProcessedEvent.tenant_id == tenant_id,
            ProcessedEvent.idempotency_key == idempotency_key,
        )
        await self.session.execute(stmt)
