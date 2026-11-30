"""Control Plane SQLAlchemy Repository for PartnerAccount aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import func, select, update

from edi.adapters.outbound.database.base_repository import GlobalSession, GlobalSqlAlchemyRepository
from edi.adapters.outbound.database.models.control_plane import (
    InboundRoute as OrmInboundRoute,
)
from edi.adapters.outbound.database.models.control_plane import (
    OutboundRoute as OrmOutboundRoute,
)
from edi.adapters.outbound.database.models.control_plane import (
    PartnerAccount as OrmPartnerAccount,
)
from edi.domain.partner.enums import PartnerAccountStatus
from edi.domain.partner.partner_account import PartnerAccount
from edi.ports.outbound.partner_account_repository import PartnerAccountRepositoryPort


class SqlAlchemyPartnerAccountRepository(PartnerAccountRepositoryPort, GlobalSqlAlchemyRepository):
    def __init__(self, session: GlobalSession) -> None:
        GlobalSqlAlchemyRepository.__init__(self, session)

    @staticmethod
    def _to_domain_model(record: OrmPartnerAccount) -> PartnerAccount:
        return PartnerAccount(
            id=str(record.id),
            tenant_id=str(record.tenant_id),
            trading_partner_id=str(record.trading_partner_id),
            account_id=str(record.account_id),
            name=str(record.name),
            status=PartnerAccountStatus(record.status),
            created_at=record.created_at,
            updated_at=record.updated_at,
            deleted_at=record.deleted_at,
        )

    @staticmethod
    def _update_record_from_domain(record: OrmPartnerAccount, account: PartnerAccount) -> None:
        record.tenant_id = account.tenant_id
        record.trading_partner_id = account.trading_partner_id
        record.account_id = account.account_id
        record.name = account.name
        record.status = account.status.value
        record.deleted_at = account.deleted_at

    async def save(self, account: PartnerAccount) -> None:
        async with self.session.begin_nested():
            result = await self.session.execute(
                select(OrmPartnerAccount).where(
                    OrmPartnerAccount.id == account.id,
                    OrmPartnerAccount.tenant_id == account.tenant_id,
                    OrmPartnerAccount.deleted_at.is_(None),
                )
            )
            record = result.scalar_one_or_none()
            if record is None:
                record = OrmPartnerAccount(id=account.id)
                self.session.add(record)

            self._update_record_from_domain(record, account)
            await self._drain_events(account)
            await self.flush()

    async def delete(self, account: PartnerAccount) -> None:
        now = datetime.now(UTC)
        await self.session.execute(
            update(OrmPartnerAccount)
            .where(
                OrmPartnerAccount.tenant_id == account.tenant_id,
                OrmPartnerAccount.id == account.id,
                OrmPartnerAccount.deleted_at.is_(None),
            )
            .values(deleted_at=now, status=PartnerAccountStatus.INACTIVE.value, updated_at=now)
        )
        await self._drain_events(account)
        await self.flush()

    async def get_by_id(self, tenant_id: str, partner_account_id: str) -> PartnerAccount | None:
        result = await self.session.execute(
            select(OrmPartnerAccount).where(
                OrmPartnerAccount.tenant_id == tenant_id,
                OrmPartnerAccount.id == partner_account_id,
                OrmPartnerAccount.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def get_by_account_id(self, tenant_id: str, account_id: str) -> PartnerAccount | None:
        normalized = account_id.strip().lower()
        result = await self.session.execute(
            select(OrmPartnerAccount).where(
                OrmPartnerAccount.tenant_id == tenant_id,
                func.lower(OrmPartnerAccount.account_id) == normalized,
                OrmPartnerAccount.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def list_accounts(
        self, tenant_id: str, *, trading_partner_id: str | None = None
    ) -> Sequence[PartnerAccount]:
        stmt = select(OrmPartnerAccount).where(
            OrmPartnerAccount.tenant_id == tenant_id,
            OrmPartnerAccount.deleted_at.is_(None),
        )
        if trading_partner_id is not None:
            stmt = stmt.where(OrmPartnerAccount.trading_partner_id == trading_partner_id)
        stmt = stmt.order_by(OrmPartnerAccount.name.asc())
        result = await self.session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def is_in_use(self, tenant_id: str, partner_account_id: str) -> bool:
        for stmt in (
            select(OrmInboundRoute.id)
            .where(
                OrmInboundRoute.tenant_id == tenant_id,
                OrmInboundRoute.partner_account_id == partner_account_id,
                OrmInboundRoute.deleted_at.is_(None),
            )
            .limit(1),
            select(OrmOutboundRoute.id)
            .where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.partner_account_id == partner_account_id,
                OrmOutboundRoute.deleted_at.is_(None),
            )
            .limit(1),
        ):
            res = await self.session.execute(stmt)
            if res.scalar_one_or_none() is not None:
                return True
        return False
