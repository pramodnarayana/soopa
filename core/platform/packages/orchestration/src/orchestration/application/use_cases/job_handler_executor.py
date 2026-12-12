"""Durable Job Handler Executor with 3-phase tx boundary, concurrent slots, live heartbeat, and >64KB S3 spillover."""

from __future__ import annotations

import asyncio
import contextlib
import copy
import hashlib
import inspect
import json
import threading
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from observability import ObservabilityProvider
from seedwork.domain.types import JsonDict
from seedwork.utils import generate_id

from orchestration.application.services.foreach_rollup import (
    TERMINAL_RUN_STATUSES,
    rollup_foreach_parent_in_uow,
)
from orchestration.application.services.step_scheduler_service import (
    WorkflowStepSchedulerService,
)
from orchestration.application.use_cases.claim_steps_use_case import (
    ClaimedStepDTO,
    ClaimStepsCommand,
    ClaimStepsUseCase,
)
from orchestration.application.use_cases.complete_step_use_case import (
    CompleteStepCommand,
    CompleteStepUseCase,
    InTxStepHook,
)
from orchestration.application.use_cases.fail_step_use_case import (
    FailStepCommand,
    FailStepUseCase,
)
from orchestration.application.use_cases.resolve_match_conditions_use_case import (
    ResolveMatchConditionsUseCase,
)
from orchestration.domain.constants import (
    DEFAULT_QUEUE_NAME,
    AttemptStatus,
    ConditionKind,
    InternalStepEventKey,
    JobDisposition,
    MatchAction,
    MatchKind,
    PayloadType,
    QueueItemKind,
    StepFailureCode,
    TimerEventPrefix,
    WorkflowErrorCode,
    WorkflowIdPrefix,
)
from orchestration.domain.exceptions import Result, WorkflowError
from orchestration.domain.failures import RetryableFailure, TerminalFailure
from orchestration.domain.handler import (
    HandlerCompleted,
    HandlerExecutionScope,
    HandlerOutcome,
    HandlerRetryableFailure,
    HandlerSkipped,
    HandlerSpec,
    HandlerWaitDependency,
)
from orchestration.domain.matching import MatchCondition, MatchEvent, WorkflowMatch
from orchestration.domain.run import StepAttempt, WorkflowRun
from orchestration.ports.inbound.handler_registry_port import HandlerRegistryPort
from orchestration.ports.inbound.step_handler_port import WorkflowDefinitionRegistryPort
from orchestration.ports.outbound.repository_ports import (
    PAYLOAD_INLINE_MAX_BYTES,
    SPILLED_SHA_KEY,
    SPILLED_SIZE_KEY,
    SPILLED_URI_KEY,
    DependencyReadinessPort,
    InTxCompletionHookPort,
    PayloadBlobStorePort,
    SpilledPayloadRef,
    WorkflowUnitOfWorkPort,
)

logger = ObservabilityProvider.logger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, kw_only=True)
class ExecuteJobWorkerTickCommand:
    """Command claiming and executing ready durable job handlers concurrently."""

    worker_id: str
    queue_name: str = DEFAULT_QUEUE_NAME
    free_slots: int = 10
    lease_ttl: timedelta = timedelta(seconds=30)
    now: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class JobWorkerTickResultDTO:
    """Summary of durable jobs processed during one worker tick."""

    completed_step_ids: tuple[str, ...]
    skipped_step_ids: tuple[str, ...]
    waiting_step_ids: tuple[str, ...]
    requeued_step_ids: tuple[str, ...]
    failed_or_retried_step_ids: tuple[str, ...]
    parked_step_ids: tuple[str, ...]
    woken_timer_step_ids: tuple[str, ...]


