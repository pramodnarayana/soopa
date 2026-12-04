"""Unit tests for JobHandlerExecutor covering concurrency, heartbeat, spillover, waits, hooks, and ForEach rollups."""

from __future__ import annotations

import asyncio
import hashlib
import time
from datetime import UTC, datetime, timedelta

import pytest
from seedwork.domain.types import JsonDict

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
from orchestration.domain.constants import (
    AttemptStatus,
    ConcurrencyStrategy,
    ConditionKind,
    EffectPolicy,
    IdempotencyEvictionPolicy,
    NodeKind,
    PayloadLocation,
    PayloadType,
    RunStatus,
    StepFailureCode,
    StepStatus,
    WorkflowErrorCode,
)
from orchestration.domain.definition import (
    ConcurrencyPolicy,
    NodeDefinition,
    WorkflowDefinition,
)
from orchestration.domain.exceptions import Result, WorkflowError
from orchestration.domain.handler import (
    HANDLER_NODE_KEY,
    HandlerCompleted,
    HandlerExecutionScope,
    HandlerOutcome,
    HandlerRetryableFailure,
    HandlerSkipped,
    HandlerSpec,
    HandlerTerminalFailure,
    HandlerWaitDependency,
)
from orchestration.ports.outbound.repository_ports import (
    PAYLOAD_INLINE_MAX_BYTES,
    DependencyReadinessPort,
    InTxCompletionHookPort,
    PayloadBlobStorePort,
    SpilledPayloadRef,
    WorkflowUnitOfWorkPort,
)
from orchestration.testing.in_memory_uow import InMemoryWorkflowUnitOfWork


class _InMemoryBlobStore(PayloadBlobStorePort):
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.attempt_ids: list[str] = []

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
        self.attempt_ids.append(attempt_id)
        uri = f"s3://test-bucket/{tenant_id}/{run_id}/{owner_id}/{attempt_id}/{payload_type.value}.json"
        self.objects[uri] = data
        return Result.ok(
            SpilledPayloadRef(
                s3_uri=uri,
                sha256=hashlib.sha256(data).hexdigest(),
                size_bytes=len(data),
            )
        )

    async def get_json_bytes(self, *, s3_uri: str) -> Result[bytes, WorkflowError]:
        raw = self.objects.get(s3_uri)
        if raw is None:
            return Result.err(
                WorkflowError(code=WorkflowErrorCode.CODEC_ERROR, message=f"Missing {s3_uri}")
            )
        return Result.ok(raw)


class _RecordingCompletionHook(InTxCompletionHookPort):
    def __init__(self, *, fail_with: WorkflowError | None = None) -> None:
        self.calls: list[tuple[HandlerExecutionScope, HandlerCompleted, JsonDict]] = []
        self._fail_with = fail_with

    async def on_completed_in_uow(
        self,
        *,
        uow: WorkflowUnitOfWorkPort,
        scope: HandlerExecutionScope,
        completed: HandlerCompleted,
        input_payload: JsonDict,
        now: datetime,
    ) -> Result[None, WorkflowError]:
        _ = (uow, now)
        self.calls.append((scope, completed, dict(input_payload)))
        if self._fail_with is not None:
            return Result.err(self._fail_with)
        return Result.ok(None)


class _StubDependencyReadiness(DependencyReadinessPort):
    def __init__(self, ready_keys: set[str]) -> None:
        self.ready_keys = ready_keys
        self.checked_keys: list[str] = []

    async def is_ready_in_uow(
        self,
        *,
        uow: WorkflowUnitOfWorkPort,
        scope: HandlerExecutionScope,
        wait_key: str,
    ) -> bool:
        _ = (uow, scope)
        self.checked_keys.append(wait_key)
        return wait_key in self.ready_keys


def _build_harness(
    *,
    uow: InMemoryWorkflowUnitOfWork,
    handlers: tuple[HandlerSpec, ...],
    blob_store: PayloadBlobStorePort | None = None,
    dependency_readiness: DependencyReadinessPort | None = None,
    in_tx_completion_hook: InTxCompletionHookPort | None = None,
) -> tuple[StartRunUseCase, JobHandlerExecutor, ResolveMatchConditionsUseCase]:
    def_reg = InMemoryWorkflowDefinitionRegistry()
    handler_reg = InMemoryHandlerRegistry(definition_registry=def_reg)
    for spec in handlers:
        assert handler_reg.register(spec).is_ok

    scheduler = WorkflowStepSchedulerService()
    match_resolver = ResolveMatchConditionsUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    start_run = StartRunUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        payload_blob_store=blob_store,
    )
    claim_steps = ClaimStepsUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )
    complete_step = CompleteStepUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )
    fail_step = FailStepUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        error_policy=DefaultStepErrorPolicy(),
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )
    executor = JobHandlerExecutor(
        uow_factory=lambda: uow,
        handler_registry=handler_reg,
        claim_steps_use_case=claim_steps,
        complete_step_use_case=complete_step,
        fail_step_use_case=fail_step,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
        payload_blob_store=blob_store,
        dependency_readiness=dependency_readiness,
        in_tx_completion_hook=in_tx_completion_hook,
    )
    return start_run, executor, match_resolver


