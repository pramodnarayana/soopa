"""Data Plane read-only SQLAlchemy Repository for replicated OutboundRoute aggregates."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from edi.adapters.outbound.database.base_repository import (
    TenantSession,
    TenantSqlAlchemyRepository,
)
from edi.adapters.outbound.database.data_plane.exceptions import ReadOnlyDataPlaneRepositoryError
from edi.adapters.outbound.database.models.data_plane import OutboundRoute as OrmOutboundRoute
from edi.domain.routing.enums import EdiConnectionType
from edi.domain.routing.outbound_route import OutboundRoute, select_outbound_route
from edi.ports.outbound.outbound_route_repository import OutboundRouteRepositoryPort


class SqlAlchemyDataPlaneOutboundRouteRepository(
    OutboundRouteRepositoryPort, TenantSqlAlchemyRepository
):
    def __init__(self, session: TenantSession) -> None:
        TenantSqlAlchemyRepository.__init__(self, session)

    async def save(self, aggregate: OutboundRoute) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def delete(self, aggregate: OutboundRoute) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def get_outbound_route_by_trading_partner_id(
        self,
        tenant_id: str,
        trading_partner_id: str,
        transaction_type: str | None = None,
        partner_account_id: str | None = None,
    ) -> OutboundRoute | None:
        stmt = select(OrmOutboundRoute).where(
            OrmOutboundRoute.tenant_id == tenant_id,
            OrmOutboundRoute.trading_partner_id == trading_partner_id,
            OrmOutboundRoute.active.is_(True),
        )
        routes = [
            self._to_domain_model(r) for r in (await self.session.execute(stmt)).scalars().all()
        ]
        return select_outbound_route(
            routes,
            transaction_type=transaction_type,
            partner_account_id=partner_account_id,
        )

    async def get_outbound_route(self, tenant_id: str, route_id: str) -> OutboundRoute | None:
        stmt = select(OrmOutboundRoute).where(
            OrmOutboundRoute.tenant_id == tenant_id,
            OrmOutboundRoute.id == route_id,
        )
        record = (await self.session.execute(stmt)).scalars().first()
        return self._to_domain_model(record) if record else None

    async def list_outbound_routes(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> Sequence[OutboundRoute]:
        stmt = (
            select(OrmOutboundRoute)
            .where(OrmOutboundRoute.tenant_id == tenant_id)
            .order_by(OrmOutboundRoute.id)
            .limit(limit)
            .offset(offset)
        )
        records = (await self.session.execute(stmt)).scalars().all()
        return [self._to_domain_model(r) for r in records]

    @staticmethod
    def _to_domain_model(record: OrmOutboundRoute) -> OutboundRoute:
        return OutboundRoute(
            id=record.id,
            tenant_id=record.tenant_id,
            trading_partner_id=record.trading_partner_id,
            partner_account_id=record.partner_account_id,
            name=record.name,
            transaction_type=record.transaction_type,
            edi_envelope_id=record.edi_envelope_id,
            active=record.active,
            created_at=record.created_at,
            updated_at=record.updated_at,
            as2_connection_id=record.as2_connection_id,
            sftp_connection_id=record.sftp_connection_id,
            connection_type=EdiConnectionType(record.connection_type)
            if record.connection_type
            else None,
        )
