"""Pure domain contracts for plain Python Job Handlers executed by the Durable Job Queue."""

from __future__ import annotations

import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum

from seedwork.domain.types import JsonDict

from orchestration.domain.constants import (
    EffectPolicy,
    NodeKind,
    Priority,
    StepFailureCode,
    WorkflowErrorCode,
)
from orchestration.domain.definition import NodeDefinition, RetryPolicy, WorkflowDefinition
from orchestration.domain.exceptions import DagValidationError, Result

HANDLER_NODE_KEY = "execute"
HANDLER_STEP_TYPE = "orchestration.job_handler"
DEFAULT_HANDLER_RETRY_POLICY = RetryPolicy()


class HandlerPriority(StrEnum):
    """Priority bulkhead lane for a registered Job Handler."""

    REALTIME = "REALTIME"
    BULK = "BULK"

    def to_priority(self) -> Priority:
        if self == HandlerPriority.BULK:
            return Priority.BULK
        return Priority.REALTIME


@dataclass(frozen=True, kw_only=True)
class HandlerExecutionScope:
    """Internal runtime scope passed to Composition Root bindings (never exposed to handler logic)."""

    tenant_id: str
    run_id: str
    step_run_id: str
    handler_id: str
    trace_id: str
    correlation_id: str | None = None
    trigger_id: str | None = None
    resource_scope_id: str | None = None
    context_metadata: JsonDict = field(default_factory=dict)
    idempotency_key: str = ""
    retry_count: int = 0
    tags: tuple[str, ...] = ()
    timeout: timedelta = timedelta(seconds=60)
    cancel_event: threading.Event | None = None


@dataclass(frozen=True)
class HandlerCompleted:
    """Handler succeeded and produced an output payload and optional external system ID."""

    output: JsonDict = field(default_factory=dict)
    external_id: str | None = None


@dataclass(frozen=True)
class HandlerSkipped:
    """Handler determined no action was needed and exited cleanly."""

    reason: str = "handler_skipped"


@dataclass(frozen=True)
class HandlerWaitDependency:
    """Handler requires an external dependency and parks durably with a mandatory bounded timeout."""

    wait_key: str
    timeout: timedelta
    reason: str = "dependency_not_ready"


@dataclass(frozen=True)
class HandlerRetryableFailure:
    """Handler encountered a transient failure that should be retried with backoff."""

    error_code: StepFailureCode
    message: str
    retry_after: timedelta | None = None


@dataclass(frozen=True)
class HandlerTerminalFailure:
    """Handler encountered a terminal domain or validation failure."""

    error_code: StepFailureCode
    message: str


HandlerOutcome = (
    HandlerCompleted
    | HandlerSkipped
    | HandlerWaitDependency
    | HandlerRetryableFailure
    | HandlerTerminalFailure
)

HandlerCallable = Callable[
    [JsonDict, HandlerExecutionScope],
    HandlerOutcome | Awaitable[HandlerOutcome],
]


@dataclass(frozen=True)
class HandlerSpec:
    """Immutable registration binding a string handler ID to a plain sync or async Python callable."""

    id: str
    name: str
    description: str
    fn: HandlerCallable
    priority: HandlerPriority = HandlerPriority.REALTIME
    retry_policy: RetryPolicy = DEFAULT_HANDLER_RETRY_POLICY
    timeout: timedelta = timedelta(minutes=2)
    tags: tuple[str, ...] = ()

    def validate(self) -> Result[HandlerSpec, DagValidationError]:
        if not self.id.strip():
            return Result.err(
                DagValidationError(
                    code=WorkflowErrorCode.DAG_VALIDATION_FAILED,
                    message="HandlerSpec id must be non-empty.",
                )
            )
        if not self.name.strip():
            return Result.err(
                DagValidationError(
                    code=WorkflowErrorCode.DAG_VALIDATION_FAILED,
                    message=f"HandlerSpec '{self.id}' name must be non-empty.",
                )
            )
        if self.timeout <= timedelta(0):
            return Result.err(
                DagValidationError(
                    code=WorkflowErrorCode.DAG_VALIDATION_FAILED,
                    message=f"HandlerSpec '{self.id}' timeout must be positive.",
                )
            )
        return Result.ok(self)

    def to_workflow_definition(self) -> Result[WorkflowDefinition, DagValidationError]:
        """Compile this single-callable HandlerSpec into a 1-node WorkflowDefinition for Postgres queuing."""
        val_res = self.validate()
        if val_res.is_err:
            return Result.err(val_res.unwrap_err())

        return WorkflowDefinition(
            workflow_id=self.id,
            version=1,
            nodes=(
                NodeDefinition(
                    node_key=HANDLER_NODE_KEY,
                    kind=NodeKind.TASK,
                    step_type=HANDLER_STEP_TYPE,
                    effect_policy=EffectPolicy.IDEMPOTENT_EFFECT,
                    retry_policy=self.retry_policy,
                    step_timeout=self.timeout,
                ),
            ),
            default_priority=self.priority.to_priority(),
            description=self.description,
        ).validate()


__all__ = [
    "DEFAULT_HANDLER_RETRY_POLICY",
    "HANDLER_NODE_KEY",
    "HANDLER_STEP_TYPE",
    "HandlerCallable",
    "HandlerCompleted",
    "HandlerExecutionScope",
    "HandlerOutcome",
    "HandlerPriority",
    "HandlerRetryableFailure",
    "HandlerSkipped",
    "HandlerSpec",
    "HandlerTerminalFailure",
    "HandlerWaitDependency",
]
