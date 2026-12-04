"""Narrow PostgreSQL SAVEPOINT integration tests for JobHandlerExecutor."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

from seedwork.domain.types import JsonDict
from sqlalchemy.ext.asyncio import AsyncSession

from orchestration.application.default_error_policy import DefaultStepErrorPolicy
from orchestration.application.services.handler_registry import InMemoryHandlerRegistry
from orchestration.application.services.registries import InMemoryWorkflowDefinitionRegistry
from orchestration.application.services.step_scheduler_service import WorkflowStepSchedulerService
from orchestration.application.use_cases.claim_steps_use_case import ClaimStepsUseCase
from orchestration.application.use_cases.complete_step_use_case import CompleteStepUseCase
from orchestration.application.use_cases.fail_step_use_case import FailStepUseCase
from orchestration.application.use_cases.job_handler_executor import (
    ExecuteJobWorkerTickCommand,
    JobHandlerExecutor,
)
from orchestration.application.use_cases.resolve_match_conditions_use_case import (
    ResolveMatchConditionsCommand,
    ResolveMatchConditionsUseCase,
)
from orchestration.application.use_cases.start_run_use_case import (
    StartRunCommand,
    StartRunUseCase,
)
from orchestration.bootstrap import create_workflow_uow
from orchestration.domain.constants import (
    ConditionKind,
    PayloadLocation,
    PayloadType,
    RunStatus,
    StepFailureCode,
    StepStatus,
    WorkflowErrorCode,
)
from orchestration.domain.exceptions import Result, WorkflowError
from orchestration.domain.handler import (
    HANDLER_NODE_KEY,
    HandlerCompleted,
    HandlerExecutionScope,
    HandlerOutcome,
    HandlerSkipped,
    HandlerSpec,
    HandlerWaitDependency,
)
from orchestration.ports.outbound.repository_ports import (
    PAYLOAD_INLINE_MAX_BYTES,
    InTxCompletionHookPort,
    PayloadBlobStorePort,
    SpilledPayloadRef,
    WorkflowUnitOfWorkPort,
)


class _PgMemoryBlobStore(PayloadBlobStorePort):
    def __init__(self) -> None:
        self.blobs: dict[str, bytes] = {}

    async def put_json_bytes(
        self,
        *,
        tenant_id: str,
        run_id: str,
        owner_id: str,
        attempt_id: str,
        payload_type: PayloadType,
        data: bytes,
    ) -> Result[SpilledPayloadRef, WorkflowError]:
        sha = hashlib.sha256(data).hexdigest()
        uri = f"s3://pg-test/{tenant_id}/{run_id}/{owner_id}/{attempt_id}/{payload_type.value}.json"
        self.blobs[uri] = data
        return Result.ok(SpilledPayloadRef(s3_uri=uri, sha256=sha, size_bytes=len(data)))

    async def get_json_bytes(self, *, s3_uri: str) -> Result[bytes, WorkflowError]:
        return Result.ok(self.blobs[s3_uri])


def _assemble_pg_executor(
    session: AsyncSession,
    handlers: tuple[HandlerSpec, ...],
    *,
    blob_store: PayloadBlobStorePort | None = None,
    in_tx_hook: InTxCompletionHookPort | None = None,
) -> tuple[StartRunUseCase, JobHandlerExecutor, ResolveMatchConditionsUseCase]:
    def_reg = InMemoryWorkflowDefinitionRegistry()
    handler_reg = InMemoryHandlerRegistry(definition_registry=def_reg)
    for spec in handlers:
        assert handler_reg.register(spec).is_ok

    scheduler = WorkflowStepSchedulerService()

    def uow_factory() -> WorkflowUnitOfWorkPort:
        return create_workflow_uow(session)

    match_resolver = ResolveMatchConditionsUseCase(
        uow_factory=uow_factory,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    start_run = StartRunUseCase(
        uow_factory=uow_factory,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        payload_blob_store=blob_store,
    )
    executor = JobHandlerExecutor(
        uow_factory=uow_factory,
        handler_registry=handler_reg,
        claim_steps_use_case=ClaimStepsUseCase(
            uow_factory=uow_factory,
            definition_registry=def_reg,
            step_scheduler=scheduler,
            match_resolver=match_resolver,
        ),
        complete_step_use_case=CompleteStepUseCase(
            uow_factory=uow_factory,
            definition_registry=def_reg,
            step_scheduler=scheduler,
            match_resolver=match_resolver,
        ),
        fail_step_use_case=FailStepUseCase(
            uow_factory=uow_factory,
            definition_registry=def_reg,
            step_scheduler=scheduler,
            match_resolver=match_resolver,
            error_policy=DefaultStepErrorPolicy(),
        ),
        definition_registry=def_reg,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
        payload_blob_store=blob_store,
        in_tx_completion_hook=in_tx_hook,
    )
    return start_run, executor, match_resolver


async def test_postgres_job_handler_wait_wakeup_cycle(
    workflow_session: AsyncSession,
) -> None:
    mappings: dict[str, str] = {}

    def sync_item(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = scope
        dep_key = str(payload["dep_key"])
        resolved = mappings.get(dep_key)
        if resolved is None:
            return HandlerWaitDependency(
                wait_key=f"dep:entity:src_1:{dep_key}:scope_pg_1",
                timeout=timedelta(minutes=30),
            )
        return HandlerCompleted(
            output={"item_id": payload["item_id"], "resolved_id": resolved},
            external_id="EXT_PG_1",
        )

    start_run, executor, match_resolver = _assemble_pg_executor(
        workflow_session,
        (
            HandlerSpec(
                id="pg.sync_item",
                name="PG Sync Item",
                description="Sync handler waiting on external dependency in Postgres",
                fn=sync_item,
            ),
        ),
    )
    now = datetime(2026, 12, 3, 17, 0, tzinfo=UTC)
    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="pg_tenant_handler",
                    workflow_id="pg.sync_item",
                    idempotency_key="pg_item_1",
                    input_payload={"item_id": "inv_pg_1", "dep_key": "src_pg_44"},
                    trace_id="trc_pg_1",
                    trigger_id="trg_pg_1",
                    resource_scope_id="scope_pg_1",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )

    tick1 = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="pg_w1", now=now))
    assert tick1.is_ok
    assert len(tick1.unwrap().waiting_step_ids) == 1

    uow = create_workflow_uow(workflow_session)
    parked = (await uow.runs.get_by_id("pg_tenant_handler", run_id)).unwrap()
    assert parked.status == RunStatus.WAITING
    assert parked.trigger_id == "trg_pg_1"
    assert parked.resource_scope_id == "scope_pg_1"
    assert parked.steps[HANDLER_NODE_KEY].retry_count == 1

    await uow.acquire_advisory_xact_lock("pg_tenant_handler:dep:entity:src_1:src_pg_44:scope_pg_1")
    mappings["src_pg_44"] = "dest_pg_88"
    wake = await match_resolver.execute(
        ResolveMatchConditionsCommand(
            tenant_id="pg_tenant_handler",
            condition_kind=ConditionKind.CANONICAL_EVENT,
            event_key="dep:entity:src_1:src_pg_44:scope_pg_1",
            payload={"dest_entity_id": "dest_pg_88"},
            now=now + timedelta(seconds=5),
        )
    )
    assert wake.is_ok
    assert len(wake.unwrap().queued_step_ids) == 1

    tick2 = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="pg_w1", now=now + timedelta(seconds=6))
    )
    assert tick2.is_ok
    assert len(tick2.unwrap().completed_step_ids) == 1

    done = (await uow.runs.get_by_id("pg_tenant_handler", run_id)).unwrap()
    assert done.status == RunStatus.SUCCEEDED
    assert done.steps[HANDLER_NODE_KEY].status == StepStatus.SUCCEEDED


async def test_postgres_job_handler_wait_timeout_expires_with_dependency_timeout(
    workflow_session: AsyncSession,
) -> None:
    def always_wait(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerWaitDependency(
            wait_key="dep:entity:src_1:never_arrives:scope_pg_2",
            timeout=timedelta(minutes=5),
        )

    start_run, executor, _ = _assemble_pg_executor(
        workflow_session,
        (
            HandlerSpec(
                id="pg.wait_timeout",
                name="PG Wait Timeout",
                description="Times out via WAIT_TIMEOUT queue item in Postgres",
                fn=always_wait,
            ),
        ),
    )
    now = datetime(2026, 12, 3, 18, 0, tzinfo=UTC)
    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="pg_tenant_timeout",
                    workflow_id="pg.wait_timeout",
                    idempotency_key="pg_wt_1",
                    input_payload={"item_id": "wt_1"},
                    trace_id="trc_pg_wt",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )

    tick1 = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="pg_w1", now=now))
    assert tick1.is_ok
    assert len(tick1.unwrap().waiting_step_ids) == 1

    tick2 = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="pg_w1", now=now + timedelta(minutes=6))
    )
    assert tick2.is_ok
    assert len(tick2.unwrap().woken_timer_step_ids) == 1

    uow = create_workflow_uow(workflow_session)
    failed = (await uow.runs.get_by_id("pg_tenant_timeout", run_id)).unwrap()
    assert failed.status == RunStatus.FAILED
    assert failed.steps[HANDLER_NODE_KEY].status == StepStatus.TIMED_OUT
    assert failed.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.DEPENDENCY_TIMEOUT.value


async def test_postgres_job_handler_spilled_payload_survives_wait_wakeup(
    workflow_session: AsyncSession,
) -> None:
    calls = 0
    seen_size = 0
    blob_store = _PgMemoryBlobStore()

    def large_waiter(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        nonlocal calls, seen_size
        _ = scope
        calls += 1
        seen_size = len(str(payload["blob"]))
        if calls == 1:
            return HandlerWaitDependency(wait_key="dep:pg_big", timeout=timedelta(minutes=10))
        return HandlerCompleted(output={"blob": payload["blob"]})

    start_run, executor, match_resolver = _assemble_pg_executor(
        workflow_session,
        (HandlerSpec(id="pg.big_wait", name="PG Big Wait", description="Spill", fn=large_waiter),),
        blob_store=blob_store,
    )
    now = datetime(2026, 12, 3, 19, 0, tzinfo=UTC)
    big = "X" * (PAYLOAD_INLINE_MAX_BYTES + 1024)
    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="pg_tenant_big",
                    workflow_id="pg.big_wait",
                    idempotency_key="pg_big_1",
                    input_payload={"blob": big},
                    trace_id="trc_pg_big",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )
    assert (
        len(
            (await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="pg_w1", now=now)))
            .unwrap()
            .waiting_step_ids
        )
        == 1
    )
    assert (
        await match_resolver.execute(
            ResolveMatchConditionsCommand(
                tenant_id="pg_tenant_big",
                condition_kind=ConditionKind.CANONICAL_EVENT,
                event_key="dep:pg_big",
                payload={"ok": True},
                now=now + timedelta(seconds=5),
            )
        )
    ).is_ok
    assert (
        len(
            (
                await executor.execute_tick(
                    ExecuteJobWorkerTickCommand(worker_id="pg_w1", now=now + timedelta(seconds=6))
                )
            )
            .unwrap()
            .completed_step_ids
        )
        == 1
    )

    uow = create_workflow_uow(workflow_session)
    done = (await uow.runs.get_by_id("pg_tenant_big", run_id)).unwrap()
    assert done.status == RunStatus.SUCCEEDED
    assert seen_size == len(big)
    step_id = done.steps[HANDLER_NODE_KEY].id
    in_rec = await uow.payloads.get_payload(
        tenant_id="pg_tenant_big", owner_id=step_id, payload_type=PayloadType.STEP_INPUT
    )
    out_rec = await uow.payloads.get_payload(
        tenant_id="pg_tenant_big", owner_id=step_id, payload_type=PayloadType.STEP_OUTPUT
    )
    assert in_rec is not None and in_rec.location == PayloadLocation.REFERENCE
    assert out_rec is not None and out_rec.location == PayloadLocation.EXTERNAL
    assert out_rec.sha256 is not None and len(out_rec.sha256) == 64


async def test_postgres_job_handler_skipped_completes_cleanly(
    workflow_session: AsyncSession,
) -> None:
    def skip_fn(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerSkipped(reason="noop")

    start_run, executor, _ = _assemble_pg_executor(
        workflow_session,
        (HandlerSpec(id="pg.skip", name="PG Skip", description="Skips", fn=skip_fn),),
    )
    now = datetime(2026, 12, 3, 19, 10, tzinfo=UTC)
    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="pg_tenant_skip",
                    workflow_id="pg.skip",
                    idempotency_key="pg_skip_1",
                    input_payload={},
                    trace_id="trc_pg_skip",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )
    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="pg_w1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().skipped_step_ids) == 1
    uow = create_workflow_uow(workflow_session)
    done = (await uow.runs.get_by_id("pg_tenant_skip", run_id)).unwrap()
    assert done.status == RunStatus.SUCCEEDED
    assert done.steps[HANDLER_NODE_KEY].status == StepStatus.SKIPPED


async def test_postgres_job_handler_in_tx_hook_failure_rolls_back(
    workflow_session: AsyncSession,
) -> None:
    class _AbortHook(InTxCompletionHookPort):
        async def on_completed_in_uow(
            self,
            *,
            uow: WorkflowUnitOfWorkPort,
            scope: HandlerExecutionScope,
            completed: HandlerCompleted,
            input_payload: JsonDict,
            now: datetime,
        ) -> Result[None, WorkflowError]:
            _ = (uow, scope, completed, input_payload, now)
            return Result.err(
                WorkflowError(code=WorkflowErrorCode.CODEC_ERROR, message="PG hook abort")
            )

    def ok_fn(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerCompleted(output={"ok": True})

    start_run, executor, _ = _assemble_pg_executor(
        workflow_session,
        (HandlerSpec(id="pg.abort", name="PG Abort", description="Hook abort", fn=ok_fn),),
        in_tx_hook=_AbortHook(),
    )
    now = datetime(2026, 12, 3, 19, 20, tzinfo=UTC)
    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="pg_tenant_abort",
                    workflow_id="pg.abort",
                    idempotency_key="pg_abort_1",
                    input_payload={},
                    trace_id="trc_pg_abort",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )
    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="pg_w1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().completed_step_ids) == 0
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1
    uow = create_workflow_uow(workflow_session)
    reloaded = (await uow.runs.get_by_id("pg_tenant_abort", run_id)).unwrap()
    assert reloaded.status != RunStatus.SUCCEEDED
    assert reloaded.steps[HANDLER_NODE_KEY].status == StepStatus.READY