@pytest.mark.asyncio
async def test_executor_invokes_in_tx_completion_hook_on_sync_success() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    hook = _RecordingCompletionHook()

    def _sync_handler(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        return HandlerCompleted(
            output={
                "external_id": f"ext_{payload['id']}",
                "resource_scope_id": scope.resource_scope_id,
                "trigger_id": scope.trigger_id,
            },
            external_id=f"ext_{payload['id']}",
        )

    spec = HandlerSpec(
        id="erp.upsert_vendor",
        name="Upsert Vendor",
        description="Sync vendor handler",
        fn=_sync_handler,
        tags=("crosswalk",),
    )
    start_run, executor, _ = _build_harness(
        uow=uow,
        handlers=(spec,),
        in_tx_completion_hook=hook,
    )

    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="erp.upsert_vendor",
            idempotency_key="v_100",
            input_payload={"id": "v_100"},
            trace_id="tr_1",
            trigger_id="st_1",
            resource_scope_id="conn_target",
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().completed_step_ids) == 1

    run = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    assert run.status == RunStatus.SUCCEEDED
    assert run.steps[HANDLER_NODE_KEY].status == StepStatus.SUCCEEDED
    assert len(hook.calls) == 1
    assert hook.calls[0][0].resource_scope_id == "conn_target"
    assert hook.calls[0][0].trigger_id == "st_1"
    assert hook.calls[0][1].external_id == "ext_v_100"
    assert hook.calls[0][2] == {"id": "v_100"}


@pytest.mark.asyncio
async def test_executor_rolls_back_commit_when_in_tx_hook_fails() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    hook = _RecordingCompletionHook(
        fail_with=WorkflowError(code=WorkflowErrorCode.CODEC_ERROR, message="Hook aborted tx")
    )

    def _sync_handler(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerCompleted(output={"ok": True}, external_id="ext_1")

    spec = HandlerSpec(
        id="erp.hook_fail",
        name="Hook Fail",
        description="Fails in-tx hook",
        fn=_sync_handler,
    )
    start_run, executor, _ = _build_harness(
        uow=uow,
        handlers=(spec,),
        in_tx_completion_hook=hook,
    )
    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="erp.hook_fail",
            idempotency_key="hf_1",
            input_payload={"id": "1"},
            trace_id="tr_hf",
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().completed_step_ids) == 0
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1
    # CompleteStep rolled back (no STEP_OUTPUT saved) and scheduled a retryable failure cleanly.
    run = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    step = run.steps[HANDLER_NODE_KEY]
    assert run.status != RunStatus.SUCCEEDED
    assert step.status == StepStatus.READY
    assert step.retry_count == 1
    assert step.id not in uow.runs.leases
    assert (
        await uow.payloads.get_payload(
            tenant_id="t_1",
            owner_id=step.id,
            payload_type=PayloadType.STEP_OUTPUT,
        )
        is None
    )


@pytest.mark.asyncio
async def test_executor_runs_multiple_claimed_slots_concurrently() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    def _slow_sync(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = scope
        time.sleep(0.12)
        return HandlerCompleted(output={"n": payload["n"]})

    spec = HandlerSpec(
        id="erp.concurrent_sync",
        name="Concurrent Sync",
        description="Slow sync handler",
        fn=_slow_sync,
    )
    start_run, executor, _ = _build_harness(uow=uow, handlers=(spec,))

    for i in range(3):
        assert (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="t_1",
                    workflow_id="erp.concurrent_sync",
                    idempotency_key=f"c_{i}",
                    input_payload={"n": i},
                    trace_id=f"tr_c_{i}",
                    now=now,
                )
            )
        ).is_ok

    t0 = time.monotonic()
    tick = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", free_slots=3, now=now)
    )
    elapsed = time.monotonic() - t0
    assert tick.is_ok
    assert len(tick.unwrap().completed_step_ids) == 3
    # 3 x 0.12s serially would be >= 0.36s; concurrently should finish well under 0.30s.
    assert elapsed < 0.30


@pytest.mark.asyncio
async def test_executor_renews_lease_during_slow_sync_handler() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    def _slow_sync(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        time.sleep(0.15)
        return HandlerCompleted(output={"done": True})

    spec = HandlerSpec(
        id="erp.slow_sync",
        name="Slow Sync",
        description="Triggers lease heartbeat",
        fn=_slow_sync,
    )
    start_run, executor, _ = _build_harness(uow=uow, handlers=(spec,))

    assert (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t_1",
                workflow_id="erp.slow_sync",
                idempotency_key="slow_1",
                input_payload={},
                trace_id="tr_slow",
                now=now,
            )
        )
    ).is_ok

    tick = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(
            worker_id="w_1",
            lease_ttl=timedelta(milliseconds=120),
            now=now,
        )
    )
    assert tick.is_ok
    assert len(tick.unwrap().completed_step_ids) == 1
    assert uow.runs.renew_lease_calls >= 1


