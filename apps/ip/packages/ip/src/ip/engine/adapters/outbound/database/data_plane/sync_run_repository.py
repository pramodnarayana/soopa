"""SQLAlchemy Data Plane implementation of SyncRunRepositoryPort."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from ip.engine.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from ip.engine.adapters.outbound.database.models.data_plane import SyncRunModel
from ip.engine.domain.replication.enums import (
    SyncRunKind,
    SyncRunStatus,
)
from ip.engine.domain.replication.sync_run import SyncRun
from ip.engine.ports.outbound.sync_run_repository_port import SyncRunRepositoryPort
from sqlalchemy import Select, and_, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession


class SqlAlchemySyncRunRepository(TenantSqlAlchemyRepository, SyncRunRepositoryPort):
    """SQLAlchemy Data Plane repository adapter for persisting and retrieving SyncRun aggregates."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    @staticmethod
    def _to_domain_model(record: SyncRunModel) -> SyncRun:
        """Strict explicit data mapper from ORM record to Domain Aggregate Root."""
        return SyncRun(
            id=record.id,
            tenant_id=record.tenant_id,
            connection_id=record.connection_id,
            stream=record.stream,
            kind=SyncRunKind(record.kind),
            generation_id=record.generation_id,
            status=SyncRunStatus(record.status),
            start_checkpoint=record.start_checkpoint,
            end_checkpoint=record.end_checkpoint,
            pages_count=record.pages_count,
            records_count=record.records_count,
            bytes_count=record.bytes_count,
            retry_count=record.retry_count,
            error_code=record.error_code,
            error_message=record.error_message,
            trace_id=record.trace_id,
            correlation_id=record.correlation_id,
            started_at=record.started_at,
            finished_at=record.finished_at,
            updated_at=record.updated_at,
            created_at=record.created_at,
        )

    @staticmethod
    def _to_orm_model(domain: SyncRun) -> SyncRunModel:
        """Strict explicit data mapper from Domain Aggregate Root to ORM model."""
        return SyncRunModel(
            id=domain.id,
            tenant_id=domain.tenant_id,
            connection_id=domain.connection_id,
            stream=domain.stream,
            kind=domain.kind.value,
            generation_id=domain.generation_id,
            status=domain.status.value,
            start_checkpoint=domain.start_checkpoint,
            end_checkpoint=domain.end_checkpoint,
            pages_count=domain.pages_count,
            records_count=domain.records_count,
            bytes_count=domain.bytes_count,
            retry_count=domain.retry_count,
            error_code=domain.error_code,
            error_message=domain.error_message,
            trace_id=domain.trace_id,
            correlation_id=domain.correlation_id,
            started_at=domain.started_at,
            finished_at=domain.finished_at,
            updated_at=domain.updated_at,
            created_at=domain.created_at,
        )

    @staticmethod
    def _update_record_from_domain(record: SyncRunModel, domain: SyncRun) -> None:
        """Strict explicit data mapper updating ORM record fields from Domain Aggregate."""
        record.status = domain.status.value
        record.start_checkpoint = domain.start_checkpoint
        record.end_checkpoint = domain.end_checkpoint
        record.pages_count = domain.pages_count
        record.records_count = domain.records_count
        record.bytes_count = domain.bytes_count
        record.retry_count = domain.retry_count
        record.error_code = domain.error_code
        record.error_message = domain.error_message
        record.started_at = domain.started_at
        record.finished_at = domain.finished_at
        record.updated_at = domain.updated_at

    async def get_by_id(self, run_id: str, tenant_id: str) -> SyncRun | None:
        stmt = select(SyncRunModel).where(
            SyncRunModel.id == run_id,
            SyncRunModel.tenant_id == tenant_id,
        )
        result = await self._session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None
        return self._to_domain_model(record)

    async def get_by_trace_id(self, trace_id: str, tenant_id: str) -> Sequence[SyncRun]:
        stmt = (
            select(SyncRunModel)
            .where(
                SyncRunModel.tenant_id == tenant_id,
                SyncRunModel.trace_id == trace_id,
            )
            .order_by(SyncRunModel.created_at.asc())
        )
        result = await self._session.execute(stmt)
        return [self._to_domain_model(rec) for rec in result.scalars().all()]

    def _build_active_run_query(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> Select[tuple[SyncRunModel]]:
        active_statuses = (SyncRunStatus.PENDING.value, SyncRunStatus.RUNNING.value)
        return (
            select(SyncRunModel)
            .where(
                SyncRunModel.tenant_id == tenant_id,
                SyncRunModel.connection_id == connection_id,
                SyncRunModel.stream == stream,
                SyncRunModel.status.in_(active_statuses),
            )
            .limit(1)
        )

    async def get_active_run(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> SyncRun | None:
        stmt = self._build_active_run_query(tenant_id, connection_id, stream)
        result = await self._session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None
        return self._to_domain_model(record)

    async def get_active_run_for_update(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> SyncRun | None:
        stmt = self._build_active_run_query(tenant_id, connection_id, stream).with_for_update()
        result = await self._session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None
        return self._to_domain_model(record)

    async def list_active_by_tenant(self, tenant_id: str) -> Sequence[SyncRun]:
        active_statuses = (SyncRunStatus.PENDING.value, SyncRunStatus.RUNNING.value)
        stmt = (
            select(SyncRunModel)
            .where(
                SyncRunModel.tenant_id == tenant_id,
                SyncRunModel.status.in_(active_statuses),
            )
            .order_by(desc(SyncRunModel.created_at))
        )
        result = await self._session.execute(stmt)
        return [self._to_domain_model(rec) for rec in result.scalars().all()]

    async def list_stale_active_runs(
        self,
        tenant_id: str,
        *,
        pending_before: datetime,
        running_before: datetime,
    ) -> Sequence[SyncRun]:
        stmt = (
            select(SyncRunModel)
            .where(
                SyncRunModel.tenant_id == tenant_id,
                or_(
                    and_(
                        SyncRunModel.status == SyncRunStatus.PENDING.value,
                        SyncRunModel.created_at < pending_before,
                    ),
                    and_(
                        SyncRunModel.status == SyncRunStatus.RUNNING.value,
                        SyncRunModel.updated_at < running_before,
                    ),
                ),
            )
            .order_by(SyncRunModel.created_at.asc())
        )
        result = await self._session.execute(stmt)
        return [self._to_domain_model(rec) for rec in result.scalars().all()]

    async def get_latest_generation_id(
        self,
        tenant_id: str,
        connection_id: str,
        stream: str,
    ) -> int:
        stmt = (
            select(SyncRunModel.generation_id)
            .where(
                SyncRunModel.tenant_id == tenant_id,
                SyncRunModel.connection_id == connection_id,
                SyncRunModel.stream == stream,
            )
            .order_by(desc(SyncRunModel.generation_id))
            .limit(1)
        )
        result = await self._session.execute(stmt)
        latest = result.scalar_one_or_none()
        return int(latest) if latest is not None else 0

    async def list_by_connection(
        self,
        tenant_id: str,
        connection_id: str,
        limit: int = 50,
    ) -> Sequence[SyncRun]:
        stmt = (
            select(SyncRunModel)
            .where(
                SyncRunModel.tenant_id == tenant_id,
                SyncRunModel.connection_id == connection_id,
            )
            .order_by(desc(SyncRunModel.created_at))
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [self._to_domain_model(rec) for rec in result.scalars().all()]

    async def save(self, run: SyncRun) -> None:
        stmt = (
            select(SyncRunModel)
            .where(SyncRunModel.id == run.id, SyncRunModel.tenant_id == run.tenant_id)
            .limit(1)
        )
        existing = (await self._session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            self._update_record_from_domain(existing, run)
        else:
            orm = self._to_orm_model(run)
            self._session.add(orm)

        self._drain_trace_events(run)
        self._drain_events(run, default_tenant_id=run.tenant_id)
        await self._session.flush()


__all__ = ["SqlAlchemySyncRunRepository"]
