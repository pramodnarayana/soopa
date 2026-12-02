"""Data Plane read-only SQLAlchemy Repository for replicated InboundRoute aggregates."""

from __future__ import annotations

from seedwork.domain.types import JsonValue
from sqlalchemy import select

from edi.adapters.outbound.database._content_rule_hydration import hydrate_content_match_rule
from edi.adapters.outbound.database._domain_mappers import map_inbound_route_record
from edi.adapters.outbound.database.base_repository import (
    TenantSession,
    TenantSqlAlchemyRepository,
)
from edi.adapters.outbound.database.data_plane.exceptions import ReadOnlyDataPlaneRepositoryError
from edi.adapters.outbound.database.models.data_plane import InboundRoute as OrmInboundRoute
from edi.domain.routing.inbound_resolution import (
    InboundRouteCandidate,
    InboundRouteResolution,
    InboundRouteResolutionStatus,
    resolve_inbound_route_candidates,
)
from edi.domain.routing.inbound_route import InboundRoute
from edi.ports.outbound.inbound_route_repository import InboundRouteRepositoryPort


class SqlAlchemyDataPlaneInboundRouteRepository(
    TenantSqlAlchemyRepository, InboundRouteRepositoryPort
):
    def __init__(self, session: TenantSession) -> None:
        super().__init__(session)

    async def save(self, aggregate: InboundRoute) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def delete(self, aggregate: InboundRoute) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def get_inbound_route(
        self,
        isa_sender_id: str | None,
        isa_receiver_id: str | None,
        tenant_id: str,
        transaction_type: str | None = None,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        payload: JsonValue = None,
    ) -> InboundRoute | None:
        resolution = await self.resolve_for_inbound(
            tenant_id,
            trading_partner_id=trading_partner_id,
            partner_account_id=partner_account_id,
            isa_sender_id=isa_sender_id,
            isa_receiver_id=isa_receiver_id,
            gs_sender_id=gs_sender_id,
            gs_receiver_id=gs_receiver_id,
            transaction_type=transaction_type,
            payload=payload,
        )
        if resolution.status != InboundRouteResolutionStatus.ACTIVE or not resolution.route_id:
            return None
        return await self.get_inbound_route_by_id(tenant_id, resolution.route_id)

    async def get_inbound_route_by_id(self, tenant_id: str, route_id: str) -> InboundRoute | None:
        stmt = select(OrmInboundRoute).where(
            OrmInboundRoute.tenant_id == tenant_id,
            OrmInboundRoute.id == route_id,
        )
        record = (await self.session.execute(stmt)).scalars().first()
        return self._to_domain_model(record) if record else None

    async def resolve_for_inbound(
        self,
        tenant_id: str,
        *,
        trading_partner_id: str | None = None,
        partner_account_id: str | None = None,
        isa_sender_id: str | None = None,
        isa_receiver_id: str | None = None,
        gs_sender_id: str | None = None,
        gs_receiver_id: str | None = None,
        transaction_type: str | None = None,
        payload: JsonValue = None,
    ) -> InboundRouteResolution:
        stmt = select(OrmInboundRoute).where(OrmInboundRoute.tenant_id == tenant_id)
        records = (await self.session.execute(stmt)).scalars().all()
        candidates = [
            InboundRouteCandidate(
                route_id=r.id,
                tenant_id=r.tenant_id,
                name=r.name,
                active=r.active,
                trading_partner_id=r.trading_partner_id,
                partner_account_id=r.partner_account_id,
                isa_sender_id=r.isa_sender_id,
                isa_receiver_id=r.isa_receiver_id,
                gs_sender_id=r.gs_sender_id,
                gs_receiver_id=r.gs_receiver_id,
                transaction_type=r.transaction_type,
                content_match_rule=hydrate_content_match_rule(
                    r.content_match_rule,
                    route_id=r.id,
                    tenant_id=r.tenant_id,
                ),
            )
            for r in records
        ]
        return resolve_inbound_route_candidates(
            candidates,
            trading_partner_id=trading_partner_id,
            partner_account_id=partner_account_id,
            isa_sender=isa_sender_id,
            isa_receiver=isa_receiver_id,
            gs_sender=gs_sender_id,
            gs_receiver=gs_receiver_id,
            transaction_type=transaction_type,
            payload=payload,
        )

    async def list_inbound_routes(self, tenant_id: str) -> list[InboundRoute]:
        stmt = select(OrmInboundRoute).where(OrmInboundRoute.tenant_id == tenant_id)
        records = (await self.session.execute(stmt)).scalars().all()
        return [self._to_domain_model(r) for r in records]

    @staticmethod
    def _to_domain_model(record: OrmInboundRoute) -> InboundRoute:
        return map_inbound_route_record(record)