@pytest.mark.asyncio
async def test_executor_enforces_local_spec_timeout() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    async def _hung_async(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        await asyncio.sleep(5.0)
        return HandlerCompleted(output={})

    spec = HandlerSpec(
        id="erp.hung",
        name="Hung Async",
        description="Exceeds spec.timeout",
        fn=_hung_async,
        timeout=timedelta(milliseconds=60),
    )
    start_run, executor, _ = _build_harness(uow=uow, handlers=(spec,))
    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="erp.hung",
            idempotency_key="hung_1",
            input_payload={},
            trace_id="tr_hung",
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1
    run = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    assert run.steps[HANDLER_NODE_KEY].status == StepStatus.READY
    assert run.steps[HANDLER_NODE_KEY].retry_count == 1
    assert run.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.TIMEOUT.value


@pytest.mark.asyncio
async def test_executor_roundtrips_spilled_payloads_with_attempt_fencing() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    blob_store = _InMemoryBlobStore()

    def _echo_large(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = scope
        return HandlerCompleted(
            output={"echo_len": len(str(payload["blob"])), "blob": payload["blob"]}
        )

    spec = HandlerSpec(
        id="erp.large_io",
        name="Large IO",
        description="Spills >64KB input & output",
        fn=_echo_large,
    )
    start_run, executor, _ = _build_harness(uow=uow, handlers=(spec,), blob_store=blob_store)

    big_text = "x" * (PAYLOAD_INLINE_MAX_BYTES + 2048)
    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="erp.large_io",
            idempotency_key="big_1",
            input_payload={"blob": big_text},
            trace_id="tr_big",
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id
    run_input = await uow.payloads.get_payload(
        tenant_id="t_1", owner_id=run_id, payload_type=PayloadType.RUN_INPUT
    )
    assert run_input is not None
    assert run_input.location == PayloadLocation.EXTERNAL
    assert run_input.sha256 is not None

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().completed_step_ids) == 1
    step_id = tick.unwrap().completed_step_ids[0]

    step_output = await uow.payloads.get_payload(
        tenant_id="t_1", owner_id=step_id, payload_type=PayloadType.STEP_OUTPUT
    )
    assert step_output is not None
    assert step_output.location == PayloadLocation.EXTERNAL
    assert len(blob_store.attempt_ids) == 2
    assert blob_store.attempt_ids[1].startswith("wf_att_")


@pytest.mark.asyncio
async def test_executor_rejects_corrupted_spilled_payload_sha256() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    blob_store = _InMemoryBlobStore()

    def _noop(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerCompleted(output={"ok": True})

    spec = HandlerSpec(id="erp.sha_check", name="SHA Check", description="Checks SHA", fn=_noop)
    start_run, executor, _ = _build_harness(uow=uow, handlers=(spec,), blob_store=blob_store)

    big_text = "y" * (PAYLOAD_INLINE_MAX_BYTES + 512)
    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="erp.sha_check",
            idempotency_key="sha_1",
            input_payload={"blob": big_text},
            trace_id="tr_sha",
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id

    # Tamper with S3 bytes after start_run wrote the valid SHA-256 pointer.
    for uri in list(blob_store.objects):
        blob_store.objects[uri] = b'{"blob":"tampered"}'

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1
    run = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    assert run.status == RunStatus.FAILED
    assert run.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.VALIDATION_REJECTED.value


@pytest.mark.asyncio
async def test_executor_requeues_immediately_when_dependency_ready_under_lock() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    wait_key = "gem:vendor:conn_src:v_9:conn_dst"
    readiness = _StubDependencyReadiness(ready_keys={wait_key})

    def _wait_handler(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerWaitDependency(wait_key=wait_key, timeout=timedelta(minutes=30))

    spec = HandlerSpec(
        id="erp.race_check",
        name="Race Check",
        description="Returns wait while dependency already arrived",
        fn=_wait_handler,
    )
    start_run, executor, _ = _build_harness(
        uow=uow,
        handlers=(spec,),
        dependency_readiness=readiness,
    )
    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="erp.race_check",
            idempotency_key="race_1",
            input_payload={"vendor_id": "v_9"},
            trace_id="tr_race",
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().requeued_step_ids) == 1
    assert len(tick.unwrap().waiting_step_ids) == 0
    assert readiness.checked_keys == [wait_key]

    run = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    step = run.steps[HANDLER_NODE_KEY]
    assert step.status == StepStatus.READY
    assert step.retry_count == 1
    assert step.app_retry_count == 0


@pytest.mark.asyncio
async def test_executor_wakes_parked_wait_without_payload_mutation() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    seen_payloads: list[JsonDict] = []

    def _bill_handler(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = scope
        seen_payloads.append(dict(payload))
        if len(seen_payloads) == 1:
            return HandlerWaitDependency(
                wait_key="gem:vendor:conn_src:v_5:conn_dst",
                timeout=timedelta(minutes=30),
            )
        return HandlerCompleted(output={"bill_synced": payload["bill_id"]})

    spec = HandlerSpec(
        id="erp.sync_bill",
        name="Sync Bill",
        description="Parks then resumes cleanly",
        fn=_bill_handler,
    )
    start_run, executor, match_resolver = _build_harness(uow=uow, handlers=(spec,))

    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="erp.sync_bill",
            idempotency_key="bill_5",
            input_payload={"bill_id": "b_5"},
            trace_id="tr_b5",
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id

    tick1 = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick1.is_ok
    assert len(tick1.unwrap().waiting_step_ids) == 1

    run_waiting = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    assert run_waiting.steps[HANDLER_NODE_KEY].status == StepStatus.WAITING
    assert run_waiting.steps[HANDLER_NODE_KEY].retry_count == 1
    assert uow.runs.attempts[-1].status == AttemptStatus.CANCELLED

    # Wake up via canonical event
    wake = await match_resolver.execute(
        ResolveMatchConditionsCommand(
            tenant_id="t_1",
            condition_kind=ConditionKind.CANONICAL_EVENT,
            event_key="gem:vendor:conn_src:v_5:conn_dst",
            payload={"dest_entity_id": "qb_v_5"},
            now=now + timedelta(seconds=5),
        )
    )
    assert wake.is_ok
    assert len(wake.unwrap().queued_step_ids) == 1

    tick2 = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(seconds=6))
    )
    assert tick2.is_ok
    assert len(tick2.unwrap().completed_step_ids) == 1
    # Verify original payload was NOT polluted with synthetic {"parents": ...}.
    assert seen_payloads[1] == {"bill_id": "b_5"}


@pytest.mark.asyncio
async def test_executor_waiting_step_times_out_with_dependency_timeout() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    def _always_wait(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerWaitDependency(
            wait_key="gem:vendor:conn_src:v_never:conn_dst",
            timeout=timedelta(minutes=5),
        )

    spec = HandlerSpec(
        id="erp.wait_timeout",
        name="Wait Timeout",
        description="Parks until WAIT_TIMEOUT fires",
        fn=_always_wait,
    )
    start_run, executor, _ = _build_harness(uow=uow, handlers=(spec,))

    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="erp.wait_timeout",
            idempotency_key="wt_1",
            input_payload={"bill_id": "b_never"},
            trace_id="tr_wt",
            idempotency_eviction_policy=IdempotencyEvictionPolicy.ON_TERMINAL_STATUS,
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id

    tick1 = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick1.is_ok
    assert len(tick1.unwrap().waiting_step_ids) == 1

    # Advance past timeout -> WAIT_TIMEOUT queue item fires automatically in ClaimStepsUseCase.
    tick2 = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(minutes=6))
    )
    assert tick2.is_ok
    assert len(tick2.unwrap().woken_timer_step_ids) == 1

    run_done = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    assert run_done.status == RunStatus.FAILED
    assert run_done.steps[HANDLER_NODE_KEY].status == StepStatus.TIMED_OUT
    assert run_done.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.DEPENDENCY_TIMEOUT.value
    assert ("t_1", "erp.wait_timeout", "wt_1") not in uow.idempotency.claims


