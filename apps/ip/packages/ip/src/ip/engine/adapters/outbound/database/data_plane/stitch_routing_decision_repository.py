"""SQLAlchemy repository adapter for partitioned StitchRoutingDecision audit rows."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from ip.engine.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from ip.engine.adapters.outbound.database.models.data_plane import StitchRoutingDecisionModel
from ip.engine.domain.stitch.routing_decision import (
    StitchRoutingDecision,
    StitchRoutingOutcome,
)
from ip.engine.ports.outbound.stitch_routing_decision_repository_port import (
    StitchRoutingDecisionRepositoryPort,
)
from sqlalchemy import delete, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession


class SqlAlchemyStitchRoutingDecisionRepository(
    TenantSqlAlchemyRepository, StitchRoutingDecisionRepositoryPort
):
    """Explicit static Data Mapper repository for `ip_stitch_routing_decisions`."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    @staticmethod
    def _to_orm_model(decision: StitchRoutingDecision) -> StitchRoutingDecisionModel:
        return StitchRoutingDecisionModel(
            id=decision.id,
            created_at=decision.created_at,
            tenant_id=decision.tenant_id,
            trace_id=decision.trace_id,
            correlation_id=decision.correlation_id,
            stitch_id=decision.stitch_id,
            canonical_event_type=decision.canonical_event_type,
            outcome=decision.outcome.value,
            reason=decision.reason,
            workflow_run_id=decision.workflow_run_id,
        )

    @staticmethod
    def _to_domain_model(record: StitchRoutingDecisionModel) -> StitchRoutingDecision:
        return StitchRoutingDecision(
            id=record.id,
            created_at=record.created_at,
            tenant_id=record.tenant_id,
            trace_id=record.trace_id,
            correlation_id=record.correlation_id,
            stitch_id=record.stitch_id,
            canonical_event_type=record.canonical_event_type,
            outcome=StitchRoutingOutcome(record.outcome),
            reason=record.reason,
            workflow_run_id=record.workflow_run_id,
        )

    async def save(self, decision: StitchRoutingDecision) -> None:
        self._session.add(self._to_orm_model(decision))
        await self._session.flush()

    async def list_by_trace_id(
        self,
        *,
        tenant_id: str,
        trace_id: str,
        limit: int | None = None,
    ) -> Sequence[StitchRoutingDecision]:
        stmt = (
            select(StitchRoutingDecisionModel)
            .where(
                StitchRoutingDecisionModel.tenant_id == tenant_id,
                StitchRoutingDecisionModel.trace_id == trace_id,
            )
            .order_by(
                StitchRoutingDecisionModel.created_at.asc(),
                StitchRoutingDecisionModel.id.asc(),
            )
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        rows = (await self._session.execute(stmt)).scalars().all()
        return tuple(self._to_domain_model(r) for r in rows)

    async def delete_older_than_batch(
        self,
        *,
        tenant_id: str,
        cutoff: datetime,
        limit: int = 500,
    ) -> int:
        """Delete one bounded tenant-scoped batch using composite PK (id, created_at) for partition pruning."""
        subq = (
            select(StitchRoutingDecisionModel.id, StitchRoutingDecisionModel.created_at)
            .where(
                StitchRoutingDecisionModel.tenant_id == tenant_id,
                StitchRoutingDecisionModel.created_at < cutoff,
            )
            .order_by(
                StitchRoutingDecisionModel.created_at.asc(),
                StitchRoutingDecisionModel.id.asc(),
            )
            .limit(limit)
        )
        del_stmt = (
            delete(StitchRoutingDecisionModel)
            .where(
                StitchRoutingDecisionModel.tenant_id == tenant_id,
                tuple_(
                    StitchRoutingDecisionModel.id,
                    StitchRoutingDecisionModel.created_at,
                ).in_(subq),
            )
            .returning(StitchRoutingDecisionModel.id)
        )
        deleted_ids = (await self._session.execute(del_stmt)).scalars().all()
        return len(deleted_ids)


__all__ = ["SqlAlchemyStitchRoutingDecisionRepository"]
