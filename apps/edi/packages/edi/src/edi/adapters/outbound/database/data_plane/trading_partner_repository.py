"""Data Plane read-only SQLAlchemy Repository for replicated TradingPartner aggregates."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select

from edi.adapters.outbound.database.base_repository import (
    TenantSession,
    TenantSqlAlchemyRepository,
)
from edi.adapters.outbound.database.data_plane.exceptions import ReadOnlyDataPlaneRepositoryError
from edi.adapters.outbound.database.data_plane.mappers import trading_partner_to_domain
from edi.adapters.outbound.database.models.data_plane import (
    As2Connection as OrmAs2Connection,
)
from edi.adapters.outbound.database.models.data_plane import (
    EdiEnvelope as OrmEdiEnvelope,
)
from edi.adapters.outbound.database.models.data_plane import (
    InboundRoute as OrmInboundRoute,
)
from edi.adapters.outbound.database.models.data_plane import (
    OutboundRoute as OrmOutboundRoute,
)
from edi.adapters.outbound.database.models.data_plane import (
    PartnerAccount as OrmPartnerAccount,
)
from edi.adapters.outbound.database.models.data_plane import (
    SftpConnection as OrmSftpConnection,
)
from edi.adapters.outbound.database.models.data_plane import (
    TradingPartner as OrmTradingPartner,
)
from edi.domain.partner.trading_partner import TradingPartner
from edi.ports.outbound.trading_partner_repository import TradingPartnerRepositoryPort


class SqlAlchemyDataPlaneTradingPartnerRepository(
    TradingPartnerRepositoryPort, TenantSqlAlchemyRepository
):
    def __init__(self, session: TenantSession) -> None:
        TenantSqlAlchemyRepository.__init__(self, session)

    async def save(self, partner: TradingPartner) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def delete(self, partner: TradingPartner) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def get_by_id(self, tenant_id: str, partner_id: str) -> TradingPartner | None:
        stmt = select(OrmTradingPartner).where(
            OrmTradingPartner.tenant_id == tenant_id,
            OrmTradingPartner.id == partner_id,
        )
        record = (await self.session.execute(stmt)).scalar_one_or_none()
        return trading_partner_to_domain(record) if record else None

    async def get_by_name(self, tenant_id: str, name: str) -> TradingPartner | None:
        stmt = select(OrmTradingPartner).where(
            OrmTradingPartner.tenant_id == tenant_id,
            func.lower(OrmTradingPartner.name) == name.strip().lower(),
        )
        record = (await self.session.execute(stmt)).scalar_one_or_none()
        return trading_partner_to_domain(record) if record else None

    async def list_partners(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> Sequence[TradingPartner]:
        stmt = (
            select(OrmTradingPartner)
            .where(OrmTradingPartner.tenant_id == tenant_id)
            .order_by(OrmTradingPartner.name.asc())
            .limit(limit)
            .offset(offset)
        )
        records = (await self.session.execute(stmt)).scalars().all()
        return [trading_partner_to_domain(r) for r in records]

    async def has_active_dependencies(self, tenant_id: str, partner_id: str) -> bool:
        for stmt in (
            select(OrmAs2Connection.id)
            .where(
                OrmAs2Connection.tenant_id == tenant_id,
                OrmAs2Connection.trading_partner_id == partner_id,
            )
            .limit(1),
            select(OrmSftpConnection.id)
            .where(
                OrmSftpConnection.tenant_id == tenant_id,
                OrmSftpConnection.trading_partner_id == partner_id,
            )
            .limit(1),
            select(OrmInboundRoute.id)
            .where(
                OrmInboundRoute.tenant_id == tenant_id,
                OrmInboundRoute.trading_partner_id == partner_id,
            )
            .limit(1),
            select(OrmOutboundRoute.id)
            .where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.trading_partner_id == partner_id,
            )
            .limit(1),
            select(OrmEdiEnvelope.id)
            .where(
                OrmEdiEnvelope.tenant_id == tenant_id,
                OrmEdiEnvelope.trading_partner_id == partner_id,
            )
            .limit(1),
            select(OrmPartnerAccount.id)
            .where(
                OrmPartnerAccount.tenant_id == tenant_id,
                OrmPartnerAccount.trading_partner_id == partner_id,
            )
            .limit(1),
        ):
            if (await self.session.execute(stmt)).scalar_one_or_none() is not None:
                return True
        return False