@pytest.mark.asyncio
async def test_executor_releases_resources_on_handler_skipped() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    def _skip_handler(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerSkipped(reason="already_synced")

    spec = HandlerSpec(id="erp.skip", name="Skip", description="Skips cleanly", fn=_skip_handler)
    start_run, executor, _ = _build_harness(uow=uow, handlers=(spec,))

    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="erp.skip",
            idempotency_key="sk_1",
            input_payload={},
            trace_id="tr_sk",
            idempotency_eviction_policy=IdempotencyEvictionPolicy.ON_TERMINAL_STATUS,
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().skipped_step_ids) == 1
    run = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    assert run.status == RunStatus.SUCCEEDED
    assert run.steps[HANDLER_NODE_KEY].status == StepStatus.SKIPPED
    assert run.steps[HANDLER_NODE_KEY].duration_ms is not None
    assert uow.runs.attempts[-1].status == AttemptStatus.SUCCEEDED
    assert ("t_1", "erp.skip", "sk_1") not in uow.idempotency.claims


@pytest.mark.asyncio
async def test_executor_parks_rate_limited_retryable_failure() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    def _rate_limited(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerRetryableFailure(
            error_code=StepFailureCode.RATE_LIMITED,
            message="429 Too Many Requests",
            retry_after=timedelta(seconds=30),
        )

    start_run, executor, _ = _build_harness(
        uow=uow,
        handlers=(HandlerSpec(id="erp.rl", name="RL", description="429", fn=_rate_limited),),
    )
    r1 = (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t_1",
                workflow_id="erp.rl",
                idempotency_key="rl_1",
                input_payload={},
                trace_id="tr_rl",
                now=now,
            )
        )
    ).unwrap()

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1

    run1 = (await uow.runs.get_by_id("t_1", r1.run_id)).unwrap()
    assert run1.steps[HANDLER_NODE_KEY].status == StepStatus.READY
    assert len(uow.queue.paused_items) == 1
    assert uow.queue.paused_items[0].requeue_after == now + timedelta(seconds=30)


@pytest.mark.asyncio
async def test_executor_fails_run_on_terminal_handler_failure() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    def _terminal(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerTerminalFailure(
            error_code=StepFailureCode.UPSTREAM_4XX,
            message="400 Invalid Account",
        )

    start_run, executor, _ = _build_harness(
        uow=uow,
        handlers=(HandlerSpec(id="erp.bad", name="Bad", description="400", fn=_terminal),),
    )
    r2 = (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t_1",
                workflow_id="erp.bad",
                idempotency_key="bad_1",
                input_payload={},
                trace_id="tr_bad",
                now=now,
            )
        )
    ).unwrap()

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1

    run2 = (await uow.runs.get_by_id("t_1", r2.run_id)).unwrap()
    assert run2.status == RunStatus.FAILED
    assert run2.steps[HANDLER_NODE_KEY].failure_code == StepFailureCode.UPSTREAM_4XX.value


