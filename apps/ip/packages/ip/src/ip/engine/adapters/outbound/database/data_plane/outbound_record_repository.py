"""SQLAlchemy adapter for Layer 5 OutboundRecord repository."""

from __future__ import annotations

from collections.abc import Sequence

from ip.engine.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from ip.engine.adapters.outbound.database.data_plane.mappers import outbound_record_to_domain
from ip.engine.adapters.outbound.database.models.data_plane import OutboundRecordModel
from ip.engine.domain.dispatch.outbound_record import OutboundRecord
from ip.engine.ports.outbound.outbound_record_repository_port import OutboundRecordRepositoryPort
from sqlalchemy import CursorResult, select, update
from sqlalchemy.ext.asyncio import AsyncSession


class SqlAlchemyOutboundRecordRepository(TenantSqlAlchemyRepository, OutboundRecordRepositoryPort):
    """Repository persisting and retrieving OutboundRecord audit entities (S3 hydration happens outside UoWs)."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    @staticmethod
    def _to_domain_model(orm: OutboundRecordModel) -> OutboundRecord:
        """Strict type-safe Data Mapper from ORM model to Domain Aggregate."""
        return outbound_record_to_domain(orm)

    @staticmethod
    def _to_orm_model(domain: OutboundRecord) -> OutboundRecordModel:
        """Strict type-safe Data Mapper from Domain Aggregate to ORM model."""
        return OutboundRecordModel(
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
            operation=domain.operation,
            idempotency_key=domain.idempotency_key,
            external_record_id=domain.external_record_id,
            target_url=domain.target_url,
            http_method=domain.http_method,
            request_headers=domain.request_headers,
            request_body=domain.request_body,
            request_s3_key=domain.request_s3_key,
            request_size_bytes=domain.request_size_bytes,
            request_sha256=domain.request_sha256,
            status=domain.status.value,
            response_status_code=domain.response_status_code,
            response_headers=domain.response_headers,
            response_body=domain.response_body,
            response_s3_key=domain.response_s3_key,
            duration_ms=domain.duration_ms,
            attempt_number=domain.attempt_number,
            conflict_strategy=domain.conflict_strategy,
            failure_category=domain.failure_category,
            retry_after_seconds=domain.retry_after_seconds,
            error_message=domain.error_message,
            causation_depth=domain.causation_depth,
            in_flight_started_at=domain.in_flight_started_at,
            sent_at=domain.sent_at,
        )

    async def save(self, record: OutboundRecord) -> None:
        orm = self._to_orm_model(record)
        await self._session.merge(orm)
        self._drain_trace_events(record)
        self._drain_events(record, default_tenant_id=record.tenant_id)
        await self._session.flush()

    async def save_fenced(
        self,
        record: OutboundRecord,
        *,
        expected_attempt_number: int,
        expected_status: str = "IN_FLIGHT",
    ) -> bool:
        stmt = (
            update(OutboundRecordModel)
            .where(
                OutboundRecordModel.tenant_id == record.tenant_id,
                OutboundRecordModel.id == record.id,
                OutboundRecordModel.sent_at == record.sent_at,
                OutboundRecordModel.attempt_number == expected_attempt_number,
                OutboundRecordModel.status == expected_status,
            )
            .values(
                external_record_id=record.external_record_id,
                target_url=record.target_url,
                http_method=record.http_method,
                request_headers=record.request_headers,
                status=record.status.value,
                response_status_code=record.response_status_code,
                response_headers=record.response_headers,
                response_body=record.response_body,
                response_s3_key=record.response_s3_key,
                duration_ms=record.duration_ms,
                attempt_number=record.attempt_number,
                failure_category=record.failure_category,
                retry_after_seconds=record.retry_after_seconds,
                error_message=record.error_message,
                in_flight_started_at=record.in_flight_started_at,
            )
        )
        result = await self._session.execute(stmt)
        matched = isinstance(result, CursorResult) and result.rowcount == 1
        if not matched:
            record.clear_trace_events()
            record.clear_domain_events()
            return False
        self._drain_trace_events(record)
        self._drain_events(record, default_tenant_id=record.tenant_id)
        await self._session.flush()
        return True

    async def get_by_id(
        self,
        record_id: str,
        tenant_id: str,
    ) -> OutboundRecord | None:
        stmt = (
            select(OutboundRecordModel)
            .where(
                OutboundRecordModel.id == record_id,
                OutboundRecordModel.tenant_id == tenant_id,
            )
            .order_by(OutboundRecordModel.sent_at.desc())
            .limit(1)
        )
        result = await self._session.execute(stmt)
        orm = result.scalar_one_or_none()
        if orm is None:
            return None
        return self._to_domain_model(orm)

    async def get_by_trace_id(
        self,
        trace_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> Sequence[OutboundRecord]:
        stmt = (
            select(OutboundRecordModel)
            .where(
                OutboundRecordModel.trace_id == trace_id,
                OutboundRecordModel.tenant_id == tenant_id,
            )
            .order_by(OutboundRecordModel.sent_at.asc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        return [self._to_domain_model(orm) for orm in result.scalars().all()]

    async def get_by_idempotency_key(
        self,
        tenant_id: str,
        connection_id: str,
        idempotency_key: str,
    ) -> OutboundRecord | None:
        stmt = (
            select(OutboundRecordModel)
            .where(
                OutboundRecordModel.tenant_id == tenant_id,
                OutboundRecordModel.connection_id == connection_id,
                OutboundRecordModel.idempotency_key == idempotency_key,
            )
            .order_by(OutboundRecordModel.sent_at.desc())
            .limit(1)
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
        app_id: str | None = None,
        stream_name: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[OutboundRecord]:
        stmt = select(OutboundRecordModel).where(OutboundRecordModel.tenant_id == tenant_id)
        if connection_id is not None:
            stmt = stmt.where(OutboundRecordModel.connection_id == connection_id)
        if app_id is not None:
            stmt = stmt.where(OutboundRecordModel.app_id == app_id)
        if stream_name is not None:
            stmt = stmt.where(OutboundRecordModel.stream_name == stream_name)
        if status is not None:
            stmt = stmt.where(OutboundRecordModel.status == status)

        stmt = stmt.order_by(OutboundRecordModel.sent_at.desc()).offset(offset).limit(limit)
        result = await self._session.execute(stmt)
        return [self._to_domain_model(orm) for orm in result.scalars().all()]
