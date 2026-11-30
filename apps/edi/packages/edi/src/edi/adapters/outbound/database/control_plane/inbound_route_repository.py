"""Control Plane SQLAlchemy Repository for tenant-scoped InboundRoute aggregates."""

from __future__ import annotations

from datetime import UTC, datetime

from seedwork.domain.types import JsonValue
from sqlalchemy import select, update

from edi.adapters.outbound.database._content_rule_hydration import hydrate_content_match_rule
from edi.adapters.outbound.database.base_repository import GlobalSession, GlobalSqlAlchemyRepository
from edi.adapters.outbound.database.models.control_plane import (
    InboundRoute as OrmInboundRoute,
)
from edi.domain.routing.enums import EdiConnectionType, ProcessingMode
from edi.domain.routing.inbound_resolution import (
    InboundRouteCandidate,
    InboundRouteResolution,
    InboundRouteResolutionStatus,
    resolve_inbound_route_candidates,
)
from edi.domain.routing.inbound_route import InboundRoute
from edi.ports.outbound.inbound_route_repository import InboundRouteRepositoryPort


class SqlAlchemyInboundRouteRepository(InboundRouteRepositoryPort, GlobalSqlAlchemyRepository):
    def __init__(self, session: GlobalSession) -> None:
        GlobalSqlAlchemyRepository.__init__(self, session)

    @staticmethod
    def _update_record_from_domain(record: OrmInboundRoute, aggregate: InboundRoute) -> None:
        record.tenant_id = aggregate.tenant_id
        record.name = aggregate.name or "Inbound Route"
        record.isa_sender_id = aggregate.isa_sender_id
        record.isa_receiver_id = aggregate.isa_receiver_id
        record.active = aggregate.active
        record.trading_partner_id = aggregate.trading_partner_id
        record.partner_account_id = aggregate.partner_account_id
        record.gs_sender_id = aggregate.gs_sender_id
        record.gs_receiver_id = aggregate.gs_receiver_id
        record.transaction_type = aggregate.transaction_type
        record.content_match_rule = (
            aggregate.content_match_rule.to_dict()
            if aggregate.content_match_rule is not None
            else None
        )
        record.processing_mode = (
            aggregate.processing_mode.value
            if aggregate.processing_mode
            else ProcessingMode.TRANSFORM.value
        )
        record.webhook_id = aggregate.webhook_id
        record.as2_connection_id = aggregate.as2_connection_id
        record.sftp_connection_id = aggregate.sftp_connection_id
        record.connection_type = (
            aggregate.connection_type.value
            if aggregate.connection_type
            else EdiConnectionType.WEBHOOK.value
        )

    @staticmethod
    def _to_domain_model(record: OrmInboundRoute) -> InboundRoute:
        return InboundRoute(
            id=record.id,
            tenant_id=record.tenant_id,
            name=record.name,
            isa_sender_id=record.isa_sender_id,
            isa_receiver_id=record.isa_receiver_id,
            active=record.active,
            created_at=record.created_at,
            updated_at=record.updated_at,
            trading_partner_id=record.trading_partner_id,
            partner_account_id=record.partner_account_id,
            gs_sender_id=record.gs_sender_id,
            gs_receiver_id=record.gs_receiver_id,
            transaction_type=record.transaction_type,
            content_match_rule=hydrate_content_match_rule(
                record.content_match_rule,
                route_id=record.id,
                tenant_id=record.tenant_id,
            ),
            processing_mode=ProcessingMode(record.processing_mode)
            if record.processing_mode
            else None,
            webhook_id=record.webhook_id,
            as2_connection_id=record.as2_connection_id,
            sftp_connection_id=record.sftp_connection_id,
            connection_type=EdiConnectionType(record.connection_type)
            if record.connection_type
            else None,
        )

    async def save(self, aggregate: InboundRoute) -> None:
        async with self.session.begin_nested():
            result = await self.session.execute(
                select(OrmInboundRoute).where(
                    OrmInboundRoute.id == aggregate.id,
                    OrmInboundRoute.tenant_id == aggregate.tenant_id,
                    OrmInboundRoute.deleted_at.is_(None),
                )
            )
            record = result.scalar_one_or_none()
            if record is None:
                record = OrmInboundRoute(id=aggregate.id)
                self.session.add(record)

            self._update_record_from_domain(record, aggregate)
            await self._drain_events(aggregate)
            await self.flush()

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
        result = await self.session.execute(
            select(OrmInboundRoute).where(
                OrmInboundRoute.tenant_id == tenant_id,
                OrmInboundRoute.id == route_id,
                OrmInboundRoute.deleted_at.is_(None),
            )
        )
        record = result.scalar_one_or_none()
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
        result = await self.session.execute(
            select(OrmInboundRoute).where(
                OrmInboundRoute.tenant_id == tenant_id,
                OrmInboundRoute.deleted_at.is_(None),
            )
        )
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
            for r in result.scalars().all()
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

    async def delete(self, aggregate: InboundRoute) -> None:
        await self._drain_events(aggregate)
        now = datetime.now(UTC)
        await self.session.execute(
            update(OrmInboundRoute)
            .where(
                OrmInboundRoute.tenant_id == aggregate.tenant_id,
                OrmInboundRoute.id == aggregate.id,
                OrmInboundRoute.deleted_at.is_(None),
            )
            .values(deleted_at=now, active=False, updated_at=now)
        )
        await self.flush()

    async def list_inbound_routes(self, tenant_id: str) -> list[InboundRoute]:
        result = await self.session.execute(
            select(OrmInboundRoute)
            .where(
                OrmInboundRoute.tenant_id == tenant_id,
                OrmInboundRoute.deleted_at.is_(None),
            )
            .order_by(OrmInboundRoute.created_at.desc())
        )
        return [self._to_domain_model(r) for r in result.scalars().all()]