@pytest.mark.asyncio
async def test_foreach_parent_rollup_settles_when_child_fails_terminally() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    def _child(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = scope
        if payload.get("fail"):
            return HandlerTerminalFailure(
                error_code=StepFailureCode.UPSTREAM_4XX,
                message="Child rejected",
            )
        return HandlerCompleted(output={"ok": True})

    def _parent(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerCompleted(output={})

    start_run, executor, _ = _build_harness(
        uow=uow,
        handlers=(
            HandlerSpec(id="erp.parent", name="Parent", description="Fan-out", fn=_parent),
            HandlerSpec(id="erp.child", name="Child", description="Child", fn=_child),
        ),
    )

    parent_started = (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t_1",
                workflow_id="erp.parent",
                idempotency_key="p_1",
                input_payload={},
                trace_id="tr_p",
                now=now,
            )
        )
    ).unwrap()
    parent_run = (await uow.runs.get_by_id("t_1", parent_started.run_id)).unwrap()
    parent_step = parent_run.steps[HANDLER_NODE_KEY]
    # Simulate claimed parent entering ForEach WAIT_ALL with 2 children.
    assert parent_run.claim_step(node_key=HANDLER_NODE_KEY, worker_id="w_1", now=now).is_ok
    assert parent_run.start_foreach_wait(
        node_key=HANDLER_NODE_KEY,
        fencing_retry_count=0,
        expected_children=2,
        now=now,
    ).is_ok
    await uow.runs.save(parent_run)
    await uow.queue.remove_for_run("t_1", parent_run.id)

    for idx, should_fail in enumerate((False, True)):
        assert (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="t_1",
                    workflow_id="erp.child",
                    idempotency_key=f"ch_{idx}",
                    input_payload={"fail": should_fail},
                    trace_id="tr_p",
                    parent_run_id=parent_run.id,
                    parent_step_run_id=parent_step.id,
                    now=now,
                )
            )
        ).is_ok

    tick = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", free_slots=5, now=now)
    )
    assert tick.is_ok
    assert len(tick.unwrap().completed_step_ids) == 1
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1

    settled_parent = (await uow.runs.get_by_id("t_1", parent_run.id)).unwrap()
    assert settled_parent.status == RunStatus.FAILED
    assert settled_parent.steps[HANDLER_NODE_KEY].completed_children == 1
    assert settled_parent.steps[HANDLER_NODE_KEY].failed_children == 1
    assert settled_parent.steps[HANDLER_NODE_KEY].status == StepStatus.FAILED


@pytest.mark.asyncio
async def test_executor_cancels_handler_on_heartbeat_fencing_loss() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    cancelled = asyncio.Event()
    observed_cancel_flag = False

    async def _long_async(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        nonlocal observed_cancel_flag
        _ = payload
        try:
            await asyncio.sleep(5.0)
        except asyncio.CancelledError:
            cancelled.set()
            observed_cancel_flag = scope.cancel_event is not None and scope.cancel_event.is_set()
            raise
        return HandlerCompleted(output={"should_not_commit": True})

    spec = HandlerSpec(id="erp.fenced", name="Fenced", description="Lease stolen", fn=_long_async)
    start_run, executor, _ = _build_harness(uow=uow, handlers=(spec,))
    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="t_1",
                    workflow_id="erp.fenced",
                    idempotency_key="fence_1",
                    input_payload={},
                    trace_id="tr_fence",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )

    async def _steal_lease() -> None:
        await asyncio.sleep(0.02)
        uow.runs.leases.clear()

    stealer = asyncio.create_task(_steal_lease())
    tick = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(
            worker_id="w_1",
            lease_ttl=timedelta(milliseconds=90),
            now=now,
        )
    )
    await stealer

    assert tick.is_ok
    assert cancelled.is_set()
    assert observed_cancel_flag is True
    assert len(tick.unwrap().completed_step_ids) == 0
    assert len(tick.unwrap().failed_or_retried_step_ids) == 1
    run = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    assert run.status != RunStatus.SUCCEEDED
    assert any(a.status == AttemptStatus.EVICTED for a in uow.runs.attempts)


@pytest.mark.asyncio
async def test_executor_preserves_spilled_external_payload_across_wait_wakeup() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    blob_store = _InMemoryBlobStore()
    calls = 0
    seen_len = 0

    def _large_waiter(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        nonlocal calls, seen_len
        _ = scope
        calls += 1
        seen_len = len(str(payload["blob"]))
        if calls == 1:
            return HandlerWaitDependency(
                wait_key="dep:big_vendor",
                timeout=timedelta(minutes=10),
            )
        return HandlerCompleted(output={"hydrated_len": seen_len})

    spec = HandlerSpec(
        id="erp.large_wait", name="Large Wait", description=">64KB wait/wakeup", fn=_large_waiter
    )
    start_run, executor, match_resolver = _build_harness(
        uow=uow, handlers=(spec,), blob_store=blob_store
    )
    big_blob = "Z" * (PAYLOAD_INLINE_MAX_BYTES + 2048)
    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="t_1",
                    workflow_id="erp.large_wait",
                    idempotency_key="lw_1",
                    input_payload={"blob": big_blob},
                    trace_id="tr_lw",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )

    tick1 = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick1.is_ok
    assert len(tick1.unwrap().waiting_step_ids) == 1

    wake = await match_resolver.execute(
        ResolveMatchConditionsCommand(
            tenant_id="t_1",
            condition_kind=ConditionKind.CANONICAL_EVENT,
            event_key="dep:big_vendor",
            payload={"ready": True},
            now=now + timedelta(seconds=10),
        )
    )
    assert wake.is_ok

    run = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    step_id = run.steps[HANDLER_NODE_KEY].id
    step_input_rec = await uow.payloads.get_payload(
        tenant_id="t_1", owner_id=step_id, payload_type=PayloadType.STEP_INPUT
    )
    assert step_input_rec is not None
    # Zero-copy REFERENCE (or EXTERNAL) preserved — NEVER overwritten with INLINE sentinel dict!
    assert step_input_rec.location in (PayloadLocation.REFERENCE, PayloadLocation.EXTERNAL)

    tick2 = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(seconds=11))
    )
    assert tick2.is_ok
    assert len(tick2.unwrap().completed_step_ids) == 1
    assert seen_len == len(big_blob)


