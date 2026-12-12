"""Use case dispatching due scheduled pull sync runs and reaping stale active runs in Data Plane."""

from __future__ import annotations

import contextlib
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType

import structlog

from ip.engine.domain.replication.connection_entity import ConnectionEntity
from ip.engine.domain.replication.enums import SyncErrorCode, SyncRunStatus
from ip.engine.domain.replication.stream_sync_state import StreamSyncState
from ip.engine.domain.replication.sync_run import SyncRun
from ip.engine.ports.outbound.uow import (
    IpControlPlaneUnitOfWorkPort,
    IpDataPlaneUnitOfWorkProviderPort,
)

logger = structlog.get_logger(__name__)

MAX_FAILURE_BACKOFF_SECONDS = 3600
MAX_FAILURE_BACKOFF_EXPONENT = 6


@dataclass(frozen=True)
class DispatchDueScheduledSyncsCommand:
    """Command triggering one scheduled sync poll & stale-run watchdog sweep."""

    now: datetime | None = None
    pending_timeout_seconds: int = 300
    running_timeout_seconds: int = 900


@dataclass(frozen=True)
class DispatchDueScheduledSyncsResultDTO:
    """Summary metrics from a single scheduled sync poll sweep."""

    tenants_scanned: int = 0
    tenants_failed: int = 0
    dispatched_count: int = 0
    timed_out_count: int = 0
    skipped_active_count: int = 0
    skipped_not_due_count: int = 0


def _to_utc(dt: datetime) -> datetime:
    return dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _is_still_stale(
    run: SyncRun,
    *,
    pending_before: datetime,
    running_before: datetime,
) -> bool:
    """Re-evaluates staleness under the stream advisory lock to prevent TOCTOU overwrites."""
    if run.status == SyncRunStatus.PENDING:
        return _to_utc(run.created_at) < _to_utc(pending_before)
    if run.status == SyncRunStatus.RUNNING:
        return _to_utc(run.updated_at) < _to_utc(running_before)
    return False


def compute_effective_interval_seconds(
    base_interval_seconds: int,
    consecutive_failures: int,
) -> int:
    """Applies bounded exponential backoff after consecutive sync failures (never below base cadence)."""
    if consecutive_failures <= 0:
        return base_interval_seconds
    exponent = min(consecutive_failures, MAX_FAILURE_BACKOFF_EXPONENT)
    scaled = int(base_interval_seconds * (1 << exponent))
    effective_cap = max(MAX_FAILURE_BACKOFF_SECONDS, base_interval_seconds * 4)
    return min(effective_cap, scaled)


def is_entity_sync_due(
    *,
    entity: ConnectionEntity,
    sync_state: StreamSyncState | None,
    now: datetime,
) -> bool:
    """Pure domain schedule check deciding whether an enabled scheduled entity is due to run."""
    base_interval = entity.schedule.interval_seconds()
    if not entity.is_enabled or base_interval is None:
        return False

    if sync_state is None:
        return True

    effective_interval = compute_effective_interval_seconds(
        base_interval,
        sync_state.consecutive_failures,
    )

    anchor: datetime
    if sync_state.consecutive_failures > 0:
        anchor = sync_state.updated_at
    else:
        if sync_state.last_synced_at is None:
            return True
        anchor = sync_state.last_synced_at

    utc_now = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
    utc_anchor = anchor.astimezone(UTC) if anchor.tzinfo is not None else anchor.replace(tzinfo=UTC)
    return (utc_now - utc_anchor).total_seconds() >= effective_interval


ControlPlaneUoWScopeFactory = Callable[
    [], contextlib.AbstractAsyncContextManager[IpControlPlaneUnitOfWorkPort]
]
AllTenantIdsProvider = Callable[[], Awaitable[Sequence[str]]]


