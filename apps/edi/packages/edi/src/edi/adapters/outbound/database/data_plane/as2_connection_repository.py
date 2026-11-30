"""Data Plane read-only SQLAlchemy Repository for replicated As2Connection aggregates."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from edi.adapters.outbound.database.base_repository import (
    TenantSession,
    TenantSqlAlchemyRepository,
)
from edi.adapters.outbound.database.data_plane.exceptions import ReadOnlyDataPlaneRepositoryError
from edi.adapters.outbound.database.data_plane.mappers import (
    as2_connection_to_domain,
    local_as2_profile_to_domain,
)
from edi.adapters.outbound.database.models.data_plane import (
    As2Connection as OrmAs2Connection,
)
from edi.adapters.outbound.database.models.data_plane import (
    InboundRoute as OrmInboundRoute,
)
from edi.adapters.outbound.database.models.data_plane import (
    LocalAs2Profile as OrmLocalAs2Profile,
)
from edi.adapters.outbound.database.models.data_plane import (
    OutboundRoute as OrmOutboundRoute,
)
from edi.adapters.outbound.database.models.data_plane import (
    TradingPartner as OrmTradingPartner,
)
from edi.domain.partner.as2.connection import As2Connection
from edi.domain.partner.as2.local_profile import LocalAs2Profile
from edi.domain.partner.enums import TradingPartnerStatus
from edi.ports.outbound.as2_connection_repository import As2ConnectionRepositoryPort


class SqlAlchemyDataPlaneAs2ConnectionRepository(
    As2ConnectionRepositoryPort, TenantSqlAlchemyRepository
):
    def __init__(self, session: TenantSession) -> None:
        TenantSqlAlchemyRepository.__init__(self, session)

    async def save(self, connection: As2Connection) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def delete(self, connection: As2Connection) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def get_by_id(self, tenant_id: str, connection_id: str) -> As2Connection | None:
        stmt = select(OrmAs2Connection).where(
            OrmAs2Connection.tenant_id == tenant_id,
            OrmAs2Connection.id == connection_id,
        )
        record = (await self.session.execute(stmt)).scalar_one_or_none()
        return as2_connection_to_domain(record) if record else None

    async def get_by_as2_headers(
        self,
        *,
        tenant_id: str,
        local_as2_id: str,
        remote_as2_id: str,
    ) -> tuple[As2Connection, LocalAs2Profile] | None:
        stmt = (
            select(OrmAs2Connection, OrmLocalAs2Profile)
            .join(
                OrmLocalAs2Profile,
                OrmAs2Connection.local_profile_id == OrmLocalAs2Profile.id,
            )
            .join(
                OrmTradingPartner,
                OrmAs2Connection.trading_partner_id == OrmTradingPartner.id,
            )
            .where(
                OrmAs2Connection.tenant_id == tenant_id,
                OrmLocalAs2Profile.tenant_id == tenant_id,
                OrmTradingPartner.tenant_id == tenant_id,
                OrmTradingPartner.status == TradingPartnerStatus.ACTIVE.value,
                OrmLocalAs2Profile.as2_id == local_as2_id,
                OrmLocalAs2Profile.active.is_(True),
                OrmAs2Connection.remote_as2_id == remote_as2_id,
                OrmAs2Connection.active.is_(True),
            )
        )
        row = (await self.session.execute(stmt)).first()
        if row is None:
            return None
        conn_orm, profile_orm = row
        return (
            as2_connection_to_domain(conn_orm),
            local_as2_profile_to_domain(profile_orm),
        )

    async def get_with_local_profile(
        self,
        tenant_id: str,
        connection_id: str,
    ) -> tuple[As2Connection, LocalAs2Profile] | None:
        stmt = (
            select(OrmAs2Connection, OrmLocalAs2Profile)
            .join(
                OrmLocalAs2Profile,
                OrmAs2Connection.local_profile_id == OrmLocalAs2Profile.id,
            )
            .where(
                OrmAs2Connection.tenant_id == tenant_id,
                OrmAs2Connection.id == connection_id,
                OrmLocalAs2Profile.tenant_id == tenant_id,
            )
        )
        row = (await self.session.execute(stmt)).first()
        if row is None:
            return None
        conn_orm, profile_orm = row
        return (
            as2_connection_to_domain(conn_orm),
            local_as2_profile_to_domain(profile_orm),
        )

    async def list_connections(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
    ) -> Sequence[As2Connection]:
        stmt = select(OrmAs2Connection).where(OrmAs2Connection.tenant_id == tenant_id)
        if trading_partner_id is not None:
            stmt = stmt.where(OrmAs2Connection.trading_partner_id == trading_partner_id)
        stmt = stmt.order_by(OrmAs2Connection.created_at.desc())
        records = (await self.session.execute(stmt)).scalars().all()
        return [as2_connection_to_domain(r) for r in records]

    async def is_referenced_by_routes(self, tenant_id: str, connection_id: str) -> bool:
        for stmt in (
            select(OrmInboundRoute.id)
            .where(
                OrmInboundRoute.tenant_id == tenant_id,
                OrmInboundRoute.as2_connection_id == connection_id,
            )
            .limit(1),
            select(OrmOutboundRoute.id)
            .where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.as2_connection_id == connection_id,
            )
            .limit(1),
        ):
            if (await self.session.execute(stmt)).scalar_one_or_none() is not None:
                return True
        return False
