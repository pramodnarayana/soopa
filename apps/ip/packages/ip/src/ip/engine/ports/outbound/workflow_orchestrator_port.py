"""Outbound port abstracting durable workflow execution and dispatch."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from seedwork.domain.types import JsonDict

from ip.engine.domain.exceptions import IpError, Result


@dataclass(frozen=True, kw_only=True)
class StartWorkflowRunCommand:
    """Command to start or deduplicate a durable workflow execution run."""

    tenant_id: str
    workflow_id: str
    workflow_version: int | None = None
    idempotency_key: str | None = None
    input_payload: JsonDict
    trace_id: str
    correlation_id: str | None = None
    stitch_id: str | None = None
    target_connection_id: str | None = None
    context_metadata: JsonDict = field(default_factory=dict)
    parent_run_id: str | None = None
    parent_trace_id: str | None = None
    original_trace_id: str | None = None
    replay_count: int = 0
    concurrency_key: str | None = None
    deduplicate_if_exists: bool = True
    now: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class StartWorkflowRunResultDTO:
    """Summary outcome of starting a durable workflow run."""

    run_id: str
    was_deduplicated: bool


class WorkflowOrchestratorPort(Protocol):
    """Outbound port implemented by workflow engine adapters."""

    async def start_run(
        self, command: StartWorkflowRunCommand
    ) -> Result[StartWorkflowRunResultDTO, IpError]:
        """Start a new workflow run or deduplicate against an existing run."""
        ...


__all__ = [
    "StartWorkflowRunCommand",
    "StartWorkflowRunResultDTO",
    "WorkflowOrchestratorPort",
]
