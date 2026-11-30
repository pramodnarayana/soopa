"""Control Plane SQLAlchemy Repository for EdiEnvelope aggregates."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select, update

from edi.adapters.outbound.database.base_repository import GlobalSession, GlobalSqlAlchemyRepository
from edi.adapters.outbound.database.models.control_plane import (
    EdiEnvelope as OrmEdiEnvelope,
)
from edi.adapters.outbound.database.models.control_plane import (
    OutboundRoute as OrmOutboundRoute,
)
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.domain.routing.enums import EdiEnvelopeStandard, EdiUsageIndicator
from edi.ports.outbound.edi_envelope_repository import EdiEnvelopeRepositoryPort


class SqlAlchemyEdiEnvelopeRepository(EdiEnvelopeRepositoryPort, GlobalSqlAlchemyRepository):
    def __init__(self, session: GlobalSession) -> None:
        GlobalSqlAlchemyRepository.__init__(self, session)

    @staticmethod
    def _update_record_from_domain(record: OrmEdiEnvelope, aggregate: EdiEnvelope) -> None:
        record.tenant_id = aggregate.tenant_id
        record.trading_partner_id = aggregate.trading_partner_id
        record.name = aggregate.name
        record.standard = aggregate.standard.value
        record.version = aggregate.version
        record.usage_indicator = aggregate.usage_indicator.value
        record.interchange_sender_qualifier = aggregate.interchange_sender_qualifier
        record.interchange_sender_id = aggregate.interchange_sender_id
        record.interchange_receiver_qualifier = aggregate.interchange_receiver_qualifier
        record.interchange_receiver_id = aggregate.interchange_receiver_id
        record.gs_sender_id = aggregate.gs_sender_id
        record.gs_receiver_id = aggregate.gs_receiver_id
        record.syntax_identifier = aggregate.syntax_identifier
        record.segment_terminator = aggregate.segment_terminator
        record.element_separator = aggregate.element_separator
        record.subelement_separator = aggregate.subelement_separator

    @staticmethod
    def _to_domain_model(record: OrmEdiEnvelope) -> EdiEnvelope:
        return EdiEnvelope(
            id=str(record.id),
            tenant_id=str(record.tenant_id),
            trading_partner_id=str(record.trading_partner_id),
            name=str(record.name),
            standard=EdiEnvelopeStandard(record.standard),
            version=str(record.version),
            usage_indicator=EdiUsageIndicator(record.usage_indicator),
            interchange_sender_qualifier=str(record.interchange_sender_qualifier),
            interchange_sender_id=str(record.interchange_sender_id),
            interchange_receiver_qualifier=str(record.interchange_receiver_qualifier),
            interchange_receiver_id=str(record.interchange_receiver_id),
            gs_sender_id=record.gs_sender_id,
            gs_receiver_id=record.gs_receiver_id,
            syntax_identifier=record.syntax_identifier,
            segment_terminator=record.segment_terminator,
            element_separator=record.element_separator,
            subelement_separator=record.subelement_separator,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )

    async def save(self, aggregate: EdiEnvelope) -> None:
        async with self.session.begin_nested():
            result = await self.session.execute(
                select(OrmEdiEnvelope).where(
                    OrmEdiEnvelope.id == aggregate.id,
                    OrmEdiEnvelope.tenant_id == aggregate.tenant_id,
                    OrmEdiEnvelope.deleted_at.is_(None),
                )
            )
            record = result.scalar_one_or_none()
            if record is None:
                record = OrmEdiEnvelope(id=aggregate.id)
                self.session.add(record)

            self._update_record_from_domain(record, aggregate)
            await self._drain_events(aggregate)
            await self.flush()

    async def delete(self, aggregate: EdiEnvelope) -> None:
        now = datetime.now(UTC)
        await self.session.execute(
            update(OrmEdiEnvelope)
            .where(
                OrmEdiEnvelope.id == aggregate.id,
                OrmEdiEnvelope.tenant_id == aggregate.tenant_id,
                OrmEdiEnvelope.deleted_at.is_(None),
            )
            .values(deleted_at=now, updated_at=now)
        )
        await self._drain_events(aggregate)
        await self.flush()

    async def get_by_id(self, tenant_id: str, envelope_id: str) -> EdiEnvelope | None:
        stmt = select(OrmEdiEnvelope).where(
            OrmEdiEnvelope.tenant_id == tenant_id,
            OrmEdiEnvelope.id == envelope_id,
            OrmEdiEnvelope.deleted_at.is_(None),
        )
        result = await self.session.execute(stmt)
        record = result.scalar_one_or_none()
        return self._to_domain_model(record) if record else None

    async def list_by_tenant(self, tenant_id: str) -> Sequence[EdiEnvelope]:
        stmt = (
            select(OrmEdiEnvelope)
            .where(
                OrmEdiEnvelope.tenant_id == tenant_id,
                OrmEdiEnvelope.deleted_at.is_(None),
            )
            .order_by(OrmEdiEnvelope.created_at.desc())
        )
        result = await self.session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def list_by_partner(
        self, tenant_id: str, trading_partner_id: str
    ) -> Sequence[EdiEnvelope]:
        stmt = (
            select(OrmEdiEnvelope)
            .where(
                OrmEdiEnvelope.tenant_id == tenant_id,
                OrmEdiEnvelope.trading_partner_id == trading_partner_id,
                OrmEdiEnvelope.deleted_at.is_(None),
            )
            .order_by(OrmEdiEnvelope.created_at.desc())
        )
        result = await self.session.execute(stmt)
        return [self._to_domain_model(r) for r in result.scalars().all()]

    async def is_in_use(self, tenant_id: str, envelope_id: str) -> bool:
        stmt = (
            select(OrmOutboundRoute.id)
            .where(
                OrmOutboundRoute.tenant_id == tenant_id,
                OrmOutboundRoute.edi_envelope_id == envelope_id,
                OrmOutboundRoute.deleted_at.is_(None),
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None
