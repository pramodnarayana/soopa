"""Focused SRP unit tests for Data Plane sync tracing, cancellation, and scheduled pull dispatch."""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from types import TracebackType

import pytest
from helpers.trace_fakes import InMemoryDataPlaneUoW, InMemoryDataPlaneUoWProvider
from ip.engine.adapters.inbound.api.dtos.connection_entity_dtos import (
    ConnectionEntityScheduleHttp,
    UpdateConnectionEntityHttpRequest,
)
from ip.engine.adapters.inbound.api.routers.connection_entities_router import (
    _SCHEDULE_MAP,
)
from ip.engine.application.use_cases.ingestion.dispatch_due_scheduled_syncs_use_case import (
    DispatchDueScheduledSyncsCommand,
    DispatchDueScheduledSyncsUseCase,
    compute_effective_interval_seconds,
)
from ip.engine.application.use_cases.ingestion.sync_run_use_cases import (
    CancelSyncRunCommand,
    CancelSyncRunUseCase,
    TriggerSyncRunCommand,
    TriggerSyncRunUseCase,
)
from ip.engine.application.use_cases.trace.get_ip_trace_use_case import GetIpTraceUseCase
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.connection.enums import AuthType, ConnectionStatus
from ip.engine.domain.exceptions import DuplicateConnectionFingerprintError, Result
from ip.engine.domain.replication.connection_entity import ConnectionEntity
from ip.engine.domain.replication.enums import (
    CursorUpdatePolicy,
    EntitySyncSchedule,
    SyncMode,
    SyncRunKind,
    SyncRunStatus,
)
from ip.engine.domain.replication.stream_sync_state import StreamSyncState
from ip.engine.domain.replication.sync_run import SyncRun
from ip.engine.domain.trace import IpTraceStatus
from ip.engine.domain.trace.enums import IpTraceEventType
from ip.engine.ports.outbound.connection_entity_repository_port import (
    ConnectionEntityRepositoryPort,
)
from ip.engine.ports.outbound.connection_repository_port import ConnectionRepositoryPort
from ip.engine.ports.outbound.uow import IpControlPlaneUnitOfWorkPort
from seedwork.events import EventEnvelope


