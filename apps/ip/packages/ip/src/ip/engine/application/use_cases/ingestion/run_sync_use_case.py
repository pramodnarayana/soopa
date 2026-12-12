"""Use case for executing resilient, checkpointed Data Plane pull sync runs."""

from __future__ import annotations

import contextlib
import json
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import structlog
from security.ports.cipher_port import CipherPort
from seedwork.domain.exceptions import Result
from seedwork.domain.types import JsonDict, JsonValue
from seedwork.utils import generate_id

from ip.engine.application.use_cases.connections.token_manager_service import (
    GetValidCredentialsCommand,
    TokenManagerService,
)
from ip.engine.domain.connection.connection import Connection
from ip.engine.domain.constants import IpIdPrefix
from ip.engine.domain.exceptions import (
    ConnectionEntityNotFoundError,
    InvalidSyncRunStateError,
)
from ip.engine.domain.replication.enums import (
    CursorUpdatePolicy,
    IngestionMode,
    SyncErrorCode,
    SyncRunKind,
    SyncRunStatus,
)
from ip.engine.domain.replication.inbound_record import InboundRecord
from ip.engine.domain.replication.stream_sync_state import (
    StreamSyncState,
    is_cursor_advancing,
)
from ip.engine.domain.replication.sync_run import SyncRun
from ip.engine.ports.outbound.connector_port import RecordEnvelopeDTO, SourceConnectorPort
from ip.engine.ports.outbound.tiered_storage_port import TieredStoragePort
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)

logger = structlog.get_logger(__name__)


def calculate_lookback_cursor(
    cursor_value: str | None,
    lookback_seconds: int = 300,
) -> str | None:
    """Adjusts an ISO timestamp cursor backward by lookback_seconds to tolerate clock skew."""
    if not cursor_value:
        return None
    try:
        dt = datetime.fromisoformat(cursor_value.replace("Z", "+00:00"))
        adjusted = dt - timedelta(seconds=lookback_seconds)
        if dt.tzinfo is None:
            return adjusted.isoformat()
        return adjusted.astimezone(UTC).isoformat()
    except (ValueError, TypeError):
        return cursor_value


@dataclass(frozen=True)
class RunSyncCommand:
    """Command payload to execute a pull sync run for a connection stream."""

    tenant_id: str
    connection_id: str
    stream_name: str
    forced_kind: SyncRunKind | None = None
    lookback_seconds: int = 300
    max_pages: int = 500
    page_batch_size: int = 100
    trace_id: str | None = None
    correlation_id: str | None = None


