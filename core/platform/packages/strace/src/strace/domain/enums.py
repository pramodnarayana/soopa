"""Domain enums for the centralized Soopa platform trace capability."""

from __future__ import annotations

from enum import StrEnum


class TraceStatus(StrEnum):
    """Generic lifecycle status of a distributed trace across bounded contexts."""

    PENDING = "PENDING"
    STARTED = "STARTED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class TraceEventType(StrEnum):
    """Generic canonical event types for platform-wide immutable audit ledger trace events."""

    RECEIVED = "RECEIVED"
    STARTED = "STARTED"
    PROCESSING_SUCCESSFUL = "PROCESSING_SUCCESSFUL"
    PROCESSING_FAILED = "PROCESSING_FAILED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    REPLAY_TRIGGERED = "REPLAY_TRIGGERED"


DEAD_LETTERED_TRACE_STATUS = "DEAD_LETTERED"
REJECTED_TRACE_STATUS = "REJECTED"
TERMINAL_FAILURE_TRACE_STATUSES: frozenset[str] = frozenset(
    {
        TraceStatus.FAILED.value,
        DEAD_LETTERED_TRACE_STATUS,
        REJECTED_TRACE_STATUS,
    }
)


__all__ = [
    "DEAD_LETTERED_TRACE_STATUS",
    "REJECTED_TRACE_STATUS",
    "TERMINAL_FAILURE_TRACE_STATUSES",
    "TraceEventType",
    "TraceStatus",
]