class _StubConnectionRepo(ConnectionRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[str, Connection] = {}

    async def save(
        self, connection: Connection
    ) -> Result[Connection, DuplicateConnectionFingerprintError]:
        self.items[connection.id] = connection
        return Result.ok(connection)

    async def get_by_id(self, connection_id: str) -> Connection | None:
        return self.items.get(connection_id)

    async def get_by_fingerprint(self, tenant_id: str, fingerprint: str) -> Connection | None:
        _ = (tenant_id, fingerprint)
        return None

    async def list_by_tenant(
        self, tenant_id: str, status: ConnectionStatus | None = None
    ) -> Sequence[Connection]:
        _ = status
        return [c for c in self.items.values() if c.tenant_id == tenant_id]

    async def list_statuses_by_tenant(self, tenant_id: str) -> list[ConnectionStatus]:
        return [c.status for c in await self.list_by_tenant(tenant_id)]


class _StubEntityRepo(ConnectionEntityRepositoryPort):
    def __init__(self) -> None:
        self.items: dict[tuple[str, str, str], ConnectionEntity] = {}

    async def save(self, entity: ConnectionEntity) -> None:
        self.items[(entity.tenant_id, entity.connection_id, entity.stream_name)] = entity

    async def get_by_stream(
        self, tenant_id: str, connection_id: str, stream_name: str
    ) -> ConnectionEntity | None:
        return self.items.get((tenant_id, connection_id, stream_name))

    async def list_by_connection(
        self, tenant_id: str, connection_id: str
    ) -> Sequence[ConnectionEntity]:
        return [
            e
            for e in self.items.values()
            if e.tenant_id == tenant_id and e.connection_id == connection_id
        ]

    async def list_by_tenant(self, tenant_id: str) -> Sequence[ConnectionEntity]:
        return [e for e in self.items.values() if e.tenant_id == tenant_id]

    async def list_scheduled_enabled(self) -> Sequence[ConnectionEntity]:
        return [
            e
            for e in self.items.values()
            if e.is_enabled and e.schedule != EntitySyncSchedule.MANUAL
        ]

    async def delete(self, entity: ConnectionEntity) -> None:
        self.items.pop((entity.tenant_id, entity.connection_id, entity.stream_name), None)


class _StubControlPlaneUoW(IpControlPlaneUnitOfWorkPort):
    def __init__(self) -> None:
        self.connections = _StubConnectionRepo()
        self.entities = _StubEntityRepo()

    async def __aenter__(self) -> _StubControlPlaneUoW:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass

    async def record_idempotency(self, tenant_id: str, idempotency_key: str) -> bool:
        _ = (tenant_id, idempotency_key)
        return True

    async def release_idempotency(self, tenant_id: str, idempotency_key: str) -> None:
        _ = (tenant_id, idempotency_key)

    async def stage_outbox_envelope(self, envelope: EventEnvelope) -> None:
        _ = envelope


async def _seed_active_connection_entity(
    cp_uow: _StubControlPlaneUoW,
    *,
    tenant_id: str = "ten_sched_01",
    connection_id: str = "conn_sched_01",
    stream_name: str = "records_alpha",
    schedule: EntitySyncSchedule = EntitySyncSchedule.EVERY_30S,
) -> ConnectionEntity:
    conn = Connection(
        id=connection_id,
        tenant_id=tenant_id,
        app_id="acme_source",
        name="Scheduled Source",
        auth_type=AuthType.API_KEY,
        connection_fingerprint=f"fp_{connection_id}",
        status=ConnectionStatus.ACTIVE,
    )
    await cp_uow.connections.save(conn)
    entity = ConnectionEntity.try_create(
        tenant_id=tenant_id,
        connection_id=connection_id,
        stream_name=stream_name,
        sync_mode=SyncMode.INCREMENTAL,
        schedule=schedule,
    ).unwrap()
    await cp_uow.entities.save(entity)
    return entity


@pytest.mark.asyncio
async def test_trigger_sync_run_records_pending_trace_in_data_plane() -> None:
    cp_uow = _StubControlPlaneUoW()
    dp_uow = InMemoryDataPlaneUoW()
    dp_provider = InMemoryDataPlaneUoWProvider(dp_uow)
    await _seed_active_connection_entity(cp_uow, schedule=EntitySyncSchedule.MANUAL)

    trigger_uc = TriggerSyncRunUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    res = await trigger_uc.execute(
        TriggerSyncRunCommand(
            tenant_id="ten_sched_01",
            connection_id="conn_sched_01",
            stream_name="records_alpha",
        )
    )
    assert res.is_ok
    run_dto = res.unwrap()
    assert run_dto.status == SyncRunStatus.PENDING.value

    saved_run = await dp_uow.sync_runs.get_by_id(run_dto.run_id, "ten_sched_01")
    assert saved_run is not None
    trace_types = [evt.event_type for evt in saved_run.trace_events]
    assert IpTraceEventType.SYNC_RUN_REQUESTED.value in trace_types

    # Zero-404 contract: GetIpTraceUseCase hydrates Data Plane SyncRun even before L1 Inbound exists.
    trace_dto = await GetIpTraceUseCase.assemble_in_uow(
        dp_uow,
        tenant_id="ten_sched_01",
        trace_id=run_dto.trace_id,
    )
    assert trace_dto is not None
    assert trace_dto.status == IpTraceStatus.PENDING.value


@pytest.mark.asyncio
async def test_cancel_sync_run_unblocks_subsequent_trigger() -> None:
    cp_uow = _StubControlPlaneUoW()
    dp_uow = InMemoryDataPlaneUoW()
    dp_provider = InMemoryDataPlaneUoWProvider(dp_uow)
    await _seed_active_connection_entity(cp_uow, schedule=EntitySyncSchedule.MANUAL)

    trigger_uc = TriggerSyncRunUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    first_res = await trigger_uc.execute(
        TriggerSyncRunCommand(
            tenant_id="ten_sched_01",
            connection_id="conn_sched_01",
            stream_name="records_alpha",
        )
    )
    assert first_res.is_ok
    first_run = first_res.unwrap()

    cancel_uc = CancelSyncRunUseCase(
        control_plane_uow=cp_uow,
        data_plane_uow_provider=dp_provider,
    )
    cancel_res = await cancel_uc.execute(
        CancelSyncRunCommand(
            tenant_id="ten_sched_01",
            connection_id="conn_sched_01",
            run_id=first_run.run_id,
            actor="usr_operator_1",
        )
    )
    assert cancel_res.is_ok
    assert cancel_res.unwrap().status == SyncRunStatus.CANCELLED.value

    cancelled_agg = await dp_uow.sync_runs.get_by_id(first_run.run_id, "ten_sched_01")
    assert cancelled_agg is not None
    assert any(
        evt.event_type == IpTraceEventType.SYNC_RUN_CANCELLED.value
        for evt in cancelled_agg.trace_events
    )

    second_res = await trigger_uc.execute(
        TriggerSyncRunCommand(
            tenant_id="ten_sched_01",
            connection_id="conn_sched_01",
            stream_name="records_alpha",
        )
    )
    assert second_res.is_ok
    assert second_res.unwrap().run_id != first_run.run_id


@pytest.mark.asyncio
async def test_dispatch_due_scheduled_syncs_triggers_30s_entity() -> None:
    cp_uow = _StubControlPlaneUoW()
    dp_uow = InMemoryDataPlaneUoW()
    dp_provider = InMemoryDataPlaneUoWProvider(dp_uow)
    await _seed_active_connection_entity(cp_uow, schedule=EntitySyncSchedule.EVERY_30S)

    @contextlib.asynccontextmanager
    async def _cp_scope() -> AsyncIterator[IpControlPlaneUnitOfWorkPort]:
        yield cp_uow

    uc = DispatchDueScheduledSyncsUseCase(
        control_plane_uow_factory=_cp_scope,
        data_plane_uow_provider=dp_provider,
    )
    now = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
    result = await uc.execute(DispatchDueScheduledSyncsCommand(now=now))
    assert result.tenants_scanned == 1
    assert result.dispatched_count == 1
    assert result.skipped_active_count == 0
    assert len(dp_uow.sync_runs.runs) == 1

    # Immediate second sweep must skip because active PENDING run exists
    second = await uc.execute(DispatchDueScheduledSyncsCommand(now=now + timedelta(seconds=10)))
    assert second.dispatched_count == 0
    assert second.skipped_active_count == 1


@pytest.mark.asyncio
async def test_dispatch_due_scheduled_syncs_respects_failure_backoff() -> None:
    cp_uow = _StubControlPlaneUoW()
    dp_uow = InMemoryDataPlaneUoW()
    dp_provider = InMemoryDataPlaneUoWProvider(dp_uow)
    await _seed_active_connection_entity(cp_uow, schedule=EntitySyncSchedule.EVERY_1M)

    base_time = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
    state = StreamSyncState.create(
        tenant_id="ten_sched_01",
        connection_id="conn_sched_01",
        stream_name="records_alpha",
    )
    state.record_failure(error_code="UPSTREAM_503", error_message="Temporary", failed_at=base_time)
    state.record_failure(error_code="UPSTREAM_503", error_message="Temporary", failed_at=base_time)
    await dp_uow.stream_sync_states.save(state)

    # 2 consecutive failures on 60s schedule => 60 * 2^2 = 240s effective interval
    assert compute_effective_interval_seconds(60, 2) == 240

    @contextlib.asynccontextmanager
    async def _cp_scope() -> AsyncIterator[IpControlPlaneUnitOfWorkPort]:
        yield cp_uow

    uc = DispatchDueScheduledSyncsUseCase(
        control_plane_uow_factory=_cp_scope,
        data_plane_uow_provider=dp_provider,
    )

    too_early = await uc.execute(
        DispatchDueScheduledSyncsCommand(now=base_time + timedelta(seconds=120))
    )
    assert too_early.dispatched_count == 0
    assert too_early.skipped_not_due_count == 1

    due_now = await uc.execute(
        DispatchDueScheduledSyncsCommand(now=base_time + timedelta(seconds=245))
    )
    assert due_now.dispatched_count == 1


@pytest.mark.asyncio
async def test_dispatch_due_scheduled_syncs_reaps_stale_pending_run() -> None:
    cp_uow = _StubControlPlaneUoW()
    dp_uow = InMemoryDataPlaneUoW()
    dp_provider = InMemoryDataPlaneUoWProvider(dp_uow)
    await _seed_active_connection_entity(cp_uow, schedule=EntitySyncSchedule.EVERY_30S)

    stale_time = datetime(2026, 12, 5, 11, 0, 0, tzinfo=UTC)
    stale_run = SyncRun.create(
        tenant_id="ten_sched_01",
        connection_id="conn_sched_01",
        stream="records_alpha",
        kind=SyncRunKind.INITIAL,
        generation_id=1,
    )
    stale_run.created_at = stale_time
    stale_run.updated_at = stale_time
    await dp_uow.sync_runs.save(stale_run)

    @contextlib.asynccontextmanager
    async def _cp_scope() -> AsyncIterator[IpControlPlaneUnitOfWorkPort]:
        yield cp_uow

    uc = DispatchDueScheduledSyncsUseCase(
        control_plane_uow_factory=_cp_scope,
        data_plane_uow_provider=dp_provider,
    )
    now = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
    result = await uc.execute(
        DispatchDueScheduledSyncsCommand(
            now=now,
            pending_timeout_seconds=300,
            running_timeout_seconds=900,
        )
    )
    assert result.timed_out_count == 1
    assert stale_run.status == SyncRunStatus.FAILED
    assert stale_run.error_code == "SYNC_RUN_TIMED_OUT"


def test_http_schedule_enum_matches_domain_schedule_enum() -> None:
    domain_values = {member.value for member in EntitySyncSchedule}
    http_values = {member.value for member in ConnectionEntityScheduleHttp}
    assert http_values == domain_values
    assert set(_SCHEDULE_MAP.keys()) == set(ConnectionEntityScheduleHttp)
    for http_member, domain_member in _SCHEDULE_MAP.items():
        assert http_member.value == domain_member.value

    req_30s = UpdateConnectionEntityHttpRequest.model_validate({"schedule": "30s"})
    req_1m = UpdateConnectionEntityHttpRequest.model_validate({"schedule": "1m"})
    assert req_30s.schedule == ConnectionEntityScheduleHttp.EVERY_30S
    assert req_1m.schedule == ConnectionEntityScheduleHttp.EVERY_1M
    assert _SCHEDULE_MAP[req_30s.schedule] == EntitySyncSchedule.EVERY_30S
    assert _SCHEDULE_MAP[req_1m.schedule] == EntitySyncSchedule.EVERY_1M


def test_stream_sync_state_monotonic_cursor_blocks_regression() -> None:
    state = StreamSyncState.create(
        tenant_id="ten_mono_01",
        connection_id="conn_mono_01",
        stream_name="records_alpha",
        initial_cursor="2026-12-05T12:00:00Z",
    )
    state.advance_checkpoint(
        new_cursor_value="2026-12-05T11:55:00Z",
        records_in_batch=5,
        cursor_policy=CursorUpdatePolicy.MONOTONIC,
    )
    assert state.cursor_value == "2026-12-05T12:00:00Z"

    state.advance_checkpoint(
        new_cursor_value="2026-12-05T12:05:00Z",
        records_in_batch=5,
        cursor_policy=CursorUpdatePolicy.MONOTONIC,
    )
    assert state.cursor_value == "2026-12-05T12:05:00Z"


@pytest.mark.asyncio
async def test_watchdog_reap_records_failure_backoff_on_stream_state() -> None:
    cp_uow = _StubControlPlaneUoW()
    dp_uow = InMemoryDataPlaneUoW()
    dp_provider = InMemoryDataPlaneUoWProvider(dp_uow)
    await _seed_active_connection_entity(cp_uow, schedule=EntitySyncSchedule.EVERY_30S)

    stale_time = datetime(2026, 12, 5, 11, 0, 0, tzinfo=UTC)
    stale_run = SyncRun.create(
        tenant_id="ten_sched_01",
        connection_id="conn_sched_01",
        stream="records_alpha",
        kind=SyncRunKind.INITIAL,
        generation_id=1,
    )
    stale_run.created_at = stale_time
    stale_run.updated_at = stale_time
    await dp_uow.sync_runs.save(stale_run)

    @contextlib.asynccontextmanager
    async def _cp_scope() -> AsyncIterator[IpControlPlaneUnitOfWorkPort]:
        yield cp_uow

    uc = DispatchDueScheduledSyncsUseCase(
        control_plane_uow_factory=_cp_scope,
        data_plane_uow_provider=dp_provider,
    )
    now = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
    result = await uc.execute(
        DispatchDueScheduledSyncsCommand(
            now=now,
            pending_timeout_seconds=300,
            running_timeout_seconds=900,
        )
    )
    assert result.timed_out_count == 1
    # Must NOT immediately re-dispatch in the same tick because record_failure applied backoff
    assert result.dispatched_count == 0
    state = await dp_uow.stream_sync_states.get_by_stream(
        "ten_sched_01", "conn_sched_01", "records_alpha"
    )
    assert state is not None
    assert state.consecutive_failures == 1
    assert state.last_error_code == "SYNC_RUN_TIMED_OUT"


@pytest.mark.asyncio
async def test_watchdog_reaps_stale_runs_for_manual_only_tenant() -> None:
    cp_uow = _StubControlPlaneUoW()
    dp_uow = InMemoryDataPlaneUoW()
    dp_provider = InMemoryDataPlaneUoWProvider(dp_uow)
    # No scheduled entities in cp_uow at all!
    stale_time = datetime(2026, 12, 5, 11, 0, 0, tzinfo=UTC)
    stale_run = SyncRun.create(
        tenant_id="ten_manual_only",
        connection_id="conn_manual",
        stream="manual_stream",
        kind=SyncRunKind.INCREMENTAL,
        generation_id=1,
    )
    stale_run.created_at = stale_time
    stale_run.updated_at = stale_time
    await dp_uow.sync_runs.save(stale_run)

    @contextlib.asynccontextmanager
    async def _cp_scope() -> AsyncIterator[IpControlPlaneUnitOfWorkPort]:
        yield cp_uow

    async def _all_tenants() -> tuple[str, ...]:
        return ("ten_manual_only",)

    uc = DispatchDueScheduledSyncsUseCase(
        control_plane_uow_factory=_cp_scope,
        data_plane_uow_provider=dp_provider,
        all_tenant_ids_provider=_all_tenants,
    )
    now = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)
    result = await uc.execute(
        DispatchDueScheduledSyncsCommand(
            now=now,
            pending_timeout_seconds=300,
            running_timeout_seconds=900,
        )
    )
    assert result.timed_out_count == 1
    assert stale_run.status == SyncRunStatus.FAILED