@dataclass(frozen=True)
class RunSyncResultDTO:
    """Execution summary of a completed or failed pull sync run."""

    run_id: str
    tenant_id: str
    connection_id: str
    stream_name: str
    kind: str
    status: str
    pages_synced: int
    records_synced: int
    bytes_synced: int
    start_checkpoint: str | None = None
    end_checkpoint: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class RunSyncUseCase:
    """Worker coordinator running pull streams and persisting L1 payloads, SyncRun, and watermarks atomically in Data Plane."""

    def __init__(
        self,
        control_plane_uow: IpControlPlaneUnitOfWorkPort,
        tiered_storage: TieredStoragePort,
        cipher: CipherPort,
        connectors: Mapping[str, SourceConnectorPort],
        *,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
        token_manager: TokenManagerService | None = None,
    ) -> None:
        self._control_plane_uow = control_plane_uow
        self._data_plane_uow_provider = data_plane_uow_provider
        self._tiered_storage = tiered_storage
        self._cipher = cipher
        self._connectors = connectors
        self._token_manager = token_manager or TokenManagerService(
            control_plane_uow=control_plane_uow,
            cipher=cipher,
        )

    @contextlib.asynccontextmanager
    async def _open_uow(
        self,
        tenant_id: str,
        shard_info: tuple[str, str] | None = None,
    ) -> AsyncIterator[IpDataPlaneUnitOfWorkPort]:
        if shard_info is None:
            raise RuntimeError("Resolved shard_info is required for RunSyncUseCase.")
        shard_id, shard_dsn = shard_info
        async with self._data_plane_uow_provider.get_data_plane_uow(
            tenant_id, shard_id, shard_dsn
        ) as uow:
            yield uow

    async def execute(self, command: RunSyncCommand) -> RunSyncResultDTO:
        trace_id = command.trace_id or generate_id(IpIdPrefix.TRACE.value)

        # Pre-resolve Data Plane shard info before touching Data Plane sync state
        shard_info_res = await self._data_plane_uow_provider.resolve_shard_info(command.tenant_id)
        if shard_info_res.is_err:
            shard_err = shard_info_res.unwrap_err()
            logger.error(
                "sync_run_shard_resolution_failed",
                tenant_id=command.tenant_id,
                error=shard_err.message,
                trace_id=trace_id,
            )
            return RunSyncResultDTO(
                run_id="",
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream_name,
                kind=(command.forced_kind or SyncRunKind.INITIAL).value,
                status=SyncRunStatus.FAILED.value,
                pages_synced=0,
                records_synced=0,
                bytes_synced=0,
                error_code=SyncErrorCode.TENANT_SHARD_NOT_FOUND.value,
                error_message=shard_err.message,
            )
        shard_info: tuple[str, str] | None = shard_info_res.unwrap()

        init_res = await self._init_sync_run(command, trace_id, shard_info=shard_info)
        if isinstance(init_res, RunSyncResultDTO):
            return init_res
        sync_run, start_cursor, kind, generation_id = init_res

        try:
            conn_ctx = await self._resolve_connection_context(command)
            if conn_ctx is None:
                return await self._fail_run(
                    sync_run,
                    SyncErrorCode.CONNECTION_NOT_FOUND.value,
                    "Connection or connector could not be resolved",
                    shard_info=shard_info,
                )
            connection, connector, credentials = conn_ctx

            read_cursor = (
                calculate_lookback_cursor(start_cursor, command.lookback_seconds)
                if kind == SyncRunKind.INCREMENTAL
                else start_cursor
            )
            ingestion_mode = self._resolve_ingestion_mode(kind)

            pull_res = await self._execute_stream_pull(
                command=command,
                sync_run=sync_run,
                connection=connection,
                connector=connector,
                credentials=credentials,
                read_cursor=read_cursor,
                ingestion_mode=ingestion_mode,
                generation_id=generation_id,
                trace_id=sync_run.trace_id,
                shard_info=shard_info,
            )
            if pull_res.is_err:
                state_err = pull_res.unwrap_err()
                if sync_run.status == SyncRunStatus.RUNNING:
                    return await self._fail_run(
                        sync_run,
                        state_err.code.value,
                        state_err.message,
                        shard_info=shard_info,
                    )
                return RunSyncResultDTO(
                    run_id=sync_run.id,
                    tenant_id=sync_run.tenant_id,
                    connection_id=sync_run.connection_id,
                    stream_name=sync_run.stream,
                    kind=sync_run.kind.value,
                    status=sync_run.status.value,
                    pages_synced=sync_run.pages_count,
                    records_synced=sync_run.records_count,
                    bytes_synced=sync_run.bytes_count,
                    start_checkpoint=sync_run.start_checkpoint,
                    end_checkpoint=sync_run.end_checkpoint,
                    error_code=state_err.code.value,
                    error_message=state_err.message,
                )
            capped = pull_res.unwrap()
        except Exception as exc:
            logger.exception(
                "sync_run_execution_exception",
                run_id=sync_run.id,
                stream=command.stream_name,
                error=str(exc),
            )
            return await self._fail_run(
                sync_run,
                SyncErrorCode.STREAM_READ_ERROR.value,
                str(exc),
                shard_info=shard_info,
            )

        if connector.last_error is not None:
            err = connector.last_error
            logger.error(
                "sync_run_connector_stream_error",
                run_id=sync_run.id,
                stream=command.stream_name,
                error_code=err.code.value,
                error=err.message,
                trace_id=sync_run.trace_id,
            )
            return await self._fail_run(
                sync_run,
                err.code.value,
                err.message,
                shard_info=shard_info,
            )

        if capped and sync_run.kind == SyncRunKind.FULL_REFRESH:
            logger.error(
                "sync_run_full_refresh_capped_incomplete",
                run_id=sync_run.id,
                stream=command.stream_name,
                max_pages=command.max_pages,
                trace_id=sync_run.trace_id,
            )
            return await self._fail_run(
                sync_run,
                SyncErrorCode.MAX_PAGES_REACHED.value,
                f"FULL_REFRESH reached maximum page limit of {command.max_pages} pages before stream completion.",
                shard_info=shard_info,
            )

        return await self._complete_run(
            sync_run,
            start_cursor,
            sync_run.trace_id,
            shard_info=shard_info,
        )

    @staticmethod
    async def _fail_missing_entity_pending_run(
        dp_uow: IpDataPlaneUnitOfWorkPort,
        *,
        command: RunSyncCommand,
        active_run: SyncRun,
        sync_state: StreamSyncState | None,
    ) -> RunSyncResultDTO:
        missing_err = ConnectionEntityNotFoundError.for_stream(
            command.connection_id, command.stream_name
        )
        active_run.fail(
            error_code=missing_err.code.value,
            error_message=missing_err.message,
        )
        await dp_uow.sync_runs.save(active_run)
        if sync_state is not None:
            sync_state.record_failure(
                error_code=missing_err.code.value,
                error_message=missing_err.message,
            )
            await dp_uow.stream_sync_states.save(sync_state)
        await dp_uow.commit()
        return RunSyncResultDTO(
            run_id=active_run.id,
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            stream_name=command.stream_name,
            kind=active_run.kind.value,
            status=SyncRunStatus.FAILED.value,
            pages_synced=0,
            records_synced=0,
            bytes_synced=0,
            start_checkpoint=active_run.start_checkpoint,
            end_checkpoint=active_run.end_checkpoint,
            error_code=missing_err.code.value,
            error_message=missing_err.message,
        )

    async def _init_sync_run(
        self,
        command: RunSyncCommand,
        trace_id: str,
        *,
        shard_info: tuple[str, str] | None,
    ) -> tuple[SyncRun, str | None, SyncRunKind, int] | RunSyncResultDTO:
        # 1. Read immutable entity configuration from Control Plane (read-only)
        async with self._control_plane_uow:
            entity = await self._control_plane_uow.entities.get_by_stream(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream_name,
            )

        # 2. Initialize or claim the SyncRun strictly inside Tenant Data Plane
        async with self._open_uow(command.tenant_id, shard_info=shard_info) as dp_uow:
            await dp_uow.acquire_advisory_xact_lock(
                f"sync_run:{command.tenant_id}:{command.connection_id}:{command.stream_name}"
            )
            active_run = await dp_uow.sync_runs.get_active_run_for_update(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream=command.stream_name,
            )
            sync_state = await dp_uow.stream_sync_states.get_by_stream(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream_name,
            )
            current_cursor = sync_state.cursor_value if sync_state is not None else None

            if active_run is not None:
                if (
                    active_run.status == SyncRunStatus.PENDING
                    and command.trace_id is not None
                    and active_run.trace_id == command.trace_id
                ):
                    if entity is None:
                        return await self._fail_missing_entity_pending_run(
                            dp_uow,
                            command=command,
                            active_run=active_run,
                            sync_state=sync_state,
                        )

                    pending_plan_res = entity.plan_sync_execution(
                        latest_generation_id=active_run.generation_id,
                        current_cursor_value=current_cursor,
                        forced_kind=active_run.kind,
                    )
                    if pending_plan_res.is_err:
                        pending_err = pending_plan_res.unwrap_err()
                        active_run.fail(
                            error_code=pending_err.code.value,
                            error_message=pending_err.message,
                        )
                        await dp_uow.sync_runs.save(active_run)
                        failure_state = sync_state or StreamSyncState.create(
                            tenant_id=command.tenant_id,
                            connection_id=command.connection_id,
                            stream_name=command.stream_name,
                        )
                        failure_state.record_failure(
                            error_code=pending_err.code.value,
                            error_message=pending_err.message,
                        )
                        await dp_uow.stream_sync_states.save(failure_state)
                        await dp_uow.commit()
                        return RunSyncResultDTO(
                            run_id=active_run.id,
                            tenant_id=command.tenant_id,
                            connection_id=command.connection_id,
                            stream_name=command.stream_name,
                            kind=active_run.kind.value,
                            status=SyncRunStatus.FAILED.value,
                            pages_synced=0,
                            records_synced=0,
                            bytes_synced=0,
                            start_checkpoint=active_run.start_checkpoint,
                            end_checkpoint=active_run.end_checkpoint,
                            error_code=pending_err.code.value,
                            error_message=pending_err.message,
                        )

                    start_res = active_run.start()
                    if start_res.is_err:
                        err = start_res.unwrap_err()
                        return RunSyncResultDTO(
                            run_id=active_run.id,
                            tenant_id=command.tenant_id,
                            connection_id=command.connection_id,
                            stream_name=command.stream_name,
                            kind=active_run.kind.value,
                            status=SyncRunStatus.FAILED.value,
                            pages_synced=0,
                            records_synced=0,
                            bytes_synced=0,
                            start_checkpoint=active_run.start_checkpoint,
                            end_checkpoint=active_run.end_checkpoint,
                            error_code=err.code.value,
                            error_message=err.message,
                        )
                    await dp_uow.sync_runs.save(active_run)
                    await dp_uow.commit()
                    return (
                        active_run,
                        active_run.start_checkpoint,
                        active_run.kind,
                        active_run.generation_id,
                    )
                logger.info(
                    "active_sync_run_already_exists",
                    existing_run_id=active_run.id,
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream=command.stream_name,
                    status=active_run.status.value,
                    trace_id=trace_id,
                )
                return RunSyncResultDTO(
                    run_id=active_run.id,
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream_name=command.stream_name,
                    kind=active_run.kind.value,
                    status=SyncRunStatus.SKIPPED_ALREADY_ACTIVE.value,
                    pages_synced=0,
                    records_synced=0,
                    bytes_synced=0,
                    start_checkpoint=active_run.start_checkpoint,
                    end_checkpoint=active_run.end_checkpoint,
                    error_code=SyncErrorCode.ACTIVE_SYNC_RUN_EXISTS.value,
                    error_message=(
                        f"Active sync run '{active_run.id}' is already in state '{active_run.status.value}' "
                        f"for connection '{command.connection_id}' stream '{command.stream_name}'."
                    ),
                )

            if entity is None:
                missing_err = ConnectionEntityNotFoundError.for_stream(
                    command.connection_id, command.stream_name
                )
                logger.error(
                    "sync_run_entity_not_subscribed",
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream=command.stream_name,
                    error_code=missing_err.code.value,
                    trace_id=trace_id,
                )
                return RunSyncResultDTO(
                    run_id="",
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream_name=command.stream_name,
                    kind=(command.forced_kind or SyncRunKind.INITIAL).value,
                    status=SyncRunStatus.FAILED.value,
                    pages_synced=0,
                    records_synced=0,
                    bytes_synced=0,
                    error_code=missing_err.code.value,
                    error_message=missing_err.message,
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
                current_cursor_value=current_cursor,
                forced_kind=command.forced_kind,
            )
            if plan_res.is_err or plan_res.value is None:
                plan_err = plan_res.unwrap_err()
                logger.error(
                    "sync_run_entity_policy_rejected",
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream=command.stream_name,
                    error_code=plan_err.code.value,
                    trace_id=trace_id,
                )
                return RunSyncResultDTO(
                    run_id="",
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream_name=command.stream_name,
                    kind=(command.forced_kind or SyncRunKind.INITIAL).value,
                    status=SyncRunStatus.FAILED.value,
                    pages_synced=0,
                    records_synced=0,
                    bytes_synced=0,
                    error_code=plan_err.code.value,
                    error_message=plan_err.message,
                )

            plan = plan_res.value
            kind = plan.kind
            generation_id = plan.generation_id
            start_cursor = plan.start_checkpoint

            sync_run = SyncRun.create(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream=command.stream_name,
                kind=kind,
                generation_id=generation_id,
                start_checkpoint=start_cursor,
                trace_id=trace_id,
                correlation_id=command.correlation_id,
            )
            start_res = sync_run.start()
            if start_res.is_err:
                err = start_res.unwrap_err()
                return RunSyncResultDTO(
                    run_id=sync_run.id,
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream_name=command.stream_name,
                    kind=sync_run.kind.value,
                    status=SyncRunStatus.FAILED.value,
                    pages_synced=0,
                    records_synced=0,
                    bytes_synced=0,
                    start_checkpoint=sync_run.start_checkpoint,
                    end_checkpoint=sync_run.end_checkpoint,
                    error_code=err.code.value,
                    error_message=err.message,
                )
            await dp_uow.sync_runs.save(sync_run)
            await dp_uow.commit()

        return sync_run, start_cursor, kind, generation_id

    async def _resolve_connection_context(
        self, command: RunSyncCommand
    ) -> tuple[Connection, SourceConnectorPort, JsonDict] | None:
        creds_res = await self._token_manager.get_valid_credentials(
            GetValidCredentialsCommand(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
            )
        )
        if creds_res.is_err or creds_res.value is None:
            return None
        resolved = creds_res.value
        connector = self._connectors.get(resolved.app_id)
        if not connector or resolved.connection is None:
            return None
        return resolved.connection, connector, resolved.credentials

    async def _execute_stream_pull(
        self,
        *,
        command: RunSyncCommand,
        sync_run: SyncRun,
        connection: Connection,
        connector: SourceConnectorPort,
        credentials: JsonDict,
        read_cursor: str | None,
        ingestion_mode: IngestionMode,
        generation_id: int,
        trace_id: str,
        shard_info: tuple[str, str] | None = None,
    ) -> Result[bool, InvalidSyncRunStateError]:
        current_page: list[RecordEnvelopeDTO] = []
        page_index = 0
        latest_page_cursor: str | None = None
        capped = False

        async for record_envelope in connector.read_stream(
            stream_name=command.stream_name,
            public_config=connection.resolved_public_config,
            credentials=credentials,
            cursor=read_cursor,
            limit=command.page_batch_size,
            tenant_id=connection.tenant_id,
            connection_id=connection.id,
        ):
            if page_index >= command.max_pages:
                logger.info(
                    "sync_run_page_cap_reached",
                    run_id=sync_run.id,
                    max_pages=command.max_pages,
                    stream=command.stream_name,
                )
                capped = True
                break

            current_page.append(record_envelope)
            if record_envelope.cursor_value and is_cursor_advancing(
                latest_page_cursor, record_envelope.cursor_value
            ):
                latest_page_cursor = record_envelope.cursor_value

            if len(current_page) >= command.page_batch_size:
                page_index += 1
                persist_res = await self._persist_page(
                    page=current_page,
                    sync_run=sync_run,
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    app_id=connection.app_id,
                    stream_name=command.stream_name,
                    ingestion_mode=ingestion_mode,
                    generation_id=generation_id,
                    next_cursor=latest_page_cursor,
                    trace_id=trace_id,
                    shard_info=shard_info,
                )
                if persist_res.is_err:
                    return Result.fail(persist_res.unwrap_err())
                current_page = []
                latest_page_cursor = None

        if current_page:
            persist_res = await self._persist_page(
                page=current_page,
                sync_run=sync_run,
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                app_id=connection.app_id,
                stream_name=command.stream_name,
                ingestion_mode=ingestion_mode,
                generation_id=generation_id,
                next_cursor=latest_page_cursor,
                trace_id=trace_id,
                shard_info=shard_info,
            )
            if persist_res.is_err:
                return Result.fail(persist_res.unwrap_err())

        return Result.ok(capped)

    async def _complete_run(
        self,
        sync_run: SyncRun,
        start_cursor: str | None,
        trace_id: str,
        *,
        shard_info: tuple[str, str] | None = None,
    ) -> RunSyncResultDTO:
        end_checkpoint = sync_run.end_checkpoint or start_cursor
        succeed_res = sync_run.succeed(end_checkpoint=end_checkpoint)
        if succeed_res.is_err:
            err = succeed_res.unwrap_err()
            return RunSyncResultDTO(
                run_id=sync_run.id,
                tenant_id=sync_run.tenant_id,
                connection_id=sync_run.connection_id,
                stream_name=sync_run.stream,
                kind=sync_run.kind.value,
                status=sync_run.status.value,
                pages_synced=sync_run.pages_count,
                records_synced=sync_run.records_count,
                bytes_synced=sync_run.bytes_count,
                start_checkpoint=sync_run.start_checkpoint,
                end_checkpoint=sync_run.end_checkpoint,
                error_code=err.code.value,
                error_message=err.message,
            )

        async with self._open_uow(sync_run.tenant_id, shard_info=shard_info) as dp_uow:
            await dp_uow.acquire_advisory_xact_lock(
                f"sync_run:{sync_run.tenant_id}:{sync_run.connection_id}:{sync_run.stream}"
            )
            persisted = await dp_uow.sync_runs.get_by_id(sync_run.id, sync_run.tenant_id)
            if persisted is not None and persisted.status != SyncRunStatus.RUNNING:
                logger.info(
                    "sync_run_complete_aborted_fenced",
                    run_id=sync_run.id,
                    persisted_status=persisted.status.value,
                    trace_id=trace_id,
                )
                return RunSyncResultDTO(
                    run_id=persisted.id,
                    tenant_id=persisted.tenant_id,
                    connection_id=persisted.connection_id,
                    stream_name=persisted.stream,
                    kind=persisted.kind.value,
                    status=persisted.status.value,
                    pages_synced=persisted.pages_count,
                    records_synced=persisted.records_count,
                    bytes_synced=persisted.bytes_count,
                    start_checkpoint=persisted.start_checkpoint,
                    end_checkpoint=persisted.end_checkpoint,
                    error_code=persisted.error_code,
                    error_message=persisted.error_message,
                )

            await dp_uow.sync_runs.save(sync_run)
            sync_state = await dp_uow.stream_sync_states.get_by_stream(
                tenant_id=sync_run.tenant_id,
                connection_id=sync_run.connection_id,
                stream_name=sync_run.stream,
            )
            if sync_state is None:
                sync_state = StreamSyncState.create(
                    tenant_id=sync_run.tenant_id,
                    connection_id=sync_run.connection_id,
                    stream_name=sync_run.stream,
                )
            sync_state.record_success(
                generation_id=sync_run.generation_id,
                end_checkpoint=end_checkpoint,
                records_synced_count=(
                    sync_run.records_count if sync_run.kind == SyncRunKind.FULL_REFRESH else None
                ),
                cursor_policy=(
                    CursorUpdatePolicy.OVERWRITE
                    if sync_run.kind == SyncRunKind.FULL_REFRESH
                    else CursorUpdatePolicy.MONOTONIC
                ),
            )
            await dp_uow.stream_sync_states.save(sync_state)
            await dp_uow.commit()

        logger.info(
            "sync_run_completed",
            run_id=sync_run.id,
            stream=sync_run.stream,
            kind=sync_run.kind.value,
            pages=sync_run.pages_count,
            records=sync_run.records_count,
            bytes=sync_run.bytes_count,
            trace_id=trace_id,
        )

        return RunSyncResultDTO(
            run_id=sync_run.id,
            tenant_id=sync_run.tenant_id,
            connection_id=sync_run.connection_id,
            stream_name=sync_run.stream,
            kind=sync_run.kind.value,
            status=sync_run.status.value,
            pages_synced=sync_run.pages_count,
            records_synced=sync_run.records_count,
            bytes_synced=sync_run.bytes_count,
            start_checkpoint=sync_run.start_checkpoint,
            end_checkpoint=sync_run.end_checkpoint,
        )

    async def _persist_page(
        self,
        *,
        page: list[RecordEnvelopeDTO],
        sync_run: SyncRun,
        tenant_id: str,
        connection_id: str,
        app_id: str,
        stream_name: str,
        ingestion_mode: IngestionMode,
        generation_id: int,
        next_cursor: str | None,
        trace_id: str,
        shard_info: tuple[str, str] | None = None,
    ) -> Result[None, InvalidSyncRunStateError]:
        """Atomically commits L1 InboundRecord, SyncRun progress, and StreamSyncState watermark in ONE Data Plane transaction."""
        page_payload: list[JsonValue] = [envelope.data for envelope in page]
        page_bytes = json.dumps(page_payload, separators=(",", ":"), sort_keys=True).encode("utf-8")

        if sync_run.status != SyncRunStatus.RUNNING:
            err = InvalidSyncRunStateError(
                message=(
                    f"SyncRun '{sync_run.id}' cannot persist page in status "
                    f"'{sync_run.status.value}'."
                ),
                run_id=sync_run.id,
                current_status=sync_run.status.value,
                attempted_action="persist_page",
            )
            logger.error(
                "sync_run_record_page_invalid_state",
                run_id=sync_run.id,
                status=sync_run.status.value,
                reason=err.message,
            )
            return Result.fail(err)

        # 1. Store raw payload in Data Plane (Tiered Storage)
        storage_result = await self._tiered_storage.store(
            tenant_id=tenant_id,
            trace_id=trace_id,
            payload_bytes=page_bytes,
            parsed_payload=page_payload,
        )

        # 2. Create InboundRecord aggregate root (emits InboundRecordCreatedEvent into Data Plane outbox)
        inbound_record = InboundRecord.create(
            tenant_id=tenant_id,
            connection_id=connection_id,
            app_id=app_id,
            stream_name=stream_name,
            payload_bytes=page_bytes,
            is_inlined=storage_result.is_inlined,
            batch_record_count=len(page),
            request_body=storage_result.raw_payload,
            request_s3_key=storage_result.s3_key,
            response_status_code=200,
            trace_id=trace_id,
            correlation_id=sync_run.correlation_id,
            ingestion_mode=ingestion_mode,
            sync_run_id=sync_run.id,
            generation_id=generation_id,
        )

        # 3. Single atomic ACID commit in Tenant Data Plane (fenced against CANCELLED/reaped runs!)
        async with self._open_uow(tenant_id, shard_info=shard_info) as dp_uow:
            await dp_uow.acquire_advisory_xact_lock(
                f"sync_run:{tenant_id}:{connection_id}:{stream_name}"
            )
            persisted = await dp_uow.sync_runs.get_by_id(sync_run.id, tenant_id)
            if persisted is not None and persisted.status != SyncRunStatus.RUNNING:
                sync_run.status = persisted.status
                logger.info(
                    "sync_run_page_aborted_fenced",
                    run_id=sync_run.id,
                    persisted_status=persisted.status.value,
                    trace_id=trace_id,
                )
                return Result.fail(
                    InvalidSyncRunStateError(
                        message=(
                            f"SyncRun '{sync_run.id}' cannot persist page in status "
                            f"'{persisted.status.value}'."
                        ),
                        run_id=sync_run.id,
                        current_status=persisted.status.value,
                        attempted_action="persist_page",
                    )
                )

            page_res = sync_run.record_page(
                records_in_page=len(page),
                bytes_size=len(page_bytes),
                next_checkpoint=next_cursor,
            )
            if page_res.is_err:
                return Result.fail(page_res.unwrap_err())

            await dp_uow.inbound_records.save(inbound_record)
            if sync_run.kind != SyncRunKind.FULL_REFRESH:
                sync_state = await dp_uow.stream_sync_states.get_by_stream(
                    tenant_id=tenant_id,
                    connection_id=connection_id,
                    stream_name=stream_name,
                )
                if sync_state is None:
                    sync_state = StreamSyncState.create(
                        tenant_id=tenant_id,
                        connection_id=connection_id,
                        stream_name=stream_name,
                    )
                sync_state.advance_checkpoint(
                    new_cursor_value=next_cursor,
                    records_in_batch=len(page),
                    generation_id=generation_id,
                    cursor_policy=CursorUpdatePolicy.MONOTONIC,
                )
                await dp_uow.stream_sync_states.save(sync_state)
            await dp_uow.sync_runs.save(sync_run)
            await dp_uow.commit()

        return Result.ok(None)

    async def _fail_run(
        self,
        sync_run: SyncRun,
        error_code: str,
        error_message: str,
        *,
        shard_info: tuple[str, str] | None = None,
    ) -> RunSyncResultDTO:
        fail_res = sync_run.fail(error_code=error_code, error_message=error_message)
        if fail_res.is_err:
            err = fail_res.unwrap_err()
            logger.error(
                "sync_run_fail_invalid_state",
                run_id=sync_run.id,
                status=sync_run.status.value,
                reason=err.message,
            )
            return RunSyncResultDTO(
                run_id=sync_run.id,
                tenant_id=sync_run.tenant_id,
                connection_id=sync_run.connection_id,
                stream_name=sync_run.stream,
                kind=sync_run.kind.value,
                status=sync_run.status.value,
                pages_synced=sync_run.pages_count,
                records_synced=sync_run.records_count,
                bytes_synced=sync_run.bytes_count,
                start_checkpoint=sync_run.start_checkpoint,
                end_checkpoint=sync_run.end_checkpoint,
                error_code=err.code.value,
                error_message=err.message,
            )

        async with self._open_uow(sync_run.tenant_id, shard_info=shard_info) as dp_uow:
            await dp_uow.acquire_advisory_xact_lock(
                f"sync_run:{sync_run.tenant_id}:{sync_run.connection_id}:{sync_run.stream}"
            )
            persisted = await dp_uow.sync_runs.get_by_id(sync_run.id, sync_run.tenant_id)
            if persisted is not None and persisted.status not in (
                SyncRunStatus.PENDING,
                SyncRunStatus.RUNNING,
            ):
                logger.info(
                    "sync_run_fail_aborted_fenced",
                    run_id=sync_run.id,
                    persisted_status=persisted.status.value,
                )
                return RunSyncResultDTO(
                    run_id=persisted.id,
                    tenant_id=persisted.tenant_id,
                    connection_id=persisted.connection_id,
                    stream_name=persisted.stream,
                    kind=persisted.kind.value,
                    status=persisted.status.value,
                    pages_synced=persisted.pages_count,
                    records_synced=persisted.records_count,
                    bytes_synced=persisted.bytes_count,
                    start_checkpoint=persisted.start_checkpoint,
                    end_checkpoint=persisted.end_checkpoint,
                    error_code=persisted.error_code,
                    error_message=persisted.error_message,
                )

            await dp_uow.sync_runs.save(sync_run)
            sync_state = await dp_uow.stream_sync_states.get_by_stream(
                tenant_id=sync_run.tenant_id,
                connection_id=sync_run.connection_id,
                stream_name=sync_run.stream,
            )
            if sync_state is None:
                sync_state = StreamSyncState.create(
                    tenant_id=sync_run.tenant_id,
                    connection_id=sync_run.connection_id,
                    stream_name=sync_run.stream,
                )
            sync_state.record_failure(
                error_code=error_code,
                error_message=error_message,
            )
            await dp_uow.stream_sync_states.save(sync_state)
            await dp_uow.commit()

        return RunSyncResultDTO(
            run_id=sync_run.id,
            tenant_id=sync_run.tenant_id,
            connection_id=sync_run.connection_id,
            stream_name=sync_run.stream,
            kind=sync_run.kind.value,
            status=sync_run.status.value,
            pages_synced=sync_run.pages_count,
            records_synced=sync_run.records_count,
            bytes_synced=sync_run.bytes_count,
            start_checkpoint=sync_run.start_checkpoint,
            end_checkpoint=sync_run.end_checkpoint,
            error_code=error_code,
            error_message=error_message,
        )

    @staticmethod
    def _resolve_ingestion_mode(kind: SyncRunKind) -> IngestionMode:
        mapping = {
            SyncRunKind.INITIAL: IngestionMode.PULL_INITIAL,
            SyncRunKind.INCREMENTAL: IngestionMode.PULL_INCREMENTAL,
            SyncRunKind.FULL_REFRESH: IngestionMode.PULL_FULL_REFRESH,
            SyncRunKind.RECONCILIATION: IngestionMode.PULL_RECONCILIATION,
        }
        return mapping.get(kind, IngestionMode.PULL_INCREMENTAL)
