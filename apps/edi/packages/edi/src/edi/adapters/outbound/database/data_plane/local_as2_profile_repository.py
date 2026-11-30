"""Data Plane read-only SQLAlchemy Repository for replicated LocalAs2Profile aggregates."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from edi.adapters.outbound.database.base_repository import (
    TenantSession,
    TenantSqlAlchemyRepository,
)
from edi.adapters.outbound.database.data_plane.exceptions import ReadOnlyDataPlaneRepositoryError
from edi.adapters.outbound.database.data_plane.mappers import local_as2_profile_to_domain
from edi.adapters.outbound.database.models.data_plane import (
    As2Connection as OrmAs2Connection,
)
from edi.adapters.outbound.database.models.data_plane import (
    LocalAs2Profile as OrmLocalAs2Profile,
)
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import PartnerEnvironment
from edi.ports.outbound.local_as2_profile_repository import LocalAs2ProfileRepositoryPort


class SqlAlchemyDataPlaneLocalAs2ProfileRepository(
    LocalAs2ProfileRepositoryPort, TenantSqlAlchemyRepository
):
    def __init__(self, session: TenantSession) -> None:
        TenantSqlAlchemyRepository.__init__(self, session)

    async def save(self, profile: LocalAs2Profile) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def delete(self, profile: LocalAs2Profile) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def get_by_id(self, tenant_id: str, profile_id: str) -> LocalAs2Profile | None:
        stmt = select(OrmLocalAs2Profile).where(
            OrmLocalAs2Profile.tenant_id == tenant_id,
            OrmLocalAs2Profile.id == profile_id,
        )
        record = (await self.session.execute(stmt)).scalar_one_or_none()
        return local_as2_profile_to_domain(record) if record else None

    async def get_by_as2_id(self, tenant_id: str, as2_id: str) -> LocalAs2Profile | None:
        stmt = select(OrmLocalAs2Profile).where(
            OrmLocalAs2Profile.tenant_id == tenant_id,
            OrmLocalAs2Profile.as2_id == as2_id,
        )
        record = (await self.session.execute(stmt)).scalar_one_or_none()
        return local_as2_profile_to_domain(record) if record else None

    async def get_default(
        self,
        tenant_id: str,
        environment: PartnerEnvironment = PartnerEnvironment.PROD,
    ) -> LocalAs2Profile | None:
        stmt = select(OrmLocalAs2Profile).where(
            OrmLocalAs2Profile.tenant_id == tenant_id,
            OrmLocalAs2Profile.environment == environment.value,
            OrmLocalAs2Profile.is_default.is_(True),
        )
        record = (await self.session.execute(stmt)).scalar_one_or_none()
        return local_as2_profile_to_domain(record) if record else None

    async def list_profiles(self, tenant_id: str) -> Sequence[LocalAs2Profile]:
        stmt = (
            select(OrmLocalAs2Profile)
            .where(OrmLocalAs2Profile.tenant_id == tenant_id)
            .order_by(OrmLocalAs2Profile.is_default.desc(), OrmLocalAs2Profile.created_at.asc())
        )
        records = (await self.session.execute(stmt)).scalars().all()
        return [local_as2_profile_to_domain(r) for r in records]

    async def is_referenced_by_connections(self, tenant_id: str, profile_id: str) -> bool:
        stmt = (
            select(OrmAs2Connection.id)
            .where(
                OrmAs2Connection.tenant_id == tenant_id,
                OrmAs2Connection.local_profile_id == profile_id,
            )
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none() is not None
