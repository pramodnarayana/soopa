"""Control Plane SQLAlchemy Unit of Work."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from database.uow import BaseSqlAlchemyUnitOfWork
from edi.ports.outbound.as2_connection_repository import As2ConnectionRepositoryPort
from edi.ports.outbound.control_plane_outbox_repository_port import (
    ControlPlaneOutboxRepositoryPort,
)
from edi.ports.outbound.edi_envelope_repository import EdiEnvelopeRepositoryPort
from edi.ports.outbound.inbound_route_repository import InboundRouteRepositoryPort
from edi.ports.outbound.local_as2_profile_repository import LocalAs2ProfileRepositoryPort
from edi.ports.outbound.outbound_route_repository import OutboundRouteRepositoryPort
from edi.ports.outbound.partner_account_repository import PartnerAccountRepositoryPort
from edi.ports.outbound.settings_repository import SettingsRepositoryPort
from edi.ports.outbound.sftp_connection_repository import SftpConnectionRepositoryPort
from edi.ports.outbound.tenant_repository import TenantRepositoryPort
from edi.ports.outbound.trading_partner_repository import TradingPartnerRepositoryPort
from edi.ports.outbound.webhook_repository import WebhookRepositoryPort

logger = structlog.get_logger(__name__)


class SqlAlchemyControlPlaneUnitOfWork(BaseSqlAlchemyUnitOfWork):
    """Concrete Unit of Work for the EDI Control Plane (Global Schema)."""

    local_as2_profiles: LocalAs2ProfileRepositoryPort
    trading_partners: TradingPartnerRepositoryPort
    partner_accounts: PartnerAccountRepositoryPort
    as2_connections: As2ConnectionRepositoryPort
    sftp_connections: SftpConnectionRepositoryPort
    inbound_routes: InboundRouteRepositoryPort
    outbound_routes: OutboundRouteRepositoryPort
    tenants: TenantRepositoryPort
    edi_envelopes: EdiEnvelopeRepositoryPort
    control_plane_outbox: ControlPlaneOutboxRepositoryPort
    settings: SettingsRepositoryPort
    webhooks: WebhookRepositoryPort

    def __init__(
        self,
        global_session: AsyncSession,
        *,
        local_as2_profiles: LocalAs2ProfileRepositoryPort,
        trading_partners: TradingPartnerRepositoryPort,
        partner_accounts: PartnerAccountRepositoryPort,
        as2_connections: As2ConnectionRepositoryPort,
        sftp_connections: SftpConnectionRepositoryPort,
        inbound_routes: InboundRouteRepositoryPort,
        outbound_routes: OutboundRouteRepositoryPort,
        tenants: TenantRepositoryPort,
        edi_envelopes: EdiEnvelopeRepositoryPort,
        control_plane_outbox: ControlPlaneOutboxRepositoryPort,
        settings: SettingsRepositoryPort,
        webhooks: WebhookRepositoryPort,
    ) -> None:
        super().__init__(global_session)
        self.global_session = global_session
        self.local_as2_profiles = local_as2_profiles
        self.trading_partners = trading_partners
        self.partner_accounts = partner_accounts
        self.as2_connections = as2_connections
        self.sftp_connections = sftp_connections
        self.inbound_routes = inbound_routes
        self.outbound_routes = outbound_routes
        self.tenants = tenants
        self.edi_envelopes = edi_envelopes
        self.control_plane_outbox = control_plane_outbox
        self.settings = settings
        self.webhooks = webhooks
        self._post_commit_hooks: list[Callable[[], Awaitable[None]]] = []

    def add_post_commit_hook(self, hook: Callable[[], Awaitable[None]]) -> None:
        """Register an async side-effect (e.g., external secret cleanup) to run ONLY after DB commit."""
        self._post_commit_hooks.append(hook)

    async def rollback(self) -> None:
        self._post_commit_hooks.clear()
        await super().rollback()

    async def _post_commit(self) -> None:
        hooks = self._post_commit_hooks
        self._post_commit_hooks = []
        for hook in hooks:
            try:
                await hook()
            except Exception:
                logger.exception("control_plane_uow_post_commit_hook_failed")
