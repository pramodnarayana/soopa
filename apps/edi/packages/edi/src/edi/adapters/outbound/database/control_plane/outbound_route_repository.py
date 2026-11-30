"""Control Plane SQLAlchemy Repository for OutboundRoute aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select, update

from edi.adapters.outbound.database.base_repository import GlobalSession, GlobalSqlAlchemyRepository
from edi.adapters.outbound.database.models.control_plane import (
    OutboundRoute as OrmOutboundRoute,
)
from edi.domain.routing.enums import EdiConnectionType
from edi.domain.routing.outbound_route import OutboundRoute, select_outbound_route
from edi.ports.outbound.outbound_route_repository import OutboundRouteRepositoryPort


class SqlAlchemyOutboundRouteRepository(OutboundRouteRepositoryPort, GlobalSqlAlchemyRepository):
    def __init__(self, session: GlobalSession) -> None:
        GlobalSqlAlchemyRepository.__init__(self, session)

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

    @staticmethod
    def _update_record_from_domain(record: OrmOutboundRoute, aggregate: OutboundRoute) -> None:
        record.tenant_id = aggregate.tenant_id
        record.trading_partner_id = aggregate.trading_partner_id
        record.partner_account_id = aggregate.partner_account_id
        record.name = aggregate.name or "Outbound Route"
        record.transaction_type = aggregate.transaction_type
        record.edi_envelope_id = aggregate.edi_envelope_id
        record.active = aggregate.active
        record.as2_connection_id = aggregate.as2_connection_id
        record.sftp_connection_id = aggregate.sftp_connection_id
        record.connection_type = (
            aggregate.connection_type.value
            if aggregate.connection_type
            else EdiConnectionType.AS2.value
        )

    async def save(self, aggregate: OutboundRoute) -> None:
        async with self.session.begin_nested():
            result = await self.session.execute(
                select(OrmOutboundRoute).where(
                    OrmOutboundRoute.id == aggregate.id,
                    OrmOutboundRoute.tenant_id == aggregate.tenant_id,
                    OrmOutboundRoute.deleted_at.is_(None),
                )
            )
            record = result.scalar_one_or_none()
            if record is None:
                record = OrmOutboundRoute(id=aggregate.id)
                self.session.add(record)

            self._update_record_from_domain(record, aggregate)
            await self._drain_events(aggregate)
            await self.flush()

    async def delete(self, aggregate: OutboundRoute) -> None:
        now = datetime.now(UTC)
        await self.session.execute(
            update(OrmOutboundRoute)
            .where(
                OrmOutboundRoute.tenant_id == aggregate.tenant_id,
                OrmOutboundRoute.id == aggregate.id,
                OrmOutboundRoute.deleted_at.is_(None),
            )
            .values(deleted_at=now, active=False, updated_at=now)
        )
        await self._drain_events(aggregate)
        await self.flush()

    async def get_outbound_route(self, tenant_id: str, route_id: str) -> OutboundRoute | None:
        result = await self.session.execute(
            select(OrmOutboundRoute).where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.id == route_id,
                OrmOutboundRoute.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def get_outbound_route_by_trading_partner_id(
        self,
        tenant_id: str,
        trading_partner_id: str,
        transaction_type: str | None = None,
        partner_account_id: str | None = None,
    ) -> OutboundRoute | None:
        result = await self.session.execute(
            select(OrmOutboundRoute).where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.trading_partner_id == trading_partner_id,
                OrmOutboundRoute.active.is_(True),
                OrmOutboundRoute.deleted_at.is_(None),
            )
        )
        routes = [self._to_domain_model(r) for r in result.scalars().all()]
        return select_outbound_route(
            routes,
            transaction_type=transaction_type,
            partner_account_id=partner_account_id,
        )

    async def list_outbound_routes(
        self, tenant_id: str, limit: int = 100, offset: int = 0
    ) -> Sequence[OutboundRoute]:
        result = await self.session.execute(
            select(OrmOutboundRoute)
            .where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.deleted_at.is_(None),
            )
            .order_by(OrmOutboundRoute.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return [self._to_domain_model(r) for r in result.scalars().all()]
