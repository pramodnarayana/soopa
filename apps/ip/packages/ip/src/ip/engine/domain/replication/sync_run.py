"""SyncRun traced aggregate root representing a scheduled or manual Data Plane pull sync execution."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import ClassVar

from seedwork.domain.exceptions import Result
from seedwork.utils import generate_id
from strace.domain import TracedAggregateRoot

from ip.engine.domain.constants import IpIdPrefix
from ip.engine.domain.enums import PipelineStage
from ip.engine.domain.exceptions import InvalidSyncRunStateError
from ip.engine.domain.replication.enums import SyncRunKind, SyncRunStatus
from ip.engine.domain.replication.events import (
    GenerationCompletedEvent,
    SyncRunCancelledEvent,
    SyncRunCompletedEvent,
    SyncRunFailedEvent,
    SyncRunRequestedEvent,
    SyncRunStartedEvent,
)
from ip.engine.domain.replication.stream_sync_state import is_cursor_advancing
from ip.engine.domain.trace.enums import IpTraceEventType, TraceEventStatus
from ip.engine.domain.trace.trace_event import IpTraceEvent


@dataclass(kw_only=True, eq=False)
class SyncRun(TracedAggregateRoot):
    """Data Plane Traced Aggregate Root tracking execution of a stream pull sync run."""

    ID_PREFIX: ClassVar[str] = IpIdPrefix.SYNC_RUN.value

    id: str
    connection_id: str
    stream: str
    kind: SyncRunKind
    generation_id: int
    status: SyncRunStatus = SyncRunStatus.PENDING
    start_checkpoint: str | None = None
    end_checkpoint: str | None = None
    pages_count: int = 0
    records_count: int = 0
    bytes_count: int = 0
    retry_count: int = 0
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @classmethod
    def create(
        cls,
        *,
        tenant_id: str,
        connection_id: str,
        stream: str,
        kind: SyncRunKind,
        generation_id: int = 1,
        start_checkpoint: str | None = None,
        trace_id: str | None = None,
        correlation_id: str | None = None,
    ) -> SyncRun:
        run_id = generate_id(cls.ID_PREFIX)
        resolved_trace_id = trace_id or generate_id(IpIdPrefix.TRACE.value)
        now = datetime.now(UTC)
        return cls(
            id=run_id,
            tenant_id=tenant_id,
            connection_id=connection_id,
            stream=stream,
            kind=kind,
            generation_id=generation_id,
            status=SyncRunStatus.PENDING,
            start_checkpoint=start_checkpoint,
            end_checkpoint=start_checkpoint,
            trace_id=resolved_trace_id,
            correlation_id=correlation_id,
            created_at=now,
            updated_at=now,
        )

    @classmethod
    def request(
        cls,
        *,
        tenant_id: str,
        connection_id: str,
        stream: str,
        kind: SyncRunKind,
        generation_id: int = 1,
        start_checkpoint: str | None = None,
        trace_id: str | None = None,
        correlation_id: str | None = None,
    ) -> SyncRun:
        """Creates a PENDING Data Plane SyncRun, staging outbox and trace lifecycle events."""
        run = cls.create(
            tenant_id=tenant_id,
            connection_id=connection_id,
            stream=stream,
            kind=kind,
            generation_id=generation_id,
            start_checkpoint=start_checkpoint,
            trace_id=trace_id,
            correlation_id=correlation_id,
        )
        run.add_domain_event(
            SyncRunRequestedEvent(
                tenant_id=tenant_id,
                connection_id=connection_id,
                stream=stream,
                kind=kind.value,
                trace_id=run.trace_id,
                correlation_id=correlation_id,
            )
        )
        run.add_trace_event(
            IpTraceEvent.create(
                tenant_id=tenant_id,
                trace_id=run.trace_id,
                correlation_id=correlation_id,
                event_type=IpTraceEventType.SYNC_RUN_REQUESTED.value,
                stage=PipelineStage.INGEST,
                status=TraceEventStatus.SUCCESS,
                summary_message=(
                    f"Pull sync run '{run.id}' ({kind.value}) queued for stream '{stream}'."
                ),
                extra_metadata={
                    "sync_run_id": run.id,
                    "connection_id": connection_id,
                    "stream": stream,
                    "kind": kind.value,
                    "generation_id": generation_id,
                    "sync_run_status": SyncRunStatus.PENDING.value,
                },
            )
        )
        return run

    def start(self) -> Result[SyncRun, InvalidSyncRunStateError]:
        """Transitions from PENDING to RUNNING, emitting outbox and trace lifecycle events."""
        if self.status != SyncRunStatus.PENDING:
            return Result.fail(
                InvalidSyncRunStateError(
                    run_id=self.id,
                    current_status=self.status.value,
                    attempted_action="start",
                    message=f"Cannot start sync run in state '{self.status}'. Must be PENDING.",
                )
            )
        now = datetime.now(UTC)
        self.status = SyncRunStatus.RUNNING
        self.started_at = now
        self.updated_at = now
        self.add_domain_event(
            SyncRunStartedEvent(
                run_id=self.id,
                tenant_id=self.tenant_id,
                connection_id=self.connection_id,
                stream=self.stream,
                kind=self.kind.value,
                generation_id=self.generation_id,
                start_checkpoint=self.start_checkpoint,
                trace_id=self.trace_id,
            )
        )
        self.add_trace_event(
            IpTraceEvent.create(
                tenant_id=self.tenant_id,
                trace_id=self.trace_id,
                correlation_id=self.correlation_id,
                event_type=IpTraceEventType.SYNC_RUN_STARTED.value,
                stage=PipelineStage.INGEST,
                status=TraceEventStatus.SUCCESS,
                summary_message=(
                    f"Pull sync run '{self.id}' started reading stream '{self.stream}'."
                ),
                extra_metadata={
                    "sync_run_id": self.id,
                    "connection_id": self.connection_id,
                    "stream": self.stream,
                    "kind": self.kind.value,
                    "start_checkpoint": self.start_checkpoint,
                    "sync_run_status": SyncRunStatus.RUNNING.value,
                },
            )
        )
        return Result.ok(self)

    def record_page(
        self,
        *,
        records_in_page: int,
        bytes_size: int,
        next_checkpoint: str | None = None,
    ) -> Result[SyncRun, InvalidSyncRunStateError]:
        """Records page metrics and advances the run's end_checkpoint and heartbeat timestamp."""
        if self.status != SyncRunStatus.RUNNING:
            return Result.fail(
                InvalidSyncRunStateError(
                    run_id=self.id,
                    current_status=self.status.value,
                    attempted_action="record_page",
                    message=f"Cannot record page on sync run in state '{self.status}'.",
                )
            )
        self.pages_count += 1
        self.records_count += records_in_page
        self.bytes_count += bytes_size
        if next_checkpoint is not None and is_cursor_advancing(
            self.end_checkpoint, next_checkpoint
        ):
            self.end_checkpoint = next_checkpoint
        self.updated_at = datetime.now(UTC)
        return Result.ok(self)

    def record_retry(self) -> None:
        """Records an intermediate retry attempt."""
        self.retry_count += 1
        self.updated_at = datetime.now(UTC)

    def succeed(
        self, end_checkpoint: str | None = None
    ) -> Result[SyncRun, InvalidSyncRunStateError]:
        """Marks run as SUCCEEDED, emitting completion, trace, and generation events."""
        if self.status != SyncRunStatus.RUNNING:
            return Result.fail(
                InvalidSyncRunStateError(
                    run_id=self.id,
                    current_status=self.status.value,
                    attempted_action="succeed",
                    message=f"Cannot succeed sync run in state '{self.status}'. Must be RUNNING.",
                )
            )
        if end_checkpoint is not None:
            self.end_checkpoint = end_checkpoint
        now = datetime.now(UTC)
        self.status = SyncRunStatus.SUCCEEDED
        self.finished_at = now
        self.updated_at = now
        self.add_domain_event(
            SyncRunCompletedEvent(
                run_id=self.id,
                tenant_id=self.tenant_id,
                connection_id=self.connection_id,
                stream=self.stream,
                kind=self.kind.value,
                generation_id=self.generation_id,
                end_checkpoint=self.end_checkpoint,
                pages_count=self.pages_count,
                records_count=self.records_count,
                bytes_count=self.bytes_count,
                trace_id=self.trace_id,
            )
        )
        self.add_trace_event(
            IpTraceEvent.create(
                tenant_id=self.tenant_id,
                trace_id=self.trace_id,
                correlation_id=self.correlation_id,
                event_type=IpTraceEventType.SYNC_RUN_COMPLETED.value,
                stage=PipelineStage.INGEST,
                status=TraceEventStatus.SUCCESS,
                summary_message=(
                    f"Pull sync run '{self.id}' completed for stream '{self.stream}' "
                    f"({self.records_count} records across {self.pages_count} pages)."
                ),
                extra_metadata={
                    "sync_run_id": self.id,
                    "connection_id": self.connection_id,
                    "stream": self.stream,
                    "pages_count": self.pages_count,
                    "records_count": self.records_count,
                    "bytes_count": self.bytes_count,
                    "end_checkpoint": self.end_checkpoint,
                    "sync_run_status": SyncRunStatus.SUCCEEDED.value,
                },
            )
        )
        if self.kind == SyncRunKind.FULL_REFRESH:
            self.add_domain_event(
                GenerationCompletedEvent(
                    tenant_id=self.tenant_id,
                    connection_id=self.connection_id,
                    stream=self.stream,
                    generation_id=self.generation_id,
                    trace_id=self.trace_id,
                )
            )
        return Result.ok(self)

    def fail(
        self, error_code: str, error_message: str
    ) -> Result[SyncRun, InvalidSyncRunStateError]:
        """Marks run as FAILED with error context, emitting outbox and trace events."""
        if self.status in (
            SyncRunStatus.SUCCEEDED,
            SyncRunStatus.FAILED,
            SyncRunStatus.CANCELLED,
            SyncRunStatus.SKIPPED_ALREADY_ACTIVE,
        ):
            return Result.fail(
                InvalidSyncRunStateError(
                    run_id=self.id,
                    current_status=self.status.value,
                    attempted_action="fail",
                    message=f"Cannot fail sync run in terminal state '{self.status}'.",
                )
            )
        now = datetime.now(UTC)
        self.status = SyncRunStatus.FAILED
        self.error_code = error_code
        self.error_message = error_message
        self.finished_at = now
        self.updated_at = now
        self.add_domain_event(
            SyncRunFailedEvent(
                run_id=self.id,
                tenant_id=self.tenant_id,
                connection_id=self.connection_id,
                stream=self.stream,
                kind=self.kind.value,
                generation_id=self.generation_id,
                error_code=error_code,
                error_message=error_message,
                trace_id=self.trace_id,
            )
        )
        self.add_trace_event(
            IpTraceEvent.create(
                tenant_id=self.tenant_id,
                trace_id=self.trace_id,
                correlation_id=self.correlation_id,
                event_type=IpTraceEventType.SYNC_RUN_FAILED.value,
                stage=PipelineStage.INGEST,
                status=TraceEventStatus.FAILED,
                summary_message=(
                    f"Pull sync run '{self.id}' failed for stream '{self.stream}': {error_message}"
                ),
                error_details={
                    "error_code": error_code,
                    "error_message": error_message,
                },
                extra_metadata={
                    "sync_run_id": self.id,
                    "connection_id": self.connection_id,
                    "stream": self.stream,
                    "sync_run_status": SyncRunStatus.FAILED.value,
                },
            )
        )
        return Result.ok(self)

    def cancel(
        self,
        reason: str = "User cancelled",
        *,
        actor: str = "USER",
    ) -> Result[SyncRun, InvalidSyncRunStateError]:
        """Cancels an active or pending sync run and records cancellation trace event."""
        if self.status in (
            SyncRunStatus.SUCCEEDED,
            SyncRunStatus.FAILED,
            SyncRunStatus.CANCELLED,
            SyncRunStatus.SKIPPED_ALREADY_ACTIVE,
        ):
            return Result.fail(
                InvalidSyncRunStateError(
                    run_id=self.id,
                    current_status=self.status.value,
                    attempted_action="cancel",
                    message=f"Cannot cancel sync run in terminal state '{self.status}'.",
                )
            )
        now = datetime.now(UTC)
        self.status = SyncRunStatus.CANCELLED
        self.error_message = reason
        self.finished_at = now
        self.updated_at = now
        self.add_domain_event(
            SyncRunCancelledEvent(
                run_id=self.id,
                tenant_id=self.tenant_id,
                connection_id=self.connection_id,
                stream=self.stream,
                kind=self.kind.value,
                generation_id=self.generation_id,
                reason=reason,
                trace_id=self.trace_id,
            )
        )
        self.add_trace_event(
            IpTraceEvent.create(
                tenant_id=self.tenant_id,
                trace_id=self.trace_id,
                correlation_id=self.correlation_id,
                actor=actor,
                event_type=IpTraceEventType.SYNC_RUN_CANCELLED.value,
                stage=PipelineStage.INGEST,
                status=TraceEventStatus.FAILED,
                summary_message=(
                    f"Pull sync run '{self.id}' cancelled for stream '{self.stream}': {reason}"
                ),
                extra_metadata={
                    "sync_run_id": self.id,
                    "connection_id": self.connection_id,
                    "stream": self.stream,
                    "reason": reason,
                    "sync_run_status": SyncRunStatus.CANCELLED.value,
                },
            )
        )
        return Result.ok(self)
