"""Data Plane use cases for triggering, listing, inspecting, and cancelling pull sync runs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import structlog

from ip.engine.domain.connection.enums import ConnectionStatus
from ip.engine.domain.exceptions import (
    ActiveSyncRunAlreadyExistsError,
    ConnectionDeactivatedError,
    ConnectionEntityNotFoundError,
    ConnectionNotFoundError,
    IpError,
    Result,
    SyncRunNotFoundError,
)
from ip.engine.domain.replication.enums import SyncRunKind
from ip.engine.domain.replication.sync_run import SyncRun
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class SyncRunSummaryDTO:
    """Pure boundary DTO representing a Data Plane SyncRun aggregate."""

    run_id: str
    tenant_id: str
    connection_id: str
    stream_name: str
    kind: str
    generation_id: int
    status: str
    start_checkpoint: str | None
    end_checkpoint: str | None
    pages_count: int
    records_count: int
    bytes_count: int
    retry_count: int
    error_code: str | None
    error_message: str | None
    trace_id: str
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class TriggerSyncRunCommand:
    """Command to request an asynchronous pull sync run via the Tenant Data Plane outbox."""

    tenant_id: str
    connection_id: str
    stream_name: str
    forced_kind: SyncRunKind | None = None
    correlation_id: str | None = None


@dataclass(frozen=True)
class ListSyncRunsQuery:
    """Query to list recent Data Plane SyncRuns for a connection."""

    tenant_id: str
    connection_id: str
    limit: int = 50


@dataclass(frozen=True)
class GetSyncRunQuery:
    """Query to retrieve a specific Data Plane SyncRun by ID."""

    tenant_id: str
    connection_id: str
    run_id: str


@dataclass(frozen=True)
class CancelSyncRunCommand:
    """Command to cancel a PENDING or RUNNING SyncRun in the Tenant Data Plane."""

    tenant_id: str
    connection_id: str
    run_id: str
    reason: str = "Cancelled by user"
    actor: str = "USER"


def _to_sync_run_dto(run: SyncRun) -> SyncRunSummaryDTO:
    return SyncRunSummaryDTO(
        run_id=run.id,
        tenant_id=run.tenant_id,
        connection_id=run.connection_id,
        stream_name=run.stream,
        kind=run.kind.value,
        generation_id=run.generation_id,
        status=run.status.value,
        start_checkpoint=run.start_checkpoint,
        end_checkpoint=run.end_checkpoint,
        pages_count=run.pages_count,
        records_count=run.records_count,
        bytes_count=run.bytes_count,
        retry_count=run.retry_count,
        error_code=run.error_code,
        error_message=run.error_message,
        trace_id=run.trace_id,
        started_at=run.started_at,
        finished_at=run.finished_at,
        created_at=run.created_at,
    )


class TriggerSyncRunUseCase:
    """Reads immutable Control Plane config, queues PENDING SyncRun & outbox event in Data Plane."""

    def __init__(
        self,
        *,
        control_plane_uow: IpControlPlaneUnitOfWorkPort,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._cp_uow = control_plane_uow
        self._dp_uow_provider = data_plane_uow_provider

    async def execute(self, command: TriggerSyncRunCommand) -> Result[SyncRunSummaryDTO, IpError]:
        bound = logger.bind(
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            stream=command.stream_name,
        )
        bound.info("trigger_sync_run.received")
        async with self._cp_uow:
            conn = await self._cp_uow.connections.get_by_id(command.connection_id)
            if conn is None or conn.tenant_id != command.tenant_id:
                bound.error("trigger_sync_run.connection_not_found")
                return Result.err(ConnectionNotFoundError.for_id(command.connection_id))

            if conn.status == ConnectionStatus.DEACTIVATED:
                bound.error("trigger_sync_run.connection_deactivated")
                return Result.err(ConnectionDeactivatedError.for_id(command.connection_id))

            entity = await self._cp_uow.entities.get_by_stream(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream_name,
            )
            if entity is None:
                bound.error("trigger_sync_run.entity_not_subscribed")
                return Result.err(
                    ConnectionEntityNotFoundError.for_stream(
                        command.connection_id, command.stream_name
                    )
                )

        shard_res = await self._dp_uow_provider.resolve_shard_info(command.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            bound.error("trigger_sync_run.shard_resolution_failed", error_code=err.code.value)
            return Result.err(err)
        shard_id, shard_dsn = shard_res.unwrap()

        async with self._dp_uow_provider.get_data_plane_uow(
            command.tenant_id, shard_id, shard_dsn
        ) as dp_uow:
            await dp_uow.acquire_advisory_xact_lock(
                f"sync_run:{command.tenant_id}:{command.connection_id}:{command.stream_name}"
            )
            active_run = await dp_uow.sync_runs.get_active_run(
                connection_id=command.connection_id,
                stream=command.stream_name,
                tenant_id=command.tenant_id,
            )
            if active_run is not None:
                bound.error(
                    "trigger_sync_run.active_run_exists",
                    existing_run_id=active_run.id,
                    existing_status=active_run.status.value,
                )
                return Result.err(
                    ActiveSyncRunAlreadyExistsError.for_stream(
                        command.connection_id, command.stream_name
                    )
                )

            sync_state = await dp_uow.stream_sync_states.get_by_stream(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream_name,
            )
            latest_gen = await dp_uow.sync_runs.get_latest_generation_id(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream=command.stream_name,
            )
            if sync_state is not None and sync_state.latest_generation_id > latest_gen:
                latest_gen = sync_state.latest_generation_id

            plan_res = entity.plan_sync_execution(
                latest_generation_id=latest_gen,
                current_cursor_value=sync_state.cursor_value if sync_state is not None else None,
                forced_kind=command.forced_kind,
            )
            if plan_res.is_err or plan_res.value is None:
                plan_err = plan_res.unwrap_err()
                bound.error("trigger_sync_run.policy_rejected", error_code=plan_err.code.value)
                return Result.err(plan_err)
            plan = plan_res.value

            sync_run = SyncRun.request(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream=command.stream_name,
                kind=plan.kind,
                generation_id=plan.generation_id,
                start_checkpoint=plan.start_checkpoint,
                correlation_id=command.correlation_id,
            )
            await dp_uow.sync_runs.save(sync_run)
            await dp_uow.commit()

            bound.info(
                "trigger_sync_run.completed",
                run_id=sync_run.id,
                kind=plan.kind.value,
                generation_id=plan.generation_id,
                trace_id=sync_run.trace_id,
            )
            return Result.ok(_to_sync_run_dto(sync_run))


class ListSyncRunsUseCase:
    """Lists recent Data Plane SyncRuns for a connection."""

    def __init__(
        self,
        *,
        control_plane_uow: IpControlPlaneUnitOfWorkPort,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._cp_uow = control_plane_uow
        self._dp_uow_provider = data_plane_uow_provider

    async def execute(
        self, query: ListSyncRunsQuery
    ) -> Result[tuple[SyncRunSummaryDTO, ...], IpError]:
        bound = logger.bind(
            tenant_id=query.tenant_id,
            connection_id=query.connection_id,
        )
        bound.info("list_sync_runs.received")
        async with self._cp_uow:
            conn = await self._cp_uow.connections.get_by_id(query.connection_id)
            if conn is None or conn.tenant_id != query.tenant_id:
                bound.error("list_sync_runs.connection_not_found")
                return Result.err(ConnectionNotFoundError.for_id(query.connection_id))

        shard_res = await self._dp_uow_provider.resolve_shard_info(query.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            bound.error("list_sync_runs.shard_resolution_failed", error_code=err.code.value)
            return Result.err(err)
        shard_id, shard_dsn = shard_res.unwrap()

        async with self._dp_uow_provider.get_data_plane_uow(
            query.tenant_id, shard_id, shard_dsn
        ) as dp_uow:
            runs = await dp_uow.sync_runs.list_by_connection(
                tenant_id=query.tenant_id,
                connection_id=query.connection_id,
                limit=query.limit,
            )
            dtos = tuple(_to_sync_run_dto(r) for r in runs)
            bound.info("list_sync_runs.completed", count=len(dtos))
            return Result.ok(dtos)


class GetSyncRunUseCase:
    """Retrieves a specific Data Plane SyncRun by ID for a connection."""

    def __init__(
        self,
        *,
        control_plane_uow: IpControlPlaneUnitOfWorkPort,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._cp_uow = control_plane_uow
        self._dp_uow_provider = data_plane_uow_provider

    async def execute(self, query: GetSyncRunQuery) -> Result[SyncRunSummaryDTO, IpError]:
        bound = logger.bind(
            tenant_id=query.tenant_id,
            connection_id=query.connection_id,
            run_id=query.run_id,
        )
        bound.info("get_sync_run.received")
        async with self._cp_uow:
            conn = await self._cp_uow.connections.get_by_id(query.connection_id)
            if conn is None or conn.tenant_id != query.tenant_id:
                bound.error("get_sync_run.connection_not_found")
                return Result.err(ConnectionNotFoundError.for_id(query.connection_id))

        shard_res = await self._dp_uow_provider.resolve_shard_info(query.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            bound.error("get_sync_run.shard_resolution_failed", error_code=err.code.value)
            return Result.err(err)
        shard_id, shard_dsn = shard_res.unwrap()

        async with self._dp_uow_provider.get_data_plane_uow(
            query.tenant_id, shard_id, shard_dsn
        ) as dp_uow:
            run = await dp_uow.sync_runs.get_by_id(
                run_id=query.run_id,
                tenant_id=query.tenant_id,
            )
            if run is None or run.connection_id != query.connection_id:
                bound.error("get_sync_run.not_found")
                return Result.err(SyncRunNotFoundError.for_id(query.run_id))

            bound.info("get_sync_run.completed", status=run.status.value)
            return Result.ok(_to_sync_run_dto(run))


class CancelSyncRunUseCase:
    """Cancels an active PENDING or RUNNING Data Plane SyncRun to release its stream lock."""

    def __init__(
        self,
        *,
        control_plane_uow: IpControlPlaneUnitOfWorkPort,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._cp_uow = control_plane_uow
        self._dp_uow_provider = data_plane_uow_provider

    async def execute(self, command: CancelSyncRunCommand) -> Result[SyncRunSummaryDTO, IpError]:
        bound = logger.bind(
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            run_id=command.run_id,
        )
        bound.info("cancel_sync_run.received")
        async with self._cp_uow:
            conn = await self._cp_uow.connections.get_by_id(command.connection_id)
            if conn is None or conn.tenant_id != command.tenant_id:
                bound.error("cancel_sync_run.connection_not_found")
                return Result.err(ConnectionNotFoundError.for_id(command.connection_id))

        shard_res = await self._dp_uow_provider.resolve_shard_info(command.tenant_id)
        if shard_res.is_err:
            err = shard_res.unwrap_err()
            bound.error("cancel_sync_run.shard_resolution_failed", error_code=err.code.value)
            return Result.err(err)
        shard_id, shard_dsn = shard_res.unwrap()

        async with self._dp_uow_provider.get_data_plane_uow(
            command.tenant_id, shard_id, shard_dsn
        ) as dp_uow:
            run = await dp_uow.sync_runs.get_by_id(
                run_id=command.run_id,
                tenant_id=command.tenant_id,
            )
            if run is None or run.connection_id != command.connection_id:
                bound.error("cancel_sync_run.not_found")
                return Result.err(SyncRunNotFoundError.for_id(command.run_id))

            await dp_uow.acquire_advisory_xact_lock(
                f"sync_run:{command.tenant_id}:{command.connection_id}:{run.stream}"
            )
            run = await dp_uow.sync_runs.get_by_id(
                run_id=command.run_id,
                tenant_id=command.tenant_id,
            )
            if run is None or run.connection_id != command.connection_id:
                bound.error("cancel_sync_run.not_found")
                return Result.err(SyncRunNotFoundError.for_id(command.run_id))

            cancel_res = run.cancel(reason=command.reason, actor=command.actor)
            if cancel_res.is_err:
                cancel_err = cancel_res.unwrap_err()
                bound.error("cancel_sync_run.invalid_state", error_code=cancel_err.code.value)
                return Result.err(cancel_err)

            await dp_uow.sync_runs.save(run)
            await dp_uow.commit()
            bound.info("cancel_sync_run.completed", status=run.status.value)
            return Result.ok(_to_sync_run_dto(run))


__all__ = [
    "CancelSyncRunCommand",
    "CancelSyncRunUseCase",
    "GetSyncRunQuery",
    "GetSyncRunUseCase",
    "ListSyncRunsQuery",
    "ListSyncRunsUseCase",
    "SyncRunSummaryDTO",
    "TriggerSyncRunCommand",
    "TriggerSyncRunUseCase",
]
