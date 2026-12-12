"""SQLAlchemy adapter for Layer 1 InboundRecord repository."""

from __future__ import annotations

from collections.abc import Sequence

from ip.engine.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from ip.engine.adapters.outbound.database.data_plane.mappers import inbound_record_to_domain
from ip.engine.adapters.outbound.database.models.data_plane import InboundRecordModel
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.ports.outbound.inbound_record_repository_port import InboundRecordRepositoryPort
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


class SqlAlchemyInboundRecordRepository(TenantSqlAlchemyRepository, InboundRecordRepositoryPort):
    """Repository persisting and retrieving InboundRecord audit entities (S3 hydration happens outside UoWs)."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    @staticmethod
    def _to_domain_model(orm: InboundRecordModel) -> InboundRecord:
        """Strict type-safe Data Mapper from ORM model to Domain Aggregate."""
        return inbound_record_to_domain(orm)

    @staticmethod
    def _to_orm_model(domain: InboundRecord) -> InboundRecordModel:
        """Strict type-safe Data Mapper from Domain Aggregate to ORM model."""
        return InboundRecordModel(
            id=domain.id,
            tenant_id=domain.tenant_id,
            trace_id=domain.trace_id,
            correlation_id=domain.correlation_id,
            parent_trace_id=domain.parent_trace_id,
            original_trace_id=domain.original_trace_id,
            replay_count=domain.replay_count,
            connection_id=domain.connection_id,
            app_id=domain.app_id,
            stream_name=domain.stream_name,
            batch_id=domain.batch_id,
            batch_seq=domain.batch_seq,
            causation_depth=domain.causation_depth,
            ingestion_mode=domain.ingestion_mode.value,
            sync_run_id=domain.sync_run_id,
            generation_id=domain.generation_id,
            external_event_id=domain.external_event_id,
            request_headers=domain.request_headers,
            request_body=domain.request_body,
            request_s3_key=domain.request_s3_key,
            request_size_bytes=domain.request_size_bytes,
            request_sha256=domain.request_sha256,
            response_status_code=domain.response_status_code,
            response_headers=domain.response_headers,
            response_body=domain.response_body,
            response_s3_key=domain.response_s3_key,
            duration_ms=domain.duration_ms,
            received_at=domain.received_at,
        )

    async def save(self, record: InboundRecord) -> None:
        orm = self._to_orm_model(record)
        self._session.add(orm)
        self._drain_trace_events(record)
        self._drain_events(record, default_tenant_id=record.tenant_id)
        await self._session.flush()

    async def save_batch(self, records: Sequence[InboundRecord]) -> None:
        if not records:
            return
        self._session.add_all([self._to_orm_model(record) for record in records])
        for record in records:
            self._drain_trace_events(record)
            self._drain_events(record, default_tenant_id=record.tenant_id)
        await self._session.flush()

    async def get_by_id(
        self,
        record_id: str,
        tenant_id: str,
    ) -> InboundRecord | None:
        stmt = select(InboundRecordModel).where(
            InboundRecordModel.id == record_id,
            InboundRecordModel.tenant_id == tenant_id,
        )
        result = await self._session.execute(stmt)
        orm = result.scalar_one_or_none()
        if orm is None:
            return None
        return self._to_domain_model(orm)

    async def list_by_range(
        self,
        tenant_id: str,
        *,
        batch_id: str = "",
        range_start: str = "",
        range_end: str = "",
        record_ids: Sequence[str] = (),
    ) -> Sequence[InboundRecord]:
        if batch_id and range_start and range_end:
            stmt = (
                select(InboundRecordModel)
                .where(
                    InboundRecordModel.tenant_id == tenant_id,
                    InboundRecordModel.batch_id == batch_id,
                    InboundRecordModel.id >= range_start,
                    InboundRecordModel.id <= range_end,
                )
                .order_by(InboundRecordModel.batch_seq.asc(), InboundRecordModel.id.asc())
            )
            result = await self._session.execute(stmt)
            return [self._to_domain_model(orm) for orm in result.scalars().all()]

        if batch_id:
            stmt = (
                select(InboundRecordModel)
                .where(
                    InboundRecordModel.tenant_id == tenant_id,
                    InboundRecordModel.batch_id == batch_id,
                )
                .order_by(InboundRecordModel.batch_seq.asc(), InboundRecordModel.id.asc())
            )
            result = await self._session.execute(stmt)
            return [self._to_domain_model(orm) for orm in result.scalars().all()]

        target_ids = list(record_ids)
        if not target_ids and range_start:
            target_ids = (
                [range_start]
                if not range_end or range_end == range_start
                else [range_start, range_end]
            )
        if not target_ids:
            return ()

        stmt = select(InboundRecordModel).where(
            InboundRecordModel.tenant_id == tenant_id,
            InboundRecordModel.id.in_(target_ids),
        )
        result = await self._session.execute(stmt)
        by_id = {orm.id: self._to_domain_model(orm) for orm in result.scalars().all()}
        return [by_id[rec_id] for rec_id in target_ids if rec_id in by_id]

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[InboundRecord]:
        if limit == 1:
            stmt = (
                select(InboundRecordModel)
                .where(
                    InboundRecordModel.trace_id == trace_id,
                    InboundRecordModel.tenant_id == tenant_id,
                )
                .order_by(InboundRecordModel.received_at.desc())
                .limit(1)
            )
        else:
            stmt = (
                select(InboundRecordModel)
                .where(
                    InboundRecordModel.trace_id == trace_id,
                    InboundRecordModel.tenant_id == tenant_id,
                )
                .order_by(InboundRecordModel.received_at.asc())
            )
            if limit is not None:
                stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        return [self._to_domain_model(orm) for orm in result.scalars().all()]

    async def get_by_external_event_id(
        self,
        tenant_id: str,
        connection_id: str,
        external_event_id: str,
    ) -> InboundRecord | None:
        stmt = select(InboundRecordModel).where(
            InboundRecordModel.tenant_id == tenant_id,
            InboundRecordModel.connection_id == connection_id,
            InboundRecordModel.external_event_id == external_event_id,
        )
        result = await self._session.execute(stmt)
        orm = result.scalar_one_or_none()
        if orm is None:
            return None
        return self._to_domain_model(orm)

    async def list_records(
        self,
        tenant_id: str,
        *,
        connection_id: str | None = None,
        stream_name: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[InboundRecord]:
        stmt = select(InboundRecordModel).where(InboundRecordModel.tenant_id == tenant_id)
        if connection_id is not None:
            stmt = stmt.where(InboundRecordModel.connection_id == connection_id)
        if stream_name is not None:
            stmt = stmt.where(InboundRecordModel.stream_name == stream_name)
        stmt = (
            stmt.order_by(InboundRecordModel.received_at.desc(), InboundRecordModel.id.asc())
            .offset(offset)
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return [self._to_domain_model(orm) for orm in result.scalars().all()]
