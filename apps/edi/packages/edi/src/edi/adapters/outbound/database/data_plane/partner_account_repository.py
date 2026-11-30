"""Tenant DB read-only SQLAlchemy Repository for replicated PartnerAccount aggregates."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import func, select

from edi.adapters.outbound.database.base_repository import (
    TenantSession,
    TenantSqlAlchemyRepository,
)
from edi.adapters.outbound.database.data_plane.exceptions import ReadOnlyDataPlaneRepositoryError
from edi.adapters.outbound.database.data_plane.mappers import partner_account_to_domain
from edi.adapters.outbound.database.models.data_plane import (
    PartnerAccount as OrmPartnerAccount,
)
from edi.domain.partner.partner_account import PartnerAccount
from edi.ports.outbound.partner_account_repository import PartnerAccountRepositoryPort


class SqlAlchemyDataPlanePartnerAccountRepository(
    PartnerAccountRepositoryPort, TenantSqlAlchemyRepository
):
    def __init__(self, session: TenantSession) -> None:
        TenantSqlAlchemyRepository.__init__(self, session)

    async def save(self, account: PartnerAccount) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def delete(self, account: PartnerAccount) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def get_by_id(self, tenant_id: str, partner_account_id: str) -> PartnerAccount | None:
        stmt = select(OrmPartnerAccount).where(
            OrmPartnerAccount.tenant_id == tenant_id,
            OrmPartnerAccount.id == partner_account_id,
        )
        record = (await self.session.execute(stmt)).scalars().first()
        return partner_account_to_domain(record) if record else None

    async def get_by_account_id(self, tenant_id: str, account_id: str) -> PartnerAccount | None:
        normalized = account_id.strip().lower()
        stmt = select(OrmPartnerAccount).where(
            OrmPartnerAccount.tenant_id == tenant_id,
            func.lower(OrmPartnerAccount.account_id) == normalized,
        )
        record = (await self.session.execute(stmt)).scalars().first()
        return partner_account_to_domain(record) if record else None

    async def list_accounts(
        self, tenant_id: str, *, trading_partner_id: str | None = None
    ) -> Sequence[PartnerAccount]:
        stmt = select(OrmPartnerAccount).where(OrmPartnerAccount.tenant_id == tenant_id)
        if trading_partner_id is not None:
            stmt = stmt.where(OrmPartnerAccount.trading_partner_id == trading_partner_id)
        stmt = stmt.order_by(OrmPartnerAccount.name.asc())
        records = (await self.session.execute(stmt)).scalars().all()
        return [partner_account_to_domain(r) for r in records]

    async def is_in_use(self, tenant_id: str, partner_account_id: str) -> bool:
        del tenant_id, partner_account_id
        return False
