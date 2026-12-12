"""Narrow Integration Tests for Data Plane SqlAlchemyStreamSyncStateRepository against real PostgreSQL."""

from __future__ import annotations

import pytest
from database.types import TenantSession
from ip.engine.adapters.outbound.database.data_plane.stream_sync_state_repository import (
    SqlAlchemyStreamSyncStateRepository,
)
from ip.engine.domain.replication.stream_sync_state import StreamSyncState
from sqlalchemy import text

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_stream_sync_state_repository_atomic_upsert(
    tenant_session: TenantSession,
) -> None:
    repo = SqlAlchemyStreamSyncStateRepository(tenant_session)
    tenant_id = "ten_dp_state_01"
    connection_id = "ip_conn_state_01"
    await tenant_session.execute(
        text("SELECT set_config('platform.current_tenant_id', :tid, true)"),
        {"tid": tenant_id},
    )

    state = StreamSyncState.create(
        tenant_id=tenant_id,
        connection_id=connection_id,
        stream_name="events_stream",
    )
    state.advance_checkpoint(new_cursor_value="2026-10-20T00:00:00Z", records_in_batch=50)
    state.record_success(
        end_checkpoint="2026-10-20T01:00:00Z",
        generation_id=1,
    )
    await repo.save(state)

    fetched = await repo.get_by_stream(tenant_id, connection_id, "events_stream")
    assert fetched is not None
    assert fetched.cursor_value == "2026-10-20T01:00:00Z"
    assert fetched.records_synced_count == 50
    assert fetched.latest_generation_id == 1

    # Independent fresh instance for same (tenant, conn, stream) upserts cleanly via ON CONFLICT
    conflict_writer = StreamSyncState.create(
        tenant_id=tenant_id,
        connection_id=connection_id,
        stream_name="events_stream",
    )
    conflict_writer.advance_checkpoint(new_cursor_value="2026-10-20T02:00:00Z", records_in_batch=75)
    conflict_writer.record_success(end_checkpoint="2026-10-20T02:00:00Z", generation_id=2)
    await repo.save(conflict_writer)

    refetched = await repo.get_by_stream(tenant_id, connection_id, "events_stream")
    assert refetched is not None
    assert refetched.cursor_value == "2026-10-20T02:00:00Z"
    assert refetched.latest_generation_id == 2

    listed = await repo.list_by_connection(tenant_id, connection_id)
    assert len(listed) == 1

    await repo.delete_by_stream(tenant_id, connection_id, "events_stream")
    assert await repo.get_by_stream(tenant_id, connection_id, "events_stream") is None
