"""Race-free single-transaction GEM wait, wakeup, auto-link, and bounded-timeout coordinator."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.parse import quote, unquote

import structlog
from orchestration.application.use_cases.resolve_match_conditions_use_case import (
    ResolveMatchConditionsUseCase,
)
from orchestration.domain.constants import (
    DEFAULT_QUEUE_NAME,
    ConditionKind,
    InternalStepEventKey,
    MatchAction,
    MatchKind,
    QueueItemKind,
    RunStatus,
    StepFailureCode,
    StepStatus,
    TimerEventPrefix,
    WorkflowErrorCode,
    WorkflowIdPrefix,
)
from orchestration.domain.exceptions import Result, WorkflowError
from orchestration.domain.handler import HandlerCompleted, HandlerExecutionScope
from orchestration.domain.matching import MatchCondition, MatchEvent, WorkflowMatch
from orchestration.ports.outbound.repository_ports import (
    DependencyReadinessPort,
    InTxCompletionHookPort,
    WorkflowUnitOfWorkPort,
)
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id

from ip.engine.domain.constants import IpIdPrefix
from ip.engine.domain.normalization.normalized_record import GlobalEntityMap
from ip.engine.ports.outbound.entity_map_repository_port import GlobalEntityMapRepositoryPort
from ip.engine.ports.outbound.handler_ports import HandlerTag

logger = structlog.get_logger(__name__)

GEM_HANDLER_TAG = HandlerTag.GEM_LINK.value


def format_gem_wait_key(
    entity_domain: str,
    source_connection_id: str,
    source_entity_id: str,
    dest_connection_id: str,
) -> str:
    """Canonical percent-encoded wait_key scoping GEM waits by (domain, source_conn, source_id, dest_conn)."""
    return ":".join(
        (
            "gem",
            quote(entity_domain, safe=""),
            quote(source_connection_id, safe=""),
            quote(source_entity_id, safe=""),
            quote(dest_connection_id, safe=""),
        )
    )


def parse_gem_wait_key(wait_key: str) -> tuple[str, str, str, str] | None:
    """Parse percent-encoded `gem:<domain>:<source_conn>:<source_id>:<dest_conn>` cleanly."""
    parts = wait_key.split(":")
    if len(parts) != 5 or parts[0] != "gem":
        return None
    return (
        unquote(parts[1]),
        unquote(parts[2]),
        unquote(parts[3]),
        unquote(parts[4]),
    )


def format_gem_source_lock_key(
    tenant_id: str,
    entity_domain: str,
    source_connection_id: str,
    source_entity_id: str,
) -> str:
    """Deterministic 64-bit advisory lock key serializing source-side GEM promotion and L3 upserts."""
    return ":".join(
        (
            tenant_id,
            "gem_src",
            quote(entity_domain, safe=""),
            quote(source_connection_id, safe=""),
            quote(source_entity_id, safe=""),
        )
    )


def format_gem_lock_key(
    tenant_id: str,
    entity_domain: str,
    source_connection_id: str,
    source_entity_id: str,
    dest_connection_id: str,
) -> str:
    """Deterministic 64-bit PostgreSQL advisory lock key serializing Waiter and Waker transactions."""
    wait_key = format_gem_wait_key(
        entity_domain, source_connection_id, source_entity_id, dest_connection_id
    )
    return f"{tenant_id}:{wait_key}"


async def promote_or_create_gem_link(
    entity_maps: GlobalEntityMapRepositoryPort,
    *,
    tenant_id: str,
    entity_domain: str,
    source_connection_id: str,
    source_entity_id: str,
    dest_connection_id: str,
    dest_entity_id: str,
    trace_id: str,
    correlation_id: str | None = None,
    natural_key: str | None = None,
    canonical_id: str | None = None,
) -> GlobalEntityMap:
    """Single source of truth promoting an UNMATCHED source GEM row or creating a linked row.

    Must be called inside an advisory-locked transaction keyed by `format_gem_lock_key(...)`:
    - Updates an existing `(source, dest)` row in-place.
    - Promotes an existing `dest_connection_id=None` (`UNMATCHED`) L3 source row in-place so no
      orphaned unmatched rows remain and `canonical_id`/`natural_key` are preserved.
    - On multi-target fan-out (source already linked to a different destination), inherits
      `canonical_id` and `natural_key` into a fresh crosswalk row for the new destination.
    """
    existing = await entity_maps.get_by_source_and_dest(
        tenant_id=tenant_id,
        entity_domain=entity_domain,
        source_connection_id=source_connection_id,
        source_entity_id=source_entity_id,
        dest_connection_id=dest_connection_id,
    )
    inherited_canonical_id: str | None = None
    inherited_natural_key: str | None = None
    if existing is None:
        source_entry = await entity_maps.get_by_source(
            tenant_id=tenant_id,
            entity_domain=entity_domain,
            source_connection_id=source_connection_id,
            source_entity_id=source_entity_id,
        )
        if source_entry is not None:
            if source_entry.dest_connection_id is None:
                existing = source_entry
            else:
                inherited_canonical_id = source_entry.canonical_id
                inherited_natural_key = source_entry.natural_key

    if existing is not None:
        existing.update_natural_key(natural_key)
        existing.bind_destination(dest_connection_id, dest_entity_id)
        return existing

    resolved_canonical = (
        (canonical_id.strip() if canonical_id and canonical_id.strip() else None)
        or inherited_canonical_id
        or generate_id(IpIdPrefix.NORMALIZED.value)
    )
    resolved_natural_key = (
        natural_key.strip() if natural_key and natural_key.strip() else None
    ) or inherited_natural_key
    return GlobalEntityMap.create(
        tenant_id=tenant_id,
        trace_id=trace_id,
        correlation_id=correlation_id,
        entity_domain=entity_domain,
        canonical_id=resolved_canonical,
        source_connection_id=source_connection_id,
        source_entity_id=source_entity_id,
        dest_connection_id=dest_connection_id,
        dest_entity_id=dest_entity_id,
        natural_key=resolved_natural_key,
    )


class GemWorkflowTransactionScope(Protocol):
    """Single-session transaction scope bundling WorkflowUnitOfWorkPort + GlobalEntityMapRepositoryPort."""

    @property
    def workflow(self) -> WorkflowUnitOfWorkPort: ...

    @property
    def entity_maps(self) -> GlobalEntityMapRepositoryPort: ...

    async def commit(self) -> None: ...


GemTxScopeFactory = Callable[[], AbstractAsyncContextManager[GemWorkflowTransactionScope]]
EntityMapRepoFromUowFactory = Callable[[WorkflowUnitOfWorkPort], GlobalEntityMapRepositoryPort]


@dataclass(frozen=True, kw_only=True)
class ParkGemWaitCommand:
    """Command attempting race-free atomic check-then-register for a missing GEM dependency."""

    tenant_id: str
    run_id: str
    node_key: str
    fencing_retry_count: int
    entity_domain: str
    source_connection_id: str
    source_entity_id: str
    dest_connection_id: str
    timeout: timedelta
    queue_name: str = DEFAULT_QUEUE_NAME
    existing_input_payload: JsonDict = field(default_factory=dict)
    now: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, kw_only=True)
class ParkGemWaitResultDTO:
    """Outcome of atomic GEM wait check: either already resolved or durably parked."""

    was_parked: bool
    resolved_dest_entity_id: str | None = None
    match_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class UpsertGemAndWakeCommand:
    """Command upserting a GEM crosswalk mapping and waking all waiting steps atomically."""

    entity_map: GlobalEntityMap
    now: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True, kw_only=True)
class UpsertGemAndWakeResultDTO:
    """Summary of waiting steps woken by a committed GEM mapping."""

    gem_id: str
    wait_key: str
    woken_step_ids: tuple[str, ...]


class GemDependencyCoordinator(DependencyReadinessPort, InTxCompletionHookPort):
    """Eliminates check-then-register lost wakeups via single-session 64-bit pg_advisory_xact_lock.

    Also implements `DependencyReadinessPort` and `InTxCompletionHookPort` so `JobHandlerExecutor`
    performs BOTH under-lock re-checks AND automatic GEM linking + wakeup inside Phase 3's transaction.
    """

    def __init__(
        self,
        *,
        tx_scope_factory: GemTxScopeFactory,
        match_resolver: ResolveMatchConditionsUseCase,
        entity_map_repo_from_uow: EntityMapRepoFromUowFactory | None = None,
    ) -> None:
        self._tx_scope_factory = tx_scope_factory
        self._match_resolver = match_resolver
        self._entity_map_repo_from_uow = entity_map_repo_from_uow

    async def is_ready_in_uow(
        self,
        *,
        uow: WorkflowUnitOfWorkPort,
        scope: HandlerExecutionScope,
        wait_key: str,
    ) -> bool:
        """Under-lock check executed inside JobHandlerExecutor._commit_waiting before parking."""
        if self._entity_map_repo_from_uow is None:
            return False
        parsed = parse_gem_wait_key(wait_key)
        if parsed is None:
            return False
        entity_domain, source_conn, source_id, dest_conn = parsed
        entity_maps = self._entity_map_repo_from_uow(uow)
        existing = await entity_maps.get_by_source_and_dest(
            tenant_id=scope.tenant_id,
            entity_domain=entity_domain,
            source_connection_id=source_conn,
            source_entity_id=source_id,
            dest_connection_id=dest_conn,
        )
        return existing is not None and bool(existing.dest_entity_id)

    async def on_completed_in_uow(
        self,
        *,
        uow: WorkflowUnitOfWorkPort,
        scope: HandlerExecutionScope,
        completed: HandlerCompleted,
        input_payload: JsonDict,
        now: datetime,
    ) -> Result[None, WorkflowError]:
        """Atomically upsert GEM & wake dependent waiting steps inside Phase 3 BEFORE COMMIT."""
        if self._entity_map_repo_from_uow is None or GEM_HANDLER_TAG not in scope.tags:
            return Result.ok(None)
        raw_out_conn = completed.output.get("connection_id")
        dest_conn = (
            raw_out_conn.strip()
            if isinstance(raw_out_conn, str) and raw_out_conn.strip()
            else (scope.resource_scope_id or "").strip()
        )
        if not completed.external_id or not dest_conn:
            logger.error(
                "gem_auto_link_missing_scope_or_external_id",
                tenant_id=scope.tenant_id,
                run_id=scope.run_id,
                handler_id=scope.handler_id,
                has_external_id=bool(completed.external_id),
                has_resource_scope_id=bool(dest_conn),
            )
            return Result.ok(None)

        raw_domain = (
            input_payload.get("entity_domain")
            or input_payload.get("_entity_domain")
            or input_payload.get("canonical_type")
        )
        raw_source_conn = (
            input_payload.get("source_connection_id")
            or input_payload.get("_source_connection_id")
            or input_payload.get("connection_id")
        )
        raw_source_id = input_payload.get("source_entity_id") or input_payload.get("source_id")
        raw_canonical_id = input_payload.get("canonical_id") or input_payload.get("id")
        if not (
            isinstance(raw_domain, str)
            and raw_domain
            and isinstance(raw_source_conn, str)
            and raw_source_conn
            and isinstance(raw_source_id, str)
            and raw_source_id
        ):
            logger.error(
                "gem_auto_link_missing_payload_metadata",
                tenant_id=scope.tenant_id,
                run_id=scope.run_id,
                handler_id=scope.handler_id,
                has_domain=bool(raw_domain),
                has_source_connection_id=bool(raw_source_conn),
                has_source_id=bool(raw_source_id),
            )
            return Result.ok(None)

        entity_maps = self._entity_map_repo_from_uow(uow)
        source_lock_key = format_gem_source_lock_key(
            scope.tenant_id,
            raw_domain,
            raw_source_conn,
            raw_source_id,
        )
        lock_key = format_gem_lock_key(
            scope.tenant_id,
            raw_domain,
            raw_source_conn,
            raw_source_id,
            dest_conn,
        )
        await uow.acquire_advisory_xact_lock(source_lock_key)
        await uow.acquire_advisory_xact_lock(lock_key)
        entity_map = await promote_or_create_gem_link(
            entity_maps,
            tenant_id=scope.tenant_id,
            entity_domain=raw_domain,
            source_connection_id=raw_source_conn,
            source_entity_id=raw_source_id,
            dest_connection_id=dest_conn,
            dest_entity_id=completed.external_id,
            trace_id=scope.trace_id,
            correlation_id=scope.correlation_id,
            canonical_id=(
                raw_canonical_id if isinstance(raw_canonical_id, str) and raw_canonical_id else None
            ),
        )
        wake_res = await self._upsert_and_wake_in_tx(
            uow=uow,
            entity_maps=entity_maps,
            entity_map=entity_map,
            now=now,
        )
        if wake_res.is_err:
            return Result.err(wake_res.unwrap_err())
        return Result.ok(None)

    async def park_if_missing(
        self, command: ParkGemWaitCommand
    ) -> Result[ParkGemWaitResultDTO, WorkflowError]:
        """Acquire 64-bit advisory lock -> re-check GEM in SAME tx -> return or park WAITING."""
        if command.timeout <= timedelta(0):
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.DAG_VALIDATION_FAILED,
                    message="GEM dependency wait requires a positive bounded timeout.",
                )
            )

        wait_key = format_gem_wait_key(
            command.entity_domain,
            command.source_connection_id,
            command.source_entity_id,
            command.dest_connection_id,
        )
        lock_key = format_gem_lock_key(
            command.tenant_id,
            command.entity_domain,
            command.source_connection_id,
            command.source_entity_id,
            command.dest_connection_id,
        )

        async with self._tx_scope_factory() as tx:
            uow = tx.workflow
            await uow.acquire_advisory_xact_lock(lock_key)

            existing = await tx.entity_maps.get_by_source_and_dest(
                tenant_id=command.tenant_id,
                entity_domain=command.entity_domain,
                source_connection_id=command.source_connection_id,
                source_entity_id=command.source_entity_id,
                dest_connection_id=command.dest_connection_id,
            )
            if existing is not None and existing.dest_entity_id:
                return Result.ok(
                    ParkGemWaitResultDTO(
                        was_parked=False,
                        resolved_dest_entity_id=existing.dest_entity_id,
                    )
                )

            run_res = await uow.runs.get_by_id(command.tenant_id, command.run_id)
            if run_res.is_err:
                return Result.err(run_res.unwrap_err())
            run = run_res.unwrap()

            park_res = run.park_step_waiting(
                node_key=command.node_key,
                fencing_retry_count=command.fencing_retry_count,
                now=command.now,
            )
            if park_res.is_err:
                return Result.err(park_res.unwrap_err())
            parked_step = park_res.unwrap()

            await uow.runs.release_lease(
                parked_step.id,
                fencing_retry_count=command.fencing_retry_count,
            )
            await uow.concurrency.release_slot_for_step(
                tenant_id=run.tenant_id,
                step_run_id=parked_step.id,
            )
            await uow.runs.save(run)

            timeout_at = command.now + command.timeout
            match_id = generate_id(WorkflowIdPrefix.MATCH.value)
            signal_or_group_id = generate_id(WorkflowIdPrefix.CONDITION.value)
            timeout_or_group_id = generate_id(WorkflowIdPrefix.CONDITION.value)
            match = WorkflowMatch(
                id=match_id,
                tenant_id=run.tenant_id,
                run_id=run.id,
                step_run_id=parked_step.id,
                step_created_at=parked_step.created_at,
                node_key=parked_step.node_key,
                kind=MatchKind.SIGNAL_WAIT,
                conditions=(
                    MatchCondition(
                        id=generate_id(WorkflowIdPrefix.CONDITION.value),
                        match_id=match_id,
                        tenant_id=run.tenant_id,
                        or_group_id=signal_or_group_id,
                        condition_kind=ConditionKind.CANONICAL_EVENT,
                        event_key=wait_key,
                        event_resource_hint=None,
                        predicate_id=None,
                        readable_data_key=parked_step.node_key,
                        action=MatchAction.QUEUE,
                        timeout_at=timeout_at,
                        created_at=command.now,
                    ),
                    MatchCondition(
                        id=generate_id(WorkflowIdPrefix.CONDITION.value),
                        match_id=match_id,
                        tenant_id=run.tenant_id,
                        or_group_id=timeout_or_group_id,
                        condition_kind=ConditionKind.SLEEP,
                        event_key=TimerEventPrefix.WAIT_TIMEOUT.format_key(parked_step.id),
                        event_resource_hint=None,
                        predicate_id=None,
                        readable_data_key=parked_step.node_key,
                        action=MatchAction.CANCEL,
                        timeout_at=timeout_at,
                        created_at=command.now,
                    ),
                ),
                existing_data=dict(command.existing_input_payload),
                created_at=command.now,
            )
            await uow.matches.save_match(match)
            await uow.queue.enqueue(
                tenant_id=run.tenant_id,
                run_id=run.id,
                step_run_id=parked_step.id,
                step_created_at=parked_step.created_at,
                retry_count=parked_step.retry_count,
                item_kind=QueueItemKind.WAIT_TIMEOUT,
                queue_name=command.queue_name,
                priority=run.priority,
                available_at=timeout_at,
                concurrency_key=run.concurrency_key,
            )
            await tx.commit()

        logger.info(
            "gem_dependency_step_parked",
            tenant_id=command.tenant_id,
            run_id=command.run_id,
            node_key=command.node_key,
            wait_key=wait_key,
            timeout_at=timeout_at.isoformat(),
        )
        return Result.ok(ParkGemWaitResultDTO(was_parked=True, match_id=match_id))

    async def upsert_gem_and_wake_waiters(
        self, command: UpsertGemAndWakeCommand
    ) -> Result[UpsertGemAndWakeResultDTO, WorkflowError]:
        """Acquire 64-bit advisory lock -> persist GEM -> wake all waiters in ONE transaction."""
        async with self._tx_scope_factory() as tx:
            wake_res = await self._upsert_and_wake_in_tx(
                uow=tx.workflow,
                entity_maps=tx.entity_maps,
                entity_map=command.entity_map,
                now=command.now,
            )
            if wake_res.is_err:
                return wake_res
            await tx.commit()
            return wake_res

    async def _upsert_and_wake_in_tx(
        self,
        *,
        uow: WorkflowUnitOfWorkPort,
        entity_maps: GlobalEntityMapRepositoryPort,
        entity_map: GlobalEntityMap,
        now: datetime,
    ) -> Result[UpsertGemAndWakeResultDTO, WorkflowError]:
        dest_conn = entity_map.dest_connection_id or ""
        wait_key = format_gem_wait_key(
            str(entity_map.entity_domain),
            entity_map.source_connection_id,
            entity_map.source_entity_id,
            dest_conn,
        )
        source_lock_key = format_gem_source_lock_key(
            entity_map.tenant_id,
            str(entity_map.entity_domain),
            entity_map.source_connection_id,
            entity_map.source_entity_id,
        )
        lock_key = format_gem_lock_key(
            entity_map.tenant_id,
            str(entity_map.entity_domain),
            entity_map.source_connection_id,
            entity_map.source_entity_id,
            dest_conn,
        )

        await uow.acquire_advisory_xact_lock(source_lock_key)
        await uow.acquire_advisory_xact_lock(lock_key)
        await entity_maps.save(entity_map)

        woken_step_ids: tuple[str, ...] = ()
        if dest_conn and entity_map.dest_entity_id:
            resolve_res = await self._match_resolver.resolve_in_uow(
                uow=uow,
                initial_event=MatchEvent(
                    tenant_id=entity_map.tenant_id,
                    condition_kind=ConditionKind.CANONICAL_EVENT,
                    event_key=wait_key,
                    resource_hint=None,
                    payload={
                        "gem_id": entity_map.id,
                        "entity_domain": str(entity_map.entity_domain),
                        "source_connection_id": entity_map.source_connection_id,
                        "source_entity_id": entity_map.source_entity_id,
                        "dest_connection_id": dest_conn,
                        "dest_entity_id": entity_map.dest_entity_id,
                    },
                    occurred_at=now,
                ),
                now=now,
            )
            if resolve_res.is_err:
                return Result.err(resolve_res.unwrap_err())
            woken_step_ids = resolve_res.unwrap().queued_step_ids

        logger.info(
            "gem_mapping_upserted_and_waiters_woken",
            tenant_id=entity_map.tenant_id,
            gem_id=entity_map.id,
            wait_key=wait_key,
            woken_count=len(woken_step_ids),
        )
        return Result.ok(
            UpsertGemAndWakeResultDTO(
                gem_id=entity_map.id,
                wait_key=wait_key,
                woken_step_ids=woken_step_ids,
            )
        )

    async def _expire_single_match(
        self,
        *,
        match: WorkflowMatch,
        wait_key: str,
        timestamp: datetime,
    ) -> str | None:
        async with self._tx_scope_factory() as match_tx:
            uow = match_tx.workflow
            await uow.acquire_advisory_xact_lock(f"{match.tenant_id}:{wait_key}")

            run_res = await uow.runs.get_by_id(match.tenant_id, match.run_id)
            if run_res.is_err:
                return None
            run = run_res.unwrap()
            step_res = run.get_step(match.node_key)
            if step_res.is_err:
                return None
            step = step_res.unwrap()
            if step.status != StepStatus.WAITING:
                # Already woken or finalized before we acquired the advisory lock.
                return None

            parsed = parse_gem_wait_key(wait_key)
            if parsed is not None:
                entity_domain, source_conn, source_id, dest_conn = parsed
                existing = await match_tx.entity_maps.get_by_source_and_dest(
                    tenant_id=match.tenant_id,
                    entity_domain=entity_domain,
                    source_connection_id=source_conn,
                    source_entity_id=source_id,
                    dest_connection_id=dest_conn,
                )
                if existing is not None and existing.dest_entity_id:
                    wake_res = await self._match_resolver.resolve_in_uow(
                        uow=uow,
                        initial_event=MatchEvent(
                            tenant_id=match.tenant_id,
                            condition_kind=ConditionKind.CANONICAL_EVENT,
                            event_key=wait_key,
                            resource_hint=None,
                            payload={
                                "gem_id": existing.id,
                                "entity_domain": entity_domain,
                                "source_connection_id": source_conn,
                                "source_entity_id": source_id,
                                "dest_connection_id": dest_conn,
                                "dest_entity_id": existing.dest_entity_id,
                            },
                            occurred_at=timestamp,
                        ),
                        now=timestamp,
                    )
                    if wake_res.is_ok:
                        await match_tx.commit()
                    else:
                        logger.error(
                            "gem_timeout_late_arrival_wake_failed",
                            tenant_id=match.tenant_id,
                            run_id=match.run_id,
                            node_key=match.node_key,
                            error_code=wake_res.unwrap_err().code.value,
                        )
                    return None

            satisfied_match = replace(
                match,
                is_satisfied=True,
                resolved_action=MatchAction.CANCEL,
                conditions=tuple(replace(c, is_satisfied=True) for c in match.conditions),
            )
            await uow.matches.save_match(satisfied_match)

            fail_res = run.fail_step_terminally(
                node_key=match.node_key,
                fencing_retry_count=step.retry_count,
                failure_code=StepFailureCode.DEPENDENCY_TIMEOUT,
                failure_detail=f"GEM dependency '{wait_key}' timed out before upstream mapping arrived.",
                now=timestamp,
            )
            if fail_res.is_err:
                return None
            failed_step = fail_res.unwrap()
            await uow.runs.save(run)
            prop_res = await self._match_resolver.resolve_in_uow(
                uow=uow,
                initial_event=MatchEvent(
                    tenant_id=run.tenant_id,
                    condition_kind=ConditionKind.PARENT_OVERRIDE,
                    event_key=InternalStepEventKey.FAILED.value,
                    resource_hint=failed_step.id,
                    payload={"failure_code": StepFailureCode.DEPENDENCY_TIMEOUT.value},
                    occurred_at=timestamp,
                ),
                now=timestamp,
            )
            if prop_res.is_err:
                logger.error(
                    "gem_timeout_match_propagation_failed",
                    tenant_id=run.tenant_id,
                    run_id=run.id,
                    step_run_id=failed_step.id,
                    error=prop_res.unwrap_err().message,
                )
                return None

            refreshed = await uow.runs.get_by_id(run.tenant_id, run.id)
            final_run = refreshed.unwrap() if refreshed.is_ok else run
            final_run.finalize_after_match_propagation(now=timestamp)
            await uow.runs.save(final_run)
            if final_run.status in (RunStatus.FAILED, RunStatus.CANCELLED):
                await uow.concurrency.release_slots_for_run(
                    tenant_id=final_run.tenant_id,
                    run_id=final_run.id,
                )
                await uow.idempotency.release_on_terminal_status(
                    tenant_id=final_run.tenant_id,
                    workflow_id=final_run.workflow_id,
                    run_id=final_run.id,
                )
            await match_tx.commit()
            return failed_step.id

    async def expire_timed_out_waits(
        self,
        *,
        now: datetime | None = None,
        limit: int = 100,
    ) -> Result[tuple[str, ...], WorkflowError]:
        """Fallback sweeper expiring timed-out GEM waits in isolated per-match advisory-locked txs."""
        timestamp = now or datetime.now(UTC)
        expired_step_ids: list[str] = []

        async with self._tx_scope_factory() as scan_tx:
            expired_matches = await scan_tx.workflow.matches.list_expired_signal_waits(
                now=timestamp,
                limit=limit,
            )

        for match in expired_matches:
            wait_key = next(
                (c.event_key for c in match.conditions if c.event_key.startswith("gem:")),
                None,
            )
            if wait_key is None:
                continue
            expired_id = await self._expire_single_match(
                match=match,
                wait_key=wait_key,
                timestamp=timestamp,
            )
            if expired_id is not None:
                expired_step_ids.append(expired_id)

        if expired_step_ids:
            logger.error(
                "gem_dependency_waits_timed_out",
                expired_count=len(expired_step_ids),
                step_ids=expired_step_ids,
            )
        return Result.ok(tuple(expired_step_ids))


__all__ = [
    "GEM_HANDLER_TAG",
    "EntityMapRepoFromUowFactory",
    "GemDependencyCoordinator",
    "GemTxScopeFactory",
    "GemWorkflowTransactionScope",
    "ParkGemWaitCommand",
    "ParkGemWaitResultDTO",
    "UpsertGemAndWakeCommand",
    "UpsertGemAndWakeResultDTO",
    "format_gem_lock_key",
    "format_gem_source_lock_key",
    "format_gem_wait_key",
    "parse_gem_wait_key",
    "promote_or_create_gem_link",
]
