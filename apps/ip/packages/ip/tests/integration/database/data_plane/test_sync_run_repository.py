"""Narrow Integration Tests for Data Plane SqlAlchemySyncRunRepository against real PostgreSQL."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from database.types import TenantSession
from ip.engine.adapters.outbound.database.data_plane.sync_run_repository import (
    SqlAlchemySyncRunRepository,
)
from ip.engine.adapters.outbound.database.models.data_plane import (
    IpDataPlaneOutboxRecord,
    IpTraceEventModel,
    SyncRunModel,
)
from ip.engine.domain.enums import IpEventType
from ip.engine.domain.replication.enums import (
    SyncRunKind,
    SyncRunStatus,
)
from ip.engine.domain.replication.sync_run import SyncRun
from ip.engine.domain.trace.enums import IpTraceEventType
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_sync_run_repository_persists_lifecycle_events_in_data_plane_outbox(
    tenant_session: TenantSession,
) -> None:
    run_repo = SqlAlchemySyncRunRepository(tenant_session)
    tenant_id = "ten_dp_sync_run_01"
    connection_id = "ip_conn_sync_01"
    await tenant_session.execute(
        text("SELECT set_config('platform.current_tenant_id', :tid, true)"),
        {"tid": tenant_id},
    )

    # Default generation is 0 when no runs exist
    initial_gen = await run_repo.get_latest_generation_id(
        tenant_id=tenant_id,
        connection_id=connection_id,
        stream="records_alpha",
    )
    assert initial_gen == 0

    run = SyncRun.create(
        tenant_id=tenant_id,
        connection_id=connection_id,
        stream="records_alpha",
        kind=SyncRunKind.FULL_REFRESH,
        generation_id=1,
        start_checkpoint=None,
    )
    assert run.start().is_ok
    await run_repo.save(run)

    # Active run lookup & trace lookup
    active = await run_repo.get_active_run(
        tenant_id=tenant_id,
        connection_id=connection_id,
        stream="records_alpha",
    )
    assert active is not None
    assert active.id == run.id
    assert active.status == SyncRunStatus.RUNNING

    by_trace = await run_repo.get_by_trace_id(run.trace_id, tenant_id)
    assert len(by_trace) == 1
    assert by_trace[0].id == run.id

    active_for_tenant = await run_repo.list_active_by_tenant(tenant_id)
    assert any(r.id == run.id for r in active_for_tenant)

    # Partial unique index prevents concurrent active run for same stream
    dup_run = SyncRun.create(
        tenant_id=tenant_id,
        connection_id=connection_id,
        stream="records_alpha",
        kind=SyncRunKind.INCREMENTAL,
        generation_id=2,
        start_checkpoint=None,
    )
    async with tenant_session.begin_nested():
        with pytest.raises(IntegrityError):
            await run_repo.save(dup_run)

    # Record page and complete
    assert active.record_page(
        records_in_page=40,
        bytes_size=4096,
        next_checkpoint="2026-10-23T12:00:00Z",
    ).is_ok
    assert active.succeed(end_checkpoint="2026-10-23T12:00:00Z").is_ok
    await run_repo.save(active)

    assert (
        await run_repo.get_active_run(
            tenant_id=tenant_id,
            connection_id=connection_id,
            stream="records_alpha",
        )
        is None
    )

    fetched = await run_repo.get_by_id(run.id, tenant_id)
    assert fetched is not None
    assert fetched.status == SyncRunStatus.SUCCEEDED
    assert fetched.pages_synced == 1
    assert fetched.records_synced == 40
    assert fetched.bytes_synced == 4096
    assert fetched.end_checkpoint == "2026-10-23T12:00:00Z"

    latest_gen = await run_repo.get_latest_generation_id(
        tenant_id=tenant_id,
        connection_id=connection_id,
        stream="records_alpha",
    )
    assert latest_gen == 1

    runs_list = await run_repo.list_by_connection(tenant_id, connection_id)
    assert len(runs_list) == 1
    assert runs_list[0].id == run.id

    outbox_stmt = select(IpDataPlaneOutboxRecord).where(
        IpDataPlaneOutboxRecord.tenant_id == tenant_id,
        IpDataPlaneOutboxRecord.event_type.in_(
            [
                IpEventType.SYNC_RUN_STARTED.value,
                IpEventType.SYNC_RUN_COMPLETED.value,
                IpEventType.GENERATION_COMPLETED.value,
            ]
        ),
    )
    outbox_rows = (await tenant_session.execute(outbox_stmt)).scalars().all()
    emitted_types = {r.event_type for r in outbox_rows}
    assert IpEventType.SYNC_RUN_STARTED.value in emitted_types
    assert IpEventType.SYNC_RUN_COMPLETED.value in emitted_types
    assert IpEventType.GENERATION_COMPLETED.value in emitted_types

    trace_stmt = select(IpTraceEventModel).where(
        IpTraceEventModel.tenant_id == tenant_id,
        IpTraceEventModel.trace_id == run.trace_id,
    )
    trace_rows = (await tenant_session.execute(trace_stmt)).scalars().all()
    trace_types = {r.event_type for r in trace_rows}
    assert IpTraceEventType.SYNC_RUN_STARTED.value in trace_types
    assert IpTraceEventType.SYNC_RUN_COMPLETED.value in trace_types


@pytest.mark.asyncio
async def test_sync_run_repository_lists_stale_active_runs(
    tenant_session: TenantSession,
) -> None:
    run_repo = SqlAlchemySyncRunRepository(tenant_session)
    tenant_id = "ten_dp_sync_stale_01"
    connection_id = "ip_conn_sync_stale"
    await tenant_session.execute(
        text("SELECT set_config('platform.current_tenant_id', :tid, true)"),
        {"tid": tenant_id},
    )

    stale_run = SyncRun.create(
        tenant_id=tenant_id,
        connection_id=connection_id,
        stream="stale_stream",
        kind=SyncRunKind.INCREMENTAL,
        generation_id=1,
        start_checkpoint=None,
    )
    assert stale_run.start().is_ok
    await run_repo.save(stale_run)

    past = datetime.now(UTC) - timedelta(hours=2)
    await tenant_session.execute(
        update(SyncRunModel)
        .where(SyncRunModel.id == stale_run.id)
        .values(updated_at=past, created_at=past)
    )
    await tenant_session.flush()

    now = datetime.now(UTC)
    stale = await run_repo.list_stale_active_runs(
        tenant_id=tenant_id,
        pending_before=now - timedelta(minutes=10),
        running_before=now - timedelta(minutes=30),
    )
    assert [r.id for r in stale] == [stale_run.id]