@pytest.mark.asyncio
async def test_claim_steps_ignores_stale_wait_timeout_after_second_wait() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    calls = 0

    def _two_waits(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        nonlocal calls
        _ = (payload, scope)
        calls += 1
        if calls == 1:
            return HandlerWaitDependency(wait_key="dep:first", timeout=timedelta(minutes=5))
        if calls == 2:
            return HandlerWaitDependency(wait_key="dep:second", timeout=timedelta(minutes=30))
        return HandlerCompleted(output={"done": True})

    spec = HandlerSpec(
        id="erp.two_waits", name="Two Waits", description="Sequential waits", fn=_two_waits
    )
    start_run, executor, match_resolver = _build_harness(uow=uow, handlers=(spec,))
    run_id = (
        (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="t_1",
                    workflow_id="erp.two_waits",
                    idempotency_key="tw_1",
                    input_payload={},
                    trace_id="tr_tw",
                    now=now,
                )
            )
        )
        .unwrap()
        .run_id
    )

    # Attempt 1 -> parks Wait #1 (5m timeout, retry_count=1).
    assert (
        len(
            (await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now)))
            .unwrap()
            .waiting_step_ids
        )
        == 1
    )
    # Dep #1 arrives at T+1m -> wakes step.
    assert (
        await match_resolver.execute(
            ResolveMatchConditionsCommand(
                tenant_id="t_1",
                condition_kind=ConditionKind.CANONICAL_EVENT,
                event_key="dep:first",
                payload={},
                now=now + timedelta(minutes=1),
            )
        )
    ).is_ok
    # Attempt 2 -> parks Wait #2 (30m timeout, retry_count=2).
    assert (
        len(
            (
                await executor.execute_tick(
                    ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(minutes=1))
                )
            )
            .unwrap()
            .waiting_step_ids
        )
        == 1
    )

    # At T+6m, Wait #1's stale WAIT_TIMEOUT(retry_count=1) becomes due — MUST be ignored!
    stale_tick = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(minutes=6))
    )
    assert stale_tick.is_ok
    assert stale_tick.unwrap().woken_timer_step_ids == ()
    run_still_waiting = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    assert run_still_waiting.status == RunStatus.WAITING
    assert run_still_waiting.steps[HANDLER_NODE_KEY].status == StepStatus.WAITING

    # Dep #2 arrives at T+10m -> step completes cleanly!
    assert (
        await match_resolver.execute(
            ResolveMatchConditionsCommand(
                tenant_id="t_1",
                condition_kind=ConditionKind.CANONICAL_EVENT,
                event_key="dep:second",
                payload={},
                now=now + timedelta(minutes=10),
            )
        )
    ).is_ok
    final_tick = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(minutes=10))
    )
    assert final_tick.is_ok
    assert len(final_tick.unwrap().completed_step_ids) == 1


@pytest.mark.asyncio
async def test_executor_rolls_up_foreach_parent_on_child_skipped() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    def _skip_child(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerSkipped(reason="already_synced")

    def _parent(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerCompleted(output={})

    start_run, executor, _ = _build_harness(
        uow=uow,
        handlers=(
            HandlerSpec(id="erp.parent_sk", name="Parent SK", description="Fan-out", fn=_parent),
            HandlerSpec(id="erp.child_sk", name="Child SK", description="Skips", fn=_skip_child),
        ),
    )
    parent_started = (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t_1",
                workflow_id="erp.parent_sk",
                idempotency_key="psk_1",
                input_payload={},
                trace_id="tr_psk",
                now=now,
            )
        )
    ).unwrap()
    parent_run = (await uow.runs.get_by_id("t_1", parent_started.run_id)).unwrap()
    parent_step = parent_run.steps[HANDLER_NODE_KEY]
    assert parent_run.claim_step(node_key=HANDLER_NODE_KEY, worker_id="w_1", now=now).is_ok
    assert parent_run.start_foreach_wait(
        node_key=HANDLER_NODE_KEY,
        fencing_retry_count=0,
        expected_children=1,
        now=now,
    ).is_ok
    await uow.runs.save(parent_run)
    await uow.queue.remove_for_run("t_1", parent_run.id)

    assert (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t_1",
                workflow_id="erp.child_sk",
                idempotency_key="ch_sk_1",
                input_payload={},
                trace_id="tr_psk",
                parent_run_id=parent_run.id,
                parent_step_run_id=parent_step.id,
                now=now,
            )
        )
    ).is_ok

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().skipped_step_ids) == 1
    settled_parent = (await uow.runs.get_by_id("t_1", parent_run.id)).unwrap()
    assert settled_parent.status == RunStatus.SUCCEEDED
    assert settled_parent.steps[HANDLER_NODE_KEY].completed_children == 1