class JobHandlerExecutor:
    """Executes registered sync/async Python handlers across a strict 3-phase transaction boundary:
    Phase 1: Short Claim & Load tx (<5ms, COMMIT — DB connection released).
    Phase 2: Concurrent slot execution with >64KB payload hydration + sync asyncio.to_thread
             (or direct await for async) + resilient background lease heartbeat & spec.timeout.
    Phase 3: Short Fencing-Token Commit tx (<5ms, COMMIT — atomic output/in-tx hook,
             advisory-locked dependency re-check + bounded WAIT_TIMEOUT timer, or clean skip/retry).
    """

    def __init__(
        self,
        *,
        uow_factory: Callable[[], WorkflowUnitOfWorkPort],
        handler_registry: HandlerRegistryPort,
        claim_steps_use_case: ClaimStepsUseCase,
        complete_step_use_case: CompleteStepUseCase,
        fail_step_use_case: FailStepUseCase,
        definition_registry: WorkflowDefinitionRegistryPort | None = None,
        step_scheduler: WorkflowStepSchedulerService | None = None,
        match_resolver: ResolveMatchConditionsUseCase | None = None,
        payload_blob_store: PayloadBlobStorePort | None = None,
        dependency_readiness: DependencyReadinessPort | None = None,
        in_tx_completion_hook: InTxCompletionHookPort | None = None,
        inline_payload_limit_bytes: int = PAYLOAD_INLINE_MAX_BYTES,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._uow_factory = uow_factory
        self._handler_registry = handler_registry
        self._claim_steps = claim_steps_use_case
        self._complete_step = complete_step_use_case
        self._fail_step = fail_step_use_case
        self._definition_registry = definition_registry
        self._step_scheduler = step_scheduler
        self._match_resolver = match_resolver
        self._payload_blob_store = payload_blob_store
        self._dependency_readiness = dependency_readiness
        self._in_tx_completion_hook = in_tx_completion_hook
        self._inline_payload_limit_bytes = inline_payload_limit_bytes
        self._clock = clock

    async def execute_tick(
        self, command: ExecuteJobWorkerTickCommand
    ) -> Result[JobWorkerTickResultDTO, WorkflowError]:
        claim_now = command.now if command.now is not None else self._clock()
        claim_res = await self._claim_steps.execute(
            ClaimStepsCommand(
                worker_id=command.worker_id,
                queue_name=command.queue_name,
                free_slots=command.free_slots,
                lease_ttl=command.lease_ttl,
                now=claim_now,
            )
        )
        if claim_res.is_err:
            return Result.err(claim_res.unwrap_err())
        claim_dto = claim_res.unwrap()

        return Result.ok(
            await self.execute_claimed_steps(
                claimed_steps=claim_dto.claimed_steps,
                worker_id=command.worker_id,
                queue_name=command.queue_name,
                lease_ttl=command.lease_ttl,
                frozen_now=command.now,
                parked_step_ids=claim_dto.parked_step_ids,
                woken_timer_step_ids=claim_dto.woken_timer_step_ids,
            )
        )

    async def execute_claimed_steps(
        self,
        *,
        claimed_steps: Sequence[ClaimedStepDTO],
        worker_id: str,
        queue_name: str,
        lease_ttl: timedelta,
        frozen_now: datetime | None = None,
        parked_step_ids: tuple[str, ...] = (),
        woken_timer_step_ids: tuple[str, ...] = (),
    ) -> JobWorkerTickResultDTO:
        """Execute a pre-claimed batch of job-handler steps concurrently with per-slot isolation."""
        # Execute all claimed slots concurrently so slow jobs never starve peer leases.
        raw_dispositions = await asyncio.gather(
            *(
                self._execute_single_job(
                    claimed=claimed,
                    worker_id=worker_id,
                    queue_name=queue_name,
                    lease_ttl=lease_ttl,
                    frozen_now=frozen_now,
                )
                for claimed in claimed_steps
            ),
            return_exceptions=True,
        )

        completed_ids: list[str] = []
        skipped_ids: list[str] = []
        waiting_ids: list[str] = []
        requeued_ids: list[str] = []
        failed_ids: list[str] = []

        for claimed, raw_disp in zip(claimed_steps, raw_dispositions, strict=True):
            step_id = claimed.context.step_run_id
            if isinstance(raw_disp, BaseException):
                if isinstance(raw_disp, asyncio.CancelledError):
                    raise raw_disp
                logger.error(
                    "job_handler_slot_unexpected_exception",
                    tenant_id=claimed.context.tenant_id,
                    run_id=claimed.context.run_id,
                    step_run_id=step_id,
                    workflow_id=claimed.workflow_id,
                    error=str(raw_disp),
                    exc_info=(type(raw_disp), raw_disp, raw_disp.__traceback__),
                )
                failed_ids.append(step_id)
                continue
            if raw_disp == JobDisposition.COMPLETED:
                completed_ids.append(step_id)
            elif raw_disp == JobDisposition.SKIPPED:
                skipped_ids.append(step_id)
            elif raw_disp == JobDisposition.WAITING:
                waiting_ids.append(step_id)
            elif raw_disp == JobDisposition.REQUEUED:
                requeued_ids.append(step_id)
            else:
                failed_ids.append(step_id)

        return JobWorkerTickResultDTO(
            completed_step_ids=tuple(completed_ids),
            skipped_step_ids=tuple(skipped_ids),
            waiting_step_ids=tuple(waiting_ids),
            requeued_step_ids=tuple(requeued_ids),
            failed_or_retried_step_ids=tuple(failed_ids),
            parked_step_ids=parked_step_ids,
            woken_timer_step_ids=woken_timer_step_ids,
        )

    def _current_time(self, frozen_now: datetime | None) -> datetime:
        return frozen_now if frozen_now is not None else self._clock()

    async def _execute_single_job(
        self,
        *,
        claimed: ClaimedStepDTO,
        worker_id: str,
        queue_name: str,
        lease_ttl: timedelta,
        frozen_now: datetime | None,
    ) -> JobDisposition:
        spec_res = self._handler_registry.get(claimed.workflow_id)
        if spec_res.is_err:
            await self._fail_terminal(
                claimed=claimed,
                worker_id=worker_id,
                code=StepFailureCode.VALIDATION_REJECTED,
                detail=spec_res.unwrap_err().message,
                now=self._current_time(frozen_now),
            )
            return JobDisposition.FAILED
        spec = spec_res.unwrap()

        payload_res = await self._hydrate_payload(claimed.input_payload)
        if payload_res.is_err:
            hydrate_err = payload_res.unwrap_err()
            if hydrate_err.code == WorkflowErrorCode.CODEC_ERROR:
                await self._fail_terminal(
                    claimed=claimed,
                    worker_id=worker_id,
                    code=StepFailureCode.VALIDATION_REJECTED,
                    detail=hydrate_err.message,
                    now=self._current_time(frozen_now),
                )
            else:
                await self._fail_retryable(
                    claimed=claimed,
                    worker_id=worker_id,
                    code=StepFailureCode.CONNECTION_ERROR,
                    detail=hydrate_err.message,
                    now=self._current_time(frozen_now),
                )
            return JobDisposition.FAILED
        hydrated_payload = payload_res.unwrap()

        cancel_event = threading.Event()
        scope = HandlerExecutionScope(
            tenant_id=claimed.context.tenant_id,
            run_id=claimed.context.run_id,
            step_run_id=claimed.context.step_run_id,
            handler_id=spec.id,
            trace_id=claimed.context.trace_id,
            correlation_id=claimed.context.correlation_id,
            trigger_id=claimed.trigger_id,
            resource_scope_id=claimed.resource_scope_id,
            context_metadata=copy.deepcopy(claimed.context_metadata),
            idempotency_key=f"{claimed.context.run_id}:{spec.id}",
            retry_count=claimed.context.retry_count,
            tags=spec.tags,
            timeout=spec.timeout,
            cancel_event=cancel_event,
        )

        # Phase 2: External Execution (0 DB connections held) + resilient heartbeat + timeout
        started = time.monotonic()
        outcome_res = await self._run_with_heartbeat(
            spec=spec,
            payload=copy.deepcopy(hydrated_payload),
            scope=scope,
            worker_id=worker_id,
            lease_ttl=lease_ttl,
            frozen_now=frozen_now,
            cancel_event=cancel_event,
        )
        duration_ms = int((time.monotonic() - started) * 1000)
        commit_now = self._current_time(frozen_now)

        if outcome_res.is_err:
            err = outcome_res.unwrap_err()
            if err.code == WorkflowErrorCode.FENCING_TOKEN_MISMATCH:
                logger.error(
                    "job_handler_aborted_after_fencing_loss",
                    tenant_id=scope.tenant_id,
                    run_id=scope.run_id,
                    step_run_id=scope.step_run_id,
                    handler_id=scope.handler_id,
                )
                await self._mark_attempt_evicted(
                    claimed=claimed,
                    worker_id=worker_id,
                    now=commit_now,
                )
                return JobDisposition.FAILED
            await self._fail_terminal(
                claimed=claimed,
                worker_id=worker_id,
                code=StepFailureCode.UNHANDLED_EXCEPTION,
                detail=err.message,
                now=commit_now,
            )
            return JobDisposition.FAILED

        # Phase 3: Short Atomic Fencing-Token Commit
        return await self._commit_outcome(
            claimed=claimed,
            scope=scope,
            input_payload=hydrated_payload,
            outcome=outcome_res.unwrap(),
            worker_id=worker_id,
            queue_name=queue_name,
            duration_ms=duration_ms,
            now=commit_now,
        )

    async def _mark_attempt_evicted(
        self,
        *,
        claimed: ClaimedStepDTO,
        worker_id: str,
        now: datetime,
    ) -> None:
        """Record only this worker's evicted attempt without mutating Run/Step/Lease owned by a peer."""
        try:
            async with self._uow_factory() as uow:
                await uow.runs.save_attempt(
                    StepAttempt(
                        id=claimed.attempt_id,
                        step_run_id=claimed.context.step_run_id,
                        tenant_id=claimed.context.tenant_id,
                        retry_count=claimed.context.retry_count,
                        app_retry_count=claimed.context.app_retry_count,
                        internal_retry_count=claimed.context.internal_retry_count,
                        worker_id=worker_id,
                        status=AttemptStatus.EVICTED,
                        outcome_code=WorkflowErrorCode.FENCING_TOKEN_MISMATCH.value,
                        outcome_detail="Worker evicted after lease fencing loss.",
                        started_at=now,
                        finished_at=now,
                    )
                )
                await uow.commit()
        except Exception:
            logger.exception(
                "job_handler_evicted_attempt_record_failed",
                tenant_id=claimed.context.tenant_id,
                run_id=claimed.context.run_id,
                step_run_id=claimed.context.step_run_id,
                attempt_id=claimed.attempt_id,
            )

    @staticmethod
    def _fencing_lost_error(handler_id: str) -> Result[HandlerOutcome, WorkflowError]:
        return Result.err(
            WorkflowError(
                code=WorkflowErrorCode.FENCING_TOKEN_MISMATCH,
                message=f"Lease fencing lost while executing handler '{handler_id}'.",
            )
        )

    @staticmethod
    async def _invoke_handler_spec(
        spec: HandlerSpec,
        payload: JsonDict,
        scope: HandlerExecutionScope,
    ) -> HandlerOutcome:
        if inspect.iscoroutinefunction(spec.fn):
            coro_or_val: HandlerOutcome | Awaitable[HandlerOutcome] = spec.fn(payload, scope)
            if inspect.isawaitable(coro_or_val):
                awaited_outcome: HandlerOutcome = await coro_or_val
                return awaited_outcome
            return coro_or_val
        raw_outcome = await asyncio.to_thread(spec.fn, payload, scope)
        if inspect.isawaitable(raw_outcome):
            awaited_sync_outcome: HandlerOutcome = await raw_outcome
            return awaited_sync_outcome
        return raw_outcome

    @staticmethod
    async def _handle_handler_timeout(
        *,
        handler_task: asyncio.Task[HandlerOutcome],
        scope: HandlerExecutionScope,
        timeout: timedelta,
        fencing_lost_event: asyncio.Event,
        cancel_event: threading.Event,
    ) -> Result[HandlerOutcome, WorkflowError]:
        cancel_event.set()
        handler_task.cancel()
        try:
            await handler_task
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception(
                "job_handler_exception_during_timeout_cleanup",
                tenant_id=scope.tenant_id,
                run_id=scope.run_id,
                step_run_id=scope.step_run_id,
                handler_id=scope.handler_id,
            )
        if fencing_lost_event.is_set():
            return JobHandlerExecutor._fencing_lost_error(scope.handler_id)
        logger.error(
            "job_handler_execution_timed_out",
            tenant_id=scope.tenant_id,
            run_id=scope.run_id,
            step_run_id=scope.step_run_id,
            handler_id=scope.handler_id,
            timeout_seconds=timeout.total_seconds(),
        )
        return Result.ok(
            HandlerRetryableFailure(
                error_code=StepFailureCode.TIMEOUT,
                message=f"Handler '{scope.handler_id}' exceeded timeout ({timeout}).",
            )
        )

    async def _run_with_heartbeat(
        self,
        *,
        spec: HandlerSpec,
        payload: JsonDict,
        scope: HandlerExecutionScope,
        worker_id: str,
        lease_ttl: timedelta,
        frozen_now: datetime | None,
        cancel_event: threading.Event,
    ) -> Result[HandlerOutcome, WorkflowError]:
        stop_event = asyncio.Event()
        fencing_lost_event = asyncio.Event()
        handler_task = asyncio.create_task(self._invoke_handler_spec(spec, payload, scope))
        heartbeat_task = asyncio.create_task(
            self._lease_heartbeat_loop(
                scope=scope,
                worker_id=worker_id,
                lease_ttl=lease_ttl,
                frozen_now=frozen_now,
                stop_event=stop_event,
                fencing_lost_event=fencing_lost_event,
                cancel_event=cancel_event,
                handler_task=handler_task,
            )
        )
        try:
            outcome = await asyncio.wait_for(
                handler_task,
                timeout=spec.timeout.total_seconds(),
            )
            if fencing_lost_event.is_set():
                return self._fencing_lost_error(scope.handler_id)
            return Result.ok(outcome)
        except TimeoutError:
            return await self._handle_handler_timeout(
                handler_task=handler_task,
                scope=scope,
                timeout=spec.timeout,
                fencing_lost_event=fencing_lost_event,
                cancel_event=cancel_event,
            )
        except asyncio.CancelledError:
            cancel_event.set()
            if fencing_lost_event.is_set():
                return self._fencing_lost_error(scope.handler_id)
            raise
        except Exception as exc:
            if fencing_lost_event.is_set():
                return self._fencing_lost_error(scope.handler_id)
            logger.exception(
                "job_handler_unhandled_exception",
                tenant_id=scope.tenant_id,
                run_id=scope.run_id,
                handler_id=scope.handler_id,
            )
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.HANDLER_EXECUTION_ERROR,
                    message=f"Unhandled exception in handler '{scope.handler_id}': {exc}",
                )
            )
        finally:
            stop_event.set()
            heartbeat_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat_task

    async def _lease_heartbeat_loop(
        self,
        *,
        scope: HandlerExecutionScope,
        worker_id: str,
        lease_ttl: timedelta,
        frozen_now: datetime | None,
        stop_event: asyncio.Event,
        fencing_lost_event: asyncio.Event,
        cancel_event: threading.Event,
        handler_task: asyncio.Task[HandlerOutcome],
    ) -> None:
        interval = max(0.03, lease_ttl.total_seconds() / 3.0)
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
                return
            except TimeoutError:
                pass
            try:
                async with self._uow_factory() as uow:
                    renew_res = await uow.runs.renew_lease(
                        tenant_id=scope.tenant_id,
                        step_run_id=scope.step_run_id,
                        retry_count=scope.retry_count,
                        worker_id=worker_id,
                        lease_ttl=lease_ttl,
                        now=self._current_time(frozen_now),
                    )
                    if renew_res.is_ok:
                        await uow.commit()
                    else:
                        err = renew_res.unwrap_err()
                        logger.error(
                            "job_handler_lease_fencing_lost",
                            tenant_id=scope.tenant_id,
                            run_id=scope.run_id,
                            step_run_id=scope.step_run_id,
                            handler_id=scope.handler_id,
                            error_code=err.code.value,
                            error=err.message,
                        )
                        fencing_lost_event.set()
                        cancel_event.set()
                        handler_task.cancel()
                        return
            except asyncio.CancelledError:
                raise
            except Exception:
                # Never allow a transient heartbeat DB error to crash the parent tick.
                logger.exception(
                    "job_handler_lease_heartbeat_error",
                    tenant_id=scope.tenant_id,
                    run_id=scope.run_id,
                    step_run_id=scope.step_run_id,
                    handler_id=scope.handler_id,
                )

    async def _hydrate_payload(self, raw_payload: JsonDict) -> Result[JsonDict, WorkflowError]:
        spilled_uri = raw_payload.get(SPILLED_URI_KEY)
        if not isinstance(spilled_uri, str) or not spilled_uri:
            return Result.ok(dict(raw_payload))
        if self._payload_blob_store is None:
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.CODEC_ERROR,
                    message="Spilled payload encountered without PayloadBlobStorePort configured.",
                )
            )
        bytes_res = await self._payload_blob_store.get_json_bytes(s3_uri=spilled_uri)
        if bytes_res.is_err:
            return Result.err(bytes_res.unwrap_err())
        raw_bytes = bytes_res.unwrap()

        expected_sha = raw_payload.get(SPILLED_SHA_KEY)
        if not isinstance(expected_sha, str) or not expected_sha:
            logger.error(
                "spilled_payload_missing_checksum",
                s3_uri=spilled_uri,
            )
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.CODEC_ERROR,
                    message=f"Spilled payload '{spilled_uri}' is missing required SHA-256 checksum.",
                )
            )
        actual_sha = hashlib.sha256(raw_bytes).hexdigest()
        if actual_sha != expected_sha:
            logger.error(
                "spilled_payload_checksum_mismatch",
                s3_uri=spilled_uri,
                expected_sha256=expected_sha,
                actual_sha256=actual_sha,
            )
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.CODEC_ERROR,
                    message=(
                        f"Spilled payload SHA-256 mismatch for '{spilled_uri}': "
                        f"expected {expected_sha}, got {actual_sha}."
                    ),
                )
            )

        try:
            decoded = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.CODEC_ERROR,
                    message=f"Spilled payload '{spilled_uri}' is not valid UTF-8 JSON: {exc}",
                )
            )
        if not isinstance(decoded, dict):
            return Result.err(
                WorkflowError(
                    code=WorkflowErrorCode.CODEC_ERROR,
                    message="Hydrated spilled payload must be a JSON object.",
                )
            )
        return Result.ok(decoded)

    async def _commit_outcome(
        self,
        *,
        claimed: ClaimedStepDTO,
        scope: HandlerExecutionScope,
        input_payload: JsonDict,
        outcome: HandlerOutcome,
        worker_id: str,
        queue_name: str,
        duration_ms: int,
        now: datetime,
    ) -> JobDisposition:
        if isinstance(outcome, HandlerCompleted):
            return await self._commit_completed(
                claimed=claimed,
                scope=scope,
                input_payload=input_payload,
                completed=outcome,
                worker_id=worker_id,
                duration_ms=duration_ms,
                now=now,
            )
        if isinstance(outcome, HandlerSkipped):
            return await self._commit_skipped(
                claimed=claimed,
                worker_id=worker_id,
                duration_ms=duration_ms,
                now=now,
            )
        if isinstance(outcome, HandlerWaitDependency):
            return await self._commit_waiting(
                claimed=claimed,
                scope=scope,
                wait_outcome=outcome,
                worker_id=worker_id,
                queue_name=queue_name,
                now=now,
            )
        if isinstance(outcome, HandlerRetryableFailure):
            fail_res = await self._fail_step.execute(
                FailStepCommand(
                    tenant_id=claimed.context.tenant_id,
                    run_id=claimed.context.run_id,
                    node_key=claimed.context.node_key,
                    fencing_retry_count=claimed.context.retry_count,
                    worker_id=worker_id,
                    attempt_id=claimed.attempt_id,
                    failure=RetryableFailure(
                        code=outcome.error_code,
                        detail=outcome.message,
                        retry_after=outcome.retry_after,
                    ),
                    now=now,
                )
            )
            if fail_res.is_err:
                logger.error(
                    "job_handler_retry_commit_rejected",
                    tenant_id=scope.tenant_id,
                    run_id=scope.run_id,
                    handler_id=scope.handler_id,
                    error=fail_res.unwrap_err().message,
                )
            return JobDisposition.FAILED

        await self._fail_terminal(
            claimed=claimed,
            worker_id=worker_id,
            code=outcome.error_code,
            detail=outcome.message,
            now=now,
        )
        return JobDisposition.FAILED

    async def _commit_completed(
        self,
        *,
        claimed: ClaimedStepDTO,
        scope: HandlerExecutionScope,
        input_payload: JsonDict,
        completed: HandlerCompleted,
        worker_id: str,
        duration_ms: int,
        now: datetime,
    ) -> JobDisposition:
        try:
            encoded_bytes = json.dumps(completed.output, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError) as exc:
            await self._fail_terminal(
                claimed=claimed,
                worker_id=worker_id,
                code=StepFailureCode.VALIDATION_REJECTED,
                detail=f"Handler output is not JSON-serializable: {exc}",
                now=now,
            )
            return JobDisposition.FAILED

        external_ref: SpilledPayloadRef | None = None
        wire_payload: JsonDict = completed.output

        if len(encoded_bytes) > self._inline_payload_limit_bytes:
            if self._payload_blob_store is None:
                await self._fail_terminal(
                    claimed=claimed,
                    worker_id=worker_id,
                    code=StepFailureCode.VALIDATION_REJECTED,
                    detail=(
                        f"Handler output size ({len(encoded_bytes)} bytes) exceeds "
                        f"{self._inline_payload_limit_bytes} bytes without PayloadBlobStorePort."
                    ),
                    now=now,
                )
                return JobDisposition.FAILED
            spill_res = await self._payload_blob_store.put_json_bytes(
                tenant_id=claimed.context.tenant_id,
                run_id=claimed.context.run_id,
                owner_id=claimed.context.step_run_id,
                attempt_id=claimed.attempt_id,
                payload_type=PayloadType.STEP_OUTPUT,
                data=encoded_bytes,
            )
            if spill_res.is_err:
                await self._fail_retryable(
                    claimed=claimed,
                    worker_id=worker_id,
                    code=StepFailureCode.CONNECTION_ERROR,
                    detail=spill_res.unwrap_err().message,
                    now=now,
                )
                return JobDisposition.FAILED
            external_ref = spill_res.unwrap()
            wire_payload = {
                SPILLED_URI_KEY: external_ref.s3_uri,
                SPILLED_SHA_KEY: external_ref.sha256,
                SPILLED_SIZE_KEY: external_ref.size_bytes,
            }

        in_tx_hook: InTxStepHook | None = None
        if self._in_tx_completion_hook is not None:
            hook_port = self._in_tx_completion_hook

            async def _hook(uow: WorkflowUnitOfWorkPort) -> Result[None, WorkflowError]:
                return await hook_port.on_completed_in_uow(
                    uow=uow,
                    scope=scope,
                    completed=completed,
                    input_payload=input_payload,
                    now=now,
                )

            in_tx_hook = _hook

        comp_res = await self._complete_step.execute(
            CompleteStepCommand(
                tenant_id=claimed.context.tenant_id,
                run_id=claimed.context.run_id,
                node_key=claimed.context.node_key,
                fencing_retry_count=claimed.context.retry_count,
                worker_id=worker_id,
                attempt_id=claimed.attempt_id,
                output_payload=wire_payload,
                external_payload_ref=external_ref,
                duration_ms=duration_ms,
                in_tx_hook=in_tx_hook,
                now=now,
            )
        )
        if comp_res.is_err:
            err = comp_res.unwrap_err()
            logger.error(
                "job_handler_commit_rejected",
                tenant_id=scope.tenant_id,
                run_id=scope.run_id,
                handler_id=scope.handler_id,
                error_code=err.code.value,
                error=err.message,
            )
            if err.code != WorkflowErrorCode.FENCING_TOKEN_MISMATCH:
                await self._fail_retryable(
                    claimed=claimed,
                    worker_id=worker_id,
                    code=StepFailureCode.UNHANDLED_EXCEPTION,
                    detail=f"In-tx completion failed: {err.message}",
                    now=now,
                )
            return JobDisposition.FAILED

        return JobDisposition.COMPLETED

    async def _advance_concurrency_keys_in_uow(
        self,
        *,
        uow: WorkflowUnitOfWorkPort,
        run: WorkflowRun,
        released_keys: Sequence[tuple[str, str]],
        now: datetime,
    ) -> None:
        if not released_keys or self._definition_registry is None or self._step_scheduler is None:
            return
        defn_res = self._definition_registry.get(run.workflow_id, run.workflow_version)
        if defn_res.is_err:
            return
        definition = defn_res.unwrap()
        for strat_id, conc_key in released_keys:
            await self._step_scheduler.evaluate_and_advance_concurrency_key(
                uow=uow,
                tenant_id=run.tenant_id,
                definition=definition,
                strategy_id=strat_id,
                concurrency_key=conc_key,
                now=now,
            )

    async def _commit_skipped(
        self,
        *,
        claimed: ClaimedStepDTO,
        worker_id: str,
        duration_ms: int,
        now: datetime,
    ) -> JobDisposition:
        async with self._uow_factory() as uow:
            run_res = await uow.runs.get_by_id(claimed.context.tenant_id, claimed.context.run_id)
            if run_res.is_err:
                logger.error(
                    "job_handler_skip_run_not_found",
                    tenant_id=claimed.context.tenant_id,
                    run_id=claimed.context.run_id,
                    step_run_id=claimed.context.step_run_id,
                    error=run_res.unwrap_err().message,
                )
                return JobDisposition.FAILED
            run = run_res.unwrap()
            skip_res = run.skip_step_from_running(
                node_key=claimed.context.node_key,
                fencing_retry_count=claimed.context.retry_count,
                duration_ms=duration_ms,
                now=now,
            )
            if skip_res.is_err:
                logger.error(
                    "job_handler_skip_commit_rejected",
                    tenant_id=claimed.context.tenant_id,
                    run_id=claimed.context.run_id,
                    step_run_id=claimed.context.step_run_id,
                    error=skip_res.unwrap_err().message,
                )
                return JobDisposition.FAILED
            skipped_step = skip_res.unwrap()

            await uow.runs.release_lease(
                skipped_step.id,
                fencing_retry_count=claimed.context.retry_count,
            )
            await uow.runs.save_attempt(
                StepAttempt(
                    id=claimed.attempt_id,
                    step_run_id=skipped_step.id,
                    tenant_id=run.tenant_id,
                    retry_count=claimed.context.retry_count,
                    app_retry_count=claimed.context.app_retry_count,
                    internal_retry_count=claimed.context.internal_retry_count,
                    worker_id=worker_id,
                    status=AttemptStatus.SUCCEEDED,
                    started_at=skipped_step.created_at,
                    finished_at=now,
                )
            )
            await uow.runs.save(run)
            step_released = await uow.concurrency.release_slot_for_step(
                tenant_id=run.tenant_id,
                step_run_id=skipped_step.id,
            )
            await self._advance_concurrency_keys_in_uow(
                uow=uow,
                run=run,
                released_keys=step_released,
                now=now,
            )

            already_notified_run_ids: tuple[str, ...] = ()
            if self._match_resolver is not None:
                skip_match_res = await self._match_resolver.resolve_in_uow(
                    uow=uow,
                    initial_event=MatchEvent(
                        tenant_id=run.tenant_id,
                        condition_kind=ConditionKind.PARENT_OVERRIDE,
                        event_key=InternalStepEventKey.SKIPPED.value,
                        resource_hint=skipped_step.id,
                        payload={},
                        occurred_at=now,
                    ),
                    now=now,
                )
                if skip_match_res.is_err:
                    await uow.rollback()
                    logger.error(
                        "job_handler_skip_match_propagation_failed",
                        tenant_id=run.tenant_id,
                        run_id=run.id,
                        step_run_id=skipped_step.id,
                        error=skip_match_res.unwrap_err().message,
                    )
                    return JobDisposition.FAILED
                already_notified_run_ids = skip_match_res.unwrap().newly_terminated_run_ids

            refreshed_res = await uow.runs.get_by_id(run.tenant_id, run.id)
            final_run = refreshed_res.unwrap() if refreshed_res.is_ok else run
            if final_run.status in TERMINAL_RUN_STATUSES:
                run_released = await uow.concurrency.release_slots_for_run(
                    tenant_id=final_run.tenant_id,
                    run_id=final_run.id,
                )
                await self._advance_concurrency_keys_in_uow(
                    uow=uow,
                    run=final_run,
                    released_keys=run_released,
                    now=now,
                )
                await uow.idempotency.release_on_terminal_status(
                    tenant_id=final_run.tenant_id,
                    workflow_id=final_run.workflow_id,
                    run_id=final_run.id,
                )
                if (
                    final_run.parent_run_id is not None
                    and final_run.parent_step_run_id is not None
                    and final_run.id not in already_notified_run_ids
                    and self._definition_registry is not None
                    and self._step_scheduler is not None
                    and self._match_resolver is not None
                ):
                    rollup_res = await rollup_foreach_parent_in_uow(
                        uow=uow,
                        child_run=final_run,
                        definition_registry=self._definition_registry,
                        step_scheduler=self._step_scheduler,
                        match_resolver=self._match_resolver,
                        now=now,
                    )
                    if rollup_res.is_err:
                        await uow.rollback()
                        return JobDisposition.FAILED
                    child_res = await self._match_resolver.resolve_in_uow(
                        uow=uow,
                        initial_event=MatchEvent(
                            tenant_id=final_run.tenant_id,
                            condition_kind=ConditionKind.CANONICAL_EVENT,
                            event_key=f"child_run.{final_run.workflow_id}.completed",
                            resource_hint=final_run.parent_run_id,
                            payload={
                                "child_run_id": final_run.id,
                                "child_workflow_id": final_run.workflow_id,
                                "status": final_run.status.value,
                                "trace_id": final_run.trace_id,
                                "correlation_id": final_run.correlation_id,
                            },
                            occurred_at=now,
                        ),
                        now=now,
                    )
                    if child_res.is_err:
                        await uow.rollback()
                        return JobDisposition.FAILED
            await uow.commit()

        logger.info(
            "job_handler_step_skipped",
            tenant_id=claimed.context.tenant_id,
            run_id=claimed.context.run_id,
            step_run_id=claimed.context.step_run_id,
            duration_ms=duration_ms,
        )
        return JobDisposition.SKIPPED

    async def _commit_waiting(
        self,
        *,
        claimed: ClaimedStepDTO,
        scope: HandlerExecutionScope,
        wait_outcome: HandlerWaitDependency,
        worker_id: str,
        queue_name: str,
        now: datetime,
    ) -> JobDisposition:
        if wait_outcome.timeout <= timedelta(0):
            await self._fail_terminal(
                claimed=claimed,
                worker_id=worker_id,
                code=StepFailureCode.VALIDATION_REJECTED,
                detail="HandlerWaitDependency requires a positive bounded timeout.",
                now=now,
            )
            return JobDisposition.FAILED

        async with self._uow_factory() as uow:
            lock_key = f"{claimed.context.tenant_id}:{wait_outcome.wait_key}"
            await uow.acquire_advisory_xact_lock(lock_key)

            run_res = await uow.runs.get_by_id(claimed.context.tenant_id, claimed.context.run_id)
            if run_res.is_err:
                logger.error(
                    "job_handler_wait_run_not_found",
                    tenant_id=claimed.context.tenant_id,
                    run_id=claimed.context.run_id,
                    step_run_id=claimed.context.step_run_id,
                    error=run_res.unwrap_err().message,
                )
                return JobDisposition.FAILED
            run = run_res.unwrap()

            # Race-free under-lock re-check: if the dependency arrived between Phase 2 and Phase 3,
            # re-enqueue immediately instead of parking WAITING (eliminates lost wakeups).
            if self._dependency_readiness is not None and (
                await self._dependency_readiness.is_ready_in_uow(
                    uow=uow,
                    scope=scope,
                    wait_key=wait_outcome.wait_key,
                )
            ):
                requeue_res = run.requeue_ready_from_running(
                    node_key=claimed.context.node_key,
                    fencing_retry_count=claimed.context.retry_count,
                    now=now,
                )
                if requeue_res.is_err:
                    logger.error(
                        "job_handler_requeue_rejected",
                        tenant_id=scope.tenant_id,
                        run_id=scope.run_id,
                        error=requeue_res.unwrap_err().message,
                    )
                    return JobDisposition.FAILED
                requeued_step = requeue_res.unwrap()
                await uow.runs.release_lease(
                    requeued_step.id,
                    fencing_retry_count=claimed.context.retry_count,
                )
                await uow.runs.save_attempt(
                    StepAttempt(
                        id=claimed.attempt_id,
                        step_run_id=requeued_step.id,
                        tenant_id=run.tenant_id,
                        retry_count=claimed.context.retry_count,
                        app_retry_count=claimed.context.app_retry_count,
                        internal_retry_count=claimed.context.internal_retry_count,
                        worker_id=worker_id,
                        status=AttemptStatus.CANCELLED,
                        started_at=requeued_step.created_at,
                        finished_at=now,
                    )
                )
                requeue_released = await uow.concurrency.release_slot_for_step(
                    tenant_id=run.tenant_id,
                    step_run_id=requeued_step.id,
                )
                await self._advance_concurrency_keys_in_uow(
                    uow=uow,
                    run=run,
                    released_keys=requeue_released,
                    now=now,
                )
                await uow.runs.save(run)
                scheduled_via_policy = False
                if self._definition_registry is not None and self._step_scheduler is not None:
                    defn_res = self._definition_registry.get(run.workflow_id, run.workflow_version)
                    if defn_res.is_ok:
                        defn = defn_res.unwrap()
                        node = defn.get_node(requeued_step.node_key)
                        if node is not None:
                            await self._step_scheduler.schedule_ready_step(
                                uow=uow,
                                run=run,
                                step=requeued_step,
                                definition=defn,
                                node=node,
                                available_at=now,
                                now=now,
                            )
                            scheduled_via_policy = True
                if not scheduled_via_policy:
                    await uow.queue.enqueue(
                        tenant_id=run.tenant_id,
                        run_id=run.id,
                        step_run_id=requeued_step.id,
                        step_created_at=requeued_step.created_at,
                        retry_count=requeued_step.retry_count,
                        item_kind=QueueItemKind.EXECUTE,
                        queue_name=queue_name,
                        priority=run.priority,
                        available_at=now,
                        concurrency_key=run.concurrency_key,
                    )
                await uow.commit()
                logger.info(
                    "job_handler_dependency_ready_under_lock_requeued",
                    tenant_id=scope.tenant_id,
                    run_id=scope.run_id,
                    step_run_id=requeued_step.id,
                    wait_key=wait_outcome.wait_key,
                )
                return JobDisposition.REQUEUED

            park_res = run.park_step_waiting(
                node_key=claimed.context.node_key,
                fencing_retry_count=claimed.context.retry_count,
                now=now,
            )
            if park_res.is_err:
                logger.error(
                    "job_handler_wait_commit_rejected",
                    tenant_id=scope.tenant_id,
                    run_id=scope.run_id,
                    error=park_res.unwrap_err().message,
                )
                return JobDisposition.FAILED
            parked_step = park_res.unwrap()

            await uow.runs.release_lease(
                parked_step.id,
                fencing_retry_count=claimed.context.retry_count,
            )
            await uow.runs.save_attempt(
                StepAttempt(
                    id=claimed.attempt_id,
                    step_run_id=parked_step.id,
                    tenant_id=run.tenant_id,
                    retry_count=claimed.context.retry_count,
                    app_retry_count=claimed.context.app_retry_count,
                    internal_retry_count=claimed.context.internal_retry_count,
                    worker_id=worker_id,
                    status=AttemptStatus.CANCELLED,
                    started_at=parked_step.created_at,
                    finished_at=now,
                )
            )
            # Release and advance concurrency slots so waiting jobs never deadlock their upstream wakers.
            park_released = await uow.concurrency.release_slot_for_step(
                tenant_id=run.tenant_id,
                step_run_id=parked_step.id,
            )
            await self._advance_concurrency_keys_in_uow(
                uow=uow,
                run=run,
                released_keys=park_released,
                now=now,
            )
            await uow.runs.save(run)

            timeout_at = now + wait_outcome.timeout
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
                        event_key=wait_outcome.wait_key,
                        event_resource_hint=None,
                        predicate_id=None,
                        readable_data_key=parked_step.node_key,
                        action=MatchAction.QUEUE,
                        timeout_at=timeout_at,
                        created_at=now,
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
                        created_at=now,
                    ),
                ),
                existing_data=dict(claimed.input_payload),
                created_at=now,
            )
            await uow.matches.save_match(match)
            await uow.queue.enqueue(
                tenant_id=run.tenant_id,
                run_id=run.id,
                step_run_id=parked_step.id,
                step_created_at=parked_step.created_at,
                retry_count=parked_step.retry_count,
                item_kind=QueueItemKind.WAIT_TIMEOUT,
                queue_name=queue_name,
                priority=run.priority,
                available_at=timeout_at,
                concurrency_key=run.concurrency_key,
            )
            await uow.commit()

        logger.info(
            "job_handler_step_parked_waiting",
            tenant_id=scope.tenant_id,
            run_id=scope.run_id,
            step_run_id=claimed.context.step_run_id,
            wait_key=wait_outcome.wait_key,
            timeout_at=timeout_at.isoformat(),
        )
        return JobDisposition.WAITING

    async def _fail_retryable(
        self,
        *,
        claimed: ClaimedStepDTO,
        worker_id: str,
        code: StepFailureCode,
        detail: str,
        now: datetime,
    ) -> None:
        fail_res = await self._fail_step.execute(
            FailStepCommand(
                tenant_id=claimed.context.tenant_id,
                run_id=claimed.context.run_id,
                node_key=claimed.context.node_key,
                fencing_retry_count=claimed.context.retry_count,
                worker_id=worker_id,
                attempt_id=claimed.attempt_id,
                failure=RetryableFailure(code=code, detail=detail),
                now=now,
            )
        )
        if fail_res.is_err:
            logger.error(
                "job_handler_retryable_fail_commit_rejected",
                tenant_id=claimed.context.tenant_id,
                run_id=claimed.context.run_id,
                step_run_id=claimed.context.step_run_id,
                error=fail_res.unwrap_err().message,
            )

    async def _fail_terminal(
        self,
        *,
        claimed: ClaimedStepDTO,
        worker_id: str,
        code: StepFailureCode,
        detail: str,
        now: datetime,
    ) -> None:
        fail_res = await self._fail_step.execute(
            FailStepCommand(
                tenant_id=claimed.context.tenant_id,
                run_id=claimed.context.run_id,
                node_key=claimed.context.node_key,
                fencing_retry_count=claimed.context.retry_count,
                worker_id=worker_id,
                attempt_id=claimed.attempt_id,
                failure=TerminalFailure(code=code, detail=detail),
                now=now,
            )
        )
        if fail_res.is_err:
            logger.error(
                "job_handler_terminal_fail_commit_rejected",
                tenant_id=claimed.context.tenant_id,
                run_id=claimed.context.run_id,
                step_run_id=claimed.context.step_run_id,
                error=fail_res.unwrap_err().message,
            )


__all__ = [
    "ExecuteJobWorkerTickCommand",
    "JobHandlerExecutor",
    "JobWorkerTickResultDTO",
]