class DispatchDueScheduledSyncsUseCase:
    """Reads enabled scheduled entity configs from Control Plane and dispatches due SyncRuns in Data Plane."""

    def __init__(
        self,
        *,
        control_plane_uow_factory: ControlPlaneUoWScopeFactory,
        data_plane_uow_provider: IpDataPlaneUnitOfWorkProviderPort,
        all_tenant_ids_provider: AllTenantIdsProvider | None = None,
    ) -> None:
        self._cp_uow_factory = control_plane_uow_factory
        self._dp_uow_provider = data_plane_uow_provider
        self._all_tenant_ids_provider = all_tenant_ids_provider

    async def _load_scheduled_entities_by_tenant(
        self,
    ) -> Mapping[str, tuple[ConnectionEntity, ...]]:
        entities_by_tenant: dict[str, list[ConnectionEntity]] = defaultdict(list)
        async with self._cp_uow_factory() as cp_uow:
            scheduled_entities = await cp_uow.entities.list_scheduled_enabled()
            for entity in scheduled_entities:
                entities_by_tenant[entity.tenant_id].append(entity)
        return MappingProxyType({tid: tuple(items) for tid, items in entities_by_tenant.items()})

    async def _reap_stale_runs_for_tenant(
        self,
        *,
        tenant_id: str,
        shard_id: str,
        shard_dsn: str,
        pending_before: datetime,
        running_before: datetime,
        utc_now: datetime,
    ) -> int:
        async with self._dp_uow_provider.get_data_plane_uow(
            tenant_id, shard_id, shard_dsn
        ) as read_uow:
            stale_runs = await read_uow.sync_runs.list_stale_active_runs(
                tenant_id,
                pending_before=pending_before,
                running_before=running_before,
            )

        timed_out = 0
        for stale in sorted(stale_runs, key=lambda r: (r.connection_id, r.stream, r.id)):
            try:
                async with self._dp_uow_provider.get_data_plane_uow(
                    tenant_id, shard_id, shard_dsn
                ) as dp_uow:
                    await dp_uow.acquire_advisory_xact_lock(
                        f"sync_run:{tenant_id}:{stale.connection_id}:{stale.stream}"
                    )
                    fresh = await dp_uow.sync_runs.get_by_id(stale.id, tenant_id)
                    if fresh is None or not _is_still_stale(
                        fresh,
                        pending_before=pending_before,
                        running_before=running_before,
                    ):
                        continue
                    fail_msg = (
                        f"Sync run '{fresh.id}' timed out in status '{fresh.status.value}' "
                        "and was reaped by the Data Plane watchdog."
                    )
                    fail_res = fresh.fail(
                        error_code=SyncErrorCode.SYNC_RUN_TIMED_OUT.value,
                        error_message=fail_msg,
                    )
                    if fail_res.is_ok:
                        await dp_uow.sync_runs.save(fresh)
                        sync_state = await dp_uow.stream_sync_states.get_by_stream(
                            tenant_id=tenant_id,
                            connection_id=fresh.connection_id,
                            stream_name=fresh.stream,
                        )
                        if sync_state is None:
                            sync_state = StreamSyncState.create(
                                tenant_id=tenant_id,
                                connection_id=fresh.connection_id,
                                stream_name=fresh.stream,
                            )
                        sync_state.record_failure(
                            error_code=SyncErrorCode.SYNC_RUN_TIMED_OUT.value,
                            error_message=fail_msg,
                            failed_at=utc_now,
                        )
                        await dp_uow.stream_sync_states.save(sync_state)
                        await dp_uow.commit()
                        timed_out += 1
                        logger.error(
                            "scheduled_sync_stale_run_timed_out",
                            tenant_id=tenant_id,
                            run_id=fresh.id,
                            connection_id=fresh.connection_id,
                            stream=fresh.stream,
                        )
            except Exception as exc:
                logger.exception(
                    "scheduled_sync_stale_run_reap_failed",
                    tenant_id=tenant_id,
                    run_id=stale.id,
                    connection_id=stale.connection_id,
                    stream=stale.stream,
                    error=str(exc),
                )
        return timed_out

    async def _dispatch_due_entities_for_tenant(
        self,
        *,
        tenant_id: str,
        shard_id: str,
        shard_dsn: str,
        tenant_entities: Sequence[ConnectionEntity],
        utc_now: datetime,
    ) -> tuple[int, int, int]:
        dispatched = 0
        skipped_active = 0
        skipped_not_due = 0

        async with self._dp_uow_provider.get_data_plane_uow(
            tenant_id, shard_id, shard_dsn
        ) as read_uow:
            active_runs = await read_uow.sync_runs.list_active_by_tenant(tenant_id)
            active_keys: set[tuple[str, str]] = {
                (run.connection_id, run.stream) for run in active_runs
            }
            states = await read_uow.stream_sync_states.list_by_tenant(tenant_id)
            states_by_key: dict[tuple[str, str], StreamSyncState] = {
                (st.connection_id, st.stream_name): st for st in states
            }

        for entity in sorted(tenant_entities, key=lambda e: (e.connection_id, e.stream_name)):
            stream_key = (entity.connection_id, entity.stream_name)
            if stream_key in active_keys:
                skipped_active += 1
                continue

            preflight_state = states_by_key.get(stream_key)
            if not is_entity_sync_due(entity=entity, sync_state=preflight_state, now=utc_now):
                skipped_not_due += 1
                continue

            try:
                async with self._dp_uow_provider.get_data_plane_uow(
                    tenant_id, shard_id, shard_dsn
                ) as dp_uow:
                    await dp_uow.acquire_advisory_xact_lock(
                        f"sync_run:{tenant_id}:{entity.connection_id}:{entity.stream_name}"
                    )
                    existing_active = await dp_uow.sync_runs.get_active_run(
                        connection_id=entity.connection_id,
                        stream=entity.stream_name,
                        tenant_id=tenant_id,
                    )
                    if existing_active is not None:
                        active_keys.add(stream_key)
                        skipped_active += 1
                        continue

                    # Re-read authoritative sync_state under advisory lock to eliminate TOCTOU races.
                    sync_state = await dp_uow.stream_sync_states.get_by_stream(
                        tenant_id=tenant_id,
                        connection_id=entity.connection_id,
                        stream_name=entity.stream_name,
                    )
                    if not is_entity_sync_due(entity=entity, sync_state=sync_state, now=utc_now):
                        skipped_not_due += 1
                        continue

                    state_gen = sync_state.latest_generation_id if sync_state is not None else 0
                    runs_gen = await dp_uow.sync_runs.get_latest_generation_id(
                        tenant_id=tenant_id,
                        connection_id=entity.connection_id,
                        stream=entity.stream_name,
                    )
                    latest_gen = max(state_gen, runs_gen)

                    plan_res = entity.plan_sync_execution(
                        latest_generation_id=latest_gen,
                        current_cursor_value=(
                            sync_state.cursor_value if sync_state is not None else None
                        ),
                        now=utc_now,
                    )
                    if plan_res.is_err or plan_res.value is None:
                        continue
                    plan = plan_res.value

                    sync_run = SyncRun.request(
                        tenant_id=tenant_id,
                        connection_id=entity.connection_id,
                        stream=entity.stream_name,
                        kind=plan.kind,
                        generation_id=plan.generation_id,
                        start_checkpoint=plan.start_checkpoint,
                    )
                    await dp_uow.sync_runs.save(sync_run)
                    await dp_uow.commit()
                    active_keys.add(stream_key)
                    dispatched += 1
                    logger.info(
                        "scheduled_sync_run_dispatched",
                        tenant_id=tenant_id,
                        connection_id=entity.connection_id,
                        stream=entity.stream_name,
                        schedule=entity.schedule.value,
                        run_id=sync_run.id,
                        trace_id=sync_run.trace_id,
                    )
            except Exception as exc:
                logger.exception(
                    "scheduled_sync_entity_dispatch_failed",
                    tenant_id=tenant_id,
                    connection_id=entity.connection_id,
                    stream=entity.stream_name,
                    error=str(exc),
                )

        return dispatched, skipped_active, skipped_not_due

    async def execute(
        self, command: DispatchDueScheduledSyncsCommand
    ) -> DispatchDueScheduledSyncsResultDTO:
        now = command.now or datetime.now(UTC)
        utc_now = now.astimezone(UTC) if now.tzinfo is not None else now.replace(tzinfo=UTC)
        pending_before = utc_now - timedelta(seconds=max(1, command.pending_timeout_seconds))
        running_before = utc_now - timedelta(seconds=max(1, command.running_timeout_seconds))

        entities_by_tenant = await self._load_scheduled_entities_by_tenant()
        target_tenants: set[str] = set(entities_by_tenant.keys())
        if self._all_tenant_ids_provider is not None:
            all_tenants = await self._all_tenant_ids_provider()
            target_tenants.update(all_tenants)

        dispatched = 0
        timed_out = 0
        skipped_active = 0
        skipped_not_due = 0
        tenants_failed = 0

        for tenant_id in sorted(target_tenants):
            tenant_entities = entities_by_tenant.get(tenant_id, ())
            shard_res = await self._dp_uow_provider.resolve_shard_info(tenant_id)
            if shard_res.is_err:
                tenants_failed += 1
                logger.error(
                    "scheduled_sync_tenant_shard_resolution_failed",
                    tenant_id=tenant_id,
                    error=shard_res.unwrap_err().message,
                )
                continue
            shard_id, shard_dsn = shard_res.unwrap()

            try:
                t_timed_out = await self._reap_stale_runs_for_tenant(
                    tenant_id=tenant_id,
                    shard_id=shard_id,
                    shard_dsn=shard_dsn,
                    pending_before=pending_before,
                    running_before=running_before,
                    utc_now=utc_now,
                )
                t_dispatched = 0
                t_active = 0
                t_not_due = 0
                if tenant_entities:
                    (
                        t_dispatched,
                        t_active,
                        t_not_due,
                    ) = await self._dispatch_due_entities_for_tenant(
                        tenant_id=tenant_id,
                        shard_id=shard_id,
                        shard_dsn=shard_dsn,
                        tenant_entities=tenant_entities,
                        utc_now=utc_now,
                    )
                timed_out += t_timed_out
                dispatched += t_dispatched
                skipped_active += t_active
                skipped_not_due += t_not_due
            except Exception as exc:
                tenants_failed += 1
                logger.exception(
                    "scheduled_sync_tenant_sweep_failed",
                    tenant_id=tenant_id,
                    error=str(exc),
                )

        return DispatchDueScheduledSyncsResultDTO(
            tenants_scanned=len(target_tenants),
            tenants_failed=tenants_failed,
            dispatched_count=dispatched,
            timed_out_count=timed_out,
            skipped_active_count=skipped_active,
            skipped_not_due_count=skipped_not_due,
        )


__all__ = [
    "ControlPlaneUoWScopeFactory",
    "DispatchDueScheduledSyncsCommand",
    "DispatchDueScheduledSyncsResultDTO",
    "DispatchDueScheduledSyncsUseCase",
    "compute_effective_interval_seconds",
    "is_entity_sync_due",
]