@pytest.mark.asyncio
async def test_executor_isolates_slot_exception_inside_concurrent_gather() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    def _ok_handler(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = (payload, scope)
        return HandlerCompleted(output={"ok": True})

    class _ExplodingHook(InTxCompletionHookPort):
        async def on_completed_in_uow(
            self,
            *,
            uow: WorkflowUnitOfWorkPort,
            scope: HandlerExecutionScope,
            completed: HandlerCompleted,
            input_payload: JsonDict,
            now: datetime,
        ) -> Result[None, WorkflowError]:
            _ = (uow, completed, now)
            if input_payload.get("boom"):
                raise RuntimeError("Simulated Phase 3 crash in slot 1")
            return Result.ok(None)

    start_run, executor, _ = _build_harness(
        uow=uow,
        handlers=(
            HandlerSpec(id="erp.iso", name="Iso", description="Slot isolation", fn=_ok_handler),
        ),
        in_tx_completion_hook=_ExplodingHook(),
    )
    for idx, boom in enumerate((True, False)):
        assert (
            await start_run.execute(
                StartRunCommand(
                    tenant_id="t_1",
                    workflow_id="erp.iso",
                    idempotency_key=f"iso_{idx}",
                    input_payload={"boom": boom},
                    trace_id=f"tr_iso_{idx}",
                    now=now,
                )
            )
        ).is_ok

    tick = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", free_slots=5, now=now)
    )
    assert tick.is_ok
    dto = tick.unwrap()
    assert len(dto.completed_step_ids) == 1
    assert len(dto.failed_or_retried_step_ids) == 1


@pytest.mark.asyncio
async def test_start_run_delay_holds_job_until_due_time() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()

    def _delayed_ok(payload: JsonDict, scope: HandlerExecutionScope) -> HandlerOutcome:
        _ = scope
        return HandlerCompleted(output={"echo": payload.get("id")})

    start_run, executor, _ = _build_harness(
        uow=uow,
        handlers=(
            HandlerSpec(
                id="job.delayed",
                name="Delayed",
                description="Delayed escalation",
                fn=_delayed_ok,
            ),
        ),
    )

    started = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="job.delayed",
            idempotency_key="delay_1",
            input_payload={"id": "out_1"},
            trace_id="tr_delay_1",
            delay=timedelta(hours=4),
            now=now,
        )
    )
    assert started.is_ok
    run_id = started.unwrap().run_id

    early_tick = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(hours=3, minutes=59))
    )
    assert early_tick.is_ok
    assert early_tick.unwrap().completed_step_ids == ()

    due_tick = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(hours=4))
    )
    assert due_tick.is_ok
    assert len(due_tick.unwrap().completed_step_ids) == 1
    run = (await uow.runs.get_by_id("t_1", run_id)).unwrap()
    assert run.status == RunStatus.SUCCEEDED


@pytest.mark.asyncio
async def test_start_run_rejects_negative_delay() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    start_run, _, _ = _build_harness(
        uow=uow,
        handlers=(
            HandlerSpec(
                id="job.delayed_neg",
                name="DelayedNeg",
                description="Rejects negative delay",
                fn=lambda _p, _s: HandlerCompleted(output={}),
            ),
        ),
    )

    res = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="job.delayed_neg",
            idempotency_key="delay_neg",
            input_payload={},
            trace_id="tr_delay_neg",
            delay=timedelta(seconds=-1),
            now=now,
        )
    )
    assert res.is_err
    assert res.unwrap_err().code == WorkflowErrorCode.INVALID_STATE_TRANSITION


@pytest.mark.asyncio
async def test_start_run_delay_extends_idempotency_ttl_past_delay() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    start_run, _, _ = _build_harness(
        uow=uow,
        handlers=(
            HandlerSpec(
                id="job.delayed_ttl",
                name="DelayedTTL",
                description="Long delay preserves idempotency claim",
                fn=lambda _p, _s: HandlerCompleted(output={}),
            ),
        ),
    )

    first = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="job.delayed_ttl",
            idempotency_key="long_delay_1",
            input_payload={},
            trace_id="tr_ttl_1",
            delay=timedelta(hours=48),
            idempotency_ttl=timedelta(hours=24),
            deduplicate_if_exists=True,
            now=now,
        )
    )
    assert first.is_ok
    first_run_id = first.unwrap().run_id

    # At T+30h (past base 24h TTL but before 48h delay), duplicate submission MUST deduplicate.
    dup = await start_run.execute(
        StartRunCommand(
            tenant_id="t_1",
            workflow_id="job.delayed_ttl",
            idempotency_key="long_delay_1",
            input_payload={},
            trace_id="tr_ttl_2",
            delay=timedelta(hours=48),
            idempotency_ttl=timedelta(hours=24),
            deduplicate_if_exists=True,
            now=now + timedelta(hours=30),
        )
    )
    assert dup.is_ok
    assert dup.unwrap().was_deduplicated is True
    assert dup.unwrap().run_id == first_run_id


