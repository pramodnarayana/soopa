"""Shared atomic fan-out/ForEach parent rollup helper invoked on terminal child run settlement."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from orchestration.application.services.step_scheduler_service import (
    WorkflowStepSchedulerService,
)
from orchestration.domain.constants import (
    ConditionKind,
    ForeachChildOutcome,
    InternalStepEventKey,
    RunStatus,
    StepStatus,
)
from orchestration.domain.exceptions import Result, WorkflowError
from orchestration.domain.matching import MatchEvent
from orchestration.domain.run import StepRun, WorkflowRun
from orchestration.ports.inbound.step_handler_port import WorkflowDefinitionRegistryPort
from orchestration.ports.outbound.repository_ports import WorkflowUnitOfWorkPort

TERMINAL_RUN_STATUSES: tuple[RunStatus, ...] = (
    RunStatus.SUCCEEDED,
    RunStatus.FAILED,
    RunStatus.CANCELLED,
)


class MatchResolverInUowProtocol(Protocol):
    """Minimal structural port for in-transaction match propagation without circular imports."""

    async def resolve_in_uow(
        self,
        *,
        uow: WorkflowUnitOfWorkPort,
        initial_event: MatchEvent,
        now: datetime,
    ) -> Result[object, WorkflowError]: ...


def _resolve_parent_foreach_step(
    parent_run: WorkflowRun,
    parent_step_run_id: str,
) -> StepRun | None:
    return next(
        (
            step
            for step in parent_run.steps.values()
            if step.id == parent_step_run_id
            and step.status == StepStatus.WAITING
            and step.expected_children is not None
        ),
        None,
    )


async def _release_terminal_parent_resources(
    *,
    uow: WorkflowUnitOfWorkPort,
    final_parent: WorkflowRun,
    definition_registry: WorkflowDefinitionRegistryPort,
    step_scheduler: WorkflowStepSchedulerService,
    now: datetime,
) -> None:
    parent_defn_res = definition_registry.get(
        final_parent.workflow_id, final_parent.workflow_version
    )
    released_keys = await uow.concurrency.release_slots_for_run(
        tenant_id=final_parent.tenant_id,
        run_id=final_parent.id,
    )
    if parent_defn_res.is_ok:
        parent_defn = parent_defn_res.unwrap()
        for strat_id, conc_key in released_keys:
            await step_scheduler.evaluate_and_advance_concurrency_key(
                uow=uow,
                tenant_id=final_parent.tenant_id,
                definition=parent_defn,
                strategy_id=strat_id,
                concurrency_key=conc_key,
                now=now,
            )
    await uow.idempotency.release_on_terminal_status(
        tenant_id=final_parent.tenant_id,
        workflow_id=final_parent.workflow_id,
        run_id=final_parent.id,
    )


async def rollup_foreach_parent_in_uow(
    *,
    uow: WorkflowUnitOfWorkPort,
    child_run: WorkflowRun,
    definition_registry: WorkflowDefinitionRegistryPort,
    step_scheduler: WorkflowStepSchedulerService,
    match_resolver: MatchResolverInUowProtocol,
    now: datetime,
) -> Result[None, WorkflowError]:
    """Atomically increment parent ForEach WAIT_ALL counters and finalize parent when settled."""
    if (
        child_run.parent_run_id is None
        or child_run.parent_step_run_id is None
        or child_run.status not in TERMINAL_RUN_STATUSES
    ):
        return Result.ok(None)
    parent_res = await uow.runs.get_by_id(child_run.tenant_id, child_run.parent_run_id)
    if parent_res.is_err:
        return Result.ok(None)
    parent_run = parent_res.unwrap()
    waiting_step = _resolve_parent_foreach_step(parent_run, child_run.parent_step_run_id)
    if waiting_step is None:
        return Result.ok(None)

    outcome = (
        ForeachChildOutcome.SUCCEEDED
        if child_run.status == RunStatus.SUCCEEDED
        else ForeachChildOutcome.FAILED
    )
    settled_res = parent_run.record_foreach_child_outcome(
        node_key=waiting_step.node_key,
        outcome=outcome,
        now=now,
    )
    if settled_res.is_err:
        return Result.err(settled_res.unwrap_err())
    await uow.runs.save(parent_run)
    if not settled_res.unwrap():
        return Result.ok(None)

    event_key = (
        InternalStepEventKey.COMPLETED.value
        if waiting_step.status == StepStatus.SUCCEEDED
        else InternalStepEventKey.FAILED.value
    )
    match_res = await match_resolver.resolve_in_uow(
        uow=uow,
        initial_event=MatchEvent(
            tenant_id=parent_run.tenant_id,
            condition_kind=ConditionKind.PARENT_OVERRIDE,
            event_key=event_key,
            resource_hint=waiting_step.id,
            payload={
                "expected_children": waiting_step.expected_children or 0,
                "completed_children": waiting_step.completed_children,
                "failed_children": waiting_step.failed_children,
            },
            occurred_at=now,
        ),
        now=now,
    )
    if match_res.is_err:
        return Result.err(match_res.unwrap_err())

    refreshed_res = await uow.runs.get_by_id(parent_run.tenant_id, parent_run.id)
    final_parent = refreshed_res.unwrap() if refreshed_res.is_ok else parent_run
    was_terminal = final_parent.status in TERMINAL_RUN_STATUSES
    final_parent.finalize_after_match_propagation(now=now)
    await uow.runs.save(final_parent)

    if final_parent.status not in TERMINAL_RUN_STATUSES:
        return Result.ok(None)

    await _release_terminal_parent_resources(
        uow=uow,
        final_parent=final_parent,
        definition_registry=definition_registry,
        step_scheduler=step_scheduler,
        now=now,
    )
    if not was_terminal and final_parent.parent_run_id is not None:
        return await rollup_foreach_parent_in_uow(
            uow=uow,
            child_run=final_parent,
            definition_registry=definition_registry,
            step_scheduler=step_scheduler,
            match_resolver=match_resolver,
            now=now,
        )
    return Result.ok(None)


__all__ = ["TERMINAL_RUN_STATUSES", "MatchResolverInUowProtocol", "rollup_foreach_parent_in_uow"]
