"""Data Plane read-only SQLAlchemy Repository for replicated EdiEnvelope aggregates."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select

from edi.adapters.outbound.database.base_repository import (
    TenantSession,
    TenantSqlAlchemyRepository,
)
from edi.adapters.outbound.database.data_plane.exceptions import ReadOnlyDataPlaneRepositoryError
from edi.adapters.outbound.database.models.data_plane import (
    EdiEnvelope as OrmEdiEnvelope,
)
from edi.domain.routing.edi_envelope import EdiEnvelope
from edi.domain.routing.enums import EdiEnvelopeStandard, EdiUsageIndicator
from edi.ports.outbound.edi_envelope_repository import EdiEnvelopeRepositoryPort


class SqlAlchemyDataPlaneEdiEnvelopeRepository(
    EdiEnvelopeRepositoryPort, TenantSqlAlchemyRepository
):
    def __init__(self, session: TenantSession) -> None:
        TenantSqlAlchemyRepository.__init__(self, session)

    async def save(self, aggregate: EdiEnvelope) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def delete(self, aggregate: EdiEnvelope) -> None:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def is_in_use(self, tenant_id: str, envelope_id: str) -> bool:
        raise ReadOnlyDataPlaneRepositoryError("Data Plane configs are read-only")

    async def get_by_id(self, tenant_id: str, envelope_id: str) -> EdiEnvelope | None:
        stmt = select(OrmEdiEnvelope).where(
            OrmEdiEnvelope.tenant_id == tenant_id,
            OrmEdiEnvelope.id == envelope_id,
        )
        record = (await self.session.execute(stmt)).scalars().first()
        return self._to_domain_model(record) if record else None

    async def list_by_tenant(self, tenant_id: str) -> Sequence[EdiEnvelope]:
        stmt = (
            select(OrmEdiEnvelope)
            .where(OrmEdiEnvelope.tenant_id == tenant_id)
            .order_by(OrmEdiEnvelope.created_at.asc(), OrmEdiEnvelope.id.asc())
        )
        records = (await self.session.execute(stmt)).scalars().all()
        return [self._to_domain_model(r) for r in records]

    async def list_by_partner(
        self, tenant_id: str, trading_partner_id: str
    ) -> Sequence[EdiEnvelope]:
        stmt = (
            select(OrmEdiEnvelope)
            .where(
                OrmEdiEnvelope.tenant_id == tenant_id,
                OrmEdiEnvelope.trading_partner_id == trading_partner_id,
            )
            .order_by(OrmEdiEnvelope.created_at.asc(), OrmEdiEnvelope.id.asc())
        )
        records = (await self.session.execute(stmt)).scalars().all()
        return [self._to_domain_model(r) for r in records]

    @staticmethod
    def _to_domain_model(record: OrmEdiEnvelope) -> EdiEnvelope:
        return EdiEnvelope(
            id=record.id,
            tenant_id=record.tenant_id,
            trading_partner_id=record.trading_partner_id,
            name=record.name,
            standard=EdiEnvelopeStandard(record.standard),
            version=record.version,
            usage_indicator=EdiUsageIndicator(record.usage_indicator),
            interchange_sender_qualifier=record.interchange_sender_qualifier,
            interchange_sender_id=record.interchange_sender_id,
            interchange_receiver_qualifier=record.interchange_receiver_qualifier,
            interchange_receiver_id=record.interchange_receiver_id,
            gs_sender_id=record.gs_sender_id,
            gs_receiver_id=record.gs_receiver_id,
            syntax_identifier=record.syntax_identifier,
            segment_terminator=record.segment_terminator,
            element_separator=record.element_separator,
            subelement_separator=record.subelement_separator,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )
