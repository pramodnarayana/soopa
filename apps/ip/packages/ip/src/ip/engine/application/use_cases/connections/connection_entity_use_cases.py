"""Control Plane use cases for managing subscribed ConnectionEntity aggregates and checkpoints."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import structlog
from structlog.typing import FilteringBoundLogger

from ip.engine.domain.connection.stream_schema import StreamField
from ip.engine.domain.exceptions import (
    ActiveSyncRunAlreadyExistsError,
    ConnectionEntityNotFoundError,
    ConnectionNotFoundError,
    IpError,
    IpErrorCode,
    Result,
)
from ip.engine.domain.replication.connection_entity import ConnectionEntity
from ip.engine.domain.replication.enums import EntitySyncFrom, EntitySyncSchedule, SyncMode
from ip.engine.domain.replication.stream_sync_state import StreamSyncState
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ConnectionEntityFieldDTO:
    """Pure boundary DTO representing a field on a subscribed connection entity."""

    name: str
    data_type: str
    nullable: bool = True
    description: str | None = None


@dataclass(frozen=True)
class ConnectionEntitySummaryDTO:
    """Pure boundary DTO representing a subscribed ConnectionEntity aggregate."""

    entity_id: str
    tenant_id: str
    connection_id: str
    stream_name: str
    canonical_entity_type: str | None
    sync_mode: SyncMode
    schedule: EntitySyncSchedule
    sync_from: EntitySyncFrom
    sync_from_at: datetime | None
    is_enabled: bool
    primary_key: tuple[str, ...]
    fields: tuple[ConnectionEntityFieldDTO, ...]
    cursor_field: str | None
    cursor_value: str | None
    records_synced_count: int
    last_synced_at: datetime | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class ListConnectionEntitiesQuery:
    """Query to list all subscribed entities for a connection."""

    tenant_id: str
    connection_id: str


@dataclass(frozen=True)
class AddConnectionEntityCommand:
    """Command to subscribe an entity stream on a connection."""

    tenant_id: str
    connection_id: str
    stream_name: str
    sync_mode: SyncMode = SyncMode.INCREMENTAL
    schedule: EntitySyncSchedule = EntitySyncSchedule.MANUAL
    sync_from: EntitySyncFrom = EntitySyncFrom.ALL
    sync_from_at: datetime | None = None
    is_enabled: bool = True
    canonical_entity_type: str | None = None
    primary_key: tuple[str, ...] = ()
    fields: tuple[ConnectionEntityFieldDTO, ...] = ()
    cursor_field: str | None = None


@dataclass(frozen=True)
class UpdateConnectionEntityCommand:
    """Command to update sync policy configuration on a subscribed connection entity."""

    tenant_id: str
    connection_id: str
    stream_name: str
    sync_mode: SyncMode | None = None
    schedule: EntitySyncSchedule | None = None
    sync_from: EntitySyncFrom | None = None
    sync_from_at: datetime | None = None
    is_enabled: bool | None = None
    canonical_entity_type: str | None = None


@dataclass(frozen=True)
class RemoveConnectionEntityCommand:
    """Command to unsubscribe and remove an entity from a connection."""

    tenant_id: str
    connection_id: str
    stream_name: str


@dataclass(frozen=True)
class ResetConnectionEntityCheckpointCommand:
    """Command to reset a subscribed entity's sync cursor and counters without unsubscribing."""

    tenant_id: str
    connection_id: str
    stream_name: str


def _to_entity_dto(
    entity: ConnectionEntity,
    sync_state: StreamSyncState | None = None,
) -> ConnectionEntitySummaryDTO:
    return ConnectionEntitySummaryDTO(
        entity_id=entity.id,
        tenant_id=entity.tenant_id,
        connection_id=entity.connection_id,
        stream_name=entity.stream_name,
        canonical_entity_type=entity.canonical_entity_type,
        sync_mode=entity.sync_mode,
        schedule=entity.schedule,
        sync_from=entity.sync_from,
        sync_from_at=entity.sync_from_at,
        is_enabled=entity.is_enabled,
        primary_key=entity.primary_key,
        fields=tuple(
            ConnectionEntityFieldDTO(
                name=f.name,
                data_type=f.data_type,
                nullable=f.nullable,
                description=f.description,
            )
            for f in entity.fields
        ),
        cursor_field=entity.cursor_field,
        cursor_value=sync_state.cursor_value if sync_state is not None else None,
        records_synced_count=sync_state.records_synced_count if sync_state is not None else 0,
        last_synced_at=sync_state.last_synced_at if sync_state is not None else None,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
    )


