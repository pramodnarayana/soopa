"""SQLAlchemy repository adapter for NormalizationRejection on tenant shards."""

from __future__ import annotations

from collections.abc import Sequence

from ip.engine.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from ip.engine.adapters.outbound.database.data_plane.mappers import (
    normalization_rejection_to_domain,
)
from ip.engine.adapters.outbound.database.models.data_plane import (
    NormalizationRejectionModel,
)
from ip.engine.domain.normalization.ledger import NormalizationRejectionEntry
from ip.engine.ports.outbound.normalization_rejection_repository_port import (
    NormalizationRejectionRepositoryPort,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class SqlAlchemyNormalizationRejectionRepository(
    TenantSqlAlchemyRepository, NormalizationRejectionRepositoryPort
):
    """PostgreSQL SQLAlchemy implementation of NormalizationRejectionRepositoryPort."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    @staticmethod
    def _to_orm_model(rejection: NormalizationRejectionEntry) -> NormalizationRejectionModel:
        return NormalizationRejectionModel(
            id=rejection.id,
            tenant_id=rejection.tenant_id,
            replica_record_id=rejection.replica_record_id,
            stream=rejection.stream,
            normalizer_id=rejection.normalizer_id,
            reason_code=rejection.reason_code,
            field_path=rejection.field_path,
            detail=rejection.detail,
            trace_id=rejection.trace_id,
            correlation_id=rejection.correlation_id,
            created_at=rejection.created_at,
        )

    @staticmethod
    def _to_domain_model(record: NormalizationRejectionModel) -> NormalizationRejectionEntry:
        return normalization_rejection_to_domain(record)

    async def record_rejection(self, rejection: NormalizationRejectionEntry) -> None:
        """Persist a normalization rejection entry."""
        self.session.add(self._to_orm_model(rejection))

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[NormalizationRejectionEntry]:
        stmt = (
            select(NormalizationRejectionModel)
            .where(
                NormalizationRejectionModel.trace_id == trace_id,
                NormalizationRejectionModel.tenant_id == tenant_id,
            )
            .order_by(NormalizationRejectionModel.created_at.asc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        res = await self._session.execute(stmt)
        return [self._to_domain_model(r) for r in res.scalars().all()]
