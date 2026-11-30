"""Control Plane SQLAlchemy Repository for TradingPartner aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import func, select, update

from edi.adapters.outbound.database.base_repository import GlobalSession, GlobalSqlAlchemyRepository
from edi.adapters.outbound.database.models.control_plane import (
    As2Connection as OrmAs2Connection,
)
from edi.adapters.outbound.database.models.control_plane import (
    EdiEnvelope as OrmEdiEnvelope,
)
from edi.adapters.outbound.database.models.control_plane import (
    InboundRoute as OrmInboundRoute,
)
from edi.adapters.outbound.database.models.control_plane import (
    OutboundRoute as OrmOutboundRoute,
)
from edi.adapters.outbound.database.models.control_plane import (
    PartnerAccount as OrmPartnerAccount,
)
from edi.adapters.outbound.database.models.control_plane import (
    SftpConnection as OrmSftpConnection,
)
from edi.adapters.outbound.database.models.control_plane import (
    TradingPartner as OrmTradingPartner,
)
from edi.domain.partner.enums import TradingPartnerStatus
from edi.domain.partner.trading_partner import TradingPartner
from edi.ports.outbound.trading_partner_repository import TradingPartnerRepositoryPort


class SqlAlchemyTradingPartnerRepository(TradingPartnerRepositoryPort, GlobalSqlAlchemyRepository):
    def __init__(self, session: GlobalSession) -> None:
        GlobalSqlAlchemyRepository.__init__(self, session)

    @staticmethod
    def _to_domain_model(record: OrmTradingPartner) -> TradingPartner:
        return TradingPartner(
            id=record.id,
            tenant_id=record.tenant_id,
            name=record.name,
            status=TradingPartnerStatus(record.status),
            contact_name=record.contact_name,
            contact_email=record.contact_email,
            created_at=record.created_at,
            updated_at=record.updated_at,
            deleted_at=record.deleted_at,
        )

    @staticmethod
    def _update_record_from_domain(record: OrmTradingPartner, partner: TradingPartner) -> None:
        record.tenant_id = partner.tenant_id
        record.name = partner.name
        record.status = partner.status.value
        record.contact_name = partner.contact_name
        record.contact_email = partner.contact_email
        record.deleted_at = partner.deleted_at

    async def save(self, partner: TradingPartner) -> None:
        async with self.session.begin_nested():
            result = await self.session.execute(
                select(OrmTradingPartner).where(
                    OrmTradingPartner.id == partner.id,
                    OrmTradingPartner.tenant_id == partner.tenant_id,
                    OrmTradingPartner.deleted_at.is_(None),
                )
            )
            record = result.scalar_one_or_none()
            if record is None:
                record = OrmTradingPartner(id=partner.id)
                self.session.add(record)

            self._update_record_from_domain(record, partner)
            await self._drain_events(partner)
            await self.flush()

    async def get_by_id(self, tenant_id: str, partner_id: str) -> TradingPartner | None:
        result = await self.session.execute(
            select(OrmTradingPartner).where(
                OrmTradingPartner.tenant_id == tenant_id,
                OrmTradingPartner.id == partner_id,
                OrmTradingPartner.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def get_by_name(self, tenant_id: str, name: str) -> TradingPartner | None:
        normalized = name.strip().lower()
        result = await self.session.execute(
            select(OrmTradingPartner).where(
                OrmTradingPartner.tenant_id == tenant_id,
                func.lower(OrmTradingPartner.name) == normalized,
                OrmTradingPartner.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def list_partners(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> Sequence[TradingPartner]:
        result = await self.session.execute(
            select(OrmTradingPartner)
            .where(
                OrmTradingPartner.tenant_id == tenant_id,
                OrmTradingPartner.deleted_at.is_(None),
            )
            .order_by(OrmTradingPartner.name.asc())
            .limit(limit)
            .offset(offset)
        )
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def delete(self, partner: TradingPartner) -> None:
        await self._drain_events(partner)
        now = datetime.now(UTC)
        await self.session.execute(
            update(OrmTradingPartner)
            .where(
                OrmTradingPartner.tenant_id == partner.tenant_id,
                OrmTradingPartner.id == partner.id,
                OrmTradingPartner.deleted_at.is_(None),
            )
            .values(deleted_at=now, updated_at=now)
        )
        await self.flush()

    async def has_active_dependencies(self, tenant_id: str, partner_id: str) -> bool:
        for stmt in (
            select(OrmAs2Connection.id)
            .where(
                OrmAs2Connection.tenant_id == tenant_id,
                OrmAs2Connection.trading_partner_id == partner_id,
                OrmAs2Connection.deleted_at.is_(None),
            )
            .limit(1),
            select(OrmSftpConnection.id)
            .where(
                OrmSftpConnection.tenant_id == tenant_id,
                OrmSftpConnection.trading_partner_id == partner_id,
                OrmSftpConnection.deleted_at.is_(None),
            )
            .limit(1),
            select(OrmInboundRoute.id)
            .where(
                OrmInboundRoute.tenant_id == tenant_id,
                OrmInboundRoute.trading_partner_id == partner_id,
                OrmInboundRoute.deleted_at.is_(None),
            )
            .limit(1),
            select(OrmOutboundRoute.id)
            .where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.trading_partner_id == partner_id,
                OrmOutboundRoute.deleted_at.is_(None),
            )
            .limit(1),
            select(OrmEdiEnvelope.id)
            .where(
                OrmEdiEnvelope.tenant_id == tenant_id,
                OrmEdiEnvelope.trading_partner_id == partner_id,
                OrmEdiEnvelope.deleted_at.is_(None),
            )
            .limit(1),
            select(OrmPartnerAccount.id)
            .where(
                OrmPartnerAccount.tenant_id == tenant_id,
                OrmPartnerAccount.trading_partner_id == partner_id,
                OrmPartnerAccount.deleted_at.is_(None),
            )
            .limit(1),
        ):
            res = await self.session.execute(stmt)
            if res.scalar_one_or_none() is not None:
                return True
        return False