class ListConnectionEntitiesUseCase:
    """Lists all subscribed entities configured on a connection, hydrated with Data Plane watermarks."""

    def __init__(
        self,
        *,
        control_plane_uow: IpControlPlaneUnitOfWorkPort,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._cp_uow = control_plane_uow
        self._dp_uow_provider = data_plane_uow_provider

    async def execute(
        self, query: ListConnectionEntitiesQuery
    ) -> Result[tuple[ConnectionEntitySummaryDTO, ...], IpError]:
        bound = logger.bind(tenant_id=query.tenant_id, connection_id=query.connection_id)
        bound.info("list_connection_entities.received")
        async with self._cp_uow:
            conn = await self._cp_uow.connections.get_by_id(query.connection_id)
            if conn is None or conn.tenant_id != query.tenant_id:
                bound.error("list_connection_entities.connection_not_found")
                return Result.err(ConnectionNotFoundError.for_id(query.connection_id))

            entities = await self._cp_uow.entities.list_by_connection(
                tenant_id=query.tenant_id,
                connection_id=query.connection_id,
            )

        states_by_stream: dict[str, StreamSyncState] = {}
        if entities:
            shard_res = await self._dp_uow_provider.resolve_shard_info(query.tenant_id)
            if shard_res.is_err:
                err = shard_res.unwrap_err()
                bound.error(
                    "list_connection_entities.shard_resolution_failed",
                    error_code=err.code.value,
                )
                return Result.err(err)
            shard_id, shard_dsn = shard_res.unwrap()
            async with self._dp_uow_provider.get_data_plane_uow(
                query.tenant_id, shard_id, shard_dsn
            ) as dp_uow:
                dp_states = await dp_uow.stream_sync_states.list_by_connection(
                    tenant_id=query.tenant_id,
                    connection_id=query.connection_id,
                )
                states_by_stream = {st.stream_name: st for st in dp_states}

        dtos = tuple(_to_entity_dto(e, states_by_stream.get(e.stream_name)) for e in entities)
        bound.info("list_connection_entities.completed", count=len(dtos))
        return Result.ok(dtos)


async def _load_single_stream_sync_state(
    dp_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    *,
    tenant_id: str,
    connection_id: str,
    stream_name: str,
) -> StreamSyncState | None:
    """Best-effort Data Plane watermark lookup used to hydrate entity mutation responses."""
    shard_res = await dp_uow_provider.resolve_shard_info(tenant_id)
    if shard_res.is_err:
        logger.error(
            "connection_entity_sync_state_hydration_shard_failed",
            tenant_id=tenant_id,
            connection_id=connection_id,
            stream=stream_name,
            error_code=shard_res.unwrap_err().code.value,
        )
        return None
    shard_id, shard_dsn = shard_res.unwrap()
    async with dp_uow_provider.get_data_plane_uow(tenant_id, shard_id, shard_dsn) as dp_uow:
        return await dp_uow.stream_sync_states.get_by_stream(
            tenant_id=tenant_id,
            connection_id=connection_id,
            stream_name=stream_name,
        )


class AddConnectionEntityUseCase:
    """Subscribes an entity stream on a connection (idempotent schema refresh if already subscribed)."""

    def __init__(
        self,
        *,
        control_plane_uow: IpControlPlaneUnitOfWorkPort,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._cp_uow = control_plane_uow
        self._dp_uow_provider = data_plane_uow_provider

    async def execute(
        self, command: AddConnectionEntityCommand
    ) -> Result[ConnectionEntitySummaryDTO, IpError]:
        bound = logger.bind(
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            stream=command.stream_name,
        )
        bound.info("add_connection_entity.received")
        async with self._cp_uow:
            conn = await self._cp_uow.connections.get_by_id(command.connection_id)
            if conn is None or conn.tenant_id != command.tenant_id:
                bound.error("add_connection_entity.connection_not_found")
                return Result.err(ConnectionNotFoundError.for_id(command.connection_id))

            domain_fields = tuple(
                StreamField(
                    name=f.name,
                    data_type=f.data_type,
                    nullable=f.nullable,
                    description=f.description,
                )
                for f in command.fields
            )

            existing = await self._cp_uow.entities.get_by_stream(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream_name.strip(),
            )
            if existing is not None:
                upd_res = existing.update_configuration(
                    sync_mode=command.sync_mode,
                    schedule=command.schedule,
                    sync_from=command.sync_from,
                    sync_from_at=command.sync_from_at,
                    is_enabled=command.is_enabled,
                    canonical_entity_type=command.canonical_entity_type,
                )
                if upd_res.is_err:
                    err = upd_res.unwrap_err()
                    bound.error("add_connection_entity.invalid_config", error_code=err.code.value)
                    return Result.err(err)
                existing.refresh_schema(
                    primary_key=command.primary_key if command.primary_key else None,
                    fields=domain_fields if domain_fields else None,
                    cursor_field=command.cursor_field,
                    sync_mode=command.sync_mode,
                    canonical_entity_type=command.canonical_entity_type,
                )
                entity = existing
            else:
                create_res = ConnectionEntity.try_create(
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream_name=command.stream_name,
                    sync_mode=command.sync_mode,
                    schedule=command.schedule,
                    sync_from=command.sync_from,
                    sync_from_at=command.sync_from_at,
                    is_enabled=command.is_enabled,
                    canonical_entity_type=command.canonical_entity_type,
                    primary_key=command.primary_key,
                    fields=domain_fields,
                    cursor_field=command.cursor_field,
                )
                if create_res.is_err or create_res.value is None:
                    err = create_res.unwrap_err()
                    bound.error("add_connection_entity.invalid_config", error_code=err.code.value)
                    return Result.err(err)
                entity = create_res.value

            await self._cp_uow.entities.save(entity)
            await self._cp_uow.commit()
        sync_state = await _load_single_stream_sync_state(
            self._dp_uow_provider,
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            stream_name=entity.stream_name,
        )
        bound.info("add_connection_entity.completed", entity_id=entity.id)
        return Result.ok(_to_entity_dto(entity, sync_state))


class UpdateConnectionEntityUseCase:
    """Updates sync configuration policy (schedule, sync_from, sync_mode, is_enabled) on a subscribed entity."""

    def __init__(
        self,
        *,
        control_plane_uow: IpControlPlaneUnitOfWorkPort,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._cp_uow = control_plane_uow
        self._dp_uow_provider = data_plane_uow_provider

    async def execute(
        self, command: UpdateConnectionEntityCommand
    ) -> Result[ConnectionEntitySummaryDTO, IpError]:
        bound = logger.bind(
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            stream=command.stream_name,
        )
        bound.info("update_connection_entity.received")
        async with self._cp_uow:
            conn = await self._cp_uow.connections.get_by_id(command.connection_id)
            if conn is None or conn.tenant_id != command.tenant_id:
                bound.error("update_connection_entity.connection_not_found")
                return Result.err(ConnectionNotFoundError.for_id(command.connection_id))

            entity = await self._cp_uow.entities.get_by_stream(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream_name,
            )
            if entity is None:
                bound.error("update_connection_entity.not_found")
                return Result.err(
                    ConnectionEntityNotFoundError.for_stream(
                        command.connection_id, command.stream_name
                    )
                )

            upd_res = entity.update_configuration(
                sync_mode=command.sync_mode,
                schedule=command.schedule,
                sync_from=command.sync_from,
                sync_from_at=command.sync_from_at,
                is_enabled=command.is_enabled,
                canonical_entity_type=command.canonical_entity_type,
            )
            if upd_res.is_err:
                err = upd_res.unwrap_err()
                bound.error("update_connection_entity.invalid_config", error_code=err.code.value)
                return Result.err(err)

            await self._cp_uow.entities.save(entity)
            await self._cp_uow.commit()
        sync_state = await _load_single_stream_sync_state(
            self._dp_uow_provider,
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            stream_name=entity.stream_name,
        )
        bound.info("update_connection_entity.completed", entity_id=entity.id)
        return Result.ok(_to_entity_dto(entity, sync_state))


class RemoveConnectionEntityUseCase:
    """Removes a subscribed entity from a connection when no active sync run is in progress."""

    def __init__(
        self,
        *,
        control_plane_uow: IpControlPlaneUnitOfWorkPort,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._cp_uow = control_plane_uow
        self._dp_uow_provider = data_plane_uow_provider

    async def execute(self, command: RemoveConnectionEntityCommand) -> Result[None, IpError]:
        bound = logger.bind(
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            stream=command.stream_name,
        )
        bound.info("remove_connection_entity.received")

        prep_res = await self._disable_entity_for_removal(command, bound)
        if prep_res.is_err:
            return Result.err(prep_res.unwrap_err())
        entity_id, was_enabled = prep_res.unwrap()

        shard_check_res = await self._verify_no_active_sync_run(
            command, was_enabled=was_enabled, bound=bound
        )
        if shard_check_res.is_err:
            return Result.err(shard_check_res.unwrap_err())
        resolved_shard = shard_check_res.unwrap()

        try:
            async with self._cp_uow:
                entity_to_delete = await self._cp_uow.entities.get_by_stream(
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream_name=command.stream_name,
                )
                if entity_to_delete is None:
                    return Result.ok(None)
                entity_to_delete.mark_unsubscribed()
                await self._cp_uow.entities.delete(entity_to_delete)
                await self._cp_uow.commit()
        except Exception:
            if was_enabled:
                await self._restore_entity_enabled(command)
            raise

        await self._cleanup_dp_watermark(command, resolved_shard, bound)

        bound.info("remove_connection_entity.completed", entity_id=entity_id)
        return Result.ok(None)

    async def _disable_entity_for_removal(
        self,
        command: RemoveConnectionEntityCommand,
        bound: FilteringBoundLogger,
    ) -> Result[tuple[str, bool], IpError]:
        async with self._cp_uow:
            conn = await self._cp_uow.connections.get_by_id(command.connection_id)
            if conn is None or conn.tenant_id != command.tenant_id:
                bound.error("remove_connection_entity.connection_not_found")
                return Result.err(ConnectionNotFoundError.for_id(command.connection_id))

            entity = await self._cp_uow.entities.get_by_stream(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream_name,
            )
            if entity is None:
                bound.error("remove_connection_entity.not_found")
                return Result.err(
                    ConnectionEntityNotFoundError.for_stream(
                        command.connection_id, command.stream_name
                    )
                )
            referencing_stitches = await self._cp_uow.stitches.list_by_source_connection_entity_id(
                tenant_id=command.tenant_id,
                connection_entity_id=entity.id,
            )
            active_stitch_ids = [s.id for s in referencing_stitches if s.is_active]
            if active_stitch_ids:
                bound.error(
                    "remove_connection_entity.in_use_by_active_stitches",
                    entity_id=entity.id,
                    referencing_stitch_ids=active_stitch_ids,
                )
                return Result.err(
                    IpError(
                        code=IpErrorCode.VALIDATION_FAILED,
                        message=(
                            f"Cannot remove entity '{command.stream_name}' because it is used as the "
                            f"source trigger by active stitch(es): {', '.join(active_stitch_ids)}."
                        ),
                        http_status=409,
                        details={
                            "entity_id": entity.id,
                            "referencing_stitch_ids": list(active_stitch_ids),
                        },
                    )
                )
            was_enabled = entity.is_enabled
            if was_enabled:
                # Fence out the scheduled poller before checking & clearing Data Plane state
                entity.update_configuration(is_enabled=False)
                await self._cp_uow.entities.save(entity)
                await self._cp_uow.commit()
            return Result.ok((entity.id, was_enabled))

    async def _verify_no_active_sync_run(
        self,
        command: RemoveConnectionEntityCommand,
        *,
        was_enabled: bool,
        bound: FilteringBoundLogger,
    ) -> Result[tuple[str, str], IpError]:
        try:
            shard_res = await self._dp_uow_provider.resolve_shard_info(command.tenant_id)
            if shard_res.is_err:
                if was_enabled:
                    await self._restore_entity_enabled(command)
                err = shard_res.unwrap_err()
                bound.error(
                    "remove_connection_entity.shard_resolution_failed",
                    error_code=err.code.value,
                )
                return Result.err(err)
            shard_id, shard_dsn = shard_res.unwrap()
            async with self._dp_uow_provider.get_data_plane_uow(
                command.tenant_id, shard_id, shard_dsn
            ) as dp_uow:
                await dp_uow.acquire_advisory_xact_lock(
                    f"sync_run:{command.tenant_id}:{command.connection_id}:{command.stream_name}"
                )
                active_run = await dp_uow.sync_runs.get_active_run(
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream=command.stream_name,
                )
                if active_run is not None:
                    if was_enabled:
                        await self._restore_entity_enabled(command)
                    bound.error(
                        "remove_connection_entity.active_run_exists",
                        existing_run_id=active_run.id,
                    )
                    return Result.err(
                        ActiveSyncRunAlreadyExistsError.for_stream(
                            command.connection_id, command.stream_name
                        )
                    )
            return Result.ok((shard_id, shard_dsn))
        except Exception:
            if was_enabled:
                await self._restore_entity_enabled(command)
            raise

    async def _cleanup_dp_watermark(
        self,
        command: RemoveConnectionEntityCommand,
        resolved_shard: tuple[str, str],
        bound: FilteringBoundLogger,
    ) -> None:
        shard_id, shard_dsn = resolved_shard
        try:
            async with self._dp_uow_provider.get_data_plane_uow(
                command.tenant_id, shard_id, shard_dsn
            ) as dp_uow:
                await dp_uow.acquire_advisory_xact_lock(
                    f"sync_run:{command.tenant_id}:{command.connection_id}:{command.stream_name}"
                )
                await dp_uow.stream_sync_states.delete_by_stream(
                    tenant_id=command.tenant_id,
                    connection_id=command.connection_id,
                    stream_name=command.stream_name,
                )
                await dp_uow.commit()
        except (OSError, RuntimeError):
            bound.exception("remove_connection_entity.dp_watermark_cleanup_failed")

    async def _restore_entity_enabled(self, command: RemoveConnectionEntityCommand) -> None:
        async with self._cp_uow:
            entity = await self._cp_uow.entities.get_by_stream(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream_name,
            )
            if entity is not None and not entity.is_enabled:
                entity.update_configuration(is_enabled=True)
                await self._cp_uow.entities.save(entity)
                await self._cp_uow.commit()


class ResetConnectionEntityCheckpointUseCase:
    """Resets a subscribed entity's Data Plane checkpoint cursor to force historical re-sync."""

    def __init__(
        self,
        *,
        control_plane_uow: IpControlPlaneUnitOfWorkPort,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
    ) -> None:
        self._cp_uow = control_plane_uow
        self._dp_uow_provider = data_plane_uow_provider

    async def execute(
        self, command: ResetConnectionEntityCheckpointCommand
    ) -> Result[ConnectionEntitySummaryDTO, IpError]:
        bound = logger.bind(
            tenant_id=command.tenant_id,
            connection_id=command.connection_id,
            stream=command.stream_name,
        )
        bound.info("reset_connection_entity_checkpoint.received")
        async with self._cp_uow:
            conn = await self._cp_uow.connections.get_by_id(command.connection_id)
            if conn is None or conn.tenant_id != command.tenant_id:
                bound.error("reset_connection_entity_checkpoint.connection_not_found")
                return Result.err(ConnectionNotFoundError.for_id(command.connection_id))

            entity = await self._cp_uow.entities.get_by_stream(
                tenant_id=command.tenant_id,
                connection_id=command.connection_id,
                stream_name=command.stream_name,
            )
            if entity is None:
                bound.error("reset_connection_entity_checkpoint.not_found")
                return Result.err(
                    ConnectionEntityNotFoundError.for_stream(
                        command.connection_id, command.stream_name
                    )
                )

        shard_res = await self._dp_uow_provider.resolve_shard_info(command.tenant_id)
        if shard_res.is_err:
            return Result.err(shard_res.unwrap_err())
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
                    "reset_connection_entity_checkpoint.active_run_exists",
                    existing_run_id=active_run.id,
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
            if sync_state is not None:
                sync_state.reset_checkpoint()
                await dp_uow.stream_sync_states.save(sync_state)
                await dp_uow.commit()

        bound.info("reset_connection_entity_checkpoint.completed", entity_id=entity.id)
        return Result.ok(_to_entity_dto(entity, sync_state))


__all__ = [
    "AddConnectionEntityCommand",
    "AddConnectionEntityUseCase",
    "ConnectionEntityFieldDTO",
    "ConnectionEntitySummaryDTO",
    "ListConnectionEntitiesQuery",
    "ListConnectionEntitiesUseCase",
    "RemoveConnectionEntityCommand",
    "RemoveConnectionEntityUseCase",
    "ResetConnectionEntityCheckpointCommand",
    "ResetConnectionEntityCheckpointUseCase",
    "UpdateConnectionEntityCommand",
    "UpdateConnectionEntityUseCase",
]
