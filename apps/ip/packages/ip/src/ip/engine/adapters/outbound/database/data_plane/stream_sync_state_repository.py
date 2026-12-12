"""SQLAlchemy Data Plane implementation of StreamSyncStateRepositoryPort."""

from __future__ import annotations

from collections.abc import Sequence

from ip.engine.adapters.outbound.database.base_repository import TenantSqlAlchemyRepository
from ip.engine.adapters.outbound.database.models.data_plane import StreamSyncStateModel
from ip.engine.domain.replication.stream_sync_state import StreamSyncState
from ip.engine.ports.outbound.stream_sync_state_repository_port import (
    StreamSyncStateRepositoryPort,
)
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession


class SqlAlchemyStreamSyncStateRepository(
    TenantSqlAlchemyRepository, StreamSyncStateRepositoryPort
):
    """SQLAlchemy Data Plane repository adapter for stream runtime sync watermarks."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)

    @staticmethod
    def _to_domain_model(record: StreamSyncStateModel) -> StreamSyncState:
        return StreamSyncState(
            id=record.id,
            tenant_id=record.tenant_id,
            connection_id=record.connection_id,
            stream_name=record.stream_name,
            cursor_value=record.cursor_value,
            records_synced_count=record.records_synced_count,
            latest_generation_id=record.latest_generation_id,
            last_synced_at=record.last_synced_at,
            consecutive_failures=record.consecutive_failures,
            last_error_code=record.last_error_code,
            last_error_message=record.last_error_message,
            updated_at=record.updated_at,
        )

    async def get_by_stream(
        self,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
    ) -> StreamSyncState | None:
        stmt = (
            select(StreamSyncStateModel)
            .where(
                StreamSyncStateModel.tenant_id == tenant_id,
                StreamSyncStateModel.connection_id == connection_id,
                StreamSyncStateModel.stream_name == stream_name,
            )
            .limit(1)
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None
        return self._to_domain_model(record)

    async def list_by_connection(
        self,
        tenant_id: str,
        connection_id: str,
    ) -> Sequence[StreamSyncState]:
        stmt = (
            select(StreamSyncStateModel)
            .where(
                StreamSyncStateModel.tenant_id == tenant_id,
                StreamSyncStateModel.connection_id == connection_id,
            )
            .order_by(StreamSyncStateModel.stream_name.asc())
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        return [self._to_domain_model(rec) for rec in result.scalars().all()]

    async def list_by_tenant(
        self,
        tenant_id: str,
    ) -> Sequence[StreamSyncState]:
        stmt = (
            select(StreamSyncStateModel)
            .where(StreamSyncStateModel.tenant_id == tenant_id)
            .order_by(
                StreamSyncStateModel.connection_id.asc(),
                StreamSyncStateModel.stream_name.asc(),
            )
            .execution_options(populate_existing=True)
        )
        result = await self._session.execute(stmt)
        return [self._to_domain_model(rec) for rec in result.scalars().all()]

    async def save(self, state: StreamSyncState) -> None:
        stmt = (
            pg_insert(StreamSyncStateModel)
            .values(
                id=state.id,
                tenant_id=state.tenant_id,
                connection_id=state.connection_id,
                stream_name=state.stream_name,
                cursor_value=state.cursor_value,
                records_synced_count=state.records_synced_count,
                latest_generation_id=state.latest_generation_id,
                last_synced_at=state.last_synced_at,
                consecutive_failures=state.consecutive_failures,
                last_error_code=state.last_error_code,
                last_error_message=state.last_error_message,
                updated_at=state.updated_at,
            )
            .on_conflict_do_update(
                constraint="uq_ip_stream_sync_state_stream",
                set_={
                    "cursor_value": state.cursor_value,
                    "records_synced_count": state.records_synced_count,
                    "latest_generation_id": state.latest_generation_id,
                    "last_synced_at": state.last_synced_at,
                    "consecutive_failures": state.consecutive_failures,
                    "last_error_code": state.last_error_code,
                    "last_error_message": state.last_error_message,
                    "updated_at": state.updated_at,
                },
            )
        )
        await self._session.execute(stmt)
        self._drain_events(state, default_tenant_id=state.tenant_id)
        await self._session.flush()

    async def delete_by_stream(
        self,
        tenant_id: str,
        connection_id: str,
        stream_name: str,
    ) -> None:
        stmt = delete(StreamSyncStateModel).where(
            StreamSyncStateModel.tenant_id == tenant_id,
            StreamSyncStateModel.connection_id == connection_id,
            StreamSyncStateModel.stream_name == stream_name,
        )
        await self._session.execute(stmt)
        await self._session.flush()


__all__ = ["SqlAlchemyStreamSyncStateRepository"]