@pytest.mark.asyncio
async def test_delayed_run_defers_concurrency_slot_without_delay_bleed() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    def_reg = InMemoryWorkflowDefinitionRegistry()
    wf_def = WorkflowDefinition(
        workflow_id="job.serial_delayed",
        version=1,
        nodes=(
            NodeDefinition(
                node_key=HANDLER_NODE_KEY,
                kind=NodeKind.TASK,
                step_type="orchestration.job_handler",
                effect_policy=EffectPolicy.IDEMPOTENT_EFFECT,
            ),
        ),
        workflow_concurrency=ConcurrencyPolicy(
            strategy_id="strat_serial",
            key_template="conn_1",
            strategy=ConcurrencyStrategy.SERIAL,
            max_runs=1,
        ),
    )
    assert def_reg.register(wf_def).is_ok
    handler_reg = InMemoryHandlerRegistry()
    assert handler_reg.register(
        HandlerSpec(
            id="job.serial_delayed",
            name="SerialDelayed",
            description="Serial concurrency with delayed run",
            fn=lambda p, _s: HandlerCompleted(output={"n": p["n"]}),
        )
    ).is_ok
    scheduler = WorkflowStepSchedulerService()
    match_resolver = ResolveMatchConditionsUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    start_run = StartRunUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
    )
    claim_steps = ClaimStepsUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )
    complete_step = CompleteStepUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )
    fail_step = FailStepUseCase(
        uow_factory=lambda: uow,
        definition_registry=def_reg,
        error_policy=DefaultStepErrorPolicy(),
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )
    executor = JobHandlerExecutor(
        uow_factory=lambda: uow,
        handler_registry=handler_reg,
        claim_steps_use_case=claim_steps,
        complete_step_use_case=complete_step,
        fail_step_use_case=fail_step,
        definition_registry=def_reg,
        step_scheduler=scheduler,
        match_resolver=match_resolver,
    )

    # 1. Start a delayed run (due in 4 hours) under SERIAL max_runs=1.
    delayed = (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t_1",
                workflow_id="job.serial_delayed",
                idempotency_key="ser_delayed",
                input_payload={"n": "delayed"},
                trace_id="tr_d",
                concurrency_key="conn_1",
                delay=timedelta(hours=4),
                now=now,
            )
        )
    ).unwrap()

    # 2. Start an immediate peer on the SAME concurrency key -> MUST NOT be blocked by the delayed run!
    immediate = (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t_1",
                workflow_id="job.serial_delayed",
                idempotency_key="ser_immediate",
                input_payload={"n": "immediate"},
                trace_id="tr_i",
                concurrency_key="conn_1",
                now=now,
            )
        )
    ).unwrap()

    tick_now = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick_now.is_ok
    assert len(tick_now.unwrap().completed_step_ids) == 1
    assert (
        await uow.runs.get_by_id("t_1", immediate.run_id)
    ).unwrap().status == RunStatus.SUCCEEDED
    # Delayed run MUST still be queued and NOT fired early when peer completed!
    assert (await uow.runs.get_by_id("t_1", delayed.run_id)).unwrap().status == RunStatus.QUEUED

    # 3. At T+3h59m, still not due.
    tick_early = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(hours=3, minutes=59))
    )
    assert tick_early.is_ok
    assert tick_early.unwrap().completed_step_ids == ()
    assert tick_early.unwrap().woken_timer_step_ids == ()

    # 4. At T+4h, DELAYED_SCHEDULE wakes and admits into concurrency, then next tick executes it.
    tick_wake = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(hours=4))
    )
    assert tick_wake.is_ok
    assert len(tick_wake.unwrap().woken_timer_step_ids) == 1

    tick_run = await executor.execute_tick(
        ExecuteJobWorkerTickCommand(worker_id="w_1", now=now + timedelta(hours=4))
    )
    assert tick_run.is_ok
    assert len(tick_run.unwrap().completed_step_ids) == 1
    assert (await uow.runs.get_by_id("t_1", delayed.run_id)).unwrap().status == RunStatus.SUCCEEDED


@pytest.mark.asyncio
async def test_lineage_only_child_skips_foreach_parent_rollup() -> None:
    now = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
    uow = InMemoryWorkflowUnitOfWork()
    start_run, executor, _ = _build_harness(
        uow=uow,
        handlers=(
            HandlerSpec(
                id="job.parent_lin",
                name="ParentLin",
                description="Lineage parent",
                fn=lambda _p, _s: HandlerCompleted(output={}),
            ),
            HandlerSpec(
                id="job.child_lin",
                name="ChildLin",
                description="Lineage child",
                fn=lambda _p, _s: HandlerCompleted(output={"ok": True}),
            ),
        ),
    )

    parent = (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t_1",
                workflow_id="job.parent_lin",
                idempotency_key="pl_1",
                input_payload={},
                trace_id="tr_pl",
                now=now,
            )
        )
    ).unwrap()
    parent_run = (await uow.runs.get_by_id("t_1", parent.run_id)).unwrap()
    assert parent_run.claim_step(node_key=HANDLER_NODE_KEY, worker_id="w_1", now=now).is_ok
    assert parent_run.start_foreach_wait(
        node_key=HANDLER_NODE_KEY,
        fencing_retry_count=0,
        expected_children=1,
        now=now,
    ).is_ok
    await uow.runs.save(parent_run)
    await uow.queue.remove_for_run("t_1", parent_run.id)

    # Spawn a fire-and-forget lineage child (parent_run_id set, parent_step_run_id=None).
    assert (
        await start_run.execute(
            StartRunCommand(
                tenant_id="t_1",
                workflow_id="job.child_lin",
                idempotency_key="cl_1",
                input_payload={},
                trace_id="tr_pl",
                parent_run_id=parent_run.id,
                parent_step_run_id=None,
                now=now,
            )
        )
    ).is_ok

    tick = await executor.execute_tick(ExecuteJobWorkerTickCommand(worker_id="w_1", now=now))
    assert tick.is_ok
    assert len(tick.unwrap().completed_step_ids) == 1
    # Parent's ForEach counter MUST remain untouched (no parent row lock / rollup).
    reloaded_parent = (await uow.runs.get_by_id("t_1", parent_run.id)).unwrap()
    assert reloaded_parent.status == RunStatus.WAITING
    assert reloaded_parent.steps[HANDLER_NODE_KEY].completed_children == 0
